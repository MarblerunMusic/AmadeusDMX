import copy
import json
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pytest

from amadeus.director import RuleDirector, direct, role_looks
from amadeus.engine import Engine, motion
from amadeus.rig.loader import load_rig_dict
from amadeus.show import arc, playback, saved
from tests.synthetic import synthetic_analysis


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    song = tmp_path / "song.wav"
    song.write_bytes(b"synthetic audio")
    a = synthetic_analysis()
    a.path = str(song)
    raw = json.loads(Path("tests\\sets\\showcase.json").read_text())
    assigned = {"aura1": "primary_mover", "aura2": "secondary_mover",
                "flat1": "primary_wash", "flat2": "tertiary_wash"}
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] in assigned]
    for f in raw["fixtures"]:
        f["lighting_role"] = assigned[f["id"]]
        f["group"] = "stage"
    rig = load_rig_dict(raw)
    plan = [replace(d, head_light="steady", par_base="full", par_accent="none",
                    dynamics="steady", movement="circle", grouping="unison")
            for d in direct(a, RuleDirector(), verbose=False)]
    settings = {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"}
    sections = [{"start": d.start, "end": d.end, "name": d.section} for d in plan]
    record = playback.prepare(a, song, rig, "test", settings, sections, plan)
    return song, a, rig, record


def resolved(prepared, record=None, settings=None):
    song, a, rig, original = prepared
    return playback.resolve(record or original, a, song, rig, "test",
                            current_sections=original["sections"], settings=settings)


def test_independent_looks_reach_output_and_leave_other_roles_unchanged(prepared):
    _, a, rig, record = prepared
    baseline = Engine(a, resolved(prepared), rig)
    record["edits"] = [
        {"section": 0, "role": "primary_wash", "values": {"palette": "warm", "par_base": "dim"}},
        {"section": 0, "role": "secondary_mover", "values": {"movement": "nod", "head_color": "accent"}},
    ]
    before = copy.deepcopy(record)
    chosen = Engine(a, resolved(prepared), rig)
    assert baseline.groups == chosen.groups
    assert baseline.hgroup == chosen.hgroup
    assert np.array_equal(baseline.goals["aura1"][0], chosen.goals["aura1"][0])
    assert not np.array_equal(baseline.goals["aura2"][1], chosen.goals["aura2"][1])
    differences = []
    for t in (2, 5, 8):
        old, new = baseline.render(t)[1], chosen.render(t)[1]
        assert new["aura1"] == old["aura1"]
        assert new["flat2"] == old["flat2"]
        differences.append(new["flat1"] != old["flat1"])
        assert baseline.dmx(old) != chosen.dmx(new)
    assert any(differences)
    assert record == before


def test_whole_role_off_survives_cues_and_only_affects_selected_section(prepared):
    _, a, rig, record = prepared
    record["edits"] = [
        {"section": 0, "role": "primary_mover", "values": {"enabled": False}},
        {"section": 0, "role": "primary_wash", "values": {"enabled": False}},
    ]
    chosen = Engine(a, resolved(prepared), rig)
    for t in (2, 5, 8):
        for eid in ("aura1", "flat1"):
            state = chosen.render(t)[1][eid]
            assert state.dimmer == state.white == state.strobe_hz == 0
    assert chosen.render(chosen.plan[1].start + 2)[1]["flat1"].lit > 0
    chosen.rig["safety"]["master"] = 0
    assert all(state.lit == 0 for state in chosen.render(5)[1].values())


def test_temporary_ambience_retains_role_off_and_restores_the_manual_show_without_writing(prepared):
    _, a, rig, record = prepared
    record["edits"] = [
        {"section": 0, "role": "primary_mover", "values": {"enabled": False}},
        {"section": 0, "role": "primary_wash", "values": {"enabled": False}},
        {"section": 0, "role": "shared", "values": {"palette": "cool"}},
    ]
    before = copy.deepcopy(record)
    regular = resolved(prepared)
    temporary = resolved(prepared, settings={**record["settings"], "ambience": "on"})
    chosen = Engine(a, temporary, rig)
    assert temporary[0].palette == "cool"
    for t in (2, 5, 8):
        states = chosen.render(t)[1]
        assert all(states[eid].lit == states[eid].strobe_hz == 0 for eid in ("aura1", "flat1"))
    assert chosen.render(temporary[1].start + 2)[1]["flat1"].lit > 0
    assert resolved(prepared) == regular
    rig["safety"]["master"] = 0
    assert all(state.lit == 0 for state in chosen.render(5)[1].values())
    assert record == before


def test_role_generated_inherited_blank_and_manual_values_are_distinct(prepared, monkeypatch):
    _, _, _, record = prepared
    record["source_generated"][0]["role_looks"] = {"primary_wash": {"palette": "warm"}}
    record["generated"][0]["role_looks"] = {"primary_wash": {"palette": "warm"}}
    assert resolved(prepared)[0].role_looks["primary_wash"]["palette"] == "warm"
    record["edits"] = [{"section": 0, "role": "primary_wash", "values": {"palette": "inherit"}}]
    assert "palette" not in resolved(prepared)[0].role_looks["primary_wash"]
    fallback = resolved(prepared)
    fallback[0].role_looks = {"primary_wash": {"palette": "neon"}}
    monkeypatch.setattr(playback, "_rules_fallback", lambda *args: fallback)
    record["edits"][0]["values"]["palette"] = None
    assert resolved(prepared)[0].role_looks["primary_wash"]["palette"] == "neon"
    assert record["edits"][0]["values"]["palette"] is None
    record["edits"][0]["values"]["palette"] = "cool"
    target = {**record["settings"], "intensity": 5, "movement": "beat"}
    assert resolved(prepared, settings=target)[0].role_looks["primary_wash"]["palette"] == "cool"


@pytest.mark.parametrize("version", (1, 2, 3))
def test_old_saved_shows_keep_exact_output_without_role_fields(prepared, version):
    _, a, rig, record = prepared
    old = copy.deepcopy(record)
    old["version"] = version
    if version < 3:
        old.pop("source_settings")
    if version < 2:
        old.pop("source_generated")
    for key in ("generated", "source_generated"):
        for d in old.get(key, []):
            d.pop("role_looks")
    current, legacy = resolved(prepared), resolved(prepared, old)
    assert current == legacy
    now, before = Engine(a, current, rig), Engine(a, legacy, rig)
    assert now.dmx(now.render(5)[1]) == before.dmx(before.render(5)[1])
    saved._validate(old)


def test_role_shaping_uses_existing_preferences_and_does_not_mutate_source(prepared):
    plan = resolved(prepared)
    plan[0].role_looks = {"secondary_mover": {"movement": "bounce", "move_clock": "beat", "intensity": 3}}
    before = copy.deepcopy(plan)
    from amadeus.show import prefs

    shape = (0, 1, True, False, 1, prefs.key({"movement": "flowing", "sequencing": "auto", "ambience": "off"}))
    shaped = arc.shape_plan(plan, shape)
    expected = arc.shape_plan([role_looks.effective(d, "secondary_mover") for d in plan], shape)
    assert shaped[0].role_looks["secondary_mover"] == {
        name: getattr(expected[0], name) for name in plan[0].role_looks["secondary_mover"]
    }
    assert plan == before


def test_arc_holding_cannot_make_role_off_stick_to_other_sections(prepared):
    plan = resolved(prepared)
    plan[0].role_looks = {"primary_wash": {"enabled": False}, "primary_mover": {"head_light": "off"}}
    plan[2].role_looks = {"primary_wash": {"enabled": False}, "primary_mover": {"head_light": "off"}}
    before = copy.deepcopy(plan)
    shaped = arc.shape_plan(plan, (2, 4, False, False, 2))
    assert shaped[0].role_looks["primary_wash"]["enabled"] is False
    assert shaped[1].role_looks["primary_wash"]["enabled"] is True
    assert shaped[2].role_looks["primary_wash"]["enabled"] is False
    assert shaped[1].role_looks["primary_mover"]["head_light"] == plan[1].head_light
    assert shaped[2].role_looks["primary_mover"]["head_light"] == "off"
    assert plan == before


def test_independent_looks_preserve_strobe_free_and_group_safety(prepared):
    from amadeus.rig.group_settings import light_groups

    _, a, rig, record = prepared
    rig["safety"].update(strobe_free=True, master=.4)
    rig["groups"] = {group["name"]: {"max": .1} for group in light_groups(rig)}
    plan = [replace(playback.Decision(**d), role_looks={
        "primary_mover": {"head_light": "strobe", "intensity": 3},
        "primary_wash": {"par_accent": "pulse", "trigger": "kick"},
    }) for d in record["generated"]]
    engine = Engine(a, plan, rig, real_output=True)
    for t in (2, 5, 18, 48, 65, 105):
        states = engine.render(t)[1]
        assert all(state.strobe_hz == 0 for state in states.values())
        assert all(state.dimmer <= .1 + 1e-9 and state.white <= .1 + 1e-9 for state in states.values())
        assert engine.dmx(states)


def test_role_capabilities_rules_and_model_answers_are_connected(prepared, tmp_path, monkeypatch):
    _, a, rig, _ = prepared
    described = role_looks.describe(rig)
    assert "primary_mover" in described and "primary_wash" in described
    assert "movement" not in described["primary_wash"]
    rule = RuleDirector()
    rule.role_fields = described
    d = rule.decide(a, 0, [])
    assert d.role_looks["primary_wash"]["enabled"] is True
    from amadeus.director.llm import OpenAIDirector

    monkeypatch.setattr("amadeus.aikey.missing", lambda: True)
    model = OpenAIDirector(tmp_path / "answers.json", role_fields=described)
    answers = {
        "secondary_mover__movement": {"type": "choice", "choice": "nod", "confidence": .9},
        "primary_wash__palette": {"type": "choice", "choice": "warm", "confidence": .8},
        "tertiary_wash__enabled": {"type": "choice", "choice": "false", "confidence": .9},
    }
    monkeypatch.setattr(model, "_ask", lambda prompt: answers)
    selected = model.decide(a, 0, [])
    assert selected.role_looks["secondary_mover"]["movement"] == "nod"
    assert selected.role_looks["primary_wash"]["palette"] == "warm"
    assert selected.role_looks["tertiary_wash"]["enabled"] is False
    assert "primary_wash__palette" in selected.confidence
    role_looks.validate(asdict(selected)["role_looks"])


def test_role_clock_is_independent_and_changes_actual_motor_targets(prepared):
    _, a, rig, record = prepared
    shared = [replace(playback.Decision(**d), move_clock="flow", intensity=1) for d in record["generated"]]
    baseline = Engine(a, shared, rig)
    plan = [replace(d, role_looks={"secondary_mover": {"move_clock": "flow_fast"}}) for d in shared]
    chosen = Engine(a, plan, rig)
    times = np.arange(1., 12., .1)
    assert np.allclose(chosen._flow_pos_v(times, "secondary_mover"), 2 * chosen._flow_pos_v(times))
    assert any(not np.array_equal(before, after)
               for before, after in zip(baseline.goals["aura2"], chosen.goals["aura2"], strict=True))
    assert np.array_equal(baseline.goals["aura1"][0], chosen.goals["aura1"][0])


@pytest.mark.parametrize("trigger", ("cumbia", "afro", "log", "drums", "dubstep", "dembow"))
def test_role_only_trigger_initializes_its_instrument_data(prepared, trigger):
    _, a, rig, record = prepared
    original = [replace(playback.Decision(**d), trigger="kick") for d in record["generated"]]
    plan = [replace(d, role_looks={"primary_wash": {"trigger": trigger}}) for d in original]
    engine = Engine(a, plan, rig)
    if trigger in ("afro", "log"):
        assert trigger in engine.afro_voices
    assert engine.dmx(engine.render(5)[1])


def test_spot_role_colour_off_and_dj_priority_reach_output(prepared):
    _, a, rig, record = prepared
    for f in rig["fixtures"]:
        f["lighting_role"] = "primary_spot"
    rig["fixtures"][-1]["dj_spot"] = True
    original = [playback.Decision(**d) for d in record["generated"]]
    baseline = Engine(a, original, rig)
    plan = [replace(d, role_looks={"primary_spot": {"palette": "warm", "head_color": "base"}}) for d in original]
    chosen = Engine(a, plan, rig)
    old, new = baseline.render(5)[1], chosen.render(5)[1]
    assert (old["flat1"].r, old["flat1"].g, old["flat1"].b) != (new["flat1"].r, new["flat1"].g, new["flat1"].b)
    assert new["flat1"].dimmer <= .7 * rig["safety"]["master"]
    assert np.array_equal(baseline.goals["aura1"][0], chosen.goals["aura1"][0])
    assert new["flat2"] == old["flat2"]
    off = Engine(a, [replace(d, role_looks={"primary_spot": {"enabled": False}}) for d in original], rig)
    assert off.render(5)[1]["flat1"].lit == 0
    dj = off.render(5)[1]["flat2"]
    assert dj.lit > 0
    assert (dj.r, dj.g, dj.b, dj.pan, dj.tilt) == (
        old["flat2"].r, old["flat2"].g, old["flat2"].b, old["flat2"].pan, old["flat2"].tilt
    )
    assert "movement" not in role_looks.describe(rig)["primary_spot"]


def test_same_role_across_groups_preserves_each_groups_ceiling(prepared):
    _, a, rig, record = prepared
    for f in rig["fixtures"]:
        if f["id"].startswith("flat"):
            f["lighting_role"] = "primary_wash"
            f["group"] = f["id"]
    rig["groups"] = {"flat1": {"max": .15}, "flat2": {"max": .25}}
    plan = [replace(playback.Decision(**d), role_looks={"primary_wash": {"palette": "warm"}})
            for d in record["generated"]]
    engine = Engine(a, plan, rig, real_output=True)
    states = engine.render(5)[1]
    assert 0 < states["flat1"].dimmer <= .15
    assert 0 < states["flat2"].dimmer <= .25
    assert (states["flat1"].r, states["flat1"].g, states["flat1"].b) == (
        states["flat2"].r, states["flat2"].g, states["flat2"].b
    )
    assert any(any(buffer) for buffer in engine.dmx(states).values())


@pytest.mark.parametrize("effect", ("", "sequence", "stars"))
def test_role_scene_renders_heads_once_and_matches_full_rig_reference(prepared, monkeypatch, effect):
    _, a, _, record = prepared
    raw = json.loads(Path("tests\\sets\\showcase.json").read_text())
    for i, fixture in enumerate(raw["fixtures"]):
        fixture["lighting_role"] = role_looks.ROLES[i % len(role_looks.ROLES)]
    rig = load_rig_dict(raw)
    described = role_looks.describe(rig)
    plan = [replace(playback.Decision(**d), role_looks={
        role: {"palette": ("warm", "cool", "neon")[i % 3], "intensity": i % 4}
        for i, role in enumerate(described)
    }, sequence="4x1 colour 1/8 all" if effect == "sequence" else "",
        special="stars" if effect == "stars" else "off") for d in record["generated"]]
    engine, reference = Engine(a, plan, rig), Engine(a, plan, rig)
    head_zooms = []
    original_zoom = engine._head_zoom

    def zoom(d, eid, *args):
        head_zooms.append(eid)
        return original_zoom(d, eid, *args)

    monkeypatch.setattr(engine, "_head_zoom", zoom)
    for t in (2, 5, 18, 35, 48, 65, 105):
        d = engine.decision_at(t)[1]
        expected = reference._scene_shared(d, t)
        for role in d.role_looks:
            chosen = reference._scene_shared(role_looks.effective(d, role), t)
            expected.update({eid: chosen[eid] for eid in reference.look_role_ids.get(role, ())})
        head_zooms.clear()
        actual = engine._scene(d, t)
        assert actual == expected
        assert len(head_zooms) == len(set(head_zooms)) == len(engine.heads)
        assert engine.dmx(actual) == reference.dmx(expected)
