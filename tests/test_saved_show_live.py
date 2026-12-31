"""Prepared shows in the performance: played as saved, and kept in step with the song's sections."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from amadeus import pipeline
from amadeus.audio import analysis as audio_analysis
from amadeus.audio import edits
from amadeus.show import playback, prefs, saved, tracks
from amadeus.show.arc import ShowArc
from amadeus.show.live import follow_settings, settings_control
from amadeus.show.mixer import Mixer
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


@pytest.fixture
def settings_live(live, monkeypatch):
    queued = []
    monkeypatch.setattr(tracks, "Jobs", lambda: SimpleNamespace(submit=lambda fn, *args: queued.append((fn, args))))
    shows = tracks.TrackShows(live.rig, "openai", live.cache, selection=object())
    arc = ShowArc(live.rig, live.cache / "arc.json", now=10)
    shows.set_shape(arc.plan_shape())
    file = str(live.song)
    deck = SimpleNamespace(deck=1, file=file, stream=None, artist="", title="")
    assert shows._saved(file)

    def settle():
        while queued:
            fn, args = queued.pop(0)
            fn(*args)

    def change(**message):
        assert settings_control({"type": "arc", "deck": 1, "track": live.song.stem, **message},
                                arc, shows, {1: deck}, deck)

    return SimpleNamespace(shows=shows, arc=arc, file=file, deck=deck, queued=queued, settle=settle, change=change)


def test_matching_saved_settings_play_exactly_once_and_ignore_other_songs_targets(live, settings_live):
    s = settings_live
    before = s.shows.shows[s.file]
    assert before[1] == [playback.Decision(**d) for d in live.record["generated"]]
    s.shows.set_shape((2, 1, True, False, 5, prefs.key({"movement": "beat", "sequencing": "boost"})))
    assert not s.queued  # the other song's settings must not rebuild this one's show
    assert s.shows._level(tracks.SAVED, s.file) == live.record["settings"]["intensity"]
    assert s.shows.shows[s.file] is before


def test_live_settings_are_absolute_temporary_and_return_to_the_saved_show(live, settings_live):
    s = settings_live
    track = edits.identify(live.song)
    record = saved.edit_values(live.record, [0], "shared", {"head_light": "off", "par_base": None})
    saved.save(track, "rig", "shared", record, saved.load(track, "rig", "shared").revision)
    assert s.shows._saved(s.file)
    original_plan = _load(live).plan
    before = saved.load(track, "rig", "shared")
    s.change(level=5, prefs={"movement": "beat", "sequencing": "boost"})
    assert len(s.queued) == 1
    s.settle()
    target = s.shows.settings(s.file)
    expected = playback.resolve(record, live.analysis, live.song, live.rig, "",
                                current_sections=live.form["sections"], settings=target, strict=False)
    assert s.shows.shows[s.file][1] == expected
    assert expected[0].head_light == "off"
    assert expected[0].par_base == playback._rules_fallback(live.analysis, live.song, live.rig, target)[0].par_base
    assert s.shows._level(tracks.SAVED, s.file) == 5
    assert follow_settings(s.arc, s.shows, s.deck)["temporary"] is True

    s.change(restore_song_settings=True)
    s.settle()
    assert s.shows.shows[s.file][1] == original_plan
    assert follow_settings(s.arc, s.shows, s.deck)["temporary"] is False
    assert saved.load(track, "rig", "shared") == before
    assert len(saved.history(track, "rig", "shared")) == 1  # only the explicit edit, never a live change


def test_turning_off_saved_settings_uses_night_settings_and_turning_on_resets(live, settings_live):
    s = settings_live
    s.change(use_song_settings=False, level=1, prefs={"movement": "flowing"})
    s.settle()
    assert s.shows.settings(s.file)["intensity"] == 1
    assert s.shows.shows[s.file][1] != [playback.Decision(**d) for d in live.record["generated"]]
    s.change(use_song_settings=True)
    s.settle()
    assert s.shows.settings(s.file) == live.record["settings"]
    assert not s.shows.live_settings


def test_each_deck_keeps_its_settings_and_unprepared_songs_use_the_last_used(live, settings_live, monkeypatch):
    s = settings_live
    second = live.cache / "second.wav"
    second.write_bytes(b"different synthetic audio")
    analysis = copy.deepcopy(live.analysis)
    analysis.path = str(second)
    original_form = playback._current_form
    monkeypatch.setattr(playback, "_current_form", lambda path, *args:
                        (analysis, live.form["sections"]) if path == second else original_form(path, *args))
    target = {**live.record["settings"], "intensity": 4, "movement": "flowing"}
    record = playback.prepare(analysis, second, live.rig, "test-v2", target, live.form["sections"],
                              [playback.Decision(**d) for d in live.record["source_generated"]])
    saved.save(edits.identify(second), "rig", "shared", record, None)
    other = SimpleNamespace(deck=2, file=str(second), stream=None, artist="", title="")
    assert s.shows._saved(str(second))
    before = s.shows.shows[str(second)]
    follow_settings(s.arc, s.shows, other)
    s.shows.set_shape(s.arc.plan_shape())
    assert not s.queued
    assert s.shows.settings("an unprepared song") == target

    # The displayed settings belong to deck 2, but a queued message for deck 1 must merge against deck 1.
    assert settings_control({"type": "arc", "deck": 1, "track": live.song.stem, "level": 5},
                            s.arc, s.shows, {1: s.deck, 2: other}, other)
    s.settle()
    assert s.shows.settings(s.file) == {**live.record["settings"], "intensity": 5}
    assert s.shows.settings(str(second)) == target
    assert s.shows.shows[str(second)] is before
    first = s.shows.shows[s.file]
    first_states, other_states = first[2].render(3)[1], before[2].render(3)[1]
    mixed, dominant = Mixer(live.rig).mix([
        (0.8, first_states, s.deck, first, 3, 0), (0.2, other_states, other, before, 3, 0),
    ])
    par = next(e["id"] for e in live.rig["elements"] if e["kind"] == "par")
    assert mixed[par].dimmer == pytest.approx(0.8 * first_states[par].lit + 0.2 * other_states[par].lit)
    assert dominant[2] is s.deck
    assert first[2].dmx(mixed)  # real DMX after the independent engines and existing volume-weighted mix


def test_unloading_discards_only_that_songs_temporary_settings(live, settings_live, monkeypatch):
    s = settings_live
    monkeypatch.setattr(s.shows, "_recheck", lambda file: None)
    s.shows.apply_saved({s.file}, {s.file})
    s.change(level=5)
    s.settle()
    s.shows.apply_saved(set(), set())
    assert s.file not in s.shows.live_settings
    s.shows.apply_saved({s.file}, set())
    s.settle()
    assert s.shows.shows[s.file][1] == [playback.Decision(**d) for d in live.record["generated"]]

    s.change(level=5)
    assert s.queued
    s.shows.apply_saved(set(), set())
    current = s.shows.shows[s.file]
    s.settle()
    assert s.shows.shows[s.file] is current  # unloaded songs do no extra engine work
    s.shows.set_shape((2, 1, True, False, 1, prefs.key({})))
    assert not s.queued


def test_rapid_changes_are_coalesced_and_obsolete_engines_never_take_over(live, settings_live, monkeypatch):
    s = settings_live
    for level in (5, 4, 1, 3):
        s.change(level=level)
    assert len(s.queued) == 1
    current = s.shows.shows[s.file]
    original = s.shows._engine
    built = []

    def build(*args):
        engine = original(*args)
        built.append(engine)
        if len(built) == 1:
            s.change(level=4)
            assert not s.queued
            assert s.shows.shows[s.file] is current
        return engine

    monkeypatch.setattr(s.shows, "_engine", build)
    s.settle()
    assert len(built) == 2
    assert s.shows.shows[s.file][2] is built[1]
    assert s.shows._level(tracks.SAVED, s.file) == 4
    assert not s.shows.replanning()


def test_failed_temporary_settings_preserve_the_engine_and_can_be_restored(live, settings_live, monkeypatch):
    s = settings_live
    before = s.shows.shows[s.file]
    original = s.shows._engine

    def fail(*args):
        raise ValueError("engine could not be built")

    monkeypatch.setattr(s.shows, "_engine", fail)
    s.change(level=5)
    s.settle()
    assert s.shows.shows[s.file] is before
    assert follow_settings(s.arc, s.shows, s.deck)["error"] == "engine could not be built"
    assert not s.shows.replanning()
    monkeypatch.setattr(s.shows, "_engine", original)
    s.change(level=5)  # retry the same requested value after a failure
    assert len(s.queued) == 1
    s.settle()
    assert s.file not in s.shows.settings_errors
    assert s.shows._level(tracks.SAVED, s.file) == 5
    s.change(restore_song_settings=True)
    s.settle()
    assert s.file not in s.shows.settings_errors


def test_ambience_keeps_the_selected_intensity_for_the_next_song(live, settings_live):
    s = settings_live
    s.change(level=5, prefs={"ambience": "on"})
    s.settle()
    assert all(d.ambience for d in s.shows.shows[s.file][1])
    assert s.shows.settings(s.file)["intensity"] == 5
    follow_settings(s.arc, s.shows, s.deck)
    s.shows.set_shape(s.arc.plan_shape(), {"intensity": s.arc.level, **s.arc.prefs})
    assert s.shows.settings("an unprepared song")["intensity"] == 5
    s.change(prefs={"ambience": "off"})
    s.settle()
    assert not any(d.ambience for d in s.shows.shows[s.file][1])
    assert s.shows.settings(s.file)["intensity"] == 5


def test_automatic_songs_snapshot_the_last_settings_and_keep_them_during_overlap(live, settings_live):
    s = settings_live
    s.change(level=5)
    s.settle()
    automatic = live.cache / "automatic.wav"
    automatic.write_bytes(b"another synthetic song")
    analysis = copy.deepcopy(live.analysis)
    analysis.path = str(automatic)
    plan = [playback.Decision(**d) for d in live.record["source_generated"]]
    s.shows._install(str(automatic), analysis, plan, "rules")
    before = s.shows.shows[str(automatic)]
    assert s.shows.settings(str(automatic))["intensity"] == 5
    s.change(restore_song_settings=True)
    s.settle()
    assert s.shows.shows[str(automatic)] is before
    assert s.shows.settings(str(automatic))["intensity"] == 5
    assert s.shows.settings("a future song") == live.record["settings"]
    deck = SimpleNamespace(deck=2, file=str(automatic), stream=None, artist="", title="")
    assert settings_control({"type": "arc", "deck": 2, "track": "automatic", "prefs": {"movement": "flowing"}},
                            s.arc, s.shows, {2: deck}, s.deck)
    s.settle()
    assert s.shows.settings(str(automatic))["intensity"] == 5
    assert s.shows.settings(str(automatic))["movement"] == "flowing"
    assert s.shows.settings(s.file) == live.record["settings"]


def test_timecode_ignores_song_preferences_and_the_regular_reference_is_unchanged(live, settings_live):
    s = settings_live
    before = saved.load(edits.identify(live.song), "rig", "shared")
    normal = s.shows.shows[s.file]
    s.shows.timecoded[s.file] = True
    coded = (*normal[:3], tracks.SHOW_PIECE)
    s.shows.shows[s.file] = coded
    assert not settings_control({"type": "arc", "deck": 1, "track": live.song.stem, "level": 5,
                                 "prefs": {"movement": "beat"}}, s.arc, s.shows, {1: s.deck}, s.deck)
    assert not s.queued
    assert s.shows.shows[s.file] is coded
    assert s.file not in s.shows.live_settings
    assert follow_settings(s.arc, s.shows, s.deck)["timecode"] is True
    assert s.shows._shape(tracks.SHOW_PIECE, s.file) == tracks.AS_MADE
    s.shows.timecoded[s.file] = False
    assert s.shows._saved(s.file)
    assert s.shows.shows[s.file][1] == normal[1]
    assert saved.load(edits.identify(live.song), "rig", "shared") == before


def test_arc_reshaping_keeps_saved_section_timing_and_never_changes_the_reference(live, settings_live):
    s = settings_live
    record = copy.deepcopy(s.shows.bases[s.file].record)
    s.shows.set_shape((0, 2, True, False, 5, prefs.key({})))
    s.settle()
    assert [(d.start, d.end, d.section) for d in s.shows.shows[s.file][1]] == [
        (d["start"], d["end"], d["section"]) for d in live.record["generated"]
    ]
    assert s.shows.bases[s.file].record == record
    assert s.shows._level(tracks.SAVED, s.file) == record["settings"]["intensity"]


def test_older_shows_reject_temporary_changes_without_replacing_the_show(live, settings_live):
    s = settings_live
    base = s.shows.bases[s.file]
    base.record["version"] = 1
    base.record.pop("source_generated")
    base.record.pop("source_settings")
    before = s.shows.shows[s.file]
    s.change(level=5)
    s.settle()
    assert s.shows.shows[s.file] is before
    assert "older show needs regeneration" in s.shows.settings_errors[s.file]
    s.change(restore_song_settings=True)
    s.settle()
    assert s.file not in s.shows.settings_errors


def test_stale_deck_controls_are_rejected_and_the_toggle_survives_restart(live, settings_live):
    s = settings_live
    before = copy.deepcopy(s.shows.settings(s.file))
    s.deck.file = str(live.cache / "replacement.wav")
    assert not settings_control({"type": "arc", "deck": 1, "track": live.song.stem, "level": 5},
                                s.arc, s.shows, {1: s.deck}, s.deck)
    assert s.shows.settings(s.file) == before
    assert not s.queued
    with pytest.raises(ValueError, match="must be true or false"):
        settings_control({"use_song_settings": "false"}, s.arc, s.shows, {}, None)
    settings_control({"type": "arc", "use_song_settings": False}, s.arc, s.shows, {}, None)
    s.arc.save(10)
    restarted = ShowArc(live.rig, s.arc.path, now=11)
    assert restarted.use_song_settings is False
    assert restarted.snapshot(11)["use_song_settings"] is False
    assert not tracks.TrackShows(live.rig, "rules", live.cache).live_settings


def test_load_tokens_reject_another_copy_with_the_same_title(live, settings_live):
    s = settings_live
    token = follow_settings(s.arc, s.shows, s.deck)["token"]
    s.deck.file = str(live.cache / "another-folder" / live.song.name)
    s.shows.settings_token(s.deck.file)
    assert not settings_control({"type": "arc", "deck": 1, "track": live.song.stem, "token": token, "level": 5},
                                s.arc, s.shows, {1: s.deck}, s.deck)
    assert not s.queued
    s.deck.file = s.file
    s.shows.apply_saved({s.file}, set())
    assert follow_settings(s.arc, s.shows, s.deck)["token"] != token


def test_failed_new_revision_remains_retryable_and_preserves_the_loaded_reference(live, settings_live, monkeypatch):
    s = settings_live
    track = edits.identify(live.song)
    old = saved.load(track, "rig", "shared")
    record = saved.edit_values(old.data, [0], "shared", {"palette": "warm"})
    saved.save(track, "rig", "shared", record, old.revision)
    original = s.shows._engine

    def fail(*args):
        raise ValueError("engine failed")

    monkeypatch.setattr(s.shows, "_engine", fail)
    with pytest.raises(ValueError, match="engine failed"):
        s.shows._saved(s.file)
    assert s.shows.prepared[s.file][0] == old.revision
    assert s.shows.bases[s.file].revision == old.revision
    assert s.shows._saved_changed(s.file)
    monkeypatch.setattr(s.shows, "_engine", original)
    assert s.shows._saved(s.file)
    assert s.shows.shows[s.file][1][0].palette == "warm"
    assert not s.shows._saved_changed(s.file)
