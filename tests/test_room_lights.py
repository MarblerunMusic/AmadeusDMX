"""Room lights stay out of automatic looks and follow the operator."""

import asyncio
import copy
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from amadeus.director import RuleDirector, direct
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine, motion
from amadeus.engine.djspot import DjSpots
from amadeus.engine.state import State
from amadeus.library import fixtures as fxlib
from amadeus.rig import store
from amadeus.rig.loader import load_rig_dict
from amadeus.show import feed as feedlib
from amadeus.show import live as live_show
from amadeus.show import prefs
from amadeus.show.arc import ShowArc
from amadeus.show.room import RoomLights
from amadeus.timecode import tape
from tests.synthetic import synthetic_analysis
from tests.test_cinematic import cinematic_analysis
from tests.test_spotlight_roles import rig_doc as spotlight_rig


def rig_doc():
    return {
        "fixtures": [
            {"id": "room", "fixture": "generic/generic-rgb", "address": 1, "x": 0.3,
             "lighting_role": "room", "group": "room"},
            {"id": "individual", "fixture": "generic/generic-rgb", "address": 10, "x": 0.5,
             "lighting_role": "room", "room_lighting": {"brightness": 0.4, "color": [1, 0, 0]}},
            {"id": "show", "fixture": "generic/generic-rgb", "address": 20, "x": 0.7},
        ],
        "room_lighting": {"brightness": 0.8, "color": [0.2, 0.4, 1]},
        "groups": {"room": {"max": 0.3}},
        "safety": {"master": 0.5},
    }


def test_night_and_first_music_fade_then_manual_controls_and_caps():
    rig = load_rig_dict(rig_doc())
    room = RoomLights(rig)
    states = {}
    room.light(states, 0)
    assert states["room"].lit == states["individual"].lit == 0
    room.start()
    room.light(states, 1)
    assert states["room"].lit == pytest.approx(0.3)
    assert states["individual"].lit == pytest.approx(0.2)
    assert (states["room"].r, states["room"].g, states["room"].b) == (0.2, 0.4, 1)
    room.music(2)
    room.light(states, 3)
    assert states["room"].lit == pytest.approx(0.2)
    assert states["individual"].lit == pytest.approx(0.1)
    room.light(states, 4)
    assert states["room"].lit == states["individual"].lit == 0
    room.control({"brightness": 0.6}, 5)
    room.control({"fixture": "individual", "brightness": None, "color": None}, 5)
    room.music(6)
    room.light(states, 8)
    assert states["room"].lit == pytest.approx(0.3)
    assert states["individual"].lit == pytest.approx(0.3)
    assert states["individual"].b == 1


def test_manual_change_during_fade_cancels_it():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start()
    room.music(1)
    room.control({"fixture": "individual", "brightness": 0.7}, 2)
    states = {}
    room.light(states, 5)
    assert states["room"].lit == pytest.approx(0.2)
    assert states["individual"].lit == pytest.approx(0.35)
    for bad in ({"brightness": float("nan")}, {"color": [2, 0, 0]}, {"fixture": "missing", "brightness": 1}):
        with pytest.raises(ValueError):
            room.control(bad, 6)


def test_music_fades_a_manual_stopped_look_over_the_selected_time():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start(fade_on_music=False)
    room.control({"brightness": 0.6}, 0)
    room.control({"fade_seconds": 4}, 0)
    room.music(1, force=True)
    room.advance(3)
    assert room.shared["brightness"] == pytest.approx(0.3)
    room.control({"brightness": 0.7}, 3)
    room.advance(5)
    assert room.shared["brightness"] == pytest.approx(0.7)
    restored = RoomLights(load_rig_dict(rig_doc()))
    restored.restore(room.snapshot())
    assert restored.fade_seconds == 4 and restored.shared["brightness"] == pytest.approx(0.7)
    restored.music(6, force=True)
    restored.advance(10)
    assert restored.shared["brightness"] == 0
    with pytest.raises(ValueError):
        restored.control({"fade_seconds": -1}, 10)


def test_changing_fade_time_during_fade_keeps_current_level():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start(fade_on_music=False)
    room.control({"brightness": 1.0}, 0)
    room.control({"fade_seconds": 4}, 0)
    room.music(0, force=True)
    room.control({"fade_seconds": 2}, 2)
    assert room.shared["brightness"] == pytest.approx(0.5)
    room.advance(3)
    assert room.shared["brightness"] == pytest.approx(0.25)
    room.control({"fade_seconds": 0}, 3)
    room.advance(3)
    assert room.shared["brightness"] == 0


