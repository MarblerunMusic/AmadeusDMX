"""A row of moving bars across the room plays as one: one group, no wall uplighter among them, tilt figures bar by
bar and the kick as a line of light along all their cells."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct
from amadeus.engine import Engine, barrow, motion, mover_roles
from amadeus.library import fixtures as fxlib
from amadeus.rig import geometry
from amadeus.rig.groups import director_groups, head_groups, laser_list
from amadeus.rig.loader import load_rig_dict
from amadeus.rig.uplights import is_uplight, uplight_fixtures
from tests.synthetic import synthetic_analysis

FUZE = Path(__file__).parent / "sets" / "fuze24.json"
BAR = "chauvet/colorband-pix-m"  # a tilting bar of 12 cells
ROW_X = (9.4, 10.7, 12.0, 13.3)  # the stage is 12 m with 2 m of room either side: the last bar 0.7 m from the wall


def _bar(k: int, x: float, y: float, w: float, **more) -> dict:
    return {
        "id": f"bar{k + 1}",
        "fixture": BAR,
        "mode": "38ch",
        "universe": 2,
        "address": 1 + 40 * k,
        "x": x / w,
        "y_m": y,
        "z_m": 0.2,
        "mount": "floor",
        "rot_deg": 180,
        **more,
    }  # fmt: skip


def _rig(xs=ROW_X, **more) -> dict:
    rig = json.loads(FUZE.read_text())
    w = rig["stage"]["width_m"]
    rig["fixtures"] += [_bar(k, x, 1.0, w, **more) for k, x in enumerate(xs)]
    return rig


@pytest.fixture(scope="module")
def show():
    rig = load_rig_dict(_rig())
    a = synthetic_analysis()
    plan = direct(a, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    return Engine(a, plan, rig, real_output=False), plan


def _up_deg(e, eid, s) -> float:
    """How high a cell's beam points: 90 straight up, less leaning out over the crowd."""
    fx = next(f for f in e.rig["fixtures"] if f["id"] == eid.split(".")[0])
    d = geometry.fk(fx, fxlib.get(fx["fixture"]), s.pan, s.tilt)
    return float(np.degrees(np.arctan2(d[2], d[1])))


def test_a_row_across_the_room_is_one_group_and_none_of_it_a_wall_uplighter(show):
    e, _ = show
    assert not uplight_fixtures(e.rig)
    assert e.bar_rows == [["bar1", "bar2", "bar3", "bar4"]]
    groups = [g for g in head_groups(e.rig) if any(i.startswith("bar") for i in g["ids"])]
    assert len(groups) == 1 and len(groups[0]["ids"]) == 4 * 12
    assert all(i.startswith("bar") for i in groups[0]["ids"])  # (not mixed with the heads standing by it)


def test_a_bar_alone_by_the_wall_and_a_pair_each_by_its_own_wall_stay_uplighters():
    alone = _rig(xs=(13.3,))
    assert is_uplight(alone, alone["fixtures"][-1])
    pair = _rig(xs=(-1.3, 13.3))
    assert all(is_uplight(pair, f) for f in pair["fixtures"][-2:])
    narrow = _rig(xs=(0.6, 2.0))  # a room hardly wider than two bars: each by its wall
    narrow["stage"].update(width_m=2.6, room_width_m=2.6)
    w = 2.6
    for f, x in zip(narrow["fixtures"][-2:], (0.6, 2.0)):
        f["x"] = x / w
    assert all(is_uplight(narrow, f) for f in narrow["fixtures"][-2:])


def test_a_bar_given_its_own_group_by_hand_plays_with_that_group():
    rig = _rig()
    rig["fixtures"][-1]["group"] = "mine"
    e_rig = load_rig_dict(rig)
    assert not uplight_fixtures(e_rig)  # (still no uplighter: it stands in the row)
    names = {g["name"]: len(g["ids"]) for g in head_groups(e_rig)}
    assert names["mine"] == 12


