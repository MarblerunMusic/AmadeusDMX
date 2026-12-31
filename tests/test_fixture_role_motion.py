"""Fixture roles shape ordinary smooth head motion without changing unassigned fixtures."""

from dataclasses import replace

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine, motion, mover_roles
from amadeus.library import fixtures as fxlib
from amadeus.rig.loader import load_rig_dict
from amadeus.show import prefs
from amadeus.timecode import tape
from tests.synthetic import synthetic_analysis
from tests.test_cinematic import cinematic_analysis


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
        for role in (
            None, "default", "effect", "laser", "strobe", "blinder",
            "primary_mover", "secondary_mover", "tertiary_mover",
        ):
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


def test_default_and_primary_preserve_existing_motion(engines):
    base = engines[None]
    for role in ("default", "primary_mover"):
        other = engines[role]
        assert all(np.array_equal(a, b) for a, b in zip(base.traj["head"], other.traj["head"], strict=True))
        assert all(np.array_equal(a, b) for a, b in zip(base.goals["head"], other.goals["head"], strict=True))


@pytest.mark.parametrize("role", ("default", "effect", "laser", "strobe", "blinder"))
def test_organizational_roles_leave_show_output_unchanged(engines, role):
    base, labeled = engines[None], engines[role]
    for t in (1.0, 5.0, 9.0):
        baseline = base.render(t)[1]
        actual = labeled.render(t)[1]
        assert actual == baseline
        assert labeled.dmx(actual) == base.dmx(baseline)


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


@pytest.mark.parametrize(("field", "value"), (("range", 0.4), ("speed", 0.5), ("phase", 2.0)))
@pytest.mark.parametrize("clock", ("beat", "flow"))
def test_tilt_wave_uses_each_mover_setting(engines, monkeypatch, field, value, clock):
    e = engines["secondary_mover"]
    decision = replace(e.plan[0], movement="tilt_wave", formation="sync", move_clock=clock)
    ts = np.arange(2.0, 10.0, 0.05)
    initial = mover_roles.Settings(0.75, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._head_dir_v(decision, ts, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, **{field: value}))
    assert not np.allclose(before, e._head_dir_v(decision, ts, 0))


def test_tilt_wave_preserves_default_and_respects_supporting_styles_and_safety(engines, monkeypatch):
    ts = np.arange(2.0, 10.0, 0.05)
    base = engines[None]
    decision = replace(base.plan[0], movement="tilt_wave", formation="mirror", move_clock="beat")
    original = base._head_dir_v(decision, ts, 0)
    assert np.array_equal(original, engines["default"]._head_dir_v(decision, ts, 0))
    assert np.array_equal(original, engines["primary_mover"]._head_dir_v(decision, ts, 0))

    e = engines["secondary_mover"]
    follow = mover_roles.Settings(0.75, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", follow)
    before = e._head_dir_v(decision, ts, 0)
    for style in ("opposite", "complement"):
        monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style=style))
        assert not np.allclose(before, e._head_dir_v(decision, ts, 0))
    monkeypatch.setitem(e.stage, "eye_safety", True)
    guarded = e._head_dir_v(decision, ts, 0)
    assert np.allclose(guarded, e._eye_safe_v(guarded, e.head_pos[0][2]))


def test_tilt_wave_mirror_reflects_a_role_group(engines, tmp_path, monkeypatch):
    base = engines["secondary_mover"]
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    fixtures = [
        {
            "id": f"h{k}",
            "fixture": "claypaky/sharpy",
            "universe": 1,
            "address": 1 + k * 20,
            "x": x,
            "z_m": 3.0,
            "mount": "hang",
            "lighting_role": "secondary_mover",
        }
        for k, x in enumerate((0.2, 0.8))
    ]
    e = Engine(base.a, list(base.plan), load_rig_dict({"fixtures": fixtures}), real_output=True)
    decision = replace(e.plan[0], movement="tilt_wave", formation="fan", move_clock="beat")
    ts = np.arange(2.0, 10.0, 0.05)
    follow = mover_roles.Settings(0.75, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", follow)
    before = e._head_dir_v(decision, ts, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(follow, style="mirror"))
    assert not np.allclose(before, e._head_dir_v(decision, ts, 0))


def test_tilt_wave_role_settings_change_rendered_dmx(engines, tmp_path, monkeypatch):
    base = engines["secondary_mover"]
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    plan = [replace(d, movement="tilt_wave", formation="sync", move_clock="beat") for d in base.plan]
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
    original = Engine(base.a, list(plan), load_rig_dict(rig), real_output=True)
    rig["mover_roles"] = {"secondary_mover": {"range": 0.4, "speed": 0.5, "phase": 2, "style": "follow"}}
    edited = Engine(base.a, list(plan), load_rig_dict(rig), real_output=True)
    assert any(not np.array_equal(a, b) for a, b in zip(original.goals["head"], edited.goals["head"], strict=True))
    outputs = []
    for e in (original, edited):
        frames = []
        for t in (2.0, 4.0, 6.0, 8.0):
            frame = bytearray(512)
            fxlib.patch(frame, e.rig["fixtures"][0], e.render(t)[1])
            frames.append(frame)
        outputs.append(frames)
    assert outputs[0] != outputs[1]


@pytest.mark.parametrize(("field", "value"), (("range", 0.4), ("speed", 0.5), ("phase", 2.0)))
def test_pour_uses_mover_settings_without_shortening_its_safe_cycle(engines, monkeypatch, field, value):
    e = engines["secondary_mover"]
    d = replace(e.plan[0], movement="pour", formation="sync", grouping="unison", move_clock="beat")
    role = e._role(d, 0)
    aim = e._aim_name(d.aim, 0)
    pos = np.arange(2.0, 30.0, 0.05)
    initial = mover_roles.Settings(1, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._pour_dir_v(d, pos, 0, role, aim)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, **{field: value}))
    assert not np.allclose(before, e._pour_dir_v(d, pos, 0, role, aim))
    _, period = e._pour_cycle(d, pos, 0, role)
    assert period >= e._pour_period(d)


