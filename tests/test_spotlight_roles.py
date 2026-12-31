"""Spotlight roles keep their aim and look inside the existing output and safety pipeline."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine, motion
from amadeus.engine.spotlights import Spotlights
from amadeus.engine.state import State
from amadeus.rig import geometry, store
from amadeus.rig.loader import load_rig_dict
from amadeus.show import prefs
from amadeus.show.arc import ShowArc
from amadeus.timecode import tape
from tests.synthetic import synthetic_analysis
from tests.test_cinematic import cinematic_analysis


def rig_doc():
    doc = json.loads(Path("tests/sets/showcase.json").read_text())
    doc["fixtures"] = [f for f in doc["fixtures"] if f["id"] in {"aura1", "aura2", "flat1", "flat2"}]
    for fixture in doc["fixtures"]:
        fixture["group"] = "spotlights"
    return doc


@pytest.fixture
def track():
    analysis = synthetic_analysis()
    analysis.duration = 8.0
    plan = [
        replace(d, head_light="steady", par_base="full", par_accent="none", dynamics="steady", grouping="unison")
        for d in direct(analysis, RuleDirector(), verbose=False)
    ]
    return analysis, plan


def test_shared_and_individual_look_and_target_reach_real_output(track, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    raw = rig_doc()
    raw["spotlight_roles"] = {"primary_spot": {"color": [0.2, 0.6, 1], "brightness": 0.6}}
    for f in raw["fixtures"]:
        f["lighting_role"] = "primary_spot"
    raw["fixtures"][0]["spotlight"] = {"target": [2, -2, 1], "color": [1, 0, 0], "brightness": 0.4}
    raw["fixtures"][1]["spotlight"] = {"target": [4, -2, 1]}
    analysis, plan = track
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    scene = engine.render(5.0)[1]
    assert (scene["aura1"].r, scene["aura1"].g, scene["aura1"].b) == pytest.approx((1, 0, 0))
    assert (scene["flat1"].r, scene["flat1"].g, scene["flat1"].b) == pytest.approx((0.2, 0.6, 1))
    assert 0 < scene["aura1"].dimmer <= 0.4
    assert 0 < scene["flat1"].dimmer <= 0.6
    assert any(any(universe) for universe in engine.dmx(scene).values())
    for j, element in enumerate(engine.heads):
        desired = engine.spotlights.target(element["id"], engine.head_pos[j])
        dirs = engine._head_dirs_v(np.array([2.0, 5.0]), j)
        expected = geometry.room_safe_v(np.tile(desired, (2, 1)), engine.head_pos[j], engine.stage)
        expected = engine._eye_safe_v(expected, engine.head_pos[j][2])
        assert np.allclose(dirs, expected)
    assert not np.array_equal(engine.goals["aura1"][0], engine.goals["aura2"][0])
    raw["fixtures"][0]["spotlight"]["target"] = [5, -2, 1]
    changed = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    assert any(not np.array_equal(a, b) for a, b in zip(engine.goals["aura1"], changed.goals["aura1"], strict=True))
    assert engine.dmx(scene) != changed.dmx(changed.render(5.0)[1])


def test_roles_variety_dark_cues_limits_and_dj_priority(track, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    raw = rig_doc()
    for fixture in raw["fixtures"]:
        fixture["lighting_role"] = {
            "aura1": "primary_spot", "aura2": "secondary_spot",
            "flat1": "tertiary_spot", "flat2": "primary_spot",
        }[fixture["id"]]
    raw["fixtures"][-1]["dj_spot"] = True
    raw["groups"] = {"spotlights": {"max": 0.08}}
    analysis, plan = track
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    assert "flat2" not in engine.spotlights.looks
    base = replace(plan[0], phrase=0)
    variation = replace(base, phrase=3)
    first, later = engine._scene(base, 5), engine._scene(variation, 5)
    assert (first["aura2"].r, first["aura2"].g, first["aura2"].b) != (
        later["aura2"].r, later["aura2"].g, later["aura2"].b
    )
    assert later["flat1"].zoom == 1
    assert engine.render(5)[1]["aura1"].dimmer <= 0.08
    dark = {"aura1": State(dimmer=0), "flat1": State(dimmer=0)}
    engine.spotlights.limit(dark, 1)
    assert all(state.dimmer == 0 for state in dark.values())
    engine.rig["safety"]["master"] = 0
    assert engine.render(5)[1]["aura1"].dimmer == 0


def test_spotlights_respect_physical_group_solo(track, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    raw = rig_doc()
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] in {"aura1", "aura2"}]
    for fixture, group in zip(raw["fixtures"], ("one", "two"), strict=True):
        fixture.update(lighting_role="primary_spot", group=group)
    analysis, plan = track
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    solo = replace(plan[0], grouping="solo", featured="one")
    scene = engine._scene(solo, 5)
    assert scene["aura1"].dimmer > 0
    assert scene["aura2"].dimmer == 0


def test_spotlight_cells_share_their_moving_bar_motor(track, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    raw = {
        "fixtures": [{"id": "bar", "fixture": "chauvet/colorband-pix-m", "address": 1,
                      "x": 0.5, "mount": "hang", "lighting_role": "primary_spot",
                      "spotlight": {"target": [2, -2, 1]}}],
    }
    analysis, plan = track
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    assert len(engine.heads) > 1
    goals = [engine.goals[e["id"]] for e in engine.heads]
    assert all(np.array_equal(a, b) for pair in goals[1:] for a, b in zip(goals[0], pair, strict=True))
    rig = load_rig_dict(raw)
    raw["fixtures"][0]["spotlight"]["target"] = list(geometry.position(rig, rig["elements"][0], rig["fixtures"][0]))
    spots = Spotlights(load_rig_dict(raw))
    assert spots.invalid == {e["id"] for e in rig["elements"]}
    assert not spots.targets and not spots.looks


def test_show_blackout_darkens_stage_spots_but_not_dj_spots(track, tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    raw = rig_doc()
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] in {"aura1", "flat1"}]
    for fixture in raw["fixtures"]:
        fixture["lighting_role"] = "primary_spot"
    raw["fixtures"][1]["dj_spot"] = True
    analysis, plan = track
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    arc = ShowArc(engine.full_rig, tmp_path / "arc.json", now=0)
    arc.control({"show_blackout": True}, now=1)
    states = engine.render(5)[1]
    assert states["aura1"].dimmer > 0
    engine.spotlights.limit(states, engine.rig["safety"]["master"])
    arc.blackout(states)
    engine.dj_spots.light(states, 5)
    assert states["aura1"].lit == 0
    assert states["flat1"].lit > 0
    arc.control({"show_blackout": False}, now=2)
    states = engine.render(5)[1]
    arc.blackout(states)
    assert states["aura1"].lit > 0


@pytest.mark.parametrize("bad", [
    {"target": [True, 0, 1]}, {"target": [1, 2, -1]}, {"target": [3, -1, 3]},
    {"brightness": -0.2}, {"color": [1, 2, 0]},
])
def test_invalid_settings_are_reported_and_do_not_light(bad, caplog):
    raw = {
        "stage": {"width_m": 6},
        "fixtures": [{"id": "head", "fixture": "martin/mac-aura", "address": 1, "x": 0.5,
                      "y_m": -1, "z_m": 3, "mount": "hang", "lighting_role": "primary_spot",
                      "spotlight": bad}],
    }
    spots = Spotlights(load_rig_dict(raw))
    states = {"head": State(dimmer=1, white=1)}
    spots.limit(states, 1)
    assert states["head"].dimmer == states["head"].white == 0
    assert "spotlight" in caplog.text.lower()


def test_spotlight_settings_belong_to_rig_and_placement():
    raw = rig_doc()
    raw["spotlight_roles"] = {"primary_spot": {"brightness": 0.4}}
    raw["fixtures"][0]["spotlight"] = {"target": [1, -2, 1]}
    gear, venue = store.split(raw, "showcase", {})
    assert "spotlight_roles" not in gear
    assert "spotlight" not in gear["fixtures"][0]
    assert venue["spotlight_roles"] == raw["spotlight_roles"]
    assert venue["placements"]["showcase"]["aura1"]["spotlight"] == {"target": [1, -2, 1]}


def test_room_settings_belong_to_rig_and_placement():
    raw = rig_doc()
    raw["room_lighting"] = {"brightness": 0.6, "color": [0.3, 0.4, 0.8]}
    raw["fixtures"][0]["room_lighting"] = {"brightness": 0.2}
    gear, venue = store.split(raw, "showcase", {})
    assert "room_lighting" not in gear
    assert "room_lighting" not in gear["fixtures"][0]
    assert venue["room_lighting"] == raw["room_lighting"]
    assert venue["placements"]["showcase"]["aura1"]["room_lighting"] == {"brightness": 0.2}
    composed = store.compose(gear, venue, "showcase")
    assert composed["room_lighting"] == raw["room_lighting"]
    assert composed["fixtures"][0]["room_lighting"] == {"brightness": 0.2}


@pytest.mark.parametrize("program", ("cinematic", "lightshow", "timecode", "ambience"))
def test_special_shows_keep_spotlight_targets_and_never_relight_dark_cues(program, tmp_path, monkeypatch):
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
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] == "aura1"]
    raw["fixtures"][0].update(lighting_role="primary_spot", spotlight={"target": [2, -2, 1], "brightness": 0.3})
    engine = Engine(analysis, plan, load_rig_dict(raw), real_output=True)
    assert engine.program == program
    dirs = engine._head_dirs_v(np.array([2.0, 5.0]), 0)
    assert np.allclose(dirs[0], dirs[1])
    for t in (1.0, 3.0, 5.0, 7.0):
        source = engine._ambience_scene(t) if program == "ambience" else engine._cinematic_scene(t)
        actual = engine.render(t)[1]["aura1"]
        assert actual.dimmer <= 0.3
        if source["aura1"].dimmer == 0:
            assert actual.dimmer == 0
    method = "_ambience_scene" if program == "ambience" else "_cinematic_scene"
    original = getattr(engine, method)

    def dark_scene(t):
        states = original(t)
        states["aura1"].dimmer = states["aura1"].white = 0
        return states

    monkeypatch.setattr(engine, method, dark_scene)
    assert engine.render(5)[1]["aura1"].dimmer == 0
