"""Head groups (amadeus/rig/groups.py): rows on the trusses stay whole, towers are real towers."""

import json
from pathlib import Path

import pytest

from amadeus.rig import trusses as T
from amadeus.rig.groups import director_groups, director_other_groups, director_signature, head_groups, signature
from amadeus.rig.loader import load_rig_dict

W = 6.0
HEAD = "claypaky/sharpy"


def head(k: int, **place) -> dict:
    return {"id": f"h{k}", "fixture": HEAD, "universe": 1, "address": 1 + 20 * k, **place}


def bridge(tid: str, x: float, y: float = -1.4, rot: float = 0.0) -> dict:
    return {"id": tid, "type": "bridge", "length_m": 3.0, "x_m": x, "y_m": y, "z_m": 3.0, "rot_deg": rot}


def studio(rot: float = 0.0) -> dict:
    """Two light stands end to end over the DJ, four heads under each, with heads on the floor and on two totems
    right under them: the layout of the studio where the truss heads were cut up into towers."""
    left, right = bridge("left", 1.5, rot=-rot), bridge("right", 4.5, rot=rot)
    totems = [{"id": f"totem{i}", "type": "quatro", "vertical": True, "length_m": 1.5, "x_m": x, "y_m": -1.7,
               "z_m": 0.75} for i, x in ((1, 1.5), (2, 4.5))]  # fmt: skip
    fixtures, k = [], 0
    for t in (left, right):
        for u in (-1.0, -0.4, 0.4, 1.0):
            fixtures.append(T.place(head(k), t, u, W, "under"))
            k += 1
    for t in totems:
        fixtures.append(T.place(head(k), t, 1.5, W, "top"))
        k += 1
    for x in (0.15, 0.3, 0.7, 0.85):  # on the floor under the truss heads
        fixtures.append(head(k, x=x, y_m=-1.3, z_m=0.25, mount="floor"))
        k += 1
    return {"stage": {"width_m": W, "ceiling_m": 4.0}, "trusses": [left, right, *totems], "fixtures": fixtures}


def groups_of(rig: dict) -> dict[str, list[str]]:
    return {g["name"]: g["ids"] for g in head_groups(load_rig_dict(rig))}


def test_heads_on_two_trusses_end_to_end_are_one_row_not_towers_with_the_floor():
    g = groups_of(studio())
    assert not any(n.startswith("tower") for n in g), g
    overhead = [ids for ids in g.values() if set(ids) & {f"h{k}" for k in range(8)}]
    assert overhead == [[f"h{k}" for k in range(8)]]  # one line, left to right
    assert sorted(len(ids) for ids in g.values()) == [2, 4, 8]  # the totems a pair, the floor a row


def test_director_context_keeps_fixture_roles_inside_physical_groups(monkeypatch, tmp_path):
    from amadeus.director import astra
    from amadeus.director.prompt import build_prompt, questions_for
    from tests.synthetic import synthetic_analysis

    fixtures = [
        head(0, x=0.1, group="front", lighting_role="primary_mover"),
        head(1, x=0.4, group="front", lighting_role="secondary_mover"),
        head(2, x=0.8, group="back", lighting_role="primary_mover"),
        head(3, x=0.9, group="back"),
    ]
    rig = load_rig_dict({"stage": {"width_m": W}, "fixtures": fixtures})
    groups = director_groups(rig)
    front = next(g for g in groups if g["name"] == "front")
    assert [m["id"] for m in front["members"]] == ["h0", "h1"]
    assert [m["role"] for m in front["members"]] == ["primary_mover", "secondary_mover"]
    assert front["members"][0]["position"][0] == 0.6
    for prompt in (
        build_prompt(synthetic_analysis(), 0, [], groups),
        astra.fixed(questions_for(groups), groups),
        astra.fixed(questions_for(groups), groups, film=True),
    ):
        assert "h0: primary_mover" in prompt
        assert "h1: secondary_mover" in prompt
        assert "h3: default" in prompt
        assert "physical" in prompt and "position (x, y, z)" in prompt
        assert "secondary_mover: supporting motion" in prompt
        assert "primary_mover: prominent motion" in prompt
    original_key = signature(groups)
    monkeypatch.setattr(astra.astra, "sound_key", lambda _: "same-song")
    for film in (False, True):
        assert astra.AstraDirector(groups=groups, film=film).cache_file(tmp_path / "song.wav") != (
            astra.AstraDirector(groups=[], film=film).cache_file(tmp_path / "song.wav")
        )
    fixtures[1]["lighting_role"] = "tertiary_mover"
    changed_role = director_groups(load_rig_dict({"stage": {"width_m": W}, "fixtures": fixtures}))
    assert signature(changed_role) != original_key
    fixtures[1]["x"] = 0.5
    changed_position = director_groups(load_rig_dict({"stage": {"width_m": W}, "fixtures": fixtures}))
    assert signature(changed_position) != signature(changed_role)


