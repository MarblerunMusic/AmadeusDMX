"""Saved form edits reach directors without being written into the automatic analysis cache."""

import copy
import hashlib
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from amadeus import pipeline, system
from amadeus.audio import analysis, edits, form, genre, halftime, ramps, stems
from amadeus.director import RuleDirector, direct, lightshow
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.llm import OpenAIDirector
from amadeus.director.prompt import build_prompt
from amadeus.director.style import Style, style_for
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine
from amadeus.engine.cinematic import CinematicMixin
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


@pytest.mark.parametrize("edge", ["start", "before", "first", "last", "after", "end"])
def test_saved_sections_respect_track_edges_through_planning(cached_track, edge):
    source, automatic = cached_track
    first, last = automatic.phrases[0], automatic.phrases[-1]
    intervals = {
        "start": (0.0, 0.2),
        "before": (0.1, 0.2),
        "first": (first.start, first.end),
        "last": (last.start, last.end),
        "after": (automatic.duration - 0.2, automatic.duration - 0.1),
        "end": (automatic.duration - 0.2, automatic.duration),
    }
    start, end = intervals[edge]
    edits.save(edits.identify(source), edits.SongEdits(
        automatic.duration, (edits.Section(start, end, "prechorus"),)
    ), scope="shared")
    a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    rig = load_rig("tests/sets/small.json")
    for director in (RuleDirector(), TimecodeDirector()):
        engine = Engine(a, direct(a, director, verbose=False), rig, real_output=False)
        if start > 0:
            assert engine.decision_at(start - 0.01)[1].section != "prechorus"
        assert engine.decision_at(start)[1].section == "prechorus"
        assert engine.decision_at(end - 0.01)[1].section == "prechorus"
        if end < automatic.duration:
            assert engine.decision_at(end)[1].section != "prechorus"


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


@pytest.mark.parametrize("section", ["verse", "verse2", "prechorus", "instrumental", "instrumental2", "middle"])
def test_model_cannot_override_the_users_section(monkeypatch, section):
    a = synthetic_analysis()
    p = a.phrases[2]
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start, p.end, section),)))
    director = OpenAIDirector.__new__(OpenAIDirector)
    director.groups, director.lasers, director.screen = [], [], False
    director.style, director.theme, director.fog, director.outdoor = style_for("hardstyle"), None, False, False
    director.other_groups = None
    director.fallback = RuleDirector(style=director.style)
    director.questions, director.base_questions = [], []
    monkeypatch.setattr(director, "_ask", lambda prompt: {"section": {"type": "choice", "choice": "drop"}})
    plan = direct(a, director, verbose=False)
    assert plan[2].section == section


@pytest.mark.parametrize("section", ["prechorus", "instrumental", "verse2", "instrumental2", "middle"])
def test_song_sections_reach_directors_and_engine_with_exact_boundaries(cached_track, section):
    source, automatic = cached_track
    phrase = automatic.phrases[2]
    start, end = phrase.start + 2.0, phrase.end - 2.0
    edits.save(edits.identify(source), edits.SongEdits(
        automatic.duration, (edits.Section(start, end, section),)
    ), scope="shared")
    a = analysis.analyze(source, cache_dir=source.parent, verbose=False)
    expected = "-songparts1" if section in ("prechorus", "instrumental") else "-songparts2"
    assert expected in pipeline._sections_key(a)
    for director in (RuleDirector(), RuleDirector(style=style_for("hardstyle")),
                     TimecodeDirector(), LightshowDirector(), CinematicDirector()):
        plan = direct(a, director, verbose=False)
        decision = next(d for d in plan if d.start == start)
        assert (decision.end, decision.section) == (end, section)
    plan = direct(a, RuleDirector(), verbose=False)
    engine = Engine(a, plan, load_rig("tests/sets/showcase.json"), real_output=False)
    assert engine.decision_at(start)[1].section == section
    assert engine.decision_at(end)[1].section != section
    assert engine.render((start + end) / 2)[1]