@pytest.mark.parametrize("separate_groups", (False, True))
def test_mover_roles_use_physical_rows_without_changing_default_bars(tmp_path, monkeypatch, separate_groups):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 6.0
    plan = [
        replace(d, movement="tilt_wave", formation="sync", grouping="unison", dynamics="steady", intensity=2)
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    fixtures = [
        _bar(k, x, 1.0, 12.0, group=("left" if k < 2 else "right") if separate_groups else "all")
        for k, x in enumerate((2.0, 4.5, 7.0, 9.5))
    ]
    rig = {"stage": {"width_m": 12.0, "ceiling_m": 5.0}, "fixtures": fixtures}
    original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    selected = (0, 2) if separate_groups else (0, 1)
    assigned = [dict(f, lighting_role="primary_mover") if k in selected else dict(f) for k, f in enumerate(fixtures)]
    edited = Engine(a, list(plan), load_rig_dict({**rig, "fixtures": assigned}), real_output=True)
    described = [member for group in director_groups(edited.rig) for member in group["members"]]
    assert len(described) == 4
    assert sum(m["role"] == "primary_mover" for m in described) == 2
    js = {e["fixture"]: j for j, e in enumerate(edited.heads) if e["id"].endswith(".1")}
    second = f"bar{selected[1] + 1}"
    assert edited.mover_row_cell[js["bar1"]]["bar"] == 0
    assert edited.mover_row_cell[js[second]]["bar"] == (0 if separate_groups else 1)
    assert edited.mover_row_cell[js["bar1"]]["bars"] == edited.mover_row_cell[js[second]]["bars"] == (
        2 if separate_groups else 4
    )
    for k in set(range(4)) - set(selected):
        bar = f"bar{k + 1}"
        assert js[bar] not in edited.mover_row_cell
        assert all(
            np.array_equal(a, b) for a, b in zip(original.goals[f"{bar}.1"], edited.goals[f"{bar}.1"], strict=True)
        )
    old_d, new_d = original.plan[0], edited.plan[0]
    monkeypatch.setattr(original, "_row_line_of", (old_d, "wipe"), raising=False)
    monkeypatch.setattr(edited, "_row_line_of", (new_d, "wipe"), raising=False)
    old_js = {e["fixture"]: j for j, e in enumerate(original.heads) if e["id"].endswith(".1")}
    for bar, j in js.items():
        old_light = original._row_light(old_d, 3.0, old_js[bar], "beat", "kick", 1, "all", 0)
        assert old_light is not None
        assert edited._row_light(new_d, 3.0, j, "beat", "kick", 1, "all", 0) == old_light
    assert all(
        np.array_equal(a, b)
        for a, b in zip(original.goals[f"{second}.1"], edited.goals[f"{second}.1"], strict=True)
    )
    before, after = bytearray(512), bytearray(512)
    fxlib.patch(before, original.rig["fixtures"][selected[1]], original.render(3.0)[1])
    fxlib.patch(after, edited.rig["fixtures"][selected[1]], edited.render(3.0)[1])
    assert before == after


def test_a_single_bar_in_each_role_moves_without_breaking_interleave(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 6.0
    plan = [
        replace(d, movement="circle", formation="cross", grouping="unison", dynamics="steady")
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    fixtures = [
        _bar(0, 3.0, 1.0, 12.0, group="one", lighting_role="primary_mover"),
        _bar(1, 6.0, 1.0, 12.0, group="two", lighting_role="secondary_mover"),
        _bar(2, 9.0, 1.0, 12.0, group="three"),
    ]
    e = Engine(a, plan, load_rig_dict({"stage": {"width_m": 12.0}, "fixtures": fixtures}), real_output=True)
    j = next(j for j, head in enumerate(e.heads) if head["id"] == "bar1.1")
    assert j not in e.row_cell and e.mover_row_cell[j]["bars"] == 1
    ts = np.arange(1.0, 6.0, 0.05)
    dirs = e._head_dir_v(e.plan[0], ts, j)
    assert np.ptp(dirs[:, 2]) > 0.05
    interleave = replace(e.plan[0], movement="interleave")
    role = e._role(interleave, j)
    aim_name = e._aim_name(interleave.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    assert e._row_dir_v(interleave, ts, j, role, aim, aim_name) is None
    assert e.heads[j]["id"] in e._dark_heads(interleave)


@pytest.fixture(scope="module")
def role_row(tmp_path_factory):
    a = synthetic_analysis()
    a.duration = 6.0
    plan = [
        replace(d, movement="circle", formation="sync", grouping="unison", dynamics="steady", intensity=2)
        for d in direct(a, RuleDirector(), verbose=False)
    ]
    fixtures = [
        _bar(0, 3.0, 1.0, 12.0, lighting_role="secondary_mover"),
        _bar(1, 6.0, 1.0, 12.0, lighting_role="secondary_mover"),
        _bar(2, 9.0, 1.0, 12.0),
    ]
    rig = {"stage": {"width_m": 12.0, "ceiling_m": 5.0}, "fixtures": fixtures}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion, "TRAJ_CACHE", tmp_path_factory.mktemp("role-row-trajectories"))
        yield Engine(a, list(plan), load_rig_dict(rig), real_output=True), rig, plan


@pytest.mark.parametrize(("field", "value"), (("range", 0.4), ("speed", 0.5), ("phase", 2.0)))
def test_row_movement_uses_each_mover_setting_without_changing_default_bars(role_row, monkeypatch, field, value):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    default = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar3")
    assert j in e.row_cell and default in e.row_cell
    d = replace(e.plan[0], movement="circle", formation="sync", dynamics="steady")
    ts = np.arange(1.0, 6.0, 0.05)
    initial = mover_roles.Settings(0.75, 1.0, 0.0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._head_dir_v(d, ts, j)
    default_before = e._head_dir_v(d, ts, default)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, **{field: value}))
    assert not np.allclose(before, e._head_dir_v(d, ts, j))
    assert np.array_equal(default_before, e._head_dir_v(d, ts, default))


@pytest.mark.parametrize("movement", ("tilt_wave", "interleave"))
def test_row_role_styles_preserve_light_timing_and_safety(role_row, monkeypatch, movement):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement=movement, formation="sync", dynamics="steady")
    ts = np.arange(1.0, 6.0, 0.05)
    initial = mover_roles.Settings(0.75, 1.0, 0.0, "follow")
    monkeypatch.setitem(e.mover_settings, "secondary_mover", initial)
    before = e._head_dir_v(d, ts, j)
    monkeypatch.setattr(e, "_row_line_of", (d, "wipe"), raising=False)
    line = e._row_light(d, 3.0, j, "beat", "kick", 1, "all", 0)
    assert line is not None
    styles = ("opposite", "complement") if movement == "interleave" else ("mirror", "opposite", "complement")
    for style in styles:
        monkeypatch.setitem(e.mover_settings, "secondary_mover", replace(initial, style=style))
        after = e._head_dir_v(d, ts, j)
        assert not np.allclose(before, after)
        assert e._row_light(d, 3.0, j, "beat", "kick", 1, "all", 0) == line
        assert np.allclose(after, e._eye_safe_v(after, e.head_pos[j][2]))
    monkeypatch.setitem(e.stage, "eye_safety", True)
    after = e._head_dir_v(d, ts, j)
    assert np.allclose(after, e._eye_safe_v(after, e.head_pos[j][2]))


def test_row_role_speed_keeps_stepped_figures_on_beats(role_row, monkeypatch):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement="bounce", formation="sync", dynamics="steady")
    role = e._role(d, j)
    aim_name = e._aim_name(d.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 1, 0, "follow"))
    times = np.arange(2.0, 12.0, 0.05)
    normal = e._row_dir_v(d, times, j, role, aim, aim_name)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.75, 0.4, 0, "follow"))
    assert not np.allclose(normal, e._row_dir_v(d, times, j, role, aim, aim_name))
    beats = np.arange(2.0, 12.0)
    at_beat = e._row_dir_v(d, beats, j, role, aim, aim_name)
    just_after = e._row_dir_v(d, beats + 0.1, j, role, aim, aim_name)
    assert np.allclose(at_beat, just_after)