def test_new_audible_decks_or_tracks_trigger_fade_without_retriggering_for_metadata():
    first = {1: ("", "", "Song A")}
    identified = {1: ("a.wav", "", "Song A")}
    assert live_show._new_audible_music({}, first)
    assert not live_show._new_audible_music(first, identified)
    assert not live_show._new_audible_music(identified, identified)
    assert live_show._new_audible_music(identified, {**identified, 2: ("b.wav", "", "Song B")})
    assert live_show._new_audible_music(identified, {1: ("b.wav", "", "Song B")})


def test_new_song_during_room_fade_restarts_from_the_current_level():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start(fade_on_music=False)
    room.control({"brightness": 1.0}, 0)
    room.control({"fade_seconds": 4}, 0)
    room.music(0, force=True)
    room.music(2, force=True)
    assert room.shared["brightness"] == pytest.approx(0.5)
    room.advance(4)
    assert room.shared["brightness"] == pytest.approx(0.25)


def test_manual_look_before_first_song_survives_music_and_stopping():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start()
    room.control({"brightness": 0.6, "color": [0.3, 0.8, 0.1]}, 0)
    room.control({"fixture": "individual", "brightness": None, "color": None}, 0)
    before = room.snapshot()
    room.music(1)
    states = {}
    room.light(states, 5)
    room.end(6)
    room.light(states, 7)
    assert room.snapshot() == before
    assert states["room"].lit == states["individual"].lit == pytest.approx(0.3)
    assert (states["room"].r, states["room"].g, states["room"].b) == (0.3, 0.8, 0.1)


def test_performance_startup_look_is_not_a_new_night_fade():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start(fade_on_music=False)
    before = room.snapshot()
    room.music(1)
    states = {}
    room.light(states, 5)
    room.end(6)
    assert room.snapshot() == before
    assert states["room"].lit == pytest.approx(0.3)
    assert states["individual"].lit == pytest.approx(0.2)


def test_waiting_for_first_song_has_a_real_rig_hello_without_track_analysis():
    rig = load_rig_dict(rig_doc())
    message = json.loads(feedlib.hello(None, [], rig, None, title="", director="rules"))
    assert message["type"] == "hello"
    assert message["track"] == ""
    assert message["duration"] == message["bpm"] == 0
    assert message["plan"] == message["energy"] == message["lighting_fields"] == []
    assert {element["fixture"] for element in message["fixtures"]} == {"room", "individual", "show"}
    assert message["stage"]
    assert message["live_token"] == ""


