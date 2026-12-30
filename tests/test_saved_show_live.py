"""Prepared shows in the performance: played as saved, and kept in step with the song's sections."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from amadeus import pipeline
from amadeus.audio import analysis as audio_analysis
from amadeus.audio import edits
from amadeus.show import playback, saved, tracks
from tests.test_saved_show_playback import prepared  # noqa: F401 (fixture)


@pytest.fixture
def live(prepared, tmp_path, monkeypatch):  # noqa: F811
    song, analysis, rig, record = prepared
    monkeypatch.setattr(saved, "DATABASE", tmp_path / "shows.db")
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(saved, "rig_identifier", lambda selection: "rig")
    form = {"analysis": analysis, "sections": record["sections"]}
    monkeypatch.setattr(playback, "_current_form", lambda *args: (form["analysis"], form["sections"]))
    monkeypatch.setattr(pipeline, "get_plan", lambda *args, **kwargs: pytest.fail("a prepared show was directed"))
    monkeypatch.setattr(audio_analysis, "readable_audio", lambda path, *args: path)  # (the song is a stand-in)
    saved.save(edits.identify(song), "rig", "shared", record, None)
    return SimpleNamespace(song=song, analysis=analysis, rig=rig, record=record, form=form, cache=tmp_path)


def _load(live):
    return playback.load_live(live.song, object(), live.rig, "test-v2", live.cache)


def test_a_saved_show_plays_after_the_rig_and_app_changed(live):
    live.rig["safety"]["master"] = 0.5
    show = _load(live)
    assert [d.head_light for d in show.plan] == [d["head_light"] for d in live.record["generated"]]
    assert show.intensity == live.record["settings"]["intensity"]


def test_live_adapts_changed_sections_without_overwriting_the_saved_show(live):
    track = edits.identify(live.song)
    record = saved.edit_values(live.record, [1], "shared", {"par_base": "off"})
    saved.save(track, "rig", "shared", record, saved.load(track, "rig", "shared").revision)
    merged = live.record["sections"]
    live.form["sections"] = [{**merged[0], "end": merged[1]["end"]}, *merged[2:]]
    second = {**merged[1], "name": merged[0]["name"]}  # the second phrase is now part of the first section
    live.analysis.phrases[1].manual_section = second["name"]
    before = saved.load(track, "rig", "shared")

    show = _load(live)

    after = saved.load(track, "rig", "shared")
    assert after == before
    assert show.revision == before.revision
    assert show.plan[1].section == live.form["sections"][0]["name"]
    assert show.plan[2].head_light == live.record["generated"][2]["head_light"]
    assert _load(live).revision == show.revision


def test_switching_back_from_timecode_restores_manual_lighting_without_writing(live, monkeypatch):
    track = edits.identify(live.song)
    record = saved.edit_values(live.record, [0], "shared", {"palette": "warm", "par_base": "off"})
    saved.save(track, "rig", "shared", record, saved.load(track, "rig", "shared").revision)
    before = saved.load(track, "rig", "shared")
    shows = tracks.TrackShows(live.rig, "openai", live.cache, selection=object())
    file = str(live.song)
    shows.timecoded[file] = True
    shows.shows[file] = (live.analysis, [], object(), tracks.SHOW_PIECE)
    shows.timecoded[file] = False
    shows._direct(file, None)
    assert shows.progress(file)["lights"] == tracks.SAVED
    assert shows.shows[file][1][0].palette == "warm"
    assert shows.shows[file][1][0].par_base == "off"
    assert saved.load(track, "rig", "shared") == before


def test_a_named_show_does_not_replace_saved_lighting(live):
    shows = tracks.TrackShows(live.rig, "openai", live.cache, selection=object())
    shows.named = "rave"
    assert shows._saved(str(live.song))
    assert shows.progress(str(live.song))["lights"] == tracks.SAVED


def test_each_rig_loads_its_own_show_and_keeps_the_other_one(live, monkeypatch):
    monkeypatch.setattr(saved, "rig_identifier", lambda selection: selection)
    track = edits.identify(live.song)
    second = saved.edit_values(live.record, [0], "shared", {"palette": "warm"})
    saved.save(track, "other-rig", "shared", second, None)
    first = playback.load_live(live.song, "rig", live.rig, "test-v2", live.cache)
    other = playback.load_live(live.song, "other-rig", live.rig, "test-v2", live.cache)
    assert other.plan[0].palette == "warm"
    assert first.revision != other.revision
    assert saved.load(track, "rig", "shared").revision == first.revision
    assert saved.load(track, "other-rig", "shared").revision == other.revision


def test_a_damaged_saved_show_reports_failure_instead_of_directing(live, monkeypatch):
    def damaged(*args, **kwargs):
        raise saved.CorruptShow("damaged show")

    monkeypatch.setattr(playback, "load_live", damaged)
    shows = tracks.TrackShows(live.rig, "openai", live.cache, selection=object())
    with pytest.raises(saved.CorruptShow, match="damaged show"):
        shows._direct(str(live.song), None)


def test_the_performance_plays_the_saved_show_whatever_the_director(live, monkeypatch):
    monkeypatch.setattr(tracks, "_analysed", lambda file: True)
    shows = tracks.TrackShows(live.rig, "openai", live.cache, selection=object())
    monkeypatch.setattr(shows, "_look_up", lambda file: None)
    file = str(live.song)

    assert shows._first_show(file) is None  # nothing left to separate or direct
    engine = shows.shows[file][2]
    assert shows.progress(file)["lights"] == tracks.SAVED
    assert shows.progress(file)["analysis"] == "done"
    shows._direct(file, None)  # the director was switched
    assert shows.shows[file][2] is engine
    assert not shows._saved_changed(file)


def test_the_intensity_dial_moves_a_saved_show_from_its_own_level(live):
    shows = tracks.TrackShows(live.rig, "rules", live.cache, selection=object())
    shows.prepared["song"] = ("revision", 4)
    shows.set_shape((2, 1, True, False, 3, ()))  # the usual level
    assert shows._level(tracks.SAVED, "song") == 4
    shows.set_shape((2, 1, True, False, 5, ()))
    assert shows._level(tracks.SAVED, "song") == 5
    shows.set_shape((2, 1, True, False, 1, ()))
    assert shows._level(tracks.SAVED, "song") == 2