def test_single_group_roles_reach_directors_without_changing_unassigned_rigs():
    from amadeus.director import astra
    from amadeus.director.prompt import build_prompt, questions_for
    from tests.synthetic import synthetic_analysis

    fixtures = [head(0, x=0.2), head(1, x=0.8)]
    raw = {"stage": {"width_m": W}, "fixtures": fixtures}
    rig = load_rig_dict(raw)
    assert director_groups(rig) == head_groups(rig)
    assert signature(director_groups(rig)) is None
    fixtures[1]["lighting_role"] = "secondary_mover"
    groups = director_groups(load_rig_dict(raw))
    assert "h1: secondary_mover" in build_prompt(synthetic_analysis(), 0, [], groups)
    assert "h1: secondary_mover" in astra.fixed(questions_for(groups), groups)
    assert signature(groups) is not None


def test_director_sees_effective_mover_settings_and_replans_when_they_change(monkeypatch, tmp_path):
    from amadeus.director import astra
    from amadeus.director.prompt import build_prompt, questions_for
    from tests.synthetic import synthetic_analysis

    raw = {
        "stage": {"width_m": W},
        "fixtures": [head(0, x=0.2, lighting_role="secondary_mover")],
        "mover_roles": {"secondary_mover": {"range": 0.4, "speed": 0.8, "phase": 2, "style": "mirror"}},
    }
    groups = director_groups(load_rig_dict(raw))
    for prompt in (
        build_prompt(synthetic_analysis(), 0, [], groups),
        astra.fixed(questions_for(groups), groups),
        astra.fixed(questions_for(groups), groups, film=True),
    ):
        assert "secondary_mover movement settings: range 0.4x, speed 0.8x, phase 2.0 beats, style mirror" in prompt
    original = signature(groups)
    monkeypatch.setattr(astra.astra, "sound_key", lambda _: "same-song")
    keys = [astra.AstraDirector(groups=groups, film=film).cache_file(tmp_path / "song.wav") for film in (False, True)]
    raw["mover_roles"]["secondary_mover"]["speed"] = 1.2
    updated = director_groups(load_rig_dict(raw))
    assert signature(updated) != original
    for film, key in zip((False, True), keys, strict=True):
        assert astra.AstraDirector(groups=updated, film=film).cache_file(tmp_path / "song.wav") != key
    raw["mover_roles"]["primary_mover"] = {"speed": 1.5}
    assert signature(director_groups(load_rig_dict(raw))) == signature(updated)


def _mixed_rig():
    raw = json.loads((Path(__file__).parent / "sets" / "showcase.json").read_text(encoding="utf-8"))
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] in {"sharpy1", "flat1", "strobe1", "spotL1"}]
    for f in raw["fixtures"]:
        f["group"] = "front"
    return raw


def test_director_context_identifies_fixture_parts():
    from amadeus.rig.groups import describe, describe_other_groups

    raw = _mixed_rig()
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] in {"sharpy1", "flat1"}]
    for fixture in raw["fixtures"]:
        fixture["id"] = "gig/" + fixture["id"]
        fixture.update(part_of="gig", part_at_m=0.1, lighting_role="secondary_wash")
    rig = load_rig_dict(raw)
    groups = director_groups(rig)
    text = describe(groups) + describe_other_groups(director_other_groups(rig, groups))
    assert "gig/sharpy1: secondary_wash, part of gig" in text
    assert "gig/flat1: secondary_wash, par, part of gig" in text