def test_pour_role_light_stays_dark_when_the_head_returns(engines, monkeypatch):
    e = engines["secondary_mover"]
    d = replace(e.plan[0], movement="pour", formation="sync", grouping="unison", move_clock="beat")
    role = e._role(d, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.5, 0.5, 1.5, "follow"))
    ts = np.arange(d.start + 0.1, d.start + 30.0, 0.01)
    beat, phase, _ = e._beat_info_v(ts)
    dirs = e._pour_dir_v(d, beat + phase, 0, role, e._aim_name(d.aim, 0))
    jumps = np.flatnonzero(np.diff(dirs[:, 2]) > 0.2) + 1
    assert len(jumps) > 0
    assert all(e.pour_light(d, float(ts[k]), 0, role) == 0 for k in jumps)


@pytest.mark.parametrize("speed", (0.25, 2.0))
def test_interleave_role_clock_keeps_figure_changes_dark_and_limits_flashes(engines, monkeypatch, speed):
    e = engines["secondary_mover"]
    d = replace(e.plan[0], movement="interleave", formation="sync", grouping="unison", move_clock="beat")
    role = e._role(d, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.5, speed, 0.5, "follow"))
    ts = np.arange(d.start + 0.1, d.start + 25.0, 0.01)
    beat, phase, _ = e._beat_info_v(ts)
    dirs = e._interleave_dir_v(d, beat + phase, 0, role, e._aim_name(d.aim, 0))
    jumps = np.flatnonzero(np.linalg.norm(np.diff(dirs, axis=0), axis=1) > 0.1) + 1
    assert len(jumps) > 0
    assert all(e.interleave_light(d, float(ts[k]), 0, role) == 0 for k in jumps)
    assert e.interleave_slot(d) == engines[None].interleave_slot(d)


@pytest.mark.parametrize("movement", ("bed", "twister"))
@pytest.mark.parametrize(("field", "value"), (("range", 0.4), ("speed", 0.5), ("phase", 2.0)))
def test_synchronized_movement_uses_mover_settings(engines, monkeypatch, movement, field, value):
    e = engines["secondary_mover"]
    d = replace(e.plan[0], movement=movement, formation="sync", grouping="unison", move_clock="beat")
    ts = np.arange(2.0, 30.0, 0.05)
    initial = mover_roles.Settings(1, 1, 0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._head_dir_v(d, ts, 0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, **{field: value}))
    after = e._head_dir_v(d, ts, 0)
    assert not np.allclose(before, after)
    assert np.isfinite(after).all()
    assert np.allclose(np.linalg.norm(after, axis=1), 1.0, atol=1e-6)