def test_live_room_output_and_controls_work_before_any_deck_plays(tmp_path, monkeypatch):
    from websockets.asyncio import server

    rig = load_rig_dict(rig_doc())
    frames, hellos, feeds = [], [], []

    class Feed(feedlib.Feed):
        @property
        def watched(self):
            return True

        def __init__(self, *args):
            super().__init__(*args)
            feeds.append(self)

        def set_hello(self, message):
            super().set_hello(message)
            hellos.append(json.loads(message))

        def send(self, status, fixtures, states):
            frames.append(({**status, **fixtures()}, copy.deepcopy(states)))

    class Server:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class StopLoop(Exception):
        pass

    async def next_frame(_):
        if len(frames) == 1:
            feeds[0].on_message({"type": "arc", "room": {"brightness": 0.2, "color": [0.1, 0.3, 0.6]}})
        else:
            raise StopLoop()

    listener = SimpleNamespace(decks={}, alive=lambda: False, label="test DJ")
    monkeypatch.setattr(live_show, "RunLog", lambda _: None)
    monkeypatch.setattr(live_show, "open_listener", lambda *args: listener)
    monkeypatch.setattr(live_show, "open_output", lambda *args: pytest.fail("Unexpected second output owner"))
    monkeypatch.setattr(live_show, "serve_http", lambda *args: SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(live_show.feedlib, "Feed", Feed)
    monkeypatch.setattr(server, "serve", lambda *args: Server())
    monkeypatch.setattr(live_show.asyncio, "sleep", next_frame)
    monkeypatch.setattr(live_show.ShowArc, "save", lambda *args: None)
    with pytest.raises(StopLoop):
        asyncio.run(live_show.run(rig, "rules", None, cache=tmp_path, show=object()))
    assert len(hellos) == 1 and hellos[0]["plan"] == []
    assert {element["fixture"] for element in hellos[0]["fixtures"]} == {"room", "individual", "show"}
    assert frames[0][0]["decks"] == frames[1][0]["decks"] == []
    assert frames[0][0]["arc"]["room"]["shared"]["brightness"] == 0.8
    assert frames[0][1]["room"].lit == pytest.approx(0.3)
    assert frames[1][1]["room"].lit == pytest.approx(0.1)
    assert (frames[1][1]["room"].r, frames[1][1]["room"].g, frames[1][1]["room"].b) == (0.1, 0.3, 0.6)
    assert frames[0][1]["show"].lit == frames[1][1]["show"].lit == 0



def test_ending_night_cancels_the_wait_for_first_music():
    room = RoomLights(load_rig_dict(rig_doc()))
    room.start()
    room.end(1)
    room.music(2)
    states = {}
    room.light(states, 4)
    assert states["room"].lit == pytest.approx(0.3)


def test_invalid_saved_settings_fail_dark_and_are_reported(caplog):
    raw = rig_doc()
    raw["room_lighting"]["brightness"] = 2
    room = RoomLights(load_rig_dict(raw))
    room.start()
    states = {}
    room.light(states, 0)
    assert states["room"].lit == states["individual"].lit == 0
    assert "Invalid shared Room settings" in caplog.text


@pytest.mark.parametrize("attr", ("party_laser", "laser_mode", "pan", "pan_fine", "tilt", "tilt_fine", "fog_mode"))
def test_unexpected_laser_movement_or_fog_channel_is_incompatible(attr, monkeypatch):
    rig = load_rig_dict(rig_doc())
    get = fxlib.get
    unsafe = copy.deepcopy(get("generic/generic-rgb"))
    unsafe["kind"] = "par_bar"
    unsafe["modes"][rig["fixtures"][0]["mode"]].append({"attr": attr})
    monkeypatch.setattr(fxlib, "get", lambda key: unsafe if key == "generic/generic-rgb" else get(key))
    room = RoomLights(rig)
    room.start()
    states = {}
    room.light(states, 1)
    assert not room.valid["room"] and states["room"].lit == 0


def test_composite_room_fixture_with_laser_part_stays_entirely_dark(monkeypatch):
    get = fxlib.get
    composite = copy.deepcopy(get("generic/generic-rgb"))
    composite["kind"] = "par_bar"
    mode = fxlib.default_mode(composite)
    composite["parts"] = {mode: [
        {"name": "Par", "kind": "par", "channels": [0, 1]},
        {"name": "Laser", "kind": "laser", "channels": [2]},
    ]}
    monkeypatch.setattr(fxlib, "get", lambda key: composite if key == "generic/generic-rgb" else get(key))
    rig = load_rig_dict({"fixtures": [
        {"id": "bar", "fixture": "generic/generic-rgb", "address": 1, "x": 0.3, "lighting_role": "room"},
    ]})
    room = RoomLights(rig)
    room.start()
    states = {}
    room.light(states, 1)
    assert room.valid and not any(room.valid.values())
    assert states and all(state.lit == 0 for state in states.values())


def test_incompatible_room_fixture_stays_dark_and_dj_spot_has_priority(caplog):
    raw = rig_doc()
    raw["fixtures"].append({"id": "head", "fixture": "claypaky/sharpy", "address": 30, "x": 0.8,
                            "lighting_role": "room"})
    raw["fixtures"].append({"id": "dj", "fixture": "generic/generic-rgb", "address": 50, "x": 0.9,
                            "lighting_role": "room", "dj_spot": True})
    room = RoomLights(load_rig_dict(raw))
    room.start()
    states = {"head": State(dimmer=1), "dj": State(dimmer=0.7)}
    room.light(states, 1)
    assert states["head"].lit == 0
    assert states["dj"].lit == 0.7
    assert "incompatible" in caplog.text


def test_room_is_excluded_from_generated_output_and_show_blackout(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    rig = load_rig_dict(rig_doc())
    analysis = synthetic_analysis()
    analysis.duration = 8
    plan = [replace(d, par_base="full") for d in direct(analysis, RuleDirector(), verbose=False)]
    engine = Engine(analysis, plan, rig, real_output=True)
    assert {"room", "individual"}.isdisjoint({e["id"] for e in engine.rig["elements"]})
    states = engine.render(5)[1]
    assert states["room"].lit == states["individual"].lit == 0
    room = RoomLights(rig)
    room.start()
    arc = ShowArc(rig, tmp_path / "arc.json", now=0)
    arc.control({"show_blackout": True}, now=1)
    arc.blackout(states)
    room.light(states, 1)
    assert states["show"].lit == 0
    assert states["room"].lit > 0
    assert any(engine.dmx(states)[1])
    arc.control({"show_blackout": False}, now=2)
    restored = engine.render(5)[1]
    arc.blackout(restored)
    room.light(restored, 2)
    assert restored["show"].lit > 0 and restored["room"].lit == states["room"].lit


def test_room_only_rig_can_render_and_drive_manual_output(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    raw = rig_doc()
    raw["fixtures"] = raw["fixtures"][:2]
    rig = load_rig_dict(raw)
    analysis = synthetic_analysis()
    analysis.duration = 8
    plan = direct(analysis, RuleDirector(), verbose=False)
    engine = Engine(analysis, plan, rig, real_output=True)
    states = engine.render(5)[1]
    assert all(state.lit == 0 for state in states.values())
    room = RoomLights(rig)
    room.start()
    room.light(states, 1)
    assert states["room"].lit > 0 and any(engine.dmx(states)[1])


def test_saved_mixed_roles_reach_output_with_room_and_dj_priority(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    raw = spotlight_rig()
    roles = {"aura1": "secondary_mover", "aura2": "primary_spot", "flat1": "secondary_wash", "flat2": "room"}
    for fixture in raw["fixtures"]:
        fixture["lighting_role"] = roles[fixture["id"]]
        fixture["group"] = "front" if fixture["id"] != "aura2" else "back"
    raw["fixtures"].append({"id": "dj", "fixture": "generic/generic-rgb", "address": 20,
                            "universe": 3, "x": 0.3, "mount": "floor", "dj_spot": True,
                            "lighting_role": "room"})
    raw["groups"] = {"front": {"max": 0.25}, "front (other)": {"max": 0.25}}
    raw["room_lighting"] = {"brightness": 0.8, "color": [0.2, 0.4, 1]}
    gear, venue = store.split(raw, "showcase", {})
    rigs = [load_rig_dict(raw), load_rig_dict(store.compose(gear, venue, "showcase"))]
    analysis = synthetic_analysis()
    analysis.duration = 8
    plan = [replace(d, movement="circle", grouping="unison", head_light="steady", par_base="full")
            for d in direct(analysis, RuleDirector(), verbose=False)]
    frames = []
    for rig in rigs:
        engine = Engine(analysis, plan, rig, real_output=True)
        states = engine.render(5)[1]
        assert states["flat2"].lit == 0
        assert states["dj"].lit > 0
        room = RoomLights(rig)
        room.start()
        arc = ShowArc(rig, tmp_path / "arc.json", now=0)
        arc.control({"show_blackout": True}, now=1)
        arc.blackout(states)
        room.light(states, 1)
        DjSpots(rig).light(states, 1)
        assert states["flat2"].lit <= 0.25
        assert states["flat2"].lit > 0 and states["dj"].lit > 0
        assert all(states[fid].lit == 0 for fid in ("aura1", "aura2", "flat1"))
        frames.append(engine.dmx(states))
    assert frames[0] == frames[1]


@pytest.mark.parametrize("program", ("cinematic", "lightshow", "timecode", "ambience"))
@pytest.mark.parametrize("room_only", (False, True))
def test_room_is_dark_in_each_special_program(program, room_only, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    monkeypatch.setattr(tape, "DIR", tmp_path / "shows")
    analysis = synthetic_analysis() if program == "ambience" else cinematic_analysis()
    analysis.duration = 8.0
    if program in ("lightshow", "timecode"):
        analysis.genre = "rock"
    director = {
        "cinematic": CinematicDirector, "lightshow": LightshowDirector,
        "timecode": TimecodeDirector, "ambience": RuleDirector,
    }[program]()
    plan = direct(analysis, director, verbose=False)
    if program == "ambience":
        plan = prefs.ambience(plan, "on")
    raw = rig_doc()
    if room_only:
        raw["fixtures"] = raw["fixtures"][:2]
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    assert engine.program == program
    for t in (1, 3, 5, 7):
        states = engine.render(t)[1]
        assert states["room"].lit == states["individual"].lit == 0
        engine.dmx(states)
