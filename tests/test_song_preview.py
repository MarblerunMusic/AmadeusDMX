import copy
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from amadeus import paths, system
from amadeus.audio import analysis, edits, form, genre, halftime, instruments, song_preview, song_section_edit
from amadeus.director import RuleDirector, direct
from tests.synthetic import synthetic_analysis


def test_waveform_keeps_stereo_peaks_in_the_correct_time_bins(tmp_path):
    song = tmp_path / "stereo.wav"
    samples = np.zeros((100_003, 2), dtype=np.float32)
    samples[0, 0] = 0.25
    samples[65_535, 1] = -0.75
    samples[-1, 0] = 0.5
    sf.write(song, samples, 10_000, subtype="FLOAT")
    duration, peaks = song_preview.waveform(song, max_peaks=17)
    expected = np.zeros(17)
    for frame, value in ((0, 0.25), (65_535, 0.75), (100_002, 0.5)):
        expected[frame * 17 // len(samples)] = value
    assert duration == pytest.approx(10.0003)
    assert peaks == pytest.approx(expected)


def test_unprepared_track_has_waveform_without_running_analysis(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, [0.0, 0.5, -0.25], 8_000, subtype="FLOAT")
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    result = song_preview.preview(song, tmp_path / "cache")
    assert result["source"] == str(song.resolve())
    assert result["form"] == "missing"
    assert result["sections"] == []
    assert result["peaks"] == pytest.approx([0, 0.5, 0.25])


def test_prepared_track_uses_offline_form_and_saved_sections(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(paths, "CONFIG", tmp_path)
    (tmp_path / "beatgrid.json").write_text('{"lighting":"virtualdj","source":"djay"}', encoding="utf-8")
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("preview attempted a connection"))
    automatic = analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    phrase = automatic.phrases[0]
    saved = edits.SongEdits(automatic.duration, (edits.Section(phrase.start, phrase.end, "verse"),))
    edits.save(edits.identify(song), saved, scope="shared")
    analyze = analysis.analyze
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    calls = []

    def detect(a, ask_model=True, song=None):
        calls.append(ask_model)
        return genre.GenreCall("pop", "you")

    monkeypatch.setattr(genre, "detect", detect)
    result = song_preview.preview(song, cache)
    assert calls == [False, False]
    assert result["form"] == "ready"
    assert result["grid_status"] == "djay"
    assert result["beats"] == pytest.approx(song_preview.beatgrid(automatic)[0])
    assert any(section["name"] == "verse" and section["manual"] for section in result["sections"])
    assert edits.load_file(song).edits == saved
    selected = next(section for section in result["sections"] if section["manual"])
    song_section_edit.change(song, result["snapshot"], selected, "chorus", cache)
    with pytest.raises(ValueError, match="changed since"):
        song_section_edit.change(song, result["snapshot"], selected, "bridge", cache)
    updated = song_preview.preview(song, cache)
    chosen = next(section for section in updated["sections"] if section["manual"])
    assert chosen["name"] == "chorus"
    with monkeypatch.context() as context:
        context.setattr(analysis, "analyze", analyze)
        detected = song_section_edit.reanalyse(song, updated["snapshot"], [chosen], cache)
    assert detected[0] in edits.SECTION_NAMES
    assert edits.load_file(song).edits.sections[0].name == "chorus"
    live = analyze(song, cache_dir=cache, verbose=False)
    plan = direct(live, RuleDirector(), verbose=False)
    assert any(p.manual_section == "chorus" and d.section == "chorus" for p, d in zip(live.phrases, plan))
    song_section_edit.change(song, updated["snapshot"], chosen, None, cache)
    assert not edits.load_file(song).edits.sections


@pytest.mark.parametrize(("missing", "already_edited"), [("centroid", False), ("tempo_ramps", True)])
def test_legacy_preview_refreshes_once_and_saves_sections(tmp_path, monkeypatch, missing, already_edited):
    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("preview attempted a connection"))
    monkeypatch.setattr(genre, "detect", lambda a, **kwargs: genre.GenreCall("pop", "you"))
    automatic = analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    phrase = automatic.phrases[0]
    original_edit = edits.SongEdits(automatic.duration, (edits.Section(phrase.start, phrase.end, "verse"),))
    if already_edited:
        edits.save(edits.identify(song), original_edit, scope="copy")
    npz, metadata = analysis.cache_paths(song, cache)
    with np.load(npz) as contents:
        legacy = {key: contents[key] for key in contents.files if key != missing}
    system.save_npz(npz, **legacy)
    assert getattr(analysis._load(npz, metadata), missing) is None

    analyze = analysis.analyze
    calls = []

    def refresh(*args, **kwargs):
        calls.append(kwargs)
        return analyze(*args, **kwargs)

    monkeypatch.setattr(analysis, "analyze", refresh)
    preview = song_preview.preview(song, cache)
    assert preview["form"] == "ready", preview["error"]
    assert len(calls) == 1 and calls[0]["cache_only"] and calls[0]["_refresh"]
    if already_edited:
        assert edits.load_file(song).edits == original_edit
        assert any(section["name"] == "verse" and section["manual"] for section in preview["sections"])
    section = preview["sections"][0]
    changed = [{"start": section["start"], "end": section["end"], "name": "chorus"}]
    song_section_edit.replace(song, preview["snapshot"], preview["sections"], changed, cache)
    reopened = song_preview.preview(song, cache)
    assert reopened["form"] == "ready", reopened["error"]
    assert any(section["name"] == "chorus" and section["manual"] for section in reopened["sections"])
    assert edits.load_file(song).scope == ("copy" if already_edited else "shared")
    assert len(calls) == 1
    refreshed = analysis._load(npz, metadata)
    assert refreshed.centroid is not None and refreshed.tempo_ramps is not None


def test_legacy_preview_refreshes_the_selected_half_time_cache(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    song.touch()
    for tempo in (None, "half"):
        for path in analysis.cache_paths(song, tmp_path, tempo):
            path.touch()
    a = synthetic_analysis()
    a.tempo_ramps = None
    refreshed = synthetic_analysis()
    monkeypatch.setattr(analysis, "_load", lambda *args: a)
    monkeypatch.setattr(halftime, "heard", lambda a: True)
    calls = []
    monkeypatch.setattr(analysis, "analyze", lambda *args, **kwargs: calls.append(kwargs) or refreshed)
    monkeypatch.setattr(analysis, "_finish", lambda a, *args, **kwargs: a)
    assert song_preview.prepared_form(song, song, tmp_path) is refreshed
    assert calls == [{"verbose": False, "tempo": "half", "_refresh": True, "cache_only": True}]


def test_refresh_also_replaces_an_old_half_time_cache_if_detection_changes(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(genre, "detect", lambda a, **kwargs: genre.GenreCall("pop", "you"))
    for tempo in (None, "half"):
        analysis.analyze(song, cache_dir=cache, verbose=False, tempo=tempo, cache_only=True)
        npz, _ = analysis.cache_paths(song, cache, tempo)
        with np.load(npz) as contents:
            legacy = {key: contents[key] for key in contents.files if key != "centroid"}
        system.save_npz(npz, **legacy)
    calls = iter((False, True))
    monkeypatch.setattr(halftime, "heard", lambda a: next(calls))
    result = song_preview.preview(song, cache)
    assert result["form"] == "ready", result["error"]
    half_npz, half_meta = analysis.cache_paths(song, cache, "half")
    assert analysis._load(half_npz, half_meta).centroid is not None
    section = result["sections"][0]
    changed = [{"start": section["start"], "end": section["end"], "name": "verse"}]
    monkeypatch.setattr(halftime, "heard", lambda a: True)
    song_section_edit.replace(song, result["snapshot"], result["sections"], changed, cache)
    assert edits.load_file(song).edits.sections[0].name == "verse"


def test_failed_legacy_refresh_keeps_existing_edits(boundary_track, monkeypatch):
    song, cache = boundary_track
    a = synthetic_analysis()
    a.centroid = None
    a.path = str(song)
    existing = edits.SongEdits(a.duration, (edits.Section(a.phrases[0].start, a.phrases[0].end, "verse"),))
    edits.save(edits.identify(song), existing, scope="shared")
    monkeypatch.setattr(analysis, "_load", lambda *args: copy.deepcopy(a))

    def fail(*args, **kwargs):
        raise OSError("Cannot refresh analysis")

    monkeypatch.setattr(analysis, "analyze", fail)
    result = song_preview.preview(song, cache)
    assert result["form"] == "error"
    assert result["error"] == "Cannot refresh analysis"
    assert edits.load_file(song).edits == existing


def test_preview_names_club_sections_and_preserves_song_and_manual_labels(tmp_path, monkeypatch):
    a = synthetic_analysis()
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    a.phrases[1].part = "instrumental"
    a.phrases[2].manual_section = "prechorus"
    monkeypatch.setattr(analysis, "_load", lambda *args: a)
    monkeypatch.setattr(analysis, "_finish", lambda *args, **kwargs: a)
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    from amadeus.director.rules import RuleDirector

    monkeypatch.setattr(RuleDirector, "decide", lambda *args: pytest.fail("preview generated a lighting decision"))
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "ready"
    sections = result["sections"]
    assert [s["name"] for s in sections[:6]] == ["intro", "instrumental", "prechorus", "drop", "drop", "breakdown"]
    assert sections[2]["manual"]
    assert all(s["name"] for s in sections)


@pytest.fixture
def boundary_track(tmp_path, monkeypatch):
    from amadeus.show import saved

    song = tmp_path / "song.wav"
    a = synthetic_analysis()
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    a.path = str(song)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(saved, "DATABASE", tmp_path / "lighting.sqlite3")
    monkeypatch.setattr(analysis, "_load", lambda *args: copy.deepcopy(a))
    monkeypatch.setattr(analysis, "_with_notes", lambda a, path: a)
    monkeypatch.setattr(analysis, "_with_vocal_pickups", lambda a, path: None)
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(form, "facts", lambda a, path: {"song": False})
    monkeypatch.setattr(genre, "detect", lambda a, **kwargs: genre.GenreCall("techno", "you"))
    return song, tmp_path


@pytest.fixture
def show_preparation(boundary_track, monkeypatch):
    from amadeus import pipeline
    from amadeus.audio import vdj_grid
    from amadeus.engine import motion
    from amadeus.rig import store

    song, cache = boundary_track
    selection = store.Selection(file=Path(__file__).parent / "sets" / "small.json")
    monkeypatch.setattr(store, "current", lambda: selection)
    monkeypatch.setattr(pipeline, "CACHE", cache)
    monkeypatch.setattr(pipeline, "theme_of", lambda _: None)
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: False)
    monkeypatch.setattr(motion, "TRAJ_CACHE", cache / "trajectories")
    preview = song_preview.preview(song, cache)
    settings = {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"}
    return song, cache, preview, settings


def test_offline_show_preparation_saves_and_resolves(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.audio import analysis
    from amadeus.pipeline import get_plan
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song

    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: pytest.fail("offline generation used the network"))
    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    assert opened["revision"] is None
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    assert prepare_song.inspect(song, preview["snapshot"], cache)["revision"] == show.revision
    a = song_preview.prepared_form(analysis.readable_audio(song, cache), song, cache)
    rig = load_rig(store.current())
    a, _ = get_plan(song, "rules", False, rig=rig, analysis=a)
    sections = [{k: row[k] for k in ("start", "end", "name")} for row in song_preview.section_rows(a, None)]
    plan = playback.resolve(show.data, a, song, rig, version("amadeus-dmx"), current_sections=sections)
    assert plan
    assert show.data["settings"] == settings


def test_show_generation_checks_revision_and_preserves_previous(show_preparation):
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    first = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    manual = copy.deepcopy(first.data)
    manual["edits"] = [{"section": 0, "role": "shared", "values": {"palette": "warm"}}]
    original = saved.save(edits.identify(song), opened["rig"], "shared", manual, first.revision)
    changed = {**settings, "intensity": 5}
    with pytest.raises(saved.ShowConflict):
        prepare_song.generate(song, preview["snapshot"], preview["sections"], changed, opened["rig"], None, cache)
    assert prepare_song.inspect(song, preview["snapshot"], cache)["revision"] == original.revision
    with pytest.raises(ValueError, match="intensity"):
        prepare_song.generate(song, preview["snapshot"], preview["sections"], {**settings, "intensity": 6},
                              opened["rig"], original.revision, cache)
    with pytest.raises(ValueError, match="song form changed"):
        prepare_song.generate(song, preview["snapshot"], [], changed, opened["rig"], original.revision, cache)
    assert saved.load(edits.identify(song), opened["rig"], "shared") == original
    second = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], changed, opened["rig"], original.revision, cache
    )
    assert second.revision != original.revision
    assert second.data["settings"] == changed and second.data["edits"] == []
    assert saved.history(edits.identify(song), opened["rig"], "shared")[0] == original


