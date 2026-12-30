"""Room lights stay out of automatic looks and follow the operator."""

import copy
from dataclasses import replace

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