def test_director_context_includes_lasers_but_not_unmounted_fixtures():
    raw = json.loads((Path(__file__).parent / "sets" / "laser-zones.json").read_text(encoding="utf-8"))
    raw["fixtures"] = [f for f in raw["fixtures"] if f["fixture"].startswith("laserworld/")][:2]
    raw["fixtures"][0]["lighting_role"] = "laser"
    raw["fixtures"][1]["_unplaced"] = True
    wash = next(f for f in _mixed_rig()["fixtures"] if f["id"] == "flat1")
    wash["lighting_role"] = "primary_wash"
    raw["fixtures"].append(wash)
    rig = load_rig_dict(raw, keep_unplaced=True)
    others = director_other_groups(rig, director_groups(rig))
    members = [(m["id"], m["role"], m["kind"]) for group in others for m in group["members"]]
    assert (raw["fixtures"][0]["id"], "default", "laser") in members
    assert not any(m[0] == raw["fixtures"][1]["id"] for m in members)


@pytest.mark.parametrize("role", ("default", "effect", "laser", "strobe", "blinder"))
def test_organizational_roles_do_not_change_director_context(role):
    raw = _mixed_rig()
    rig = load_rig_dict(raw)
    baseline = director_groups(rig)
    key = director_signature(baseline, director_other_groups(rig, baseline))
    for fixture in raw["fixtures"]:
        fixture["lighting_role"] = role
    labeled = load_rig_dict(raw)
    groups = director_groups(labeled)
    assert groups == baseline
    assert director_other_groups(labeled, groups) == []
    assert director_signature(groups, director_other_groups(labeled, groups)) == key
    raw["fixtures"][0]["lighting_role"] = "secondary_mover"
    mixed = load_rig_dict(raw)
    mixed_heads = director_groups(mixed)
    mixed_other = director_other_groups(mixed, mixed_heads)
    mixed_key = director_signature(mixed_heads, mixed_other)
    for fixture in raw["fixtures"][1:]:
        fixture.pop("lighting_role", None)
    plain = load_rig_dict(raw)
    plain_heads = director_groups(plain)
    assert mixed_heads == plain_heads
    assert mixed_other == director_other_groups(plain, plain_heads)
    assert mixed_key == director_signature(plain_heads, director_other_groups(plain, plain_heads))


def test_director_context_includes_other_families_in_their_physical_group(monkeypatch, tmp_path):
    from amadeus.director import astra
    from amadeus.director.prompt import build_prompt, questions_for
    from tests.synthetic import synthetic_analysis

    raw = _mixed_rig()
    fixtures = {f["id"]: f for f in raw["fixtures"]}
    rig = load_rig_dict(raw)
    assert director_other_groups(rig, director_groups(rig)) == []
    fixtures["flat1"]["lighting_role"] = "secondary_wash"
    fixtures["strobe1"]["lighting_role"] = "strobe"
    fixtures["spotL1"]["dj_spot"] = True
    rig = load_rig_dict(raw)
    groups = director_groups(rig)
    others = director_other_groups(rig, groups)
    assert [g["name"] for g in groups] == ["front"]
    assert [g["name"] for g in others] == ["front"]
    members = {m["id"]: m for m in others[0]["members"]}
    assert set(members) == {"flat1", "strobe1", "spotL1"}
    assert members["flat1"]["role"] == "secondary_wash"
    assert members["strobe1"]["role"] == "default"
    assert members["spotL1"]["dj_spot"]
    assert groups[0]["members"][0]["role"] == "default"
    prompts = (
        build_prompt(synthetic_analysis(), 0, [], groups, other_groups=others),
        astra.fixed(questions_for(groups), groups, other_groups=others),
        astra.fixed(questions_for(groups), groups, film=True, other_groups=others),
    )
    for prompt in prompts:
        assert "flat1: secondary_wash" in prompt
        assert "strobe1: default" in prompt
        assert "spotL1: default, moving_head, DJ spot" in prompt
        assert "sharpy1: default" in prompt
        assert "- front:" in prompt

    monkeypatch.setattr(astra.astra, "sound_key", lambda _: "same-song")
    original = director_signature(groups, others)
    for film in (False, True):
        assert astra.AstraDirector(groups=groups, other_groups=others, film=film).cache_file(tmp_path / "song.wav") != (
            astra.AstraDirector(groups=groups, film=film).cache_file(tmp_path / "song.wav")
        )
    fixtures["flat1"]["lighting_role"] = "tertiary_wash"
    changed = load_rig_dict(raw)
    changed_heads = director_groups(changed)
    changed_key = director_signature(changed_heads, director_other_groups(changed, changed_heads))
    assert changed_key != original
    fixtures["flat1"]["x"] += 0.1
    moved = load_rig_dict(raw)
    moved_heads = director_groups(moved)
    assert director_signature(moved_heads, director_other_groups(moved, moved_heads)) != changed_key