@pytest.mark.parametrize("regular,timecode", [(True, False), (False, True), (True, True)])
def test_generation_versions_keep_regular_and_timecode_separate(show_preparation, monkeypatch, regular, timecode):
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    first = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    track = edits.identify(song)
    original = saved.save(track, opened["rig"], "shared",
                          saved.edit_values(first.data, [0], "shared", {"palette": "warm"}), first.revision)
    tape = cache / "timecode.json"
    tape.write_text("original timecode", encoding="utf-8")
    calls = []
    def write(original_path, selection):
        calls.append(original_path)
        tape.write_text("new timecode", encoding="utf-8")
    monkeypatch.setattr(prepare_song, "_write_timecode", write)
    if not regular:
        monkeypatch.setattr(prepare_song, "generate", lambda *args, **kwargs: pytest.fail("regular show was generated"))
    generate_versions = prepare_song.generate_versions
    monkeypatch.setattr(prepare_song, "generate_versions",
                        lambda *args, **kwargs: generate_versions(*args, cache=cache, **kwargs))
    monkeypatch.setattr(sys, "argv", ["amadeus.show.prepare_song", str(song)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
        "action": "generate", "snapshot": preview["snapshot"], "expected_rows": preview["sections"],
        "settings": settings, "rig": opened["rig"], "revision": original.revision,
        "regular": regular, "timecode": timecode, "selection": None, "director": None, "blank": False,
    })))
    output = io.StringIO()
    monkeypatch.setattr(sys, "stdout", output)
    prepare_song.main()
    result = json.loads(output.getvalue())
    assert result["ok"]
    assert result["regular"] == regular and result["timecode"] == timecode
    assert calls == ([song] if timecode else [])
    assert tape.read_text(encoding="utf-8") == ("new timecode" if timecode else "original timecode")
    current = saved.load(track, opened["rig"], "shared")
    if regular:
        assert result["revision"] == current.revision and current.revision != original.revision
        assert saved.history(track, opened["rig"], "shared")[0] == original
    else:
        assert result["revision"] is None and current == original
        assert saved.history(track, opened["rig"], "shared") == [first]


@pytest.mark.parametrize("regular", [False, True])
def test_generation_timecode_failure_is_explicit_and_keeps_regular_lighting(show_preparation, monkeypatch, regular):
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings,
                                     opened["rig"], None, cache)
    monkeypatch.setattr(prepare_song, "_write_timecode", lambda *args: "instrument separation failed")
    if regular:
        result = prepare_song.generate_versions(song, preview["snapshot"], preview["sections"], settings,
                                               opened["rig"], original.revision, cache, timecode=True)
        assert result["regular"] and not result["timecode"]
        assert result["timecode_error"] == "instrument separation failed"
        assert saved.load(edits.identify(song), opened["rig"], "shared").revision == result["revision"]
    else:
        with pytest.raises(ValueError, match="Timecode show could not be written: instrument separation failed"):
            prepare_song.generate_versions(song, preview["snapshot"], preview["sections"], settings,
                                           opened["rig"], original.revision, cache, regular=False, timecode=True)
        assert saved.load(edits.identify(song), opened["rig"], "shared") == original


def test_timecode_only_generation_rejects_stale_form_before_writing(show_preparation, monkeypatch):
    from amadeus.show import prepare_song

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    monkeypatch.setattr(prepare_song, "_write_timecode", lambda *args: pytest.fail("stale timecode was written"))
    with pytest.raises(ValueError, match="song form changed"):
        prepare_song.generate_versions(song, preview["snapshot"], [], settings, opened["rig"], None,
                                       cache, regular=False, timecode=True)
    with pytest.raises(ValueError, match="Choose a regular show"):
        prepare_song.generate_versions(song, preview["snapshot"], preview["sections"], settings,
                                       opened["rig"], None, cache, regular=False, timecode=False)


def test_show_generation_does_not_replace_a_concurrently_saved_show(show_preparation, monkeypatch):
    from amadeus import pipeline
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    first = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    actual_plan = pipeline.get_plan
    track = edits.identify(song)
    concurrent = []

    def replace_during_generation(*args, **kwargs):
        result = actual_plan(*args, **kwargs)
        concurrent.append(saved.save(track, opened["rig"], "shared", first.data, first.revision))
        return result

    monkeypatch.setattr(pipeline, "get_plan", replace_during_generation)
    with pytest.raises(saved.ShowConflict):
        prepare_song.generate(
            song, preview["snapshot"], preview["sections"], settings, opened["rig"], first.revision, cache
        )
    assert saved.load(track, opened["rig"], "shared") == concurrent[0]


def test_show_generation_keeps_previous_if_song_edits_change(show_preparation, monkeypatch):
    from amadeus import pipeline
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    first = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    actual_plan = pipeline.get_plan

    def edit_during_generation(*args, **kwargs):
        result = actual_plan(*args, **kwargs)
        edits.save(
            edits.identify(song),
            edits.SongEdits(preview["duration"], (edits.Section(0, 5, "verse"),)),
            scope="shared",
        )
        return result

    monkeypatch.setattr(pipeline, "get_plan", edit_during_generation)
    with pytest.raises(ValueError, match="Song sections changed"):
        prepare_song.generate(
            song, preview["snapshot"], preview["sections"], settings, opened["rig"], first.revision, cache
        )
    assert saved.load(edits.identify(song), opened["rig"], "shared") == first


def test_show_generation_rejects_genre_changed_during_generation(show_preparation, monkeypatch):
    from amadeus import pipeline
    from amadeus.show import playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    first = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    actual_plan = pipeline.get_plan

    def change_genre_during_generation(*args, **kwargs):
        result = actual_plan(*args, **kwargs)
        monkeypatch.setattr(genre, "detect", lambda a, **kw: genre.GenreCall("house", "you"))
        return result

    monkeypatch.setattr(pipeline, "get_plan", change_genre_during_generation)
    with pytest.raises(playback.ShowNotPlayable, match="changed"):
        prepare_song.generate(
            song, preview["snapshot"], preview["sections"], settings, opened["rig"], first.revision, cache
        )
    assert saved.load(edits.identify(song), opened["rig"], "shared") == first


def test_show_generation_uses_the_song_edit_copy_scope(show_preparation):
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    track = edits.identify(song)
    edits.save(track, edits.SongEdits(preview["duration"], (edits.Section(0, 5, "verse"),)), scope="copy")
    preview = song_preview.preview(song, cache)
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    assert saved.load(track, opened["rig"], "copy") == show
    assert saved.load(track, opened["rig"], "shared") is None


def test_show_generation_inspection_distinguishes_independent_copies(show_preparation):
    from amadeus.show import prepare_song

    song, cache, preview, _ = show_preparation
    duplicate = song.with_name("duplicate.wav")
    duplicate.write_bytes(song.read_bytes())
    npz, metadata = analysis.cache_paths(duplicate, cache)
    npz.touch()
    metadata.touch()
    duplicate_preview = song_preview.preview(duplicate, cache)
    shared = prepare_song.inspect(song, preview["snapshot"], cache)
    shared_duplicate = prepare_song.inspect(duplicate, duplicate_preview["snapshot"], cache)
    assert shared["song_key"] == shared_duplicate["song_key"]

    edits.save(edits.identify(duplicate), edits.SongEdits(preview["duration"], ()), scope="copy")
    duplicate_preview = song_preview.preview(duplicate, cache)
    independent = prepare_song.inspect(duplicate, duplicate_preview["snapshot"], cache)
    assert independent["song_key"] != shared["song_key"]


