import copy
import json
import os
import socket
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from amadeus import system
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
    song = tmp_path / "song.wav"
    a = synthetic_analysis()
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    a.path = str(song)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(analysis, "_load", lambda *args: copy.deepcopy(a))
    monkeypatch.setattr(analysis, "_with_notes", lambda a, path: a)
    monkeypatch.setattr(analysis, "_with_vocal_pickups", lambda a, path: None)
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(form, "facts", lambda a, path: {"song": False})
    monkeypatch.setattr(genre, "detect", lambda a, **kwargs: genre.GenreCall("techno", "you"))
    return song, tmp_path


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
