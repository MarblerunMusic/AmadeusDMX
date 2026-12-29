"""Fixture roles shape ordinary smooth head motion without changing unassigned fixtures."""

from dataclasses import replace

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct
from amadeus.engine import Engine, motion, mover_roles
from amadeus.library import fixtures as fxlib
from amadeus.rig.loader import load_rig_dict
from tests.synthetic import synthetic_analysis


@pytest.fixture(scope="module")
def engines(tmp_path_factory):
    a = synthetic_analysis()
    a.duration = 12.0
    plan = [
        replace(
            d,
            movement="circle",
            formation="sync",
            grouping="unison",
            aim="crowd",
            dynamics="steady",
            move_clock="flow",
            intensity=2,
        )
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion, "TRAJ_CACHE", tmp_path_factory.mktemp("role-trajectories"))
        result = {}
        for role in (None, "default", "primary_mover", "secondary_mover", "tertiary_mover", "room"):
            fixture = {
                "id": "head",
                "fixture": "claypaky/sharpy",
                "universe": 1,
                "address": 1,
                "x": 0.5,
                "z_m": 3.0,
                "mount": "hang",
            }
            if role is not None:
                fixture["lighting_role"] = role
            rig = load_rig_dict({"stage": {"width_m": 6.0, "ceiling_m": 5.0}, "fixtures": [fixture]})
            result[role] = Engine(a, list(plan), rig, real_output=True)
        yield result


def test_default_primary_and_unimplemented_roles_preserve_existing_motion(engines):
    base = engines[None]
    for role in ("default", "primary_mover", "room"):
        other = engines[role]
        assert all(np.array_equal(a, b) for a, b in zip(base.traj["head"], other.traj["head"], strict=True))
        assert all(np.array_equal(a, b) for a, b in zip(base.goals["head"], other.goals["head"], strict=True))


def test_supporting_roles_change_smooth_motion_and_dmx_targets(engines):
    ts = np.arange(2.0, 10.0, 0.1)
    base = engines[None]
    original = base._head_dir_v(base.plan[0], ts, 0)
    outputs = {}
    for role in ("secondary_mover", "tertiary_mover"):
        engine = engines[role]
        dirs = engine._head_dir_v(engine.plan[0], ts, 0)
        assert np.isfinite(dirs).all()
        assert np.allclose(np.linalg.norm(dirs, axis=1), 1.0, atol=1e-6)
        assert not np.allclose(dirs, original)
        outputs[role] = dirs
        assert any(not np.array_equal(a, b) for a, b in zip(base.goals["head"], engine.goals["head"], strict=True))
        base_dmx, role_dmx = bytearray(512), bytearray(512)
        fxlib.patch(base_dmx, base.rig["fixtures"][0], base.render(5.0)[1])
        fxlib.patch(role_dmx, engine.rig["fixtures"][0], engine.render(5.0)[1])
        assert base_dmx != role_dmx
    assert not np.allclose(outputs["secondary_mover"], outputs["tertiary_mover"])


def test_supporting_movers_have_smaller_swings_and_tertiary_is_slower(engines):
    ts = np.arange(0.0, 80.0, 0.05)
    azimuths = {}
    for role in (None, "secondary_mover", "tertiary_mover"):
        e = engines[role]
        dirs = e._head_dir_v(e.plan[0], ts, 0)
        azimuths[role] = np.unwrap(np.arctan2(dirs[:, 0], dirs[:, 1]))
    spans = [np.ptp(azimuths[role]) for role in (None, "secondary_mover", "tertiary_mover")]
    assert spans[0] > spans[1] > spans[2] > 0.1
    frequencies = np.fft.rfftfreq(len(ts), ts[1] - ts[0])
    peaks = {
        role: frequencies[1 + np.argmax(np.abs(np.fft.rfft(values - values.mean()))[1:])]
        for role, values in azimuths.items()
    }
    assert peaks["tertiary_mover"] < peaks[None]
    assert peaks["secondary_mover"] == peaks[None]