def test_shared_lighting_editor_saves_selected_values_and_preserves_history(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert editor["revision"] == original.revision
    fields = {field["name"] for field in editor["fields"]}
    assert {"palette", "beam_fx", "gobo_style", "grouping", "featured", "movement2",
            "formation2", "layer_split", "base_glow"} <= fields
    assert not fields & {"wall_cells", "fog"}
    change = [
        {"sections": [0], "field": "palette", "inherit": False, "value": "warm"},
        {"sections": [0], "field": "dynamics", "inherit": False, "value": None},
    ]
    updated = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"], change, cache)
    assert updated.data["edits"] == [{"section": 0, "role": "shared", "values": {"palette": "warm", "dynamics": None}}]
    assert updated.data["generated"] == original.data["generated"]
    assert saved.history(edits.identify(song), editor["rig"], "shared") == [original]
    reopened = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert reopened["sections"][0]["palette"]["value"] == "warm"
    assert reopened["sections"][0]["dynamics"]["manual"] and reopened["sections"][0]["dynamics"]["value"] is None
    reset = [{"sections": [0], "field": "palette", "inherit": True, "value": None}]
    restored = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision, reset, cache)
    assert restored.data["edits"][0]["values"] == {"dynamics": None}


def test_ambience_editor_off_and_colour_controls_reach_output_and_keep_history(show_preparation):
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"],
                                     {**settings, "ambience": "on"}, opened["rig"], None, cache)
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert {field["name"] for field in editor["fields"]} == {"palette", "head_light", "par_base"}
    assert next(field["choices"] for field in editor["fields"] if field["name"] == "head_light") == ["steady", "off"]
    edited = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                  [{"sections": [0], "field": "palette", "inherit": False, "value": "warm"},
                                   {"sections": [0], "field": "head_light", "inherit": False, "value": "off"}], cache)
    assert saved.history(edits.identify(song), editor["rig"], "shared") == [original]
    reopened = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert reopened["sections"][0]["palette"]["value"] == "warm"
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    rig = load_rig(store.current())
    current, sections = playback._current_form(song, song, cache, edits.load_file(song))
    plan = playback.resolve(edited.data, current, song, rig, "test", current_sections=sections, strict=False)
    assert plan[0].ambience and plan[0].head_light == "off" and plan[0].palette == "warm"
    with pytest.raises(ValueError, match="not available"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], edited.revision,
                             [{"sections": [0], "field": "movement", "inherit": False, "value": "bounce"}], cache)


def test_explicit_copy_to_a_renamed_rig_keeps_the_source_and_refuses_replacement(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"],
                                     settings, opened["rig"], None, cache)
    target = cache / "renamed-rig.json"
    target.write_bytes(store.current().file.read_bytes())
    monkeypatch.setattr(store, "current", lambda: store.Selection(file=target))
    choices = edit_song.rig_copies(song, preview["snapshot"], None, cache)
    assert len(choices) == 1 and choices[0]["revision"] == original.revision
    copied = edit_song.copy_rig(song, preview["snapshot"], None, choices[0]["rig"], choices[0]["revision"], cache)
    assert copied.data == original.data and copied.revision != original.revision
    assert saved.load(edits.identify(song), opened["rig"], "shared") == original
    assert edit_song.open_editor(song, preview["snapshot"], None, cache)["revision"] == copied.revision
    with pytest.raises(saved.ShowConflict, match="destination rig"):
        edit_song.copy_rig(song, preview["snapshot"], None, choices[0]["rig"], choices[0]["revision"], cache)


def test_editor_reports_changed_rig_provenance_without_changing_saved_lighting(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"],
                                     settings, opened["rig"], None, cache)
    rig = load_rig(store.current())
    rig["safety"]["master"] = 0.4
    monkeypatch.setattr(edit_song, "load_rig", lambda _: rig)
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert "rig" in editor["review"]
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original


def test_other_venue_copy_previews_adaptation_and_rejects_stale_destination(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    generated = prepare_song.generate(song, preview["snapshot"], preview["sections"],
                                      settings, opened["rig"], None, cache)
    data = generated.data
    data["generated"][0].update(grouping="solo", featured="missing-group", beam_fx="gobo_spin")
    data["source_generated"][0].update(grouping="solo", featured="missing-group", beam_fx="gobo_spin")
    data = saved.edit_values(data, [0], "shared", {"beam_fx": "gobo_spin", "featured": "missing-group",
                                                "grouping": "solo", "layer_split": "alternate"})
    data = saved.edit_values(data, [1], "shared", {"grouping": "per_group", "featured": ""})
    track = edits.identify(song)
    original = saved.save(track, opened["rig"], "shared", data, generated.revision)
    target = cache / "other-venue.json"
    destination = json.loads(store.current().file.read_text(encoding="utf-8"))
    for fixture in destination["fixtures"]:
        if fixture["fixture"] == "beamz/fuze75b-beam":
            fixture["fixture"] = "beamz/mhl-74-wash-7x10w-4in1-rgbw"
    target.write_text(json.dumps(destination), encoding="utf-8")
    monkeypatch.setattr(store, "current", lambda: store.Selection(file=target))
    rig = load_rig(store.current())
    rig["safety"]["master"] = 0.4
    monkeypatch.setattr(edit_song, "load_rig", lambda _: rig)
    candidate, = edit_song.rig_copies(song, preview["snapshot"], None, cache)
    assert candidate["error"] == ""
    assert {"beam_fx", "featured", "grouping", "layer_split"} <= set(candidate["review"])
    rig["safety"]["master"] = 0.3
    with pytest.raises(saved.ShowConflict, match="destination rig changed"):
        edit_song.copy_rig(song, preview["snapshot"], None, candidate["rig"], candidate["revision"],
                          cache, target=candidate["target"])
    rig["safety"]["master"] = 0.4
    copied = edit_song.copy_rig(song, preview["snapshot"], None, candidate["rig"], candidate["revision"],
                               cache, target=candidate["target"])
    assert saved.load(track, opened["rig"], "shared") == original
    assert copied.data["edits"] == [{"section": 1, "role": "shared",
                                   "values": {"grouping": "per_group", "featured": ""}}]
    assert copied.data["generated"][0]["beam_fx"] == "open"
    current, sections = playback._current_form(song, song, cache, edits.load_file(song))
    plan = playback.resolve(copied.data, current, song, rig, "test", current_sections=sections, strict=False)
    assert plan[0].grouping == "unison" and plan[0].featured == ""
    from amadeus.engine import Engine

    engine = Engine(current, plan, rig, real_output=False)
    assert engine.dmx(engine.render(current.phrases[1].start + 2)[1])


def test_open_editor_reviews_changed_sections_before_refresh_and_preserves_history(show_preparation, monkeypatch):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"],
                                     settings, opened["rig"], None, cache)
    sections = copy.deepcopy(original.data["sections"])
    sections[0]["name"] = "chorus" if sections[0]["name"] != "chorus" else "verse"
    current, _ = edit_song.playback._current_form(song, song, cache, edits.load_file(song))
    current.phrases[0].manual_section = sections[0]["name"]
    monkeypatch.setattr(edit_song.playback, "_current_form", lambda *args: (current, sections))
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert "sections" in editor["review"]
    assert saved.history(edits.identify(song), opened["rig"], "shared") == [original]


def test_copy_recovery_lists_lighting_and_rejects_changed_or_conflicting_shows(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    old = song.with_name("previous-name.wav")
    old.write_bytes(song.read_bytes())
    original_track = edits.identify(old)
    source_edits = edits.SongEdits(preview["duration"], ())
    edits.save(original_track, source_edits, scope="copy")
    original = saved.save(original_track, opened["rig"], "copy", show.data, None)
    old.unlink()
    candidate = song_section_edit.recovery_candidates(song, preview["snapshot"], cache)["candidates"][0]
    assert candidate["lighting_revisions"] == {opened["rig"]: original.revision}
    result = song_section_edit.recover_copy(song, preview["snapshot"], preview["sections"], candidate, cache)
    current_snapshot = {**preview["snapshot"], "saved": result["saved"]}
    with pytest.raises(saved.ShowConflict, match="original lighting shows changed"):
        edit_song.recover_location(song, current_snapshot, str(old), {opened["rig"]: "stale"}, cache)
    assert saved.load(edits.identify(song), opened["rig"], "copy") is None
    recovered = edit_song.recover_location(song, current_snapshot, str(old), candidate["lighting_revisions"], cache)
    assert recovered[opened["rig"]].data == original.data
    with pytest.raises(saved.ShowConflict, match="already has"):
        edit_song.recover_location(song, current_snapshot, str(old), candidate["lighting_revisions"], cache)

def test_editing_another_venue_keeps_active_selection_and_its_saved_show(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    monkeypatch.setattr(store, "_prepare", lambda: None)
    monkeypatch.setattr(store, "sets", store._Kind(cache / "sets", cache / "active-set", "set"))
    monkeypatch.setattr(store, "rigs", store._Kind(cache / "rigs", cache / "active-rig", "rig"))
    store.sets.folder.mkdir()
    store.rigs.folder.mkdir()
    gear, venue = store.split(json.loads((Path(__file__).parent / "sets" / "small.json").read_text()), "gear", {})
    store.sets.save("gear", gear)
    for name in ("venue-a", "venue-b"):
        store.rigs.save(name, venue)
    active = store.Selection(rig="venue-a", set="gear")
    monkeypatch.setattr(store, "current", lambda rig=None, set=None:
                        store.Selection(rig=rig or active.rig, set=set or active.set))
    selections = [{"rig": name, "set": "gear"} for name in ("venue-a", "venue-b")]
    shows = []
    for selection in selections:
        info = prepare_song.inspect(song, preview["snapshot"], cache, selection=selection)
        shows.append(prepare_song.generate(
            song, preview["snapshot"], preview["sections"], settings, info["rig"], None, cache, selection=selection
        ))
    target = selections[1]
    editor = edit_song.open_editor(song, preview["snapshot"], target, cache)
    edited = edit_song.save_editor(song, preview["snapshot"], target, editor["rig"], editor["revision"],
                                  [{"sections": [0], "field": "palette", "inherit": False, "value": "warm"}], cache)
    track = edits.identify(song)
    assert store.current() == active
    assert saved.load(track, saved.rig_identifier(active), "shared") == shows[0]
    assert saved.load(track, editor["rig"], "shared") == edited
    assert edited.revision != shows[1].revision
    assert edit_song.open_editor(song, preview["snapshot"], target, cache)["sections"][0]["palette"]["value"] == "warm"


def test_role_editor_generation_fill_save_and_reset_are_connected(show_preparation, monkeypatch):
    from amadeus.rig import loader
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    rig = loader.load_rig(Path(__file__).parent / "sets" / "small.json")
    rig["fixtures"][0]["lighting_role"] = "primary_wash"
    monkeypatch.setattr(prepare_song, "load_rig", lambda *args: copy.deepcopy(rig))
    monkeypatch.setattr(edit_song, "load_rig", lambda *args: copy.deepcopy(rig))
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings,
                                     opened["rig"], None, cache, director="rules")
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    fields = {field["name"]: field for field in editor["fields"]}
    assert "primary_wash__enabled" in fields and "primary_wash__palette" in fields
    assert not any(field.startswith("secondary_wash__") for field in fields)
    operations = [
        {"sections": [0], "field": "primary_wash__palette", "inherit": False, "value": "warm"},
        {"sections": [1], "field": "primary_wash__enabled", "inherit": False, "value": "false"},
    ]
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: pytest.fail("role rules fill used the network"))
    filled = edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                   [2], ["primary_wash__palette"], operations, settings, "rules", cache)
    assert filled == [{"sections": [2], "field": "primary_wash__palette", "inherit": False, "value": "inherit"}]
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original
    updated = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                    [*operations, *filled], cache)
    assert updated.data["generated"] == original.data["generated"]
    assert updated.data["edits"][1]["values"] == {"enabled": False}
    reopened = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert reopened["sections"][0]["primary_wash__palette"]["value"] == "warm"
    assert reopened["sections"][1]["primary_wash__enabled"]["value"] == "false"
    assert reopened["sections"][2]["primary_wash__palette"]["value"] == "inherit"
    reset = [{"sections": [0], "field": "primary_wash__palette", "inherit": True, "value": None}]
    restored = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision, reset, cache)
    assert not any(entry["section"] == 0 for entry in restored.data["edits"])
    assert playback.Decision(**restored.data["generated"][0]).role_looks["primary_wash"]["enabled"] is True