@pytest.mark.parametrize("program", ("cinematic", "lightshow", "timecode", "ambience"))
def test_special_program_mover_settings_reach_dmx_without_retiming_cues(tmp_path, monkeypatch, program):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    monkeypatch.setattr(tape, "DIR", tmp_path / "shows")
    a = synthetic_analysis() if program == "ambience" else cinematic_analysis()
    if program in ("lightshow", "timecode"):
        a.genre = "rock"
    director = {
        "cinematic": CinematicDirector,
        "lightshow": LightshowDirector,
        "timecode": TimecodeDirector,
        "ambience": RuleDirector,
    }[program]()
    plan = direct(a, director, verbose=False)
    if program == "ambience":
        plan = prefs.ambience(plan, "on")
    fixtures = [
        {
            "id": f"h{k}", "fixture": "claypaky/sharpy", "address": 1 + k * 20,
            "universe": 1, "mount": "hang", "x": 0.2 + k * 0.3,
            **({"lighting_role": "secondary_mover"} if k < 2 else {}),
        }
        for k in range(3)
    ]  # fmt: skip
    settings = {"range": 1, "speed": 1, "phase": 0, "style": "follow"}
    rig = {
        "stage": {"width_m": 6.0, "ceiling_m": 5.0},
        "fixtures": fixtures,
        "mover_roles": {"secondary_mover": settings},
    }
    original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    ts = np.arange(2.0, 30.0, 0.1)
    initial = original.mover_settings["secondary_mover"]
    unassigned = [{key: value for key, value in f.items() if key != "lighting_role"} for f in fixtures]
    physical = Engine(a, list(plan), load_rig_dict({**rig, "fixtures": unassigned}), real_output=True)
    for j in range(len(fixtures)):
        assert np.allclose(original._head_dirs_v(ts, j), physical._head_dirs_v(ts, j))
    baseline = original._head_dirs_v(ts, 0)
    for field, value in (("range", 0.4), ("speed", 0.5), ("phase", 2.0), ("style", "opposite")):
        monkeypatch.setitem(original.mover_settings, "secondary_mover", replace(initial, **{field: value}))
        assert not np.allclose(baseline, original._head_dirs_v(ts, 0)), field
    monkeypatch.setitem(original.mover_settings, "secondary_mover", initial)
    if program == "timecode":
        saved_motion = original.tc_motion
        original.tc_motion = {
            "step": 0.1,
            "fan": np.full(400, 20.0),
            "el": np.full(400, 25.0),
            "sway": np.full(400, 12.0),
            "lift": np.full(400, 10.0),
            "phase": np.arange(400) * 0.04,
        }
        baseline = original._head_dirs_v(ts, 0)
        for field, value in (("range", 0.4), ("speed", 0.5), ("phase", 2.0), ("style", "opposite")):
            monkeypatch.setitem(original.mover_settings, "secondary_mover", replace(initial, **{field: value}))
            assert not np.allclose(baseline, original._head_dirs_v(ts, 0)), field
        wobble = original.tc_wob
        original.tc_wob = [{"t": 2.0, "end": 3.0, "at": [2.0, 2.5]}]
        assert np.array_equal(original._tc_wobble_dirs(ts, 0, baseline), baseline)
        _, pushed = original._motor_push(ts)
        assert pushed.tolist() == [False, False, True]
        original.tc_wob = wobble
        monkeypatch.setitem(original.mover_settings, "secondary_mover", initial)
        original.tc_motion = saved_motion
        show_path = tape.save(tape.path_for(a.path, original.rig), original.tc_tape)
        saved_show = tape.load(show_path)
        assert saved_show["cues"]
        saved_show["cues"] = saved_show["cues"][1:]
        tape.save(show_path, saved_show)
    edited_settings = {"range": 0.4, "speed": 0.5, "phase": 2, "style": "opposite"}
    edited = Engine(
        a, list(plan), load_rig_dict({**rig, "mover_roles": {"secondary_mover": edited_settings}}), real_output=True
    )
    assert original.program == edited.program == program
    assert any(not np.array_equal(a, b) for a, b in zip(original.goals["h0"], edited.goals["h0"], strict=True))
    assert all(np.array_equal(a, b) for a, b in zip(original.goals["h2"], edited.goals["h2"], strict=True))
    if program != "ambience":
        assert np.array_equal(original.cine_moves, edited.cine_moves)
    if program == "timecode":
        assert edited.tc_tape == saved_show == tape.load(show_path)
    before, after = bytearray(512), bytearray(512)
    fxlib.patch(before, original.rig["fixtures"][0], original.render(5.0)[1])
    fxlib.patch(after, edited.rig["fixtures"][0], edited.render(5.0)[1])
    assert before != after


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


def test_assigned_roles_follow_their_physical_group_for_solo_and_split(tmp_path, monkeypatch):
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
    assert not e._featured(d, index["primary"])
    assert e._featured(d, index["secondary"])
    assert e._featured(d, index["default"])
    assert e._role(d, index["primary"])["movement"] == "still"
    assert e._role(d, index["secondary"])["movement"] == "circle"
    states = e._scene(d, 2.0)
    assert states["primary"].dimmer == 0
    assert states["secondary"].dimmer > 0 and states["default"].dimmer > 0
    split = replace(d, grouping="split")
    assert e._role(split, index["primary"])["movement"] == "sweep"
    assert e._role(split, index["secondary"])["movement"] == "circle"
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 1, 0.5, "independent"))
    assert e._role(d, index["secondary"])["movement"] == "sweep"
    assert e._role(split, index["primary"])["movement"] == "sweep"
    assert e._role(split, index["secondary"])["movement"] == "sweep"
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 1, 0.5, "auto"))
    assert e._role(replace(d, phrase=7), index["primary"])["movement"] == "still"