@pytest.mark.parametrize("section", ["prechorus", "instrumental"])
def test_automatically_detected_song_parts_keep_their_own_sections(monkeypatch, section):
    a = synthetic_analysis()
    a.form = "song"
    a.phrases[2].part = section
    a.phrases[2].drop_score = a.phrases[3].drop_score = 0
    ai = OpenAIDirector.__new__(OpenAIDirector)
    ai.groups, ai.lasers, ai.screen = [], [], False
    ai.style, ai.theme, ai.fog, ai.outdoor = None, None, False, False
    ai.other_groups = None
    ai.fallback = RuleDirector()
    ai.questions, ai.base_questions = [], []
    monkeypatch.setattr(ai, "_ask", lambda prompt: {"section": {"type": "choice", "choice": "groove"}})
    for director in (RuleDirector(), TimecodeDirector(), ai):
        assert direct(a, director, verbose=False)[2].section == section
    assert "-songparts1" in pipeline._sections_key(a)


@pytest.mark.parametrize(("section", "family"), [("prechorus", "buildup"), ("instrumental", "groove")])
def test_new_sections_inherit_style_settings_without_losing_their_names(section, family):
    style = Style("test", "", ("warm",), always={family: {"intensity": 2}, section: {"head_light": "pulse"}},
                  looks={family: {"movement": "sweep"}})
    d = SimpleNamespace(section=section, intensity=0, head_light="steady", movement="still")
    assert style.enforce(d, 0)
    assert style.own_look(d)
    assert (d.section, d.intensity, d.head_light, d.movement) == (section, 2, "pulse", "sweep")


def test_new_song_parts_invalidate_only_affected_plan_keys():
    a = synthetic_analysis()
    starts = ",".join(f"{p.start:.2f}" for p in a.phrases)
    old_key = "p" + hashlib.sha1(starts.encode()).hexdigest()[:6]
    assert pipeline._sections_key(a) == old_key
    a.phrases[2].part = "prechorus"
    assert pipeline._sections_key(a) == old_key + "-songparts1"
    a.phrases[2].part = "instrumental"
    assert pipeline._sections_key(a) == old_key + "-songparts1-songparts2"


def test_instrumental_and_second_sections_have_distinct_rule_lighting():
    a = synthetic_analysis()
    phrase = a.phrases[2]
    phrase.loudness_pct = 90
    phrase.drop_score = a.phrases[3].drop_score = 0
    decisions = {}
    for section in ("instrumental", "instrumental2", "verse2", "middle"):
        phrase.manual_section = section
        decisions[section] = RuleDirector().decide(a, 2, [])
    assert decisions["instrumental"].intensity < decisions["instrumental2"].intensity
    assert decisions["middle"].intensity < decisions["verse2"].intensity
    assert decisions["instrumental"].par_base != "full"
    assert decisions["middle"].movement in ("sweep", "circle", "nod")