def test_role_ai_fill_uses_draft_guidance_and_is_atomic_on_invalid_answers(show_preparation, monkeypatch):
    from amadeus.director.llm import OpenAIDirector
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    rig = load_rig(Path(__file__).parent / "sets" / "small.json")
    rig["fixtures"][0]["lighting_role"] = "primary_wash"
    monkeypatch.setattr(prepare_song, "load_rig", lambda *args: copy.deepcopy(rig))
    monkeypatch.setattr(edit_song, "load_rig", lambda *args: copy.deepcopy(rig))
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings,
                                     opened["rig"], None, cache, director="rules")
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    field = "primary_wash__palette"
    unsaved = [{"sections": [0], "field": field, "inherit": False, "value": "warm"}]

    def answer(self, prompt):
        assert {question["name"] for question in self.questions} == {field}
        guidance = json.loads(prompt.rsplit("\n", 1)[1])
        assert guidance["fields"][field] == ["warm"]
        return {field: {"type": "choice", "choice": "cool", "confidence": .9}}

    monkeypatch.setattr(OpenAIDirector, "_ask", answer)
    filled = edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                   [0], [field], unsaved, settings, "openai", cache)
    assert filled == [{"sections": [0], "field": field, "inherit": False, "value": "cool"}]
    monkeypatch.setattr(OpenAIDirector, "_ask", lambda *args: {
        field: {"type": "choice", "choice": "invalid", "confidence": 1}
    })
    with pytest.raises(ValueError, match="did not return all"):
        edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                              [0], [field], unsaved, settings, "openai", cache)
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original


def test_rules_fill_changes_only_selected_draft_fields_and_saves_explicitly(show_preparation, monkeypatch):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    unsaved = [{"sections": [1], "field": "palette", "inherit": False, "value": "warm"}]
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: pytest.fail("rules fill used the network"))
    filled = edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                   [0, 2], ["head_light", "movement"], unsaved,
                                   {**settings, "movement": "beat"}, "rules", cache)
    assert {(item["sections"][0], item["field"]) for item in filled} == {
        (section, field) for section in (0, 2) for field in ("head_light", "movement")
    }
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original
    assert saved.history(edits.identify(song), editor["rig"], "shared") == []
    updated = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                    [*unsaved, *filled], cache)
    assert updated.data["settings"] == settings
    assert next(entry for entry in updated.data["edits"] if entry["section"] == 1)["values"] == {"palette": "warm"}
    assert updated.data["generated"] == original.data["generated"]


def test_blank_lighting_draft_uses_rules_without_ai_and_is_playable(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: pytest.fail("blank draft used the network"))
    draft = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"],
                                  None, cache, director="openai", blank=True)
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert all(cell["manual"] and cell["value"] is None for section in editor["sections"] for cell in section.values())
    assert saved.history(edits.identify(song), editor["rig"], "shared") == []
    a, sections = playback._current_form(song, song, cache, edits.load(edits.identify(song)))
    plan = playback.resolve(draft.data, a, song, load_rig(store.current()), version("amadeus-dmx"),
                            current_sections=sections)
    assert plan and all(d.source.startswith("rules") for d in plan)


def test_director_fill_receives_unsaved_guidance_and_only_asks_selected_sections(show_preparation, monkeypatch):
    from amadeus import aikey
    from amadeus.director import OpenAIDirector
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    unsaved = [{"sections": [0], "field": "palette", "inherit": False, "value": "warm"}]
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    monkeypatch.setattr(aikey, "missing", lambda: False)
    prompts = []

    def answer(self, prompt):
        prompts.append(prompt)
        assert {question["name"] for question in self.questions} == {"palette"}
        return {"palette": {"type": "choice", "choice": "cool", "confidence": 1, "probabilities": []}}

    monkeypatch.setattr(OpenAIDirector, "_ask", answer)
    filled = edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                   [0], ["palette"], unsaved, settings, "openai", cache)
    assert len(prompts) == len(filled) == 1
    guidance = json.loads(prompts[0].rsplit("\n", 1)[1])
    assert guidance["fields"] == {"palette": ["warm"]}
    assert guidance["settings"] == settings
    assert filled[0]["sections"] == [0] and filled[0]["field"] == "palette"
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original
    edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                          [0], ["palette"], [{**unsaved[0], "value": None}], settings, "openai", cache)
    assert json.loads(prompts[-1].rsplit("\n", 1)[1])["fields"] == {"palette": None}
    monkeypatch.setattr(OpenAIDirector, "_ask", lambda *args: {})
    with pytest.raises(ValueError, match="did not return all"):
        edit_song.fill_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                              [0], ["palette"], unsaved, settings, "openai", cache)
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original


def test_section_fills_reject_stale_or_invalid_requests_without_saving(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    for selected, fields in (([], ["palette"]), ([True], ["palette"]), ([0, 0], ["palette"]), ([0], ["invalid"])):
        with pytest.raises(ValueError, match="Choose distinct"):
            edit_song.fill_editor(song, preview["snapshot"], None, opened["rig"], original.revision,
                                  selected, fields, [], settings, "rules", cache)
    with pytest.raises(saved.ShowConflict):
        edit_song.fill_editor(song, preview["snapshot"], None, opened["rig"], "stale",
                              [0], ["palette"], [], settings, "rules", cache)
    with pytest.raises(ValueError, match="ambience"):
        edit_song.fill_editor(song, preview["snapshot"], None, opened["rig"], original.revision,
                              [0], ["palette"], [], {**settings, "ambience": "on"}, "rules", cache)
    assert saved.load(edits.identify(song), opened["rig"], "shared") == original


def test_keep_show_settings_preserves_source_manual_lighting_and_temporary_changes(show_preparation):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    version_two = {key: copy.deepcopy(value) for key, value in original.data.items() if key != "source_settings"}
    version_two["version"] = 2
    for key in ("generated", "source_generated"):
        for decision in version_two[key]:
            decision.pop("zoom")
            decision.pop("role_looks")
    original = saved.save(edits.identify(song), opened["rig"], "shared", version_two, original.revision)
    manual = edit_song.save_editor(song, preview["snapshot"], None, opened["rig"], original.revision,
                                  [{"sections": [0], "field": "head_light", "inherit": False, "value": "off"}], cache)
    changed = {**settings, "intensity": 5, "movement": "beat"}
    kept = edit_song.keep_settings(song, preview["snapshot"], None, opened["rig"], manual.revision, changed, cache)
    assert kept.data["generated"] == [
        {**decision, "zoom": "auto", "role_looks": {}} for decision in manual.data["generated"]
    ]
    assert kept.data["edits"] == manual.data["edits"]
    assert kept.data["source_settings"] == settings
    assert kept.data["version"] == saved.VERSION
    assert edit_song.open_editor(song, preview["snapshot"], None, cache)["settings"] == changed
    a, sections = playback._current_form(song, song, cache, edits.load(edits.identify(song)))
    rig = load_rig(store.current())
    exact = playback.resolve(kept.data, a, song, rig, version("amadeus-dmx"), current_sections=sections)
    temporary = playback.resolve(kept.data, a, song, rig, version("amadeus-dmx"),
                                 current_sections=sections, settings=settings)
    assert exact[0].head_light == temporary[0].head_light == "off"
    assert saved.history(edits.identify(song), opened["rig"], "shared")[0] == manual
    with pytest.raises(saved.ShowConflict):
        edit_song.keep_settings(song, preview["snapshot"], None, opened["rig"], manual.revision, changed, cache)
    with pytest.raises(ValueError, match="requires regenerating"):
        edit_song.keep_settings(song, preview["snapshot"], None, opened["rig"], kept.revision,
                                {**changed, "ambience": "on"}, cache)
    assert saved.load(edits.identify(song), opened["rig"], "shared") == kept


def test_generation_director_can_be_chosen_without_changing_the_rig(show_preparation, monkeypatch):
    from amadeus import pipeline
    from amadeus.show import prepare_song

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = pipeline.get_plan
    calls = []

    def plan(path, director, *args, **kwargs):
        calls.append(director)
        a, decisions = original(path, "rules", True, **kwargs)
        for decision in decisions:
            decision.source = director
        return a, decisions

    monkeypatch.setattr(pipeline, "get_plan", plan)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache,
                          director="openai")
    assert calls == ["openai"]
    with pytest.raises(ValueError, match="Choose rules"):
        prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"],
                              prepare_song.inspect(song, preview["snapshot"], cache)["revision"], cache, director="bad")