@pytest.mark.parametrize("director", ["openai", "ollama"])
def test_other_roles_reach_ai_planning_without_moving_heads(monkeypatch, tmp_path, director):
    import soundfile as sf

    from amadeus import aikey, pipeline
    from amadeus.audio import vdj_grid
    from amadeus.director.llm import OllamaDirector, OpenAIDirector
    from tests.synthetic import synthetic_analysis

    raw = _mixed_rig()
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] == "flat1"]
    raw["fixtures"][0]["lighting_role"] = "primary_wash"
    sent = []
    monkeypatch.setattr(pipeline, "CACHE", tmp_path)
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: False)
    monkeypatch.setattr(aikey, "missing", lambda: True)
    monkeypatch.setattr(OpenAIDirector, "_ask", lambda self, prompt: sent.append(prompt) or {})
    monkeypatch.setattr(OllamaDirector, "_ask", lambda self, prompt: sent.append(prompt) or {})
    song = tmp_path / "song.wav"
    sf.write(song, [0.0] * 100, 8000)
    rig = load_rig_dict(raw)
    pipeline.get_plan(song, director, False, rig=rig, analysis=synthetic_analysis())
    assert sent and all("flat1: primary_wash" in prompt for prompt in sent)
    first_count = len(sent)
    raw["fixtures"][0]["lighting_role"] = "secondary_wash"
    pipeline.get_plan(song, director, False, rig=load_rig_dict(raw), analysis=synthetic_analysis())
    assert len(sent) > first_count
    assert all("flat1: secondary_wash" in prompt for prompt in sent[first_count:])


@pytest.mark.parametrize("film", [False, True])
def test_other_roles_reach_astra_through_pipeline_and_reuse_only_matching_answers(monkeypatch, tmp_path, film):
    import soundfile as sf

    from amadeus import aikey, pipeline
    from amadeus.audio import vdj_grid
    from amadeus.director import astra
    from tests.synthetic import synthetic_analysis

    raw = _mixed_rig()
    raw["fixtures"] = [f for f in raw["fixtures"] if f["id"] == "flat1"]
    raw["fixtures"][0]["lighting_role"] = "primary_wash"
    song = tmp_path / "song.wav"
    sf.write(song, [0.0] * 100, 8000)
    a = synthetic_analysis()
    a.path = str(song)
    a.genre = "cinematic" if film else "house"
    sent = []
    monkeypatch.setattr(pipeline, "CACHE", tmp_path)
    monkeypatch.setattr(astra, "CACHE", tmp_path / "astra")
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: False)
    monkeypatch.setattr(aikey, "missing", lambda: False)
    monkeypatch.setattr(aikey, "may_ask", lambda: True)
    monkeypatch.setattr(aikey, "answered", lambda: None)
    monkeypatch.setattr(astra.astra, "sound_key", lambda _: "same-song")
    monkeypatch.setattr(
        astra.astra, "ask_whole",
        lambda path, fixed, *args, **kwargs: sent.append(fixed) or {"idea": {}, "looks": [], "blocks": []},
    )
    rig = load_rig_dict(raw)
    pipeline.get_plan(song, "astra", False, rig=rig, analysis=a, listen=True)
    pipeline.get_plan(song, "astra", False, rig=rig, analysis=a, listen=True)
    assert len(sent) == 1 and "flat1: primary_wash" in sent[0]
    raw["fixtures"][0]["lighting_role"] = "secondary_wash"
    pipeline.get_plan(song, "astra", False, rig=load_rig_dict(raw), analysis=a, listen=True)
    assert len(sent) == 2 and "flat1: secondary_wash" in sent[1]