def test_default_primary_settings_preserve_row_figures(role_row, monkeypatch):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement="circle", formation="sync", dynamics="steady")
    role = e._role(d, j)
    aim_name = e._aim_name(d.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    beats = np.arange(0.0, 12.0, 0.05)
    monkeypatch.setitem(e.mover_row_cell, j, e.row_cell[j])
    monkeypatch.setitem(e.head_fx[j][0], "lighting_role", "default")
    before = e._row_dir_v(d, beats, j, role, aim, aim_name)
    monkeypatch.setitem(e.head_fx[j][0], "lighting_role", "primary_mover")
    assert np.array_equal(before, e._row_dir_v(d, beats, j, role, aim, aim_name))


def test_synchronized_bed_respects_role_settings_in_a_row(role_row, monkeypatch):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement="bed", formation="sync", dynamics="steady")
    role = e._role(d, j)
    aim_name = e._aim_name(d.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    beats = np.arange(0.0, 12.0, 0.05)
    before = e._row_dir_v(d, beats, j, role, aim, aim_name)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(0.25, 2, 4, "opposite"))
    assert not np.allclose(before, e._row_dir_v(d, beats, j, role, aim, aim_name))


@pytest.mark.parametrize("speed", (0.25, 2.0))
def test_row_role_limits_swing_to_the_motor_and_safe_range(role_row, monkeypatch, speed):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement="circle", formation="sync", dynamics="steady")
    role = e._role(d, j)
    aim_name = e._aim_name(d.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(1.5, speed, 0, "follow"))
    beats = np.arange(0.0, 20.0, 0.005)
    dirs = e._row_dir_v(d, beats, j, role, aim, aim_name)
    cell = e.mover_row_cell[j]
    elevation = np.degrees(np.arctan2(dirs[:, 2], dirs @ cell["front"]))
    low, high = cell["range"]
    assert elevation.min() >= low - 1e-6 and elevation.max() <= high + 1e-6
    assert np.max(np.abs(np.diff(elevation))) / (0.005 * e._beat_s()) <= cell["speed"]