def test_song_sections_shape_lightshow_and_cinematic_orchestration():
    a = synthetic_analysis()
    phrase = a.phrases[2]
    phrase.loudness_pct = sorted(p.loudness_pct for p in a.phrases)[len(a.phrases) // 2]
    engine = CinematicMixin()
    engine.a, engine.cine_sections = a, []
    lightshow_ranks, cinematic_ranks = {}, {}
    a.phrases[0].manual_section = "verse2"
    for section in ("middle", "verse", "verse2", "instrumental", "instrumental2", "chorus"):
        phrase.manual_section = section
        lightshow_ranks[section] = lightshow.ranks(a)[2]
        cinematic_ranks[section] = engine._orchestrate(2)["rank"]
    for ranks in (lightshow_ranks, cinematic_ranks):
        assert ranks["middle"] < ranks["verse"] < ranks["verse2"] < ranks["chorus"]
        assert ranks["instrumental"] < ranks["instrumental2"] < ranks["chorus"]
    phrase.manual_section = "middle"
    assert CinematicDirector().decide(a, 2, []).palette == "ice"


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


def test_offline_preparation_and_saved_edits_reach_real_shows(tmp_path, monkeypatch):
    from amadeus.audio import hits, instruments, notes
    from amadeus.show.tracks import TrackShows
    from amadeus.timecode import build, tape

    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(pipeline, "CACHE", cache)
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "stems")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(tape, "DIR", tmp_path / "shows")
    monkeypatch.setattr(notes, "available", lambda: False)
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(genre, "from_model", lambda *args: pytest.fail("unexpected online genre lookup"))
    load_hits = hits.load_or_detect
    monkeypatch.setattr(hits, "load_or_detect", lambda path: load_hits(path, cache))

    automatic = analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    genre.set_track_override(song, "techno")
    start, end = 2.0, 7.0
    track = edits.identify(song)
    rig = load_rig("tests/sets/small.json")
    legacy = tape.DIR / f"song.{tape.rig_id(rig)}.timecode.json"
    legacy.parent.mkdir()
    legacy.write_text('{"legacy":true}', encoding="utf-8")

    for label in ("instrumental", "prechorus"):
        edits.save(track, edits.SongEdits(automatic.duration, (edits.Section(start, end, label),)), scope="copy")
        for director in ("rules", "timecode"):
            a, plan = pipeline.get_plan(song, director, False, rig=rig)
            assert (a.genre, a.genre_source) == ("techno", "you")
            engine = Engine(a, plan, rig, real_output=False)
            assert engine.decision_at(start)[1].section == label
            assert engine.decision_at(end)[1].section != label
            if director == "timecode":
                assert any(s["name"] == label and s["start"] == start for s in engine.tc_tape["sections"])
                assert tape.load(tape.path_for(song, rig))["key"] == engine.tc_tape["key"]

    previous_key = engine.tc_tape["key"]
    genre.set_track_override(song, "house")
    analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True, _refresh=True)
    npz, metadata = analysis.cache_paths(song, cache)
    assert not any(p.manual_section for p in analysis._load(npz, metadata).phrases)
    a, plan = pipeline.get_plan(song, "timecode", False, rig=rig)
    updated = Engine(a, plan, rig, real_output=False)
    assert (a.genre, a.genre_source) == ("house", "you")
    assert updated.decision_at(start)[1].section == "prechorus"
    assert updated.tc_tape["key"] != previous_key

    genre.set_track_override(song, "rock")
    shows = TrackShows(rig, "rules", cache, real_output=False)
    monkeypatch.setattr(shows.repertoire, "apply", lambda file, style, plan, director: plan)
    shows.set_genre.genre_for("previous.wav", "techno", "you")
    live, live_plan = pipeline.get_plan(song, "rules", False, rig=rig, style_genre=shows._style_genre(str(song)))
    assert (live.genre, live.genre_source, live.form, live.style) == ("rock", "you", "song", "rock")
    shows._install(str(song), live, live_plan, "rules")
    assert shows.shows[str(song)][2].decision_at(start)[1].section == "prechorus"
    shows.named = "prydz-tomorrow"
    named, named_plan = pipeline.get_plan(song, "rules", False, rig=rig, style_genre=shows._style_genre(str(song)))
    assert (named.genre, named.form, named.style) == ("rock", "song", "prydz-tomorrow")
    assert Engine(named, named_plan, rig, real_output=False).decision_at(start)[1].section == "prechorus"

    monkeypatch.setattr(pipeline, "separate_now", lambda wav: None)
    show_path = build.run(song, "tests/sets/small.json", quiet=True)
    single, _ = pipeline.get_plan(song, "timecode", False, rig=rig)
    assert (single.genre, single.form) == ("rock", "song")
    assert any(s["name"] == "prechorus" and s["start"] == start for s in tape.load(show_path)["sections"])
    assert tape.load(show_path)["key"] != updated.tc_tape["key"]

    genre.set_track_override(song, "house")
    edits.use_shared(track)
    restored, _ = pipeline.get_plan(song, "rules", False, rig=rig)
    assert restored.genre == "house"
    assert not any(p.manual_section for p in restored.phrases)
    assert edits.load_file(song) is None
    assert legacy.read_text(encoding="utf-8") == '{"legacy":true}'

    for edge_start, edge_end in ((0.0, 0.2), (automatic.duration - 0.2, automatic.duration)):
        edits.save(track, edits.SongEdits(
            automatic.duration, (edits.Section(edge_start, edge_end, "prechorus"),)
        ), scope="copy")
        a, plan = pipeline.get_plan(song, "timecode", False, rig=rig)
        engine = Engine(a, plan, rig, real_output=False)
        assert engine.decision_at((edge_start + edge_end) / 2)[1].section == "prechorus"
        assert any(s["name"] == "prechorus" and s["start"] == edge_start and s["end"] == edge_end
                   for s in tape.load(show_path)["sections"])


