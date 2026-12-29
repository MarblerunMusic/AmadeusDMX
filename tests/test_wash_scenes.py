"""Colour scenes from a designer's scene reel: LED strobes with colour that wash with the pars (white flashes on
top), the pars split in colour down the middle, and a drop with a steady colour wash under white beams."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.rules import RULE_LOOKS
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine import Engine, motion
from amadeus.engine.state import State
from amadeus.engine.uplights import JOE_LEVEL
from amadeus.library import fixtures as fxlib
from amadeus.rig.loader import load_rig, load_rig_dict
from amadeus.show import prefs
from amadeus.timecode import tape
from tests.synthetic import synthetic_analysis
from tests.test_cinematic import cinematic_analysis

RIGS = sorted(p.stem for p in Path("tests/sets").glob("*.json"))


@pytest.fixture(scope="module")
def track():
    a = synthetic_analysis()
    return a, direct(a, RuleDirector(), verbose=False)


def _engine(track, rig_name, section, **look):
    a, plan = track
    plan = list(plan)
    k = next((i for i, d in enumerate(plan) if d.section == section), None)
    if k is None:
        pytest.skip(f"no {section} in the synthetic track")
    plan[k] = replace(plan[k], **look)
    return Engine(a, plan, load_rig(f"tests/sets/{rig_name}.json"), real_output=False), plan[k]


def _times(d, n=40):
    return np.linspace(d.start + 0.3 * (d.end - d.start), d.end - 0.5, n)  # clear of the moments at the edges


def _strobes(e):
    ids = [x["id"] for x in e.rig["elements"] if x["kind"] == "strobe"]
    if not ids:
        pytest.skip("no strobes")
    return ids


def test_colour_strobes_wash_with_the_pars(track):
    e, d = _engine(track, "showcase", "groove", par_base="full", par_accent="none", dynamics="steady")
    ids = _strobes(e)
    e._strobe_states(d, d.start, {}, 0.0)  # (builds the lists)
    assert set(ids) <= e._strobe_rgb, "the Atomic 3000 LED mixes colour"
    for t in _times(d, 10):
        out = {}
        e._strobe_states(d, float(t), out, 0.0, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
        for s in ids:
            st = out[s]
            assert st.dimmer > 0.3 and st.strobe_hz == 0.0, "a steady wash, no strobing"
            assert (st.r, st.g, st.b) == (0.0, 0.0, 1.0), "in the pars' base colour"


@pytest.mark.parametrize("par_base", ["off"])
def test_colour_strobes_dark_when_the_pars_wait(track, par_base):
    e, d = _engine(track, "showcase", "groove", par_base=par_base, par_accent="pulse", dynamics="steady")
    ids = _strobes(e)
    lit = max(e.render(float(t))[1][s].dimmer for t in _times(d) for s in ids)
    assert lit == 0.0


def test_white_strobes_never_wash(track):
    e, d = _engine(track, "showcase", "groove", par_base="full", par_accent="none", dynamics="steady")
    ids = _strobes(e)
    e._strobe_states(d, d.start, {}, 0.0)  # (builds the lists)
    e._strobe_rgb = set()  # as if they were white-only strobes
    lit = max(e.render(float(t))[1][s].dimmer for t in _times(d) for s in ids)
    assert lit == 0.0, "a white strobe is never a steady light"


def test_the_build_up_flashes_stay_white(track):
    e, d = _engine(track, "showcase", "buildup", par_base="full", dynamics="rise")
    ids = _strobes(e)
    nxt = e.plan[d.phrase + 1] if d.phrase + 1 < len(e.plan) else None
    if nxt is None or nxt.section != "drop":
        pytest.skip("no drop after the build-up")
    out = {}
    e._strobe_states(d, d.end - 0.3, out, 0.0, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    for s in ids:
        assert (out[s].r, out[s].g, out[s].b) == (1.0, 1.0, 1.0)


@pytest.mark.parametrize("rig_name", RIGS)
def test_pars_sides_two_colours_mirrored(track, rig_name):
    """par_base sides: the outer par pairs glow in the base colour, the inner ones in the accent, mirrored."""
    e, d = _engine(track, rig_name, "groove", par_base="sides", par_accent="none", dynamics="steady")
    t = float(_times(d, 3)[1])
    taken = e._accent_players(d, t)  # the synth's accents play their own notes
    pars = [p["id"] for p in e.pars if p["id"] not in taken]
    outer = [p for p in pars if e.outer.get(p, True)]
    inner = [p for p in pars if not e.outer.get(p, True)]
    if not outer or not inner:
        pytest.skip("no inner pairs")
    out = e._scene(d, t)
    rgb = lambda p: tuple(np.round([out[p].r, out[p].g, out[p].b], 3))  # noqa: E731
    assert len({rgb(p) for p in outer}) == 1
    assert len({rgb(p) for p in inner}) == 1
    assert rgb(outer[0]) != rgb(inner[0]), "outer and inner in different colours"
    assert min(out[p].dimmer for p in pars) > 0.15, "both glow"


def test_a_drop_look_washes_under_white_beams():
    assert any(look[:2] == ("full", "none") and look[7] == "white" for look in RULE_LOOKS["drop"])


@pytest.mark.parametrize("rig_name", RIGS)
def test_the_wash_holds_steady_in_a_drop(track, rig_name):
    e, d = _engine(track, rig_name, "drop", par_base="full", par_accent="none", head_light="pulse",
                   head_color="white", dynamics="impact")  # fmt: skip
    if not e.pars:
        pytest.skip("no pars")
    seen: dict[str, list[float]] = {}
    for t in _times(d):
        out, taken = e._scene(d, float(t)), e._accent_players(d, float(t))  # (the synth's accents play notes)
        for p in e.pars:
            if p["id"] not in taken:
                assert out[p["id"]].white == 0.0, "no white flashes on the wash"
                seen.setdefault(p["id"], []).append(out[p["id"]].dimmer)
    assert seen
    assert min(min(v) for v in seen.values()) > 0.3, "the wash glows"
    assert max(max(v) - min(v) for v in seen.values()) < 0.05, "a steady wash"


@pytest.fixture(scope="module")
def wash_role_engines(tmp_path_factory):
    a = synthetic_analysis()
    a.duration = 12.0
    decisions = direct(a, RuleDirector(), verbose=False)
    plan = [
        replace(
            decisions[i],
            phrase=i,
            start=4.0 * i,
            end=4.0 * (i + 1),
            palette=palette,
            par_base="full",
            par_accent="none",
            head_light="steady",
            head_color="base",
            grouping="unison",
            trigger="kick",
            dynamics="steady",
            special="off",
            intensity=3,
        )
        for i, palette in enumerate(("cool", "warm", "neon"))
    ]
    fixtures = []
    for i, (name, role) in enumerate(
        (("primary", "primary_wash"), ("secondary", "secondary_wash"), ("tertiary", "tertiary_wash"),
         ("gradient", "tertiary_wash"), ("default", "default"), ("head", "secondary_wash"))
    ):
        fixtures.append(
            {
                "id": name,
                "fixture": "martin/mac-aura" if name == "head" else "cameo/flat-pro-18",
                "address": 1 + 30 * i,
                "universe": 1,
                "x": 0.1 + 0.15 * i,
                "z_m": 3.0,
                "mount": "hang",
                "lighting_role": role,
            }
        )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion, "TRAJ_CACHE", tmp_path_factory.mktemp("wash-trajectories"))
        rig = {"fixtures": fixtures}
        assigned = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
        for fixture in fixtures:
            fixture.pop("lighting_role")
        original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
        yield assigned, original


def _rgb(state):
    return np.array((state.r, state.g, state.b))


def test_wash_roles_change_colour_and_real_output_without_changing_default(wash_role_engines):
    assigned, original = wash_role_engines
    d, t = assigned.plan[0], 2.0
    out, before = assigned._scene(d, t), original._scene(original.plan[0], t)
    base, accent = assigned._colours(d)[0], assigned._colours(d)[2]
    assert np.allclose(_rgb(out["primary"]), base)
    assert np.allclose(_rgb(out["secondary"]), accent)
    assert np.allclose(_rgb(out["head"]), accent)
    assert out["default"] == before["default"]
    assert out["tertiary"].dimmer < out["primary"].dimmer
    assert not np.allclose(_rgb(out["tertiary"]), _rgb(out["gradient"]))
    after_dmx = assigned.dmx(assigned.render(t)[1])[1]
    before_dmx = original.dmx(original.render(t)[1])[1]
    assert after_dmx[30:38] != before_dmx[30:38]
    assert after_dmx[60:68] != before_dmx[60:68]
    assert after_dmx[150:180] != before_dmx[150:180]


def test_tertiary_wash_transitions_slowly_through_short_phrases(wash_role_engines):
    assigned, _ = wash_role_engines
    colours = [assigned._wash_background_colours(t) for t in (3.99, 4.0, 4.01, 7.99, 8.0, 8.01, 12.0)]
    for i in (0, 3):
        assert np.max(np.abs(colours[i + 1] - colours[i])) < 0.002
        assert np.max(np.abs(colours[i + 2] - colours[i + 1])) < 0.002
    assert not np.allclose(colours[1], colours[-1])
    rendered = [_rgb(assigned.render(t)[1]["tertiary"]) for t in (3.99, 4.0, 4.01, 6.0)]
    assert np.max(np.abs(rendered[1] - rendered[0])) < 0.002
    assert np.max(np.abs(rendered[2] - rendered[1])) < 0.002
    assert not np.allclose(rendered[0], rendered[-1])


@pytest.mark.parametrize(("base", "accent"), (("fade", "chase"), ("sides", "pulse"), ("off", "none")))
def test_default_wash_is_unchanged_in_other_looks(wash_role_engines, base, accent):
    assigned, original = wash_role_engines
    d = replace(assigned.plan[0], par_base=base, par_accent=accent)
    for t in (1.0, 2.0, 3.0):
        assert assigned._scene(d, t)["default"] == original._scene(d, t)["default"]


def test_wash_roles_cannot_bypass_safety_master(wash_role_engines, monkeypatch):
    assigned, _ = wash_role_engines
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.0)
    states = assigned.render(2.0)[1]
    assert all(states[fid].lit == 0 for fid in assigned.wash_roles)


def test_wash_colour_takes_priority_over_physical_group_splits(wash_role_engines, monkeypatch):
    assigned, _ = wash_role_engines
    monkeypatch.setitem(assigned.outer, "secondary", False)
    monkeypatch.setattr(assigned, "_fixture_grouping", lambda *_: "split")
    monkeypatch.setattr(assigned, "_featured", lambda *_: False)
    d = replace(assigned.plan[0], par_base="sides", head_color="base")
    out = assigned._scene(d, 2.0)
    accent = assigned._colours(d)[2]
    assert np.allclose(_rgb(out["secondary"]), accent)
    assert np.allclose(_rgb(out["head"]), accent)


def test_secondary_washes_keep_their_colour_across_real_groups(wash_role_engines, tmp_path, monkeypatch):
    a, plan = wash_role_engines[0].a, wash_role_engines[0].plan
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    fixtures = [
        {
            "id": name, "fixture": "martin/mac-aura", "universe": 1, "address": 1 + 30 * i,
            "x": 0.1 + 0.25 * i, "mount": "hang", "group": group, "lighting_role": role,
        }
        for i, (name, group, role) in enumerate(
            (("left", "left", "secondary_wash"), ("right", "right", "secondary_wash"),
             ("default", "right", "default"))
        )
    ]  # fmt: skip
    e = Engine(
        a, list(plan), load_rig_dict({"fixtures": fixtures, "groups": {"right": {"max": 0.2}}}), real_output=True
    )
    d = replace(e.plan[0], grouping="split", featured="left", head_color="base", layer_split="none")
    indices = {head["id"]: j for j, head in enumerate(e.heads)}
    assert e.multi and e._featured(d, indices["left"]) and not e._featured(d, indices["right"])
    out = e._scene(d, 2.0)
    base, accent = e._colours(d)[0], e._colours(d)[2]
    assert np.allclose(_rgb(out["left"]), accent)
    assert np.allclose(_rgb(out["right"]), accent)
    assert np.allclose(_rgb(out["default"]), accent)
    assert not np.allclose(base, accent)
    for changed in (replace(d, layer_split="featured"), replace(d, head_color="sides")):
        out = e._scene(changed, 2.0)
        assert np.allclose(_rgb(out["left"]), accent)
        assert np.allclose(_rgb(out["right"]), accent)
    assert e.render(2.0)[1]["right"].dimmer <= 0.2


def test_tertiary_wash_softens_momentary_effects_and_obeys_blackout(wash_role_engines, monkeypatch):
    assigned, _ = wash_role_engines

    def flash(_t, states, **_kwargs):
        for state in states.values():
            state.dimmer = state.white = 1.0

    monkeypatch.setattr(assigned, "_roll", flash)
    monkeypatch.setattr(assigned, "_shimmer", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(assigned, "_build_top", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(assigned, "_kick_return", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(assigned, "_drop_moment", lambda *_args, **_kwargs: None)
    states = assigned.render(2.0)[1]
    assert states["default"].white == 1.0
    assert states["tertiary"].white == pytest.approx(0.5)
    assert states["tertiary"].dimmer < states["default"].dimmer
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.2)
    state = assigned.render(2.0)[1]["tertiary"]
    assert state.dimmer <= 0.2 and state.white <= 0.2
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.0)
    states = assigned.render(2.0)[1]
    assert states["tertiary"].dimmer == states["tertiary"].white == 0.0


@pytest.mark.parametrize("program", ("cinematic", "lightshow", "timecode", "ambience"))
def test_special_shows_apply_wash_roles_without_changing_cues(tmp_path, monkeypatch, program):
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
            "id": name, "fixture": "cameo/flat-pro-18", "universe": 1, "address": 1 + 20 * i,
            "x": 0.1 + i * 0.2, "z_m": 3.0, "mount": "hang", "lighting_role": role,
        }
        for i, (name, role) in enumerate(
            (("primary", "primary_wash"), ("secondary", "secondary_wash"),
             ("tertiary", "tertiary_wash"), ("default", "default"))
        )
    ]  # fmt: skip
    fixtures.extend(
        [
            {
                "id": f"wall-{role}", "fixture": "cameo/flat-pro-18", "universe": 1,
                "address": 81 + 20 * i, "x": i, "y_m": 2 + i * 2, "z_m": 0.2,
                "mount": "floor", "aim": [180, 60], "lighting_role": role,
            }
            for i, role in enumerate(("secondary_wash", "tertiary_wash"))
        ]
    )  # fmt: skip
    fixtures.append(
        {
            "id": "head", "fixture": "martin/mac-aura", "universe": 1, "address": 121,
            "x": 0.5, "z_m": 3.0, "mount": "hang", "lighting_role": "secondary_wash",
        }
    )  # fmt: skip
    rig = {"fixtures": fixtures, "stage": {"width_m": 6, "room_width_m": 6, "room_depth_m": 12}}
    assigned = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    for fixture in fixtures:
        fixture.pop("lighting_role")
    original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    assert assigned.program == original.program == program
    assert {"wall-secondary_wash", "wall-tertiary_wash"} <= set(assigned.uplight_ids)
    if program == "timecode":
        assert assigned.tc_tape == original.tc_tape
    frames = [(assigned.render(t)[1], original.render(t)[1]) for t in np.arange(1.0, 40.0, 0.5)]
    assert all(
        after["default"] == before["default"] and after["primary"] == before["primary"] for after, before in frames
    )
    assert all(after["tertiary"].dimmer <= before["tertiary"].dimmer + 1e-8 for after, before in frames)
    assert any(after["tertiary"].dimmer < before["tertiary"].dimmer for after, before in frames)
    assert all(
        after["secondary"].strobe_hz == before["secondary"].strobe_hz
        and after["secondary"].gate == before["secondary"].gate
        and after["tertiary"].strobe_hz == before["tertiary"].strobe_hz
        and after["tertiary"].gate == before["tertiary"].gate
        for after, before in frames
    )
    changed = [
        (after, before)
        for after, before in frames
        if after["secondary"].lit > 0.01 and not np.allclose(_rgb(after["secondary"]), _rgb(before["secondary"]))
    ]
    assert changed
    after_dmx = assigned.dmx(changed[0][0])[1]
    before_dmx = original.dmx(changed[0][1])[1]
    assert after_dmx[20:40] != before_dmx[20:40]
    assert after_dmx[60:80] == before_dmx[60:80]
    assert any(
        not np.allclose(_rgb(after["wall-secondary_wash"]), _rgb(before["wall-secondary_wash"]))
        for after, before in frames
    )
    assert any(
        after["head"].lit > 0.01 and not np.allclose(_rgb(after["head"]), _rgb(before["head"]))
        for after, before in frames
    )
    if program != "ambience":
        monkeypatch.setattr(assigned, "uncle_joe", True)
        assert all(assigned.render(t)[1]["wall-tertiary_wash"].lit >= JOE_LEVEL - 1e-6 for t in (1.0, 3.0, 5.0))
        monkeypatch.setitem(assigned.rig["safety"], "master", 0.4)
        assert assigned.render(5.0)[1]["wall-tertiary_wash"].lit >= JOE_LEVEL * 0.4 - 1e-6
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.0)
    states = assigned.render(5.0)[1]
    assert all(states[fid].dimmer == states[fid].white == 0.0 for fid in assigned.wash_roles)


def test_ambience_tertiary_wheel_keeps_its_dark_colour_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    a = synthetic_analysis()
    a.duration = 12.0
    plan = prefs.ambience(direct(a, RuleDirector(), verbose=False), "on")
    rig = load_rig_dict(
        {
            "fixtures": [
                {
                    "id": "head", "fixture": "claypaky/sharpy", "address": 1, "universe": 1,
                    "x": 0.5, "mount": "hang", "lighting_role": "tertiary_wash",
                }
            ]
        }
    )  # fmt: skip
    e = Engine(a, plan, rig, real_output=True)
    assert "head" in e.wheels and "head" not in e.amb_mixers
    for t in (1.0, 3.0, 5.0, 7.0):
        state = e._ambience_scene(t)
        colour, level = _rgb(state["head"]), state["head"].dimmer
        e._special_wash_roles(state, t)
        assert np.allclose(_rgb(state["head"]), colour)
        assert state["head"].dimmer == pytest.approx(level * 0.5)


def test_special_wash_roles_preserve_white_and_dark_cues(wash_role_engines, monkeypatch):
    e = wash_role_engines[0]
    monkeypatch.setattr(e, "program", "cinematic")
    states = {eid: State(dimmer=0.0, r=1.0, g=1.0, b=1.0, gate=0.0) for eid in e.wash_roles}
    e._special_wash_roles(states, 2.0)
    for state in states.values():
        assert (state.r, state.g, state.b) == (1.0, 1.0, 1.0)
        assert state.dimmer == state.gate == 0.0


def test_tube_patterns_keep_wash_role_colours(wash_role_engines, tmp_path, monkeypatch):
    a, plan = wash_role_engines[0].a, wash_role_engines[0].plan
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    monkeypatch.setattr(fxlib, "tube", lambda _definition: True)
    fixtures = [
        {
            "id": name, "fixture": "marblerunmusic/pixeltube10", "mode": "30ch", "universe": 1,
            "address": 1 + 30 * i, "x": 0.2 + 0.3 * i, "z_m": 3.0, "mount": "hang", "lighting_role": role,
        }
        for i, (name, role) in enumerate(
            (("secondary", "secondary_wash"), ("tertiary", "tertiary_wash"), ("default", "default"))
        )
    ]  # fmt: skip
    e = Engine(a, list(plan), load_rig_dict({"fixtures": fixtures}), real_output=True)
    for fixture in fixtures:
        fixture.pop("lighting_role")
    original = Engine(a, list(plan), load_rig_dict({"fixtures": fixtures}), real_output=True)
    assert set(e.tube_cells) == {"secondary", "tertiary", "default"}
    for pattern in ("fill", "rainbow", "scroll", "zigzag"):
        monkeypatch.setattr(e, "_tube_pattern", lambda _d, p=pattern: p)
        monkeypatch.setattr(original, "_tube_pattern", lambda _d, p=pattern: p)
        before = e._scene(e.plan[0], 2.0)
        after = e.render(2.0)[1]
        unassigned = original.render(2.0)[1]
        assert all(after[cid] == unassigned[cid] for cid, _ in e.tube_cells["default"])
        assert all(np.allclose(_rgb(after[cid]), _rgb(before[cid])) for cid, _ in e.tube_cells["tertiary"])
        assert any(
            not np.allclose(_rgb(after[cid]), _rgb(unassigned[cid])) for cid, _ in e.tube_cells["secondary"]
        )
    monkeypatch.setattr(e, "_tube_pattern", lambda _d: "fill")
    after = e.render(2.0)[1]
    base, accent = e._colours(e.plan[0])[0], e._colours(e.plan[0])[2]
    assert np.allclose(_rgb(after[e.tube_cells["secondary"][0][0]]), accent)
    assert np.allclose(_rgb(after[e.tube_cells["default"][0][0]]), base)
    assert any(after[cid].dimmer > 0 for cid, _ in e.tube_cells["tertiary"])


@pytest.fixture(scope="module")
def wall_wash_engines(wash_role_engines, tmp_path_factory):
    a, plan = wash_role_engines[0].a, wash_role_engines[0].plan
    fixtures = [
        {
            "id": name,
            "fixture": "cameo/flat-pro-18",
            "universe": 1,
            "address": 1 + 20 * i,
            "x": i // 2,
            "y_m": 2 + i * 2,
            "z_m": 0.2,
            "mount": "floor",
            "aim": [180, 60],
            "lighting_role": role,
        }
        for i, (name, role) in enumerate(
            (("primary", "primary_wash"), ("secondary", "secondary_wash"),
             ("tertiary", "tertiary_wash"), ("default", "default"))
        )
    ]
    rig = {"stage": {"width_m": 6, "room_width_m": 6, "room_depth_m": 12}, "fixtures": fixtures}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion, "TRAJ_CACHE", tmp_path_factory.mktemp("wall-wash-trajectories"))
        assigned = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
        for f in fixtures:
            f.pop("lighting_role")
        original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
        for engine in (assigned, original):
            engine.up_plays = {d.phrase: "run" for d in plan}
        yield assigned, original


def test_wall_wash_roles_change_colour_and_dmx_without_changing_default(wall_wash_engines):
    assigned, original = wall_wash_engines
    assert set(assigned.uplight_ids) == {"primary", "secondary", "tertiary", "default"}
    d, t = assigned.plan[0], 2.0
    out, before = assigned._scene(d, t), original._scene(d, t)
    base, accent = assigned._colours(d)[0], assigned._colours(d)[2]
    assert np.allclose(_rgb(out["primary"]), base)
    assert np.allclose(_rgb(out["secondary"]), accent)
    assert out["default"] == before["default"]
    assert out["tertiary"].dimmer <= before["tertiary"].dimmer
    after_dmx = assigned.dmx(assigned.render(t)[1])[1]
    before_dmx = original.dmx(original.render(t)[1])[1]
    assert after_dmx[20:28] != before_dmx[20:28]
    assert after_dmx[40:48] != before_dmx[40:48]


@pytest.mark.parametrize("play", ("tide", "rainbow", "chase"))
def test_secondary_wall_wash_keeps_the_uplighter_play(wall_wash_engines, monkeypatch, play):
    assigned, original = wall_wash_engines
    for engine in (assigned, original):
        monkeypatch.setitem(engine.up_plays, 0, play)
    differs = False
    for t in (1.0, 2.0, 3.0):
        after = assigned._scene(assigned.plan[0], t)
        before = original._scene(original.plan[0], t)
        assert after["secondary"].dimmer == pytest.approx(before["secondary"].dimmer)
        assert after["default"] == before["default"]
        differs |= not np.allclose(_rgb(after["secondary"]), _rgb(before["secondary"]))
    assert differs


def test_wall_program_cues_remain_unchanged_before_applying_roles(wall_wash_engines, monkeypatch):
    assigned, original = wall_wash_engines
    for engine in (assigned, original):
        monkeypatch.setattr(engine, "program", "special")
    after, before = {}, {}
    assigned._uplight_states(assigned.plan[0], 2.0, after)
    original._uplight_states(original.plan[0], 2.0, before)
    assert after == before


def test_wash_roles_cover_each_cell_of_a_wall_bar(wash_role_engines, tmp_path, monkeypatch):
    a, plan = wash_role_engines[0].a, wash_role_engines[0].plan
    fixtures = [
        {
            "id": name, "fixture": "chauvet/colorband-pix-m", "mode": "38ch", "universe": 1,
            "address": 1 + 40 * i, "x": i, "y_m": 2 + i * 2, "z_m": 0.2,
            "mount": "floor", "lighting_role": role,
        }
        for i, (name, role) in enumerate((("secondary", "secondary_wash"), ("tertiary", "tertiary_wash")))
    ]
    rig = {"stage": {"width_m": 6, "room_width_m": 6, "room_depth_m": 12}, "fixtures": fixtures}
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path)
    assigned = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    for f in fixtures:
        f.pop("lighting_role")
    original = Engine(a, list(plan), load_rig_dict(rig), real_output=True)
    for engine in (assigned, original):
        engine.up_plays = {d.phrase: "run" for d in plan}
    assert len(assigned.uplight_ids) > 2
    assert set(assigned.wash_roles) == set(assigned.uplight_ids)
    after, before = assigned.render(2.0)[1], original.render(2.0)[1]
    assert any(not np.allclose(_rgb(after[fid]), _rgb(before[fid])) for fid in assigned.uplight_ids)
    assert assigned.dmx(after)[1] != original.dmx(before)[1]
    monkeypatch.setattr(assigned, "uncle_joe", True)
    for t in (1.0, 2.0, 4.0, 8.0):
        states = assigned.render(t)[1]
        assert all(states[fid].lit >= JOE_LEVEL - 1e-6 for fid in assigned.uplight_ids)


def test_wall_wash_roles_preserve_uncle_joe_floor_and_safety_master(wall_wash_engines, monkeypatch):
    assigned, _ = wall_wash_engines
    monkeypatch.setattr(assigned, "uncle_joe", True)
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.4)
    for t in (0.5, 2.0, 4.0, 6.0, 8.0, 10.0):
        states = assigned.render(t)[1]
        assert all(states[fid].lit >= JOE_LEVEL * 0.4 - 1e-6 for fid in assigned.uplight_ids)
    monkeypatch.setitem(assigned.rig["safety"], "master", 0.0)
    assert all(assigned.render(2.0)[1][fid].lit == 0 for fid in assigned.uplight_ids)
