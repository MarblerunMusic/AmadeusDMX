"""Saved form edits reach directors without being written into the automatic analysis cache."""

import copy
from types import SimpleNamespace

import numpy as np
import pytest

from amadeus import pipeline
from amadeus.audio import analysis, edits, form, genre, halftime, stems
from amadeus.director import RuleDirector, direct
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.llm import OpenAIDirector
from amadeus.director.prompt import build_prompt
from amadeus.director.style import style_for
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine
from amadeus.engine.timecode import TimecodeMixin
from amadeus.rig.loader import load_rig
from tests.synthetic import synthetic_analysis


@pytest.fixture
def cached_track(tmp_path, monkeypatch):
    source = tmp_path / "song.m4a"
    source.write_bytes(b"original audio")
    decoded = tmp_path / "decoded.wav"
    decoded.write_bytes(b"decoded audio")
    npz, meta = tmp_path / "cached.npz", tmp_path / "cached.json"
    npz.touch()
    meta.touch()
    automatic = synthetic_analysis()
    automatic.path = str(decoded)
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(analysis, "readable_audio", lambda path, cache: decoded)
    monkeypatch.setattr(analysis, "cache_paths", lambda path, cache, tempo=None: (npz, meta))
    monkeypatch.setattr(analysis, "_load", lambda *args: copy.deepcopy(automatic))
    monkeypatch.setattr(analysis, "_with_notes", lambda a, path: a)
    monkeypatch.setattr(analysis, "_with_vocal_pickups", lambda a, path: None)
    monkeypatch.setattr(form, "facts", lambda a, path: {"song": False})
    monkeypatch.setattr(genre, "detect", lambda a, song: genre.GenreCall("techno", "you"))
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    return source, automatic


@pytest.mark.parametrize(
    "director",
    [
        RuleDirector(),
        RuleDirector(style=style_for("hardstyle")),
        TimecodeDirector(),
        LightshowDirector(),
        CinematicDirector(),
    ],
)
def test_saved_section_follows_exact_boundaries_through_planning(cached_track, director):
    source, automatic = cached_track
    phrase = automatic.phrases[2]
    start, end = phrase.start + 2.0, phrase.end - 2.0
    saved = edits.SongEdits(automatic.duration, (edits.Section(start, end, "breakdown"),))
    edits.save(edits.identify(source), saved, scope="shared")

    a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    chosen = [p for p in a.phrases if p.manual_section]
    assert [(p.start, p.end, p.manual_section) for p in chosen] == [(start, end, "breakdown")]
    assert [p.manual_section for p in a.phrases if p.end <= start or p.start >= end] == [""] * (len(a.phrases) - 1)
    plan = direct(a, director, verbose=False)
    decision = next(d for d in plan if d.start == start)
    assert (decision.start, decision.end, decision.section) == (start, end, "breakdown")
    assert automatic.phrases[2].start == phrase.start  # the cached, automatic analysis wasn't modified


def test_label_changes_get_a_new_plan_and_removing_edits_restores_automatic(cached_track):
    source, automatic = cached_track
    p = automatic.phrases[2]
    track = edits.identify(source)
    auto_key = pipeline._sections_key(analysis.analyze(source, cache_dir=source.parent, verbose=False))
    keys = []
    for label in ("verse", "chorus"):
        edits.save(track, edits.SongEdits(automatic.duration, (edits.Section(p.start, p.end, label),)), scope="copy")
        a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
        keys.append(pipeline._sections_key(a))
        assert direct(a, RuleDirector(), verbose=False)[2].section == label
    assert len({auto_key, *keys}) == 3
    edits.use_shared(track)
    restored = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    assert pipeline._sections_key(restored) == auto_key
    assert all(not p.manual_section for p in restored.phrases)


def test_identical_copies_can_plan_different_sections(cached_track):
    source, automatic = cached_track
    other = source.with_name("copy.m4a")
    other.write_bytes(source.read_bytes())
    p = automatic.phrases[2]
    edits.save(
        edits.identify(source),
        edits.SongEdits(automatic.duration, (edits.Section(p.start, p.end, "verse"),)),
        scope="shared",
    )
    edits.save(
        edits.identify(other),
        edits.SongEdits(automatic.duration, (edits.Section(p.start, p.end, "chorus"),)),
        scope="copy",
    )
    first = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    second = analysis.analyze(other, cache_dir=source.parent, verbose=False)
    assert direct(first, RuleDirector(), verbose=False)[2].section == "verse"
    assert direct(second, RuleDirector(), verbose=False)[2].section == "chorus"
    assert pipeline._sections_key(first) != pipeline._sections_key(second)