def test_a_v_of_trusses_is_one_row():
    g = groups_of(studio(rot=20.0))
    assert sum(1 for ids in g.values() if set(ids) & {f"h{k}" for k in range(8)}) == 1


def test_rows_close_in_depth_join_and_rows_apart_stay_apart():
    near = [head(k, x=0.1 + 0.2 * k, y_m=-5.5 - 0.25 * (k % 2), z_m=0.6, mount="floor") for k in range(4)]
    assert len(groups_of({"stage": {"width_m": W}, "fixtures": near})) == 1
    apart = [head(k, x=0.1 + 0.2 * k, y_m=-0.5 - 0.6 * (k % 2), z_m=0.3, mount="floor") for k in range(4)]
    assert len(groups_of({"stage": {"width_m": W}, "fixtures": apart})) == 2


def test_a_real_tower_is_still_a_column():
    tower = {"id": "t", "type": "quatro", "vertical": True, "length_m": 4.0, "x_m": 0.5, "y_m": -1.0, "z_m": 2.0}
    fixtures = [T.place(head(k), tower, p, W, "front") for k, p in enumerate((0.8, 2.0, 3.2))]
    g = head_groups(load_rig_dict({"stage": {"width_m": W}, "trusses": [tower], "fixtures": fixtures}))
    assert [x["kind"] for x in g] == ["column"]


def test_a_totem_with_floor_heads_at_its_foot_is_no_tower_on_either_side():
    # the studio: one head up each totem, floor heads round its foot, standing a little nearer it on the right; that
    # right side was called a tower (and played a part the left didn't have)
    totems = [{"id": f"totem{i}", "type": "quatro", "vertical": True, "length_m": 1.5, "x_m": x, "y_m": -0.85,
               "z_m": 0.75} for i, x in ((1, 1.5), (2, 4.5))]  # fmt: skip
    fixtures = [T.place(head(0), totems[0], 1.5, W, "top"), T.place(head(1), totems[1], 1.5, W, "top")]
    fixtures += [
        head(2, x=0.22, y_m=-1.5, z_m=0.25, mount="floor"),
        head(3, x=0.29, y_m=-1.76, z_m=0.25, mount="floor"),
    ]
    fixtures += [head(4, x=0.70, y_m=-1.3, z_m=0.25, mount="floor"), head(5, x=0.76, y_m=-1.3, z_m=0.25, mount="floor")]
    g = head_groups(load_rig_dict({"stage": {"width_m": W}, "trusses": totems, "fixtures": fixtures}))
    assert all(x["kind"] == "row" for x in g), g
    assert sorted(len(x["ids"]) for x in g) == [2, 4]  # the totem heads a pair, the floor a row


def test_the_cells_of_one_motor_follow_their_middle_cell():
    from amadeus.engine.motion import MotionMixin

    units = {
        "l": (0.11, 0.17, 0.22),  # three heads on one yoke, stage left …
        "r": (0.78, 0.83, 0.89),  # … and its mirror twin on the right
        "b": (0.10, 0.15, 0.20, 0.25),  # a bar of four on the left: the middle cell nearer the centre
    }

    class Unit:
        heads = [{"id": f"{u}.{c}", "x": x} for u, xs in units.items() for c, x in enumerate(xs)]

        def _motor_owner(self, j):
            return self.heads[j]["id"].split(".")[0]

    lead = {o: Unit.heads[j]["id"] for o, j in MotionMixin._motor_leaders(Unit()).items()}
    assert lead == {"l": "l.1", "r": "r.1", "b": "b.2"}  # was the first cell: the outer end left, the inner right
