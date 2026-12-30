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


def test_a_saved_show_follows_changed_sections(live):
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
    assert after.revision == show.revision != before.revision
    assert after.data["sections"] == live.form["sections"]
    assert show.plan[2].head_light == live.record["generated"][2]["head_light"]
    assert _load(live).revision == show.revision  # fitted once, not again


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