def test_manual_drop_only_starts_once_and_non_drop_clears_an_automatic_drop():
    a = synthetic_analysis()
    start, end = a.phrases[2].start + 1, a.phrases[4].end - 1
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(start, end, "drop"),)))
    chosen = [p for p in a.phrases if p.manual_section]
    assert sum(p.drop_score >= 0.6 for p in chosen) == 1
    assert chosen[0].start == start

    b = synthetic_analysis()
    p = b.phrases[3]
    edits.apply(b, edits.SongEdits(b.duration, (edits.Section(p.start, p.end, "verse"),)))
    assert b.phrases[3].drop_score == 0
    assert direct(b, RuleDirector(), verbose=False)[3].section == "verse"


def test_a_manual_boundary_is_not_moved_earlier_by_an_automatic_pickup():
    a = synthetic_analysis()
    p = a.phrases[2]
    p.pickup_beats, p.pickup_kind, p.pickup_start = 2, "early", p.start - 1
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start, p.end, "verse"),)))
    assert a.phrases[2].pickup_beats == 0


def test_model_cannot_override_the_users_section(monkeypatch):
    a = synthetic_analysis()
    p = a.phrases[2]
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start, p.end, "verse"),)))
    director = OpenAIDirector.__new__(OpenAIDirector)
    director.groups, director.lasers, director.screen = [], [], False
    director.style, director.theme, director.fog, director.outdoor = style_for("hardstyle"), None, False, False
    director.fallback = RuleDirector(style=director.style)
    director.questions, director.base_questions = [], []
    monkeypatch.setattr(director, "_ask", lambda prompt: {"section": {"type": "choice", "choice": "drop"}})
    plan = direct(a, director, verbose=False)
    assert plan[2].section == "verse"


def test_drop_at_track_start_can_be_described_to_the_model():
    a = synthetic_analysis()
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(0, 5, "drop"),)))
    assert "operator set this section to drop" in build_prompt(a, 0, [])


def test_the_engine_switches_at_the_manually_chosen_boundary(cached_track):
    source, automatic = cached_track
    p = automatic.phrases[2]
    start, end = p.start + 2.0, p.end - 2.0
    edits.save(
        edits.identify(source),
        edits.SongEdits(automatic.duration, (edits.Section(start, end, "breakdown"),)),
        scope="shared",
    )
    a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    plan = direct(a, RuleDirector(), verbose=False)
    engine = Engine(a, plan, load_rig("tests/sets/showcase.json"), real_output=False)
    assert engine.decision_at(start - 0.001)[1].section != "breakdown"
    assert engine.decision_at(start)[1].section == "breakdown"
    assert engine.decision_at(end)[1].section != "breakdown"


def test_timecode_cache_includes_manual_labels_even_when_the_plan_looks_the_same(monkeypatch):
    a = synthetic_analysis()
    a.path = ""
    plan = direct(a, TimecodeDirector(), verbose=False)
    engine = SimpleNamespace(
        rig={"elements": []},
        a=a,
        tc_calm=False,
        tc_feel=0,
        tc_drive=0,
        plan=plan,
        head_pos=[],
        tc_hz=1,
        tc_gap=0,
        lead_ids=(),
    )
    a.phrases[2].manual_section = "prechorus"
    first = TimecodeMixin.tc_key(engine)
    a.phrases[2].manual_section = "buildup"
    assert TimecodeMixin.tc_key(engine) != first


def test_invalid_duration_is_reported_without_mutating_the_analysis():
    a = synthetic_analysis()
    before = copy.deepcopy(a.phrases)
    with pytest.raises(ValueError, match="duration"):
        edits.apply(a, edits.SongEdits(a.duration + 1, (edits.Section(0, 1, "intro"),)))
    assert a.phrases == before