def test_saved_choices_reach_a_running_show(tmp_path, monkeypatch):
    from amadeus.audio import vdj_grid
    from amadeus.show.tracks import TrackShows

    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(2205), 22050)
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: False)
    shows = TrackShows({"fixtures": []}, "rules", tmp_path)
    built = []
    monkeypatch.setattr(shows.pool, "submit", lambda fn, file, *args: fn(file, *args))
    monkeypatch.setattr(shows, "_direct", lambda file, done: built.append(file))
    file, on_deck = str(song), {str(song)}
    shows._note_choices(file)
    shows.shows[file] = (SimpleNamespace(duration=0.1), [], None, "rules")
    shows.set_genre.genre_for(file, "house", "sound")

    def look(loaded, audible=frozenset()):
        shows.looked = 0.0  # (due again)
        shows.apply_saved(set(loaded), set(audible))

    look(on_deck)
    assert not built  # loaded, nothing saved since

    genre.set_track_override(song, "techno")
    look(on_deck, audible=on_deck)
    assert not built  # a heard song keeps its show
    look(on_deck)
    assert built == [file]
    assert shows.set_genre.genre_for(file, "techno", "you") == "techno"
    assert shows.set_genre.recent == ["techno"]

    edits.save(edits.identify(song), edits.SongEdits(0.1, (edits.Section(0.0, 0.1, "drop"),)), scope="shared")
    look(set())  # off the decks: checked when loaded again
    assert built == [file]
    look(on_deck)
    assert built == [file, file]
    look(set())
    look(on_deck)
    assert built == [file, file]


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
        tc_reading=None,
        tc_wobbles=[],
        tc_struck=[],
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


def test_split_spans_measure_brightness_and_overlapping_ramps():
    a = synthetic_analysis()
    p = a.phrases[2]
    middle = (p.start + p.end) / 2
    t = np.arange(len(a.rms_db)) / a.fps
    a.centroid = 1000 + np.where(t < middle, (t - p.start) * 80, (p.end - t) * 80)
    a.tempo_ramps = [
        ramps.RampSpan(p.start, p.start + 3, 80, 160),
        ramps.RampSpan(middle, middle + 6, 160, 80),
    ]
    p.brightness_trend, p.ramp = 9999, 0.9

    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(middle, p.end, "verse"),)))
    first = next(part for part in a.phrases if part.start == p.start)
    second = next(part for part in a.phrases if part.start == middle)
    assert first.brightness_trend == pytest.approx(450, abs=2)
    assert second.brightness_trend == pytest.approx(-450, abs=2)
    assert first.ramp == pytest.approx(0.4)
    assert second.ramp == pytest.approx(-0.8)


def test_brightness_trend_is_measured_inside_one_bar():
    a = synthetic_analysis()
    p = a.phrases[2]
    start, end = p.start + 0.2, p.start + 1.2
    a.centroid = np.arange(len(a.rms_db)) / a.fps * 100
    edits.apply(a, edits.SongEdits(a.duration, (edits.Section(start, end, "verse"),)))
    piece = next(p for p in a.phrases if p.start == start)
    assert piece.brightness_trend == pytest.approx(50, abs=2)


@pytest.mark.parametrize("missing", ["centroid", "tempo_ramps"])
def test_split_reports_missing_source_detail_without_applying_edits(missing):
    a = synthetic_analysis()
    setattr(a, missing, None)
    before = copy.deepcopy(a.phrases)
    p = a.phrases[2]
    with pytest.raises(ValueError, match="brightness frames|tempo-ramp boundaries"):
        edits.apply(a, edits.SongEdits(a.duration, (edits.Section(p.start + 1, p.end, "verse"),)))
    assert a.phrases == before


def test_analysis_cache_preserves_ramp_intervals_and_brightness(tmp_path):
    a = synthetic_analysis()
    a.roll = np.zeros(0)
    a.pauses = np.zeros((0, 2))
    a.tempo_ramps = [ramps.RampSpan(1.25, 4.5, 120, 80)]
    npz, meta = tmp_path / "analysis.npz", tmp_path / "analysis.json"
    analysis._save(a, npz, meta)
    loaded = analysis._load(npz, meta)
    np.testing.assert_array_equal(loaded.centroid, a.centroid)
    assert loaded.tempo_ramps == a.tempo_ramps
    a.tempo_ramps = []
    analysis._save(a, npz, meta)
    assert analysis._load(npz, meta).tempo_ramps == []