def test_lighting_controls_follow_head_mode_capabilities(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.show import edit_song, prepare_song

    song, cache, preview, settings = show_preparation
    document = json.loads((Path(__file__).parent / "sets" / "small.json").read_text())
    for fixture in document["fixtures"][:2]:
        fixture["fixture"] = "martin/mac-aura"
        fixture.pop("mode")
    rig_file = cache / "wash-heads.json"
    rig_file.write_text(json.dumps(document))
    monkeypatch.setattr(store, "current", lambda: store.Selection(file=rig_file))
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    fields = {field["name"] for field in editor["fields"]}
    assert {"movement", "head_color", "zoom"} <= fields
    assert not fields & {"gobo_style", "beam_fx"}


def test_shared_lighting_editor_saves_beam_group_wall_and_smoke_choices(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    rig_file = cache / "editor-rig.json"
    rig = json.loads((Path(__file__).parent / "sets" / "small.json").read_text())
    rig["fixtures"][0]["group"] = "front"
    rig["fixtures"][1]["group"] = "back"
    rig["fixtures"].extend([
        {"id": "wall", "fixture": "ayra/compar-kit-2", "mode": "16ch", "address": 50,
         "universe": 1, "mount": "floor", "x": 0.5, "y_m": 3.9, "aim": [0, 90]},
        {"id": "hazer", "fixture": "mdg/me2", "mode": "3ch", "address": 80,
         "universe": 1, "mount": "floor", "x": 0.5, "y_m": 0},
    ])
    rig_file.write_text(json.dumps(rig))
    selection = store.Selection(file=rig_file)
    monkeypatch.setattr(store, "current", lambda: selection)
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    fields = {field["name"]: field["choices"] for field in editor["fields"]}
    assert {"", "front", "back"} <= set(fields["featured"])
    assert {"auto", "comet"} <= set(fields["wall_cells"])
    assert "light" in fields["fog"]
    values = {
        "beam_fx": "gobo", "gobo_style": "dots", "grouping": "split", "featured": "front",
        "movement2": "sweep", "formation2": "mirror", "layer_split": "featured",
        "base_glow": "medium", "wall_cells": "comet", "fog": "light",
    }
    operations = [{"sections": [0], "field": name, "inherit": False, "value": value}
                  for name, value in values.items()]
    updated = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"],
                                   operations, cache)
    reopened = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert {name: reopened["sections"][0][name]["value"] for name in values} == values
    loaded_rig = load_rig(selection)
    analysis, sections = playback._current_form(song, song, cache, edits.load(edits.identify(song)))
    before = playback.resolve(original.data, analysis, song, loaded_rig, version("amadeus-dmx"),
                              current_sections=sections)
    after = playback.resolve(updated.data, analysis, song, loaded_rig, version("amadeus-dmx"),
                             current_sections=sections)
    mapping = playback._validate_timeline(analysis, sections, after, playback._rig_features(loaded_rig)[2])
    assert all(all(getattr(after[index], name) == value for name, value in values.items()) for index in mapping[0])
    assert all(after[index] == before[index] for indices in mapping[1:] for index in indices)
    with pytest.raises(ValueError, match="Invalid lighting value"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision,
                              [{**operations[0], "field": "wall_cells", "value": "invalid"}], cache)
    with pytest.raises(playback.ShowNotPlayable, match="group that is not in this rig"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision,
                              [{**operations[0], "field": "featured", "value": ""}], cache)
    assert saved.load(edits.identify(song), editor["rig"], "shared") == updated
    blanks = [{"sections": [0], "field": name, "inherit": False, "value": None}
              for name in ("wall_cells", "fog")]
    blanked = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision, blanks, cache)
    resolved = playback.resolve(blanked.data, analysis, song, loaded_rig, version("amadeus-dmx"),
                                current_sections=sections)
    assert all(resolved[index].wall_cells in fields["wall_cells"] and resolved[index].fog in fields["fog"]
               for index in mapping[0])


def test_shared_lighting_editor_off_resolves_only_in_selected_section(show_preparation):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import edit_song, playback, prepare_song

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    operation = {"sections": [0], "field": "head_light", "inherit": False, "value": "off"}
    updated = edit_song.save_editor(
        song, preview["snapshot"], None, opened["rig"], original.revision, [operation], cache
    )
    rig = load_rig(store.current())
    track = edits.identify(song)
    analysis, sections = playback._current_form(song, song, cache, edits.load(track))
    before = playback.resolve(original.data, analysis, song, rig, version("amadeus-dmx"), current_sections=sections)
    after = playback.resolve(updated.data, analysis, song, rig, version("amadeus-dmx"), current_sections=sections)
    mapping = playback._validate_timeline(analysis, sections, after, playback._rig_features(rig)[2])
    assert all(after[index].head_light == "off" for index in mapping[0])
    assert all(after[index] == before[index] for indices in mapping[1:] for index in indices)


def test_shared_lighting_editor_rejects_stale_and_invalid_changes(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    change = [{"sections": [0], "field": "palette", "inherit": False, "value": "cool"}]
    updated = edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"], change, cache)
    with pytest.raises(saved.ShowConflict):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], original.revision, change, cache)
    with pytest.raises(ValueError, match="Invalid lighting value"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision,
                              [{**change[0], "value": "not-a-palette"}], cache)
    with pytest.raises(ValueError, match="Invalid lighting value"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], updated.revision,
                              [change[0], {**change[0], "value": "not-a-palette"}], cache)
    assert saved.load(edits.identify(song), editor["rig"], "shared") == updated


def test_shared_lighting_editor_edits_only_selected_sections(show_preparation):
    from amadeus.show import edit_song, prepare_song

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert len(editor["sections"]) >= 3
    operation = {"sections": [0, 2], "field": "palette", "inherit": False, "value": "cool"}
    updated = edit_song.save_editor(
        song, preview["snapshot"], None, editor["rig"], editor["revision"], [operation], cache
    )
    assert [(item["section"], item["values"]) for item in updated.data["edits"]] == [
        (0, {"palette": "cool"}), (2, {"palette": "cool"})
    ]
    reopened = edit_song.open_editor(song, preview["snapshot"], None, cache)
    assert reopened["sections"][0]["palette"]["value"] == "cool"
    assert not reopened["sections"][1]["palette"]["manual"]
    assert reopened["sections"][2]["palette"]["value"] == "cool"


def test_shared_lighting_editor_refuses_form_changes_before_saving(show_preparation, monkeypatch):
    from amadeus.show import edit_song, playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    editor = edit_song.open_editor(song, preview["snapshot"], None, cache)
    resolve = playback.resolve
    calls = 0

    def change_song(*args, **kwargs):
        nonlocal calls
        result = resolve(*args, **kwargs)
        calls += 1
        if calls == 3:
            edits.save(edits.identify(song), edits.SongEdits(preview["duration"], (edits.Section(0, 5, "verse"),)),
                       scope="shared")
        return result

    monkeypatch.setattr(playback, "resolve", change_song)
    operation = {"sections": [0], "field": "palette", "inherit": False, "value": "warm"}
    with pytest.raises(ValueError, match="Song sections changed"):
        edit_song.save_editor(song, preview["snapshot"], None, editor["rig"], editor["revision"], [operation], cache)
    assert saved.load(edits.identify(song), editor["rig"], "shared") == original


def test_lighting_recovery_restores_chosen_version_and_rejects_stale_requests(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    operation = {"sections": [0], "field": "palette", "inherit": False, "value": "warm"}
    changed = edit_song.save_editor(
        song, preview["snapshot"], None, opened["rig"], original.revision, [operation], cache
    )
    listing = edit_song.history(song, preview["snapshot"], None, cache)
    assert listing["revision"] == changed.revision and listing["fingerprint"] is None
    assert [item["revision"] for item in listing["versions"]] == [original.revision]
    restored = edit_song.restore(song, preview["snapshot"], None, listing["rig"], listing["revision"],
                                listing["fingerprint"], original.revision, cache)
    assert restored.data == original.data
    assert saved.history(edits.identify(song), opened["rig"], "shared")[0] == changed
    with pytest.raises(saved.ShowConflict):
        edit_song.restore(song, preview["snapshot"], None, listing["rig"], listing["revision"],
                          None, original.revision, cache)
    assert saved.load(edits.identify(song), opened["rig"], "shared") == restored


def test_lighting_recovery_quarantines_damaged_current_version(show_preparation):
    from amadeus.show import edit_song, prepare_song, saved

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    original = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache
    )
    operation = {"sections": [0], "field": "palette", "inherit": False, "value": "warm"}
    changed = edit_song.save_editor(
        song, preview["snapshot"], None, opened["rig"], original.revision, [operation], cache
    )
    with sqlite3.connect(saved.DATABASE) as db:
        db.execute("UPDATE shows SET data = ? WHERE revision = ?", ("not json", changed.revision))
    listing = edit_song.history(song, preview["snapshot"], None, cache)
    assert listing["revision"] == changed.revision and listing["fingerprint"]
    with sqlite3.connect(saved.DATABASE) as db:
        db.execute("UPDATE shows SET data = ? WHERE revision = ?", ("changed damaged data", changed.revision))
    with pytest.raises(saved.ShowConflict):
        edit_song.restore(song, preview["snapshot"], None, listing["rig"], listing["revision"],
                          listing["fingerprint"], original.revision, cache)
    with sqlite3.connect(saved.DATABASE) as db:
        assert db.execute("SELECT data FROM shows WHERE revision = ?", (changed.revision,)).fetchone() == (
            "changed damaged data",
        )
    listing = edit_song.history(song, preview["snapshot"], None, cache)
    restored = edit_song.restore(song, preview["snapshot"], None, listing["rig"], listing["revision"],
                                listing["fingerprint"], original.revision, cache)
    assert restored.data == original.data
    assert saved.damaged_history(edits.identify(song), opened["rig"], "shared") == [
        (changed.revision, "changed damaged data")
    ]