@pytest.mark.parametrize("movement", ("circle", "bounce", "still"))
def test_row_role_motor_limit_covers_chases_steps_and_drift(role_row, monkeypatch, movement):
    e, _, _ = role_row
    j = next(j for j, head in enumerate(e.heads) if head["fixture"] == "bar1")
    d = replace(e.plan[0], movement=movement, formation="wave", dynamics="steady", intensity=3)
    role = e._role(d, j)
    aim_name = e._aim_name(d.aim, j)
    aim = e._fit_aim(aim_name, e.head_pos[j])
    monkeypatch.setattr(e, "_path_var", lambda *_: 1)
    monkeypatch.setitem(e.mover_row_cell[j], "speed", 20.0)
    monkeypatch.setitem(e.mover_settings, "secondary_mover", mover_roles.Settings(1.5, 2, 0, "follow"))
    beats = np.arange(0.0, 20.0, 0.001)
    dirs = e._row_dir_v(d, beats, j, role, aim, aim_name)
    elevation = np.degrees(np.arctan2(dirs[:, 2], dirs @ e.mover_row_cell[j]["front"]))
    assert np.max(np.abs(np.diff(elevation))) / (0.001 * e._beat_s()) <= 20.0


def test_saved_row_mover_settings_change_real_dmx(role_row, tmp_path, monkeypatch):
    original, raw, plan = role_row
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    rig = {**raw, "mover_roles": {"secondary_mover": {"range": 0.4, "speed": 0.5, "phase": 2, "style": "opposite"}}}
    edited = Engine(original.a, list(plan), load_rig_dict(rig), real_output=True)
    assert any(not np.array_equal(a, b) for a, b in zip(original.goals["bar1.1"], edited.goals["bar1.1"], strict=True))
    assert all(np.array_equal(a, b) for a, b in zip(original.goals["bar3.1"], edited.goals["bar3.1"], strict=True))
    outputs = []
    for e in (original, edited):
        frames = []
        for t in (2.0, 3.0, 4.0, 5.0):
            frame = bytearray(512)
            states = e.render(t)[1]
            assert states["bar1.1"].tilt == states["bar1.12"].tilt
            fxlib.patch(frame, e.rig["fixtures"][0], states)
            frames.append(frame)
        outputs.append(frames)
    assert outputs[0] != outputs[1]


def test_the_bars_tilt_big_and_the_cells_of_a_bar_together(show):
    e, plan = show
    ts = np.arange(1.0, e.a.duration - 1.0, 0.1)
    ups = {b: [] for b in e.bar_rows[0]}
    for t in ts:
        states = e.render(float(t))[1]
        for b in ups:
            ups[b].append(_up_deg(e, f"{b}.1", states[f"{b}.1"]))
            assert states[f"{b}.1"].tilt == states[f"{b}.12"].tilt
    lo, hi = barrow.ROW_AIMS["up"]["range"]  # (no DJ on the floor: up over the stage)
    for b, v in ups.items():
        assert max(v) - min(v) > 40, b
        assert min(v) > lo - 4 and max(v) < hi + 4, b
    apart = np.abs(np.array(ups["bar1"]) - np.array(ups["bar2"]))
    assert (apart > 15).mean() > 0.1  # figures: the bars are not always one wall