@pytest.mark.parametrize("tempo", [None, "half"])
def test_legacy_cache_refreshes_only_when_an_edited_track_is_loaded(tmp_path, monkeypatch, tempo):
    source = tmp_path / "song.wav"
    sr, duration = 22050, 20
    t = np.arange(sr * duration) / sr
    audio = 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08))
    sf.write(source, audio, sr)
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(analysis, "_with_notes", lambda a, path: a)
    monkeypatch.setattr(analysis, "_with_vocal_pickups", lambda a, path: None)
    monkeypatch.setattr(form, "facts", lambda a, path: {"song": False})
    monkeypatch.setattr(genre, "detect", lambda a, song: genre.GenreCall("techno", "you"))
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(analysis.hardcore, "heard", lambda facts: False)
    monkeypatch.setattr(analysis.hardstyle, "heard", lambda facts: False)
    monkeypatch.setattr(analysis, "attack_offset", lambda *args: 0.125)
    grids = []

    def find_ramp(flux, fps, grid):
        grids.append(grid.copy())
        return [ramps.Ramp(4.0, 7.0, 80, 140, np.arange(4.0, 7.0, 0.3))]

    monkeypatch.setattr(ramps, "find", find_ramp)

    automatic = analysis.analyze(source, cache_dir=tmp_path, verbose=False, tempo=tempo)
    npz, meta = analysis.cache_paths(source, tmp_path, tempo)
    assert analysis._load(npz, meta).tempo_ramps == [ramps.RampSpan(4.125, 7.125, 80, 140)]
    with np.load(npz) as cache:
        legacy = {key: cache[key] for key in cache.files if key not in {"centroid", "tempo_ramps"}}
    system.save_npz(npz, **legacy)
    assert analysis._load(npz, meta).tempo_ramps is None

    calls = []
    spectral_features = analysis.spectral_features

    def count_features(path):
        calls.append(path)
        return spectral_features(path)

    monkeypatch.setattr(analysis, "spectral_features", count_features)
    unedited = analysis.analyze(source, cache_dir=tmp_path, verbose=False, tempo=tempo)
    assert calls == []
    assert unedited.phrases == automatic.phrases
    assert analysis._load(npz, meta).centroid is None

    p = automatic.phrases[0]
    start, end = p.start + (p.end - p.start) / 3, p.start + 2 * (p.end - p.start) / 3
    saved = edits.SongEdits(automatic.duration, (edits.Section(start, end, "verse"),))
    edits.save(edits.identify(source), saved, scope="shared")

    def fail_features(path):
        raise RuntimeError("Cannot read the audio")

    monkeypatch.setattr(analysis, "spectral_features", fail_features)
    with pytest.raises(RuntimeError, match="Cannot read the audio"):
        analysis.analyze(source, cache_dir=tmp_path, verbose=False, tempo=tempo)
    assert analysis._load(npz, meta).centroid is None
    assert edits.load_file(source).edits == saved

    monkeypatch.setattr(analysis, "spectral_features", count_features)
    updated = analysis.analyze(source, cache_dir=tmp_path, verbose=False, tempo=tempo)
    assert calls == [source]
    np.testing.assert_array_equal(grids[0], grids[1])
    assert [(p.start, p.end) for p in updated.phrases if p.manual_section] == [(start, end)]
    reloaded = analysis._load(npz, meta)
    assert reloaded.centroid is not None
    assert reloaded.tempo_ramps == [ramps.RampSpan(4.125, 7.125, 80, 140)]
    assert edits.load_file(source).edits == saved
    again = analysis.analyze(source, cache_dir=tmp_path, verbose=False, tempo=tempo)
    assert calls == [source]
    assert again.phrases == updated.phrases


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


def test_manual_plan_and_timecode_keys_include_split_brightness_and_ramps():
    a = synthetic_analysis()
    a.path = ""
    a.phrases[2].manual_section = "verse"
    engine = SimpleNamespace(
        rig={"elements": []},
        a=a,
        tc_calm=False,
        tc_feel=0,
        tc_drive=0,
        plan=direct(a, TimecodeDirector(), verbose=False),
        head_pos=[],
        tc_hz=1,
        tc_gap=0,
        tc_reading=None,
        tc_wobbles=[],
        tc_struck=[],
        lead_ids=(),
    )
    initial = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    a.phrases[2].brightness_trend += 1
    brighter = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    a.phrases[2].ramp += 0.5
    ramped = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    assert len({initial[0], brighter[0], ramped[0]}) == 3
    assert len({initial[1], brighter[1], ramped[1]}) == 3