def test_show_generation_uses_explicit_selected_set_and_rig(show_preparation, monkeypatch):
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import prepare_song, saved

    song, cache, preview, settings = show_preparation
    active = store.current()
    chosen = store.Selection(rig="venue", set="lights")
    rig = load_rig(active)
    monkeypatch.setattr(store, "current", lambda rig=None, set_name=None: chosen if rig and set_name else active)
    monkeypatch.setattr(prepare_song, "load_rig", lambda selection: rig)
    selection = {"rig": "venue", "set": "lights"}
    opened = prepare_song.inspect(song, preview["snapshot"], cache, selection=selection)
    assert opened["rig"] == saved.rig_identifier(chosen)
    show = prepare_song.generate(
        song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache, selection=selection
    )
    assert saved.load(edits.identify(song), opened["rig"], "shared") == show
    assert saved.load(edits.identify(song), saved.rig_identifier(active), "shared") is None
    with pytest.raises(ValueError, match="valid set and rig"):
        prepare_song.inspect(song, preview["snapshot"], cache, selection={"rig": "..\\venue", "set": "lights"})
    with pytest.raises(ValueError, match="rig changed"):
        prepare_song.generate(song, preview["snapshot"], preview["sections"], settings,
                              saved.rig_identifier(active), None, cache, selection=selection)