def test_split_spans_are_measured_from_their_own_audio():
    a = synthetic_analysis()
    p = a.phrases[2]
    middle = (p.start + p.end) / 2
    frames = np.arange(len(a.rms_db)) / a.fps
    a.rms_db = np.where(frames < middle, -50.0, -10.0)
    a.bands_db = {name: a.rms_db.copy() for name in a.bands_db}
    a.stutter_strength = np.where(frames < middle, 0.1, 0.9)
    a.lead_tonal = np.where(frames < middle, 0.2, 0.8)
    kicks = a.beats[a.beats >= middle]
    a.onsets["kick"] = (kicks, np.ones(len(kicks)))
    p.vocal = 0.5
    fps = 10.0
    vocal_t = np.arange(int(a.duration * fps) + 1) / fps
    sung = vocal_t >= middle
    vocal = (sung, np.ones(len(sung), dtype=bool), fps)
    a.instruments = {
        "t": np.array([p.start + 1, middle + 1]),
        "probs": np.array([[0.9, 0.05], [0.05, 0.9]]),
        "names": ["synth", "guitar"],
    }

    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(middle, p.end, "chorus"),)), vocal=vocal)
    first = next(part for part in a.phrases if part.start == p.start)
    second = next(part for part in a.phrases if part.start == middle)
    assert first.loudness_pct < second.loudness_pct
    assert first.low_pct < second.low_pct
    assert (first.kick_ratio, second.kick_ratio) == (0.0, 1.0)
    assert (first.stutter, second.stutter) == (0.1, 0.9)
    assert (first.lead_presence, second.lead_presence) == (0.2, 0.8)
    assert (first.vocal, second.vocal) == (0.0, 1.0)
    assert (first.instruments, second.instruments) == ("synth 0.90", "guitar 0.90")


def test_label_only_changes_preserve_existing_measurements():
    a = synthetic_analysis()
    p = copy.deepcopy(a.phrases[2])
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start, p.end, "verse"),)))
    result = a.phrases[2]
    assert (result.bars, result.bpm, result.loudness_pct, result.kick_ratio, result.brightness_trend) == (
        p.bars,
        p.bpm,
        p.loudness_pct,
        p.kick_ratio,
        p.brightness_trend,
    )


def test_split_uses_separated_vocals_after_reloading_analysis(cached_track, monkeypatch):
    source, automatic = cached_track
    p = automatic.phrases[2]
    middle = (p.start + p.end) / 2
    edits.save(
        edits.identify(source),
        edits.SongEdits(automatic.duration, (edits.Section(middle, p.end, "verse"),)),
        scope="shared",
    )
    before = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    fps = 10.0
    vocal_t = np.arange(int(automatic.duration * fps) + 1) / fps
    sung = vocal_t >= middle
    monkeypatch.setattr(stems, "vocal_presence", lambda path: (sung, np.ones(len(sung), bool), fps))

    def facts(a, path):
        a.phrases[2].vocal = 0.5
        return {"song": False}

    monkeypatch.setattr(form, "facts", facts)
    a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    assert next(part for part in a.phrases if part.start == p.start).vocal == 0.0
    assert next(part for part in a.phrases if part.start == middle).vocal == 1.0
    assert pipeline._sections_key(a) != pipeline._sections_key(before)


def test_missing_vocal_data_does_not_partially_apply_edits():
    a = synthetic_analysis()
    a.phrases[2].vocal = 0.5
    before = copy.deepcopy(a.phrases)
    p = a.phrases[2]
    with pytest.raises(ValueError, match="vocal analysis"):
        edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start + 1, p.end, "verse"),)))
    assert a.phrases == before


def test_subframe_section_at_the_end_has_finite_measurements():
    a = synthetic_analysis()
    start = a.duration - 0.001
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(start, a.duration, "outro"),)))
    p = a.phrases[-1]
    assert p.start == start
    assert np.isfinite([p.loudness_pct, p.low_pct, p.stutter, p.lead_presence]).all()


def test_splitting_without_a_beatgrid_keeps_measurements_finite():
    a = synthetic_analysis()
    a.beats = np.array([])
    a.downbeats = np.array([], dtype=int)
    p = a.phrases[2]
    middle = (p.start + p.end) / 2
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(middle, p.end, "verse"),)))
    split = next(part for part in a.phrases if part.start == middle)
    assert np.isfinite([split.bpm, split.loudness_pct, split.kick_ratio, split.stutter]).all()


def test_manual_plan_key_changes_when_stems_change_the_measured_music():
    a = synthetic_analysis()
    a.phrases[2].manual_section = "verse"
    first = pipeline._sections_key(a)
    a.phrases[2].vocal = 0.75
    second = pipeline._sections_key(a)
    a.synth_notes = (np.array([1.0]), np.array([0.5]), np.array([0.8]))
    third = pipeline._sections_key(a)
    assert len({first, second, third}) == 3