def test_beat_paths_also_follow_mover_settings(engines):
    ts = np.arange(2.0, 10.0, 0.1)
    base = engines[None]
    decision = replace(base.plan[0], movement="bounce", move_clock="beat")
    original = base._head_dir_v(decision, ts, 0)
    for role in ("secondary_mover", "tertiary_mover"):
        assert not np.allclose(original, engines[role]._head_dir_v(decision, ts, 0))


@pytest.mark.parametrize("movement", ("pour", "interleave"))
def test_paths_with_their_own_blackout_keep_their_clock(engines, movement):
    ts = np.arange(2.0, 10.0, 0.1)
    base = engines[None]
    decision = replace(base.plan[0], movement=movement, move_clock="beat")
    original = base._head_dir_v(decision, ts, 0)
    for role in ("secondary_mover", "tertiary_mover"):
        assert np.allclose(original, engines[role]._head_dir_v(decision, ts, 0))


def test_role_settings_change_output_and_mirror_the_path(engines, monkeypatch):
    e = engines["secondary_mover"]
    ts = np.arange(2.0, 10.0, 0.1)
    d = replace(e.plan[0], formation="sync", grouping="unison", dynamics="steady")
    follow = mover_roles.Settings(0.75, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", follow)
    normal = e._head_dir_v(d, ts, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style="mirror"))
    mirror = e._head_dir_v(d, ts, 0)
    assert np.allclose(normal[:, 0], -mirror[:, 0], atol=1e-6)
    assert np.allclose(normal[:, 1:], mirror[:, 1:], atol=1e-6)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style="complement"))
    assert not np.allclose(normal, e._head_dir_v(d, ts, 0))
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style="opposite"))
    assert not np.allclose(normal, e._head_dir_v(d, ts, 0))
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style="independent"))
    assert e._role(d, 0)["movement"] != d.movement


def test_saved_settings_change_real_dmx_and_invalidate_trajectory_cache(engines, tmp_path, monkeypatch):
    base = engines["secondary_mover"]
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    rig = {
        "fixtures": [
            {
                "id": "head",
                "fixture": "claypaky/sharpy",
                "universe": 1,
                "address": 1,
                "x": 0.5,
                "z_m": 3.0,
                "mount": "hang",
                "lighting_role": "secondary_mover",
            }
        ],
        "stage": {"width_m": 6.0, "ceiling_m": 5.0},
    }
    original = Engine(base.a, list(base.plan), load_rig_dict(rig), real_output=True)
    rig["mover_roles"] = {"secondary_mover": {"range": 0.4, "speed": 0.5, "phase": 2, "style": "opposite"}}
    edited = Engine(base.a, list(base.plan), load_rig_dict(rig), real_output=True)
    assert any(not np.array_equal(a, b) for a, b in zip(original.goals["head"], edited.goals["head"], strict=True))
    before, after = bytearray(512), bytearray(512)
    fxlib.patch(before, original.rig["fixtures"][0], original.render(5.0)[1])
    fxlib.patch(after, edited.rig["fixtures"][0], edited.render(5.0)[1])
    assert before != after


@pytest.mark.parametrize(("field", "value"), (("range", 0.4), ("speed", 0.5), ("phase", 2.0)))
def test_each_configurable_movement_control_changes_the_path(engines, monkeypatch, field, value):
    e = engines["secondary_mover"]
    ts = np.arange(2.0, 10.0, 0.1)
    initial = mover_roles.Settings(0.75, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._head_dir_v(e.plan[0], ts, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, **{field: value}))
    assert not np.allclose(before, e._head_dir_v(e.plan[0], ts, 0))