def test_saved_show_loads_into_engine_without_generating_a_plan(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus import pipeline
    from amadeus.engine import Engine
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song

    song, cache, preview, settings = show_preparation
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    monkeypatch.setattr(pipeline, "get_plan", lambda *a, **k: pytest.fail("playback generated a plan"))
    rig = load_rig(store.current())
    loaded = playback.load_engine(song, store.current(), rig, version("amadeus-dmx"), cache)
    assert loaded is not None and loaded.revision == show.revision
    original = Engine(loaded.analysis, [playback.Decision(**d) for d in show.data["generated"]], rig,
                      fog_carry=True, level=settings["intensity"])
    for when in (0.0, 3.0, 17.0, loaded.analysis.duration - 0.1):
        actual = loaded.engine.render(when)[1]
        assert loaded.engine.dmx(actual) == original.dmx(original.render(when)[1])


def test_saved_show_engine_uses_temporary_settings_without_saving(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus import pipeline
    from amadeus.engine import Engine
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    selection = store.current()
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    edited = saved.edit_values(show.data, [0], "shared", {"head_light": "off", "palette": None})
    stored = saved.save(edits.identify(song), opened["rig"], "shared", edited, show.revision)
    monkeypatch.setattr(pipeline, "get_plan", lambda *a, **k: pytest.fail("playback generated a plan"))
    target = {**settings, "intensity": 5, "movement": "beat", "sequencing": "boost"}
    rig = load_rig(selection)
    loaded = playback.load_engine(song, selection, rig, version("amadeus-dmx"), cache, settings=target)
    assert loaded is not None and loaded.revision == stored.revision
    assert loaded.plan[0].head_light == "off"
    assert loaded.plan[0].palette == playback._rules_fallback(loaded.analysis, song, rig, target)[0].palette
    expected = Engine(loaded.analysis, loaded.plan, rig, fog_carry=True, level=5)
    for when in (0.0, 3.0, 17.0, loaded.analysis.duration - 0.1):
        assert loaded.engine.dmx(loaded.engine.render(when)[1]) == expected.dmx(expected.render(when)[1])
    restored = playback.load_engine(song, selection, rig, version("amadeus-dmx"), cache)
    assert restored is not None and restored.plan != loaded.plan
    assert restored.plan[0].head_light == "off"
    assert stored.data["edits"][0]["values"]["palette"] is None
    assert saved.load(edits.identify(song), opened["rig"], "shared") == stored
    assert saved.history(edits.identify(song), opened["rig"], "shared") == [show]


def test_saved_show_loading_rejects_changed_inputs_and_concurrent_save(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song, saved

    song, cache, preview, settings = show_preparation
    selection = store.current()
    rig = load_rig(selection)
    assert playback.load_engine(song, selection, rig, version("amadeus-dmx"), cache) is None
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    show = prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    changed = copy.deepcopy(rig)
    changed["fixtures"][0]["address"] += 1
    with pytest.raises(playback.ShowNotPlayable, match="rig changed"):
        playback.load_engine(song, selection, changed, version("amadeus-dmx"), cache)
    real_engine = playback.Engine
    latest = []

    def replace_while_loading(*args, **kwargs):
        engine = real_engine(*args, **kwargs)
        latest.append(saved.save(edits.identify(song), opened["rig"], "shared", show.data, show.revision))
        return engine

    monkeypatch.setattr(playback, "Engine", replace_while_loading)
    with pytest.raises(playback.ShowNotPlayable, match="changed while it was loading"):
        playback.load_engine(song, selection, rig, version("amadeus-dmx"), cache)
    assert saved.load(edits.identify(song), opened["rig"], "shared") == latest[0]


def test_saved_show_loading_checks_the_current_form(show_preparation):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song

    song, cache, preview, settings = show_preparation
    selection = store.current()
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    edits.save(edits.identify(song), edits.SongEdits(preview["duration"], (edits.Section(0, 5, "verse"),)),
               scope="shared")
    with pytest.raises(playback.ShowNotPlayable, match="visible song form changed"):
        playback.load_engine(song, selection, load_rig(selection), version("amadeus-dmx"), cache)


def test_saved_show_loading_rechecks_virtualdj_grid(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.audio import vdj_grid
    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song

    song, cache, preview, settings = show_preparation
    selection = store.current()
    grid = [vdj_grid.Grid(1.0, 0.5)]
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: True)
    monkeypatch.setattr(vdj_grid, "find", lambda *args: vdj_grid.Result("virtualdj", grid[0]))
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    assert playback.load_engine(song, selection, load_rig(selection), version("amadeus-dmx"), cache) is not None
    grid[0] = vdj_grid.Grid(1.1, 0.5)
    with pytest.raises(playback.ShowNotPlayable, match="beatgrid changed"):
        playback.load_engine(song, selection, load_rig(selection), version("amadeus-dmx"), cache)


def test_saved_show_loading_rechecks_genre_after_building_engine(show_preparation, monkeypatch):
    from importlib.metadata import version

    from amadeus.rig import store
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, prepare_song

    song, cache, preview, settings = show_preparation
    selection = store.current()
    opened = prepare_song.inspect(song, preview["snapshot"], cache)
    prepare_song.generate(song, preview["snapshot"], preview["sections"], settings, opened["rig"], None, cache)
    real_engine = playback.Engine

    def change_genre_while_loading(*args, **kwargs):
        engine = real_engine(*args, **kwargs)
        monkeypatch.setattr(genre, "detect", lambda a, **kw: genre.GenreCall("house", "you"))
        return engine

    monkeypatch.setattr(playback, "Engine", change_genre_while_loading)
    with pytest.raises(playback.ShowNotPlayable, match="changed"):
        playback.load_engine(song, selection, load_rig(selection), version("amadeus-dmx"), cache)


@pytest.mark.parametrize("edge", ["start", "before", "first", "last", "after", "end"])
def test_preview_and_saved_edits_cover_the_song_edges(boundary_track, edge):
    song, cache = boundary_track
    a = synthetic_analysis()
    first, last = a.phrases[0], a.phrases[-1]
    intervals = {
        "start": (0.0, 0.2),
        "before": (0.1, 0.2),
        "first": (first.start, first.end),
        "last": (last.start, last.end),
        "after": (a.duration - 0.2, a.duration - 0.1),
        "end": (a.duration - 0.2, a.duration),
    }
    start, end = intervals[edge]
    preview = song_preview.preview(song, cache)
    assert preview["sections"][0]["start"] == 0
    assert preview["sections"][-1]["end"] == a.duration
    changed = [{"start": start, "end": end, "name": "prechorus"}]
    saved = song_section_edit.replace(song, preview["snapshot"], preview["sections"], changed, cache)
    reopened = song_preview.preview(song, cache)
    assert saved["sections"] == reopened["sections"]
    assert reopened["sections"][0]["start"] == 0
    assert reopened["sections"][-1]["end"] == a.duration
    assert [(row["start"], row["end"]) for row in reopened["sections"] if row["manual"]] == [(start, end)]
    assert all(left["end"] == right["start"]
               for left, right in zip(reopened["sections"], reopened["sections"][1:]))


def test_scope_switch_preserves_copy_until_explicitly_returned_to_shared(boundary_track):
    song, cache = boundary_track
    duplicate = song.with_name("duplicate.wav")
    duplicate.write_bytes(song.read_bytes())
    before = song_preview.preview(song, cache)
    section = before["sections"][1]
    song_section_edit.change(song, before["snapshot"], section, "verse", cache)
    shared = song_preview.preview(song, cache)
    copied = song_section_edit.change_scope(song, shared["snapshot"], shared["sections"], "copy", cache)
    assert copied["saved"]["scope"] == "copy"
    assert copied["sections"] == shared["sections"]

    other = edits.identify(duplicate)
    previous = edits.load(other)
    edits.change_section(other, previous, before["snapshot"]["duration"], section["start"], section["end"], "chorus")
    independent = song_preview.preview(song, cache)
    assert any(row["name"] == "verse" and row["manual"] for row in independent["sections"])
    restored = song_section_edit.change_scope(song, independent["snapshot"], independent["sections"], "shared", cache)
    assert restored["saved"]["scope"] == "shared"
    assert any(row["name"] == "chorus" and row["manual"] for row in restored["sections"])
    assert song_preview.preview(song, cache)["sections"] == restored["sections"]


def test_scope_switch_without_shared_edits_and_stale_requests(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    altered = copy.deepcopy(before["sections"])
    altered[0]["name"] = "chorus"
    with pytest.raises(ValueError, match="analysis changed"):
        song_section_edit.change_scope(song, before["snapshot"], altered, "copy", cache)
    assert edits.load_file(song) is None
    copied = song_section_edit.change_scope(song, before["snapshot"], before["sections"], "copy", cache)
    with pytest.raises(ValueError, match="changed since"):
        song_section_edit.change_scope(song, before["snapshot"], before["sections"], "copy", cache)
    current = song_preview.preview(song, cache)
    assert current["snapshot"]["saved"] == copied["saved"]
    restored = song_section_edit.change_scope(song, current["snapshot"], current["sections"], "shared", cache)
    assert restored["saved"] is None
    assert restored["sections"] == before["sections"]
    assert edits.load_file(song) is None


def test_scope_switch_copies_untagged_saved_lighting(boundary_track, monkeypatch):
    from amadeus.audio import song_identity
    from amadeus.show import saved

    monkeypatch.setattr(song_identity, "_tags_songs", lambda: False)
    song, cache = boundary_track
    preview = song_preview.preview(song, cache)
    duration = preview["snapshot"]["duration"]
    show = {
        "version": 1, "kind": "preprogrammed", "duration": duration,
        "settings": {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"},
        "provenance": {"analysis": "a", "beatgrid": None, "rig": "r", "application": "v1"},
        "sections": [{"start": 0, "end": duration, "name": "intro"}],
        "generated": [], "edits": [{"section": 0, "role": "shared", "values": {"head_light": "off"}}],
    }
    track = edits.identify(song)
    shared = saved.save(track, "rig", "shared", show, None)
    song_section_edit.change_scope(song, preview["snapshot"], preview["sections"], "copy", cache)
    copied = saved.load(edits.identify(song), "rig", "copy")
    assert copied.data == shared.data and copied.revision != shared.revision


def test_recover_copy_previews_and_restores_selected_edits_without_changing_shared(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    old = song.with_name("old-name.wav")
    old.write_bytes(song.read_bytes())
    section = before["sections"][1]
    duration = before["snapshot"]["duration"]
    original = edits.SongEdits(duration, (edits.Section(section["start"], section["end"], "chorus"),),
                               (edits.SectionLabel(section["start"], section["end"], "My chorus"),))
    edits.save(edits.identify(old), original, scope="copy")
    old.unlink()
    listing = song_section_edit.recovery_candidates(song, before["snapshot"], cache)
    assert listing["unreadable"] == 0
    assert listing["candidates"][0]["location"] == str(old)
    altered = copy.deepcopy(before["sections"])
    altered[0]["name"] = "chorus"
    with pytest.raises(ValueError, match="analysis changed"):
        song_section_edit.recover_copy(song, before["snapshot"], altered, listing["candidates"][0], cache)
    assert edits.load_file(song) is None
    restored = song_section_edit.recover_copy(song, before["snapshot"], before["sections"],
                                               listing["candidates"][0], cache)
    assert restored["saved"]["scope"] == "copy"
    assert restored["saved"]["edits"]["labels"][0]["text"] == "My chorus"
    assert song_preview.preview(song, cache)["sections"] == restored["sections"]
    assert len(list((edits.DIR / "copies").iterdir())) == 2
    assert not (edits.DIR / "shared").exists()


def test_split_move_relabel_and_merge_persist_and_reach_live_plan(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    original = before["sections"][1]
    middle = (original["start"] + original["end"]) / 2
    song_section_edit.boundary(song, before["snapshot"], original, "split", middle, None, cache)
    split = song_preview.preview(song, cache)
    left, right = split["sections"][1:3]
    assert (left["start"], left["end"], right["start"], right["end"]) == (
        original["start"], middle, middle, original["end"],
    )
    assert left["manual"] and right["manual"]
    moved = middle + 2
    song_section_edit.boundary(song, split["snapshot"], left, "move", moved, right, cache)
    after_move = song_preview.preview(song, cache)
    left, right = after_move["sections"][1:3]
    assert (left["end"], right["start"]) == (moved, moved)
    song_section_edit.change(song, after_move["snapshot"], right, "chorus", cache)
    relabelled = song_preview.preview(song, cache)
    left, right = relabelled["sections"][1:3]
    assert right["name"] == "chorus"
    live = analysis.analyze(song, cache_dir=cache, verbose=False)
    plan = direct(live, RuleDirector(), verbose=False)
    assert any(p.start == moved and p.manual_section == "chorus" and d.section == "chorus"
               for p, d in zip(live.phrases, plan))
    song_section_edit.boundary(song, relabelled["snapshot"], left, "merge", None, right, cache)
    merged = song_preview.preview(song, cache)
    combined = merged["sections"][1]
    assert (combined["start"], combined["end"], combined["name"]) == (
        original["start"], original["end"], original["name"],
    )
    assert len(merged["sections"]) == len(before["sections"])


def test_merge_across_automatic_phrase_boundary_is_one_visible_section(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    left, right = before["sections"][1:3]
    song_section_edit.boundary(song, before["snapshot"], left, "merge", None, right, cache)
    after = song_preview.preview(song, cache)
    assert len(after["sections"]) == len(before["sections"]) - 1
    assert after["sections"][1] == {
        "start": left["start"], "end": right["end"], "name": left["name"], "manual": True, "label": None,
    }


def test_merged_editor_section_can_be_prepared_and_resolved(boundary_track, tmp_path, monkeypatch):
    from pathlib import Path

    from amadeus.engine import Engine, motion
    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, saved

    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    song_section_edit.boundary(song, before["snapshot"], before["sections"][1], "merge", None,
                               before["sections"][2], cache)
    preview = song_preview.preview(song, cache)
    song_edits = edits.load(edits.identify(song))
    a = song_preview.prepared_form(song, song, cache, saved=song_edits, use_saved=True)
    rig = load_rig(Path(__file__).parent / "sets" / "small.json")
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in preview["sections"]]
    plan = direct(a, RuleDirector(), verbose=False)
    settings = {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"}
    show = playback.prepare(a, song, rig, "test-v1", settings, sections, plan)
    show["edits"] = [{"section": 1, "role": "shared", "values": {"head_light": "off"}}]
    stored = saved.save(edits.identify(song), "rig", "shared", show, None)
    result = playback.resolve(stored.data, a, song, rig, "test-v1", current_sections=sections)
    assert result[1].head_light == result[2].head_light == "off"
    engine = Engine(a, result, rig)
    assert engine.dmx(engine.render(20.0)[1])


def test_form_merge_preserves_first_lighting_choices_and_requires_compatibility_review(boundary_track):
    from pathlib import Path

    from amadeus.rig.loader import load_rig
    from amadeus.show import playback, saved

    song, cache = boundary_track
    preview = song_preview.preview(song, cache)
    a = song_preview.prepared_form(song, song, cache, saved=None, use_saved=True)
    rig = load_rig(Path(__file__).parent / "sets" / "small.json")
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in preview["sections"]]
    plan = direct(a, RuleDirector(), verbose=False)
    settings = {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"}
    show = playback.prepare(a, song, rig, "test-v1", settings, sections, plan)
    show["edits"] = [
        {"section": 1, "role": "shared", "values": {"head_light": "off"}},
        {"section": 2, "role": "shared", "values": {"head_light": "pulse"}},
    ]
    track = edits.identify(song)
    original = saved.save(track, "rig", "shared", show, None)
    song_section_edit.boundary(song, preview["snapshot"], preview["sections"][1], "merge", None,
                               preview["sections"][2], cache)
    after = song_preview.preview(song, cache)
    current_sections = [{key: row[key] for key in ("start", "end", "name")} for row in after["sections"]]
    updated = saved.resection(original.data, 1, "merge")
    assert updated["sections"] == current_sections
    assert updated["edits"] == [{"section": 1, "role": "shared", "values": {"head_light": "off"}}]
    changed = saved.save(track, "rig", "shared", updated, original.revision)
    current_analysis = song_preview.prepared_form(song, song, cache, saved=edits.load(track), use_saved=True)
    with pytest.raises(playback.ShowNotPlayable, match="analysis changed"):
        playback.resolve(changed.data, current_analysis, song, rig, "test-v1", current_sections=current_sections)
    assert saved.history(track, "rig", "shared") == [original]


def test_invalid_or_stale_boundary_operations_preserve_saved_edits(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    left, right = before["sections"][1:3]
    with pytest.raises(ValueError, match="0.1 seconds"):
        song_section_edit.boundary(song, before["snapshot"], left, "split", left["start"], None, cache)
    with pytest.raises(ValueError, match="not adjacent"):
        song_section_edit.boundary(song, before["snapshot"], left, "merge", None, before["sections"][3], cache)
    assert edits.load_file(song) is None
    song_section_edit.boundary(song, before["snapshot"], left, "split",
                               (left["start"] + left["end"]) / 2, None, cache)
    saved = edits.load_file(song)
    with pytest.raises(ValueError, match="changed since"):
        song_section_edit.boundary(song, before["snapshot"], left, "merge", None, right, cache)
    assert edits.load_file(song) == saved


def test_boundary_edits_keep_other_intervals_and_work_at_ends(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    first, last = before["sections"][0], before["sections"][-1]
    song_section_edit.boundary(song, before["snapshot"], first, "split",
                               (first["start"] + first["end"]) / 2, None, cache)
    split_first = song_preview.preview(song, cache)
    first_edits = edits.load_file(song).edits.sections
    song_section_edit.boundary(song, split_first["snapshot"], last, "split",
                               (last["start"] + last["end"]) / 2, None, cache)
    assert edits.load_file(song).edits.sections[:2] == first_edits
    split_last = song_preview.preview(song, cache)
    left, right = split_last["sections"][-2:]
    song_section_edit.boundary(song, split_last["snapshot"], left, "merge", None, right, cache)
    merged = song_preview.preview(song, cache)
    assert merged["sections"][-1] == {**last, "manual": True}
    assert edits.load_file(song).edits.sections[:2] == first_edits


def test_unknown_automatic_label_can_still_be_changed(boundary_track, monkeypatch):
    song, cache = boundary_track
    monkeypatch.setattr(song_preview, "phrase_section", lambda *args: "")
    before = song_preview.preview(song, cache)
    selected = next(section for section in before["sections"] if not section["name"])
    with pytest.raises(ValueError, match="Choose a section type"):
        song_section_edit.boundary(song, before["snapshot"], selected, "split",
                                   (selected["start"] + selected["end"]) / 2, None, cache)
    song_section_edit.change(song, before["snapshot"], selected, "verse", cache)
    assert any(section["name"] == "verse" and section["manual"]
               for section in song_preview.preview(song, cache)["sections"])


def test_beatgrid_preserves_detected_bars_and_clips_outside_audio():
    a = synthetic_analysis()
    a.beats = np.array([-0.1, 0.4, 0.9, 1.4, 1.9, a.duration + 0.1])
    a.downbeats = np.array([0, 4])
    assert song_preview.beatgrid(a) == ([0.4, 0.9, 1.4, 1.9], [3])
    a.downbeats = np.array([-0.1, 1.9])
    assert song_preview.beatgrid(a) == ([0.4, 0.9, 1.4, 1.9], [3])
    a.beats = np.arange(10, dtype=float)
    a.downbeats = np.array([1, 6])
    assert song_preview.beatgrid(a)[1] == [1, 5, 9]
    a.beats = np.array([0.4, 0.4])
    with pytest.raises(ValueError, match="invalid beat times"):
        song_preview.beatgrid(a)


def test_atomic_replace_rejects_stale_display_and_preserves_outside_changes(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    left, right = before["sections"][1:3]
    replacement = [{"start": left["start"], "end": right["end"], "name": "verse"}]
    result = song_section_edit.replace(song, before["snapshot"], before["sections"], replacement, cache)
    after = song_preview.preview(song, cache)
    assert result["sections"] == after["sections"]
    assert result["saved"] == after["snapshot"]["saved"]
    assert any(row["name"] == "verse" and row["manual"] for row in result["sections"])
    with pytest.raises(ValueError, match="changed since opening"):
        song_section_edit.replace(song, before["snapshot"], before["sections"], [], cache)
    saved = edits.load_file(song)
    incorrect = copy.deepcopy(after["sections"])
    incorrect[0]["name"] = "chorus"
    with pytest.raises(ValueError, match="analysis changed"):
        song_section_edit.replace(song, after["snapshot"], incorrect, [], cache)
    assert edits.load_file(song) == saved


def test_custom_name_is_durable_and_does_not_change_live_form(boundary_track):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    original = analysis.analyze(song, cache_dir=cache, verbose=False)
    selected = before["sections"][1]
    labels = [{"start": selected["start"], "end": selected["end"], "text": "My special section"}]
    result = song_section_edit.replace(song, before["snapshot"], before["sections"], [], cache, labels=labels)
    after = song_preview.preview(song, cache)
    assert result["sections"] == after["sections"]
    assert after["sections"][1] == {**selected, "label": "My special section"}
    assert edits.load_file(song).edits.labels == (edits.SectionLabel(**labels[0]),)
    live = analysis.analyze(song, cache_dir=cache, verbose=False)
    assert edits.plan_signature(live) == edits.plan_signature(original)
    assert not any(phrase.manual_section for phrase in live.phrases)
    cleared = song_section_edit.replace(song, after["snapshot"], after["sections"], [], cache, labels=[])
    assert cleared["sections"] == before["sections"]


def test_reanalysis_reads_only_selected_audio_and_keeps_song_cache(boundary_track, monkeypatch):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    selected = before["sections"][1]
    finish = analysis._finish
    calls = []

    def analyse_segment(path, cache_dir, verbose, cache_only):
        samples, rate = sf.read(path)
        calls.append((len(samples), rate, cache_only, path.parent == cache_dir))
        return synthetic_analysis()

    def finish_segment(a, path, *args, **kwargs):
        if path.name.startswith("section-"):
            assert kwargs["offline_preview"]
            a.phrases[0].part = "bridge"
            a.phrases = a.phrases[:1]
            return a
        return finish(a, path, *args, **kwargs)

    monkeypatch.setattr(analysis, "analyze", analyse_segment)
    monkeypatch.setattr(analysis, "_finish", finish_segment)
    assert song_section_edit.reanalyse(song, before["snapshot"], [selected], cache) == ["bridge"]
    assert calls == [(round((selected["end"] - selected["start"]) * 1000), 1000, True, True)]
    assert edits.load_file(song) is None
    assert song_preview.preview(song, cache)["sections"] == before["sections"]


def test_reanalysis_uses_unsaved_draft_without_persisting_it(boundary_track, monkeypatch):
    song, cache = boundary_track
    before = song_preview.preview(song, cache)
    original = before["sections"][1]
    middle = (original["start"] + original["end"]) / 2
    sections = [{"start": original["start"], "end": middle, "name": "verse"}]
    labels = [{"start": original["start"], "end": middle, "text": "Draft"}]
    selected = {"start": original["start"], "end": middle, "name": "verse", "manual": True, "label": "Draft"}
    finish = analysis._finish

    def analyse_segment(path, cache_dir, verbose, cache_only):
        samples, rate = sf.read(path)
        assert len(samples) == round((middle - original["start"]) * rate)
        return synthetic_analysis()

    def finish_segment(a, path, *args, **kwargs):
        if path.name.startswith("section-"):
            a.phrases[0].part = "bridge"
            a.phrases = a.phrases[:1]
            return a
        return finish(a, path, *args, **kwargs)

    monkeypatch.setattr(analysis, "analyze", analyse_segment)
    monkeypatch.setattr(analysis, "_finish", finish_segment)
    kwargs = {"expected_rows": before["sections"], "sections": sections, "labels": labels}
    assert song_section_edit.reanalyse(song, before["snapshot"], [selected], cache, **kwargs) == ["bridge"]
    assert edits.load_file(song) is None
    assert song_preview.preview(song, cache)["sections"] == before["sections"]
    wrong_rows = copy.deepcopy(before["sections"])
    wrong_rows[0]["name"] = "chorus"
    with pytest.raises(ValueError, match="analysis changed"):
        song_section_edit.reanalyse(song, before["snapshot"], [selected], cache,
                                    **{**kwargs, "expected_rows": wrong_rows})
    with pytest.raises(ValueError, match="selected sections changed"):
        song_section_edit.reanalyse(song, before["snapshot"], [{**selected, "name": "chorus"}], cache, **kwargs)
    song_section_edit.replace(song, before["snapshot"], before["sections"], sections, cache, labels=labels)
    with pytest.raises(ValueError, match="changed since opening"):
        song_section_edit.reanalyse(song, before["snapshot"], [selected], cache, **kwargs)


def test_bad_cache_keeps_waveform_and_reports_the_error(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.write_bytes(b"not an npz")
    metadata.write_text("{}", encoding="utf-8")
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "error"
    assert result["error"]
    assert len(result["peaks"]) == 100


def test_missing_half_time_cache_does_not_trigger_analysis(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    monkeypatch.setattr(analysis, "_load", lambda *args: object())
    monkeypatch.setattr(halftime, "heard", lambda a: True)
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "error"
    assert "half-time" in result["error"]
    assert len(result["peaks"]) == 100


def test_worker_returns_json_without_creating_analysis(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    data = tmp_path / "data"
    data.mkdir()
    env = {**os.environ, "AMADEUS_DATA": str(data), "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
    result = subprocess.run([sys.executable, "-B", "-m", "amadeus.audio.song_preview", str(song)],
                            env=env, capture_output=True, text=True, check=True, timeout=60)
    parsed = json.loads(result.stdout)
    assert parsed["form"] == "missing"
    assert parsed["duration"] == pytest.approx(0.0125)
    assert not list(data.rglob("*.analysis.*"))


def test_preview_and_section_workers_exchange_a_real_saved_edit(tmp_path):
    song = tmp_path / "song.wav"
    a = synthetic_analysis()
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    a.path = str(song)
    a.roll = np.zeros(len(a.beats))
    a.pauses = np.zeros((0, 2))
    data = tmp_path / "data"
    cache = data / ".cache"
    cache.mkdir(parents=True)
    analysis._save(a, *analysis.cache_paths(song, cache))
    env = {**os.environ, "AMADEUS_DATA": str(data), "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}

    def run(module, input=None, check=True):
        return subprocess.run([sys.executable, "-B", "-m", module, str(song)], env=env, input=input,
                              capture_output=True, text=True, check=check, timeout=60)

    preview = json.loads(run("amadeus.audio.song_preview").stdout)
    assert preview["form"] == "ready"
    selected = preview["sections"][1]
    request = json.dumps({"snapshot": preview["snapshot"], "selected": selected, "name": "chorus"})
    assert json.loads(run("amadeus.audio.song_section_edit", request).stdout) == {"ok": True}
    reopened = json.loads(run("amadeus.audio.song_preview").stdout)
    assert any(section["name"] == "chorus" and section["manual"] for section in reopened["sections"])
    stale = run("amadeus.audio.song_section_edit", request, check=False)
    assert stale.returncode != 0
    assert "changed since opening" in stale.stderr
    selected = next(section for section in reopened["sections"] if section["name"] == "chorus" and section["manual"])
    middle = (selected["start"] + selected["end"]) / 2
    split_request = json.dumps({"snapshot": reopened["snapshot"], "selected": selected, "action": "split",
                                "position": middle, "following": None})
    assert json.loads(run("amadeus.audio.song_section_edit", split_request).stdout) == {"ok": True}
    split = json.loads(run("amadeus.audio.song_preview").stdout)
    assert any(section["end"] == middle and section["name"] == "chorus" and section["manual"]
               for section in split["sections"])
    assert any(section["start"] == middle and section["name"] == "chorus" and section["manual"]
               for section in split["sections"])
    combined = [{"start": selected["start"], "end": selected["end"], "name": "verse"}]
    replace_request = json.dumps({"snapshot": split["snapshot"], "expected_rows": split["sections"],
                                  "sections": combined})
    result = json.loads(run("amadeus.audio.song_section_edit", replace_request).stdout)
    assert result["ok"] is True
    final = json.loads(run("amadeus.audio.song_preview").stdout)
    assert result["sections"] == final["sections"]
    assert result["saved"] == final["snapshot"]["saved"]