def _low_share(rig) -> float:
    """How much of the show the row's first bar points low into the room (under 45 degrees up)."""
    rig = load_rig_dict(rig)
    a = synthetic_analysis()
    plan = direct(a, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    e = Engine(a, plan, rig, real_output=False)
    ups = [_up_deg(e, "bar1.1", e.render(float(t))[1]["bar1.1"]) for t in np.arange(1.0, a.duration - 1.0, 0.1)]
    return float((np.array(ups) < 45).mean())


def test_where_the_row_points_follows_its_place_and_what_its_bars_say():
    """Along a stage's front: up over the stage. With the DJ on the floor and the row in front of them: low into the
    room (but for a build rising to the ceiling). `bar_aim` on a bar overrules both."""
    floor = _rig()
    floor["stage"]["dj_floor"] = True
    assert _low_share(floor) > 0.6
    told = _rig(bar_aim="up")
    told["stage"]["dj_floor"] = True
    assert _low_share(told) < 0.05
    assert _low_share(_rig()) < 0.05
    assert _low_share(_rig(bar_aim="audience")) > 0.6
    assert barrow.row_aim([{}], -3.0, {"dj_floor": True}, (0, -1.0, 1.6)) == "up"  # behind the DJ: not at their back


@pytest.mark.parametrize("name", sorted({f for pick in barrow.FIGURES.values() for f in pick}))
def test_every_figure_is_mirrored_or_rolls_and_uses_the_whole_swing(name):
    for n in (2, 3, 4, 7):
        bars = [barrow.figure(name, i, n) for i in range(n)]
        assert all(-1.0 <= g <= 1.0 and 0.0 <= b < 1.0 for g, b in bars)
        assert max(abs(g) for g, _ in bars) == pytest.approx(1.0)
        if name in ("open", "flower", "nod"):  # left and right alike
            assert all(bars[i] == pytest.approx(bars[n - 1 - i]) for i in range(n))
        if name in ("scissor", "seesaw", "clap"):  # the ends against each other (an odd row's scissor: neighbours)
            assert bars[0][0] * bars[1 if name == "scissor" else n - 1][0] < 0
        if name in ("wave", "chase", "twist"):  # every bar at its own point of the cycle
            assert len({round(b, 6) for _, b in bars}) == n
    u = np.linspace(0, 1, 201)
    assert barrow.swing(name, u).min() == pytest.approx(-1.0, abs=1e-3)
    assert barrow.swing(name, u).max() == pytest.approx(1.0, abs=1e-3)


def test_the_figure_follows_the_phrases_movement_and_formation():
    assert barrow.figure_for("tilt_wave", "sync", 0) == "wave"
    assert barrow.figure_for("twister", "mirror", 0) == "open"
    assert barrow.figure_for("scissor", "sync", 3) == "scissor"
    assert barrow.figure_for("sweep", "sync", 0) != barrow.figure_for("sweep", "sync", 1)  # a return: the next one
    assert len({barrow.figure_for("circle", f, v) for f in barrow.FIGURES for v in range(4)}) == 10


def test_the_director_goes_round_the_lines_and_keeps_calm_phrases_whole(show):
    _, plan = show
    d = next(p for p in plan if p.section == "drop")
    drop = [barrow.line_for(d, n) for n in range(len(barrow.RULE_LINES["drop"]))]
    assert drop == barrow.RULE_LINES["drop"] and len(set(drop)) == len(drop)
    calm = next(p for p in plan if p.section in ("intro", "breakdown", "outro"))
    assert barrow.line_for(calm, 3) == "whole"
    assert set().union(*barrow.RULE_LINES.values()) == set(barrow.LINES)


@pytest.mark.parametrize("name", [n for n in barrow.LINES if n != "whole"])
def test_every_line_starts_on_the_kick_and_runs_within_the_beat(show, name):
    """The kick leads: no cell lights before its hit, the line is under way at once, and every cell has played
    before the next hit (a line that sits bars out plays them on their own hits)."""
    e, plan = show
    d = next(p for p in plan if p.section == "drop")
    e._row_line_of = (d, name)
    cells = sorted(e.row_cell, key=lambda j: e.row_cell[j]["x"])
    k = int(np.searchsorted(e.kick_t, d.start + 4.0))
    played, before, gap_before = set(), [], 0.0
    for h in range(k, k + 4):
        t0, gap = float(e.kick_t[h]), float(e.kick_t[h + 1] - e.kick_t[h])
        first = [None] * len(cells)
        for t in np.arange(t0, t0 + gap, gap / 40):
            for i, j in enumerate(cells):
                v = e._row_light(d, float(t), j, "beat", "kick", h, "all", 0)
                old = e._row_light(d, float(t), j, "beat", "kick", h - 1, "all", 0) if t == t0 else 0.0
                if first[i] is None and v > max(old, 0.5):
                    first[i] = float(t) - t0
        lit = [f for f in first if f is not None]
        assert lit and min(lit) < 0.1 * gap  # on the kick
        assert max(lit) <= barrow.SPREAD * gap + gap / 40 + 1e-6  # … and across the row within the beat
        played |= {i for i, f in enumerate(first) if f is not None}
        if h > k:  # no cell starts twice within a flicker's gap
            assert all(a is None or b is None or gap_before - a + b >= 0.3 for a, b in zip(before, first))
        before, gap_before = first, gap
    assert played == set(range(len(cells)))
    del e._row_line_of


def test_a_wipe_travels_from_end_to_end_and_back(show):
    e, plan = show
    d = next(p for p in plan if p.section == "drop")
    e._row_line_of = (d, "wipe")
    cells = sorted(e.row_cell, key=lambda j: e.row_cell[j]["x"])
    k = int(np.searchsorted(e.kick_t, d.start + 4.0))
    k += k % 2  # an even hit: from stage left
    ends = []
    for h in (k, k + 1):
        t0, gap = float(e.kick_t[h]), float(e.kick_t[h + 1] - e.kick_t[h])
        t = t0 + 0.1 * gap
        ends.append([e._row_light(d, t, j, "beat", "kick", h, "all", 0) for j in (cells[0], cells[-1])])
    assert ends[0][0] > 0.5 > ends[0][1] and ends[1][1] > 0.5 > ends[1][0]
    del e._row_line_of


def test_the_rows_light_is_the_phrases_own_where_the_heads_dont_take_the_kick(show):
    e, plan = show
    d = next(p for p in plan if p.section == "drop")
    j = next(iter(e.row_cell))
    assert e._row_light(d, d.start + 4.0, j, "steady", "kick", 3, "all", 0) is None
    assert e._row_light(d, d.start + 4.0, j, "strobe", "kick", 3, "all", 0) is None
    assert e._row_light(d, d.start + 4.0, j, "pulse", "kick", -1, "all", 0) is None  # the kick out: its hold


def test_a_row_keeps_its_swing_clear_of_the_fixtures_hung_over_it():
    """A row on the stage floor under a truss of heads: its beams never pass close by them (they would light the
    fixtures up, not the room)."""
    rig = json.loads(FUZE.read_text())
    w = rig["stage"]["width_m"]
    hung = [f for f in rig["fixtures"] if f.get("mount") == "hang"]
    y, z = float(hung[0]["y_m"]), float(hung[0]["z_m"])
    xs = [float(f["x"]) * w for f in hung[:4]]
    rig["fixtures"] += [_bar(k, x, y + 0.6, w, bar_aim="up") for k, x in enumerate(xs)]  # just in front, under them
    rig = load_rig_dict(rig)
    a = synthetic_analysis()
    plan = direct(a, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    e = Engine(a, plan, rig, real_output=False)
    lo, hi = next(iter(e.row_cell.values()))["range"]
    assert (lo, hi) != barrow.ROW_AIMS["up"]["range"] and hi - lo >= barrow.CLEAR_LEAST_DEG
    steep = np.degrees(np.arctan2(z - 0.2, -0.6))  # the way up to the truss from the row
    assert not lo - 3 < steep < hi + 3