def test_assigned_roles_override_lead_group_but_default_fixtures_keep_it(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 8.0
    plan = list(direct(a, RuleDirector(), verbose=False))
    fixtures = [
        {"id": "primary", "group": "other", "lighting_role": "primary_mover", "x": 0.2},
        {"id": "secondary", "group": "stars", "lighting_role": "secondary_mover", "x": 0.5},
        {"id": "default", "group": "stars", "x": 0.8},
    ]
    for k, f in enumerate(fixtures):
        f.update(fixture="claypaky/sharpy", address=1 + k * 20, universe=1, mount="hang")
    rig = load_rig_dict({"fixtures": fixtures, "groups": {"stars": {"lead": True}}})
    e = Engine(a, plan, rig, real_output=True)
    index = {f["fixture"]: j for j, f in enumerate(e.heads)}
    d = replace(
        e.plan[0],
        phrase=0,
        grouping="solo",
        featured="lead",
        movement="circle",
        movement2="sweep",
        head_light="steady",
        dynamics="steady",
    )
    assert e._featured(d, index["primary"])
    assert not e._featured(d, index["secondary"])
    assert e._featured(d, index["default"])
    assert e._role(d, index["primary"])["movement"] == "circle"
    assert e._role(d, index["secondary"])["movement"] == "circle"
    assert e._scene(d, 2.0)["primary"].dimmer > 0
    takeover = replace(d, phrase=7)
    assert e._featured(takeover, index["secondary"])
    assert not e._featured(takeover, index["primary"])
    assert e._featured(takeover, index["default"])
    assert e._role(takeover, index["primary"])["movement"] == "sweep"


def test_physical_lead_does_not_override_assigned_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 8.0
    plan = [
        replace(d, section="intro", grouping="unison", movement="circle", formation="sync", head_light="steady")
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    fixtures = [
        {"id": "primary", "group": "other", "lighting_role": "primary_mover", "x": 0.2},
        {"id": "secondary", "group": "stars", "lighting_role": "secondary_mover", "x": 0.5},
        {"id": "default", "group": "stars", "x": 0.8},
    ]
    for k, f in enumerate(fixtures):
        f.update(fixture="claypaky/sharpy", address=1 + k * 20, universe=1, mount="hang")
    rig = load_rig_dict(
        {
            "fixtures": fixtures,
            "groups": {"stars": {"lead": True}},
            "stage": {"camera_x_m": 3.0, "camera_y_m": 8.0, "camera_share": 0.0},
        }
    )
    e = Engine(a, plan, rig, real_output=True)
    indices = {head["fixture"]: j for j, head in enumerate(e.heads)}
    d = e.plan[0]
    assert d.grouping == "solo"
    assert e._mover_decision(d, indices["secondary"]).grouping == "unison"
    assert e._mover_decision(d, indices["default"]).grouping == "solo"
    assert indices["secondary"] not in e.camera_heads
    assert indices["default"] in e.camera_heads
    states = e._scene(d, 2.0)
    assert all(states[fixture].dimmer > 0 for fixture in ("primary", "secondary", "default"))


def test_cache_distinguishes_role_decisions_before_lead_group_shaping(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 5.0
    plan = [
        replace(d, section="intro", grouping="unison", movement="circle", formation="sync", dynamics="steady")
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    fixtures = []
    for k, role in enumerate(("primary_mover", "primary_mover", "secondary_mover", "default")):
        fixtures.append(
            {
                "id": f"h{k}",
                "fixture": "claypaky/sharpy",
                "address": 1 + 20 * k,
                "universe": 1,
                "mount": "hang",
                "x": 0.1 + 0.25 * k,
                "group": "stars" if k == 3 else "other",
                "lighting_role": role,
            }
        )
    rig = load_rig_dict({"fixtures": fixtures, "groups": {"stars": {"lead": True}}})
    together = Engine(a, list(plan), rig, real_output=True)
    individual = Engine(a, [replace(d, grouping="individual") for d in plan], rig, real_output=True)
    assert together.plan == individual.plan
    assert any(not np.array_equal(a, b) for a, b in zip(together.goals["h1"], individual.goals["h1"], strict=True))


def test_default_fixture_keeps_its_physical_group_behavior_in_a_mixed_rig(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 8.0
    plan = list(direct(a, RuleDirector(), verbose=False))
    fixtures = []
    for k in range(3):
        fixtures.append(
            {
                "id": f"h{k}",
                "fixture": "claypaky/sharpy",
                "address": 1 + 20 * k,
                "universe": 1,
                "mount": "hang",
                "x": 0.2 + 0.3 * k,
                "group": "stars" if k != 0 else "other",
            }
        )
    raw = {"fixtures": fixtures, "groups": {"stars": {"lead": True}}}
    original = Engine(a, list(plan), load_rig_dict(raw), real_output=True)
    fixtures[0]["lighting_role"] = "primary_mover"
    fixtures[1]["lighting_role"] = "secondary_mover"
    mixed = Engine(a, list(plan), load_rig_dict(raw), real_output=True)
    assert all(np.array_equal(a, b) for a, b in zip(original.goals["h2"], mixed.goals["h2"], strict=True))
    for t in (2.0, 4.0, 6.0):
        assert original.render(t)[1]["h2"] == mixed.render(t)[1]["h2"]


@pytest.mark.parametrize("separate_groups", (False, True))
def test_mover_roles_form_their_own_scope_without_changing_default_grouping(tmp_path, monkeypatch, separate_groups):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 5.0
    plan = list(direct(a, RuleDirector(), verbose=False))
    fixtures = []
    for k, role in enumerate(("primary_mover", "secondary_mover", "primary_mover", "default")):
        fixtures.append(
            {
                "id": f"h{k}",
                "fixture": "claypaky/sharpy",
                "address": 1 + 20 * k,
                "universe": 1,
                "mount": "hang",
                "x": 0.1 + 0.25 * k,
                "group": f"group{k}" if separate_groups else "all",
                "lighting_role": role,
            }
        )
    e = Engine(a, plan, load_rig_dict({"fixtures": fixtures}), real_output=True)
    index = {head["fixture"]: j for j, head in enumerate(e.heads)}
    d = replace(e.plan[0], grouping="split", movement="circle", formation="fan", movement2="sweep")
    left = e._role(d, index["h0"])
    right = e._role(d, index["h2"])
    assert left["count"] == right["count"] == 2
    assert left["side"] == pytest.approx(-1)
    assert right["side"] == pytest.approx(1)
    assert e._fixture_grouping(d, index["h0"]) == "split"
    assert e._fixture_grouping(d, index["h3"]) == e._grouping(d)


def test_invalid_saved_settings_are_reported(caplog):
    result = mover_roles.settings({"mover_roles": {"secondary_mover": {"speed": -3, "style": "unknown"}}})
    assert result["secondary_mover"] == mover_roles.Settings(0.75, 1, 0.5, "auto")
    assert "Invalid speed" in caplog.text and "Invalid movement style" in caplog.text


def test_role_paths_still_use_eye_safety(engines, monkeypatch):
    ts = np.arange(0.0, 12.0, 0.05)
    for role in ("secondary_mover", "tertiary_mover"):
        e = engines[role]
        unguarded = e._head_dir_v(e.plan[0], ts, 0)
        monkeypatch.setitem(e.stage, "eye_safety", True)
        dirs = e._head_dir_v(e.plan[0], ts, 0)
        assert not np.allclose(dirs, unguarded)
        assert np.allclose(dirs, e._eye_safe_v(dirs, e.head_pos[0][2]))


def test_unrecognized_role_data_leaves_motion_unchanged(engines, monkeypatch):
    e = engines[None]
    ts = np.arange(2.0, 10.0, 0.1)
    original = e._head_dir_v(e.plan[0], ts, 0)
    monkeypatch.setitem(e.head_fx[0][0], "lighting_role", {"unexpected": "value"})
    assert np.array_equal(original, e._head_dir_v(e.plan[0], ts, 0))