def test_director_role_paths_respect_groups_and_explicit_movement_styles(tmp_path, monkeypatch):
    from amadeus.rig.groups import director_groups

    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 8.0
    fixtures = [
        {"id": "p", "group": "front", "lighting_role": "primary_mover", "x": 0.2},
        {"id": "s", "group": "front", "lighting_role": "secondary_mover", "x": 0.4},
        {"id": "t", "group": "back", "lighting_role": "tertiary_mover", "x": 0.6},
        {"id": "default", "group": "back", "x": 0.8},
    ]
    for k, fixture in enumerate(fixtures):
        fixture.update(fixture="claypaky/sharpy", address=1 + k * 20, universe=1, mount="hang")
    rig = load_rig_dict({"fixtures": fixtures})
    plan = direct(a, RuleDirector(director_groups(rig)), verbose=False)
    assert any(d.secondary_movement != "inherit" for d in plan)
    assert any(d.tertiary_movement != "inherit" for d in plan)
    e = Engine(a, plan, rig, real_output=True)
    index = {f["fixture"]: j for j, f in enumerate(e.heads)}
    d = replace(plan[0], movement="circle", grouping="unison",
                secondary_movement="sweep", tertiary_movement="nod")
    assert [e._role(d, index[x])["movement"] for x in ("p", "s", "t", "default")] == [
        "circle", "sweep", "nod", "circle"
    ]
    solo = replace(d, grouping="solo", featured="front")
    assert e._role(solo, index["t"])["movement"] == "still"
    assert e._role(replace(d, movement="pour"), index["s"])["movement"] == "pour"
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 1, 0.5, "mirror"))
    assert e._role(d, index["s"])["movement"] == "circle"
    ts = np.arange(2.0, 5.0, 0.1)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 1, 0.5, "auto"))
    assert not np.allclose(e._head_dir_v(d, ts, index["s"]),
                           e._head_dir_v(replace(d, secondary_movement="inherit"), ts, index["s"]))


@pytest.mark.parametrize("kind", ("openai", "ollama"))
def test_ai_directors_accept_valid_supporting_paths_and_reject_invalid_ones(kind, tmp_path, monkeypatch):
    from amadeus import aikey
    from amadeus.director.llm import OllamaDirector, OpenAIDirector
    from amadeus.rig.groups import director_groups

    monkeypatch.setattr(aikey, "missing", lambda: True)
    monkeypatch.setattr(aikey, "note_missing", lambda: None)
    rig = load_rig_dict({"fixtures": [{
        "id": "support", "fixture": "claypaky/sharpy", "address": 1,
        "x": 0.5, "lighting_role": "secondary_mover",
    }]})
    groups = director_groups(rig)
    director = (OpenAIDirector if kind == "openai" else OllamaDirector)(tmp_path / "cache.json", groups=groups)
    a = synthetic_analysis()
    monkeypatch.setattr(director, "_ask", lambda _: {
        "secondary_movement": {"type": "choice", "choice": "figure8", "confidence": 0.9},
    })
    assert director.decide(a, 0, []).secondary_movement == "figure8"
    fallback = director.fallback.decide(a, 0, []).secondary_movement
    monkeypatch.setattr(director, "_ask", lambda _: {
        "secondary_movement": {"type": "choice", "choice": "not-a-path", "confidence": 0.9},
    })
    assert director.decide(a, 0, []).secondary_movement == fallback


def test_physical_lead_also_applies_to_assigned_roles(tmp_path, monkeypatch):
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
    assert indices["secondary"] in e.camera_heads
    assert indices["default"] in e.camera_heads
    states = e._scene(d, 2.0)
    assert states["primary"].dimmer == 0
    assert all(states[fixture].dimmer > 0 for fixture in ("secondary", "default"))


def test_lead_group_shaping_applies_equally_to_role_fixtures(tmp_path, monkeypatch):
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
    assert all(np.array_equal(a, b) for a, b in zip(together.goals["h1"], individual.goals["h1"], strict=True))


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
def test_mover_roles_use_physical_group_geometry(tmp_path, monkeypatch, separate_groups):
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
    assert left["count"] == right["count"] == (1 if separate_groups else 4)
    if separate_groups:
        assert left["side"] == right["side"] == 0
        assert not np.array_equal(left["centre"], right["centre"])
    else:
        assert left["side"] == pytest.approx(-1)
        assert right["side"] == pytest.approx(1 / 3)
    assert e._grouping(d) == ("split" if separate_groups else "unison")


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
