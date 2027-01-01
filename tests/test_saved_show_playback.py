import copy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from amadeus.audio import edits, song_preview
from amadeus.director import RuleDirector, direct
from amadeus.engine import Engine, motion
from amadeus.library import fixtures
from amadeus.rig.groups import head_groups, laser_list
from amadeus.rig.loader import load_rig
from amadeus.show import arc, playback, prefs, saved
from tests.synthetic import synthetic_analysis


def resolve_show(record, analysis, song, rig, application):
    return playback.resolve(record, analysis, song, rig, application, current_sections=record["sections"])


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    song.write_bytes(b"synthetic audio")
    analysis = synthetic_analysis()
    analysis.path = str(song)
    rig = load_rig(Path(__file__).parent / "sets" / "small.json")
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    plan = direct(analysis, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    sections = [{"start": d.start, "end": d.end, "name": d.section} for d in plan]
    settings = {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"}
    record = playback.prepare(analysis, song, rig, "test-v1", settings, sections, plan)
    return song, analysis, rig, record


def test_saved_show_roundtrip_matches_original_engine_and_dmx(prepared, tmp_path):
    song, analysis, rig, record = prepared
    track = edits.identify(song)
    database = tmp_path / "shows.db"
    stored = saved.save(track, "rig", "shared", record, None, database=database)
    loaded = saved.load(track, "rig", "shared", database=database)
    assert loaded == stored
    plan = resolve_show(loaded.data, analysis, song, rig, "test-v1")
    original = Engine(analysis, [playback.Decision(**d) for d in record["generated"]], rig)
    restored = Engine(analysis, plan, rig)
    assert original.program == restored.program == ""
    for t in (0.0, 3.0, 17.0, 65.0, analysis.duration - 0.1):
        before, after = original.render(t)[1], restored.render(t)[1]
        assert before == after
        assert original.dmx(before) == restored.dmx(after)


@pytest.mark.parametrize("version", [3, 4])
def test_older_saved_shows_without_zoom_keep_the_automatic_look(prepared, version):
    song, analysis, rig, record = prepared
    record["version"] = version
    for key in ("generated", "source_generated"):
        for decision in record[key]:
            decision.pop("zoom")
            if version < 4:
                decision.pop("role_looks")
    saved._validate(record)
    assert all(decision.zoom == "auto" for decision in resolve_show(record, analysis, song, rig, "test-v1"))


def test_saved_feedback_does_not_override_temporary_ambience(prepared):
    song, analysis, rig, record = prepared
    record["feedback"] = [{"phrase": 0, "values": {"head_light": "pulse"}}]
    normal = resolve_show(record, analysis, song, rig, "test-v1")
    assert normal[0].head_light == "pulse"
    ambient = playback.resolve(record, analysis, song, rig, "test-v1", current_sections=record["sections"],
                               settings={**record["settings"], "ambience": "on"})
    assert ambient[0].ambience and ambient[0].head_light != "pulse"


def test_shared_manual_choice_and_blank_are_distinct(prepared, monkeypatch):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"head_light": "off"}}]
    before = copy.deepcopy(record)
    fallback = playback._rules_fallback(analysis, song, rig, record["settings"])
    fallback[0].head_light = "pulse"
    monkeypatch.setattr(playback, "_rules_fallback", lambda *args: fallback)
    plan = resolve_show(record, analysis, song, rig, "test-v1")
    assert plan[0].head_light == "off"
    assert record == before
    record["edits"][0]["values"]["head_light"] = None
    blank = copy.deepcopy(record)
    plan = resolve_show(record, analysis, song, rig, "test-v1")
    assert plan[0].head_light == "pulse"
    assert plan[0].palette == before["generated"][0]["palette"]
    assert record == blank


def test_blank_shared_fields_use_offline_rules_with_temporary_settings(prepared, monkeypatch):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"head_light": None, "par_base": "off"}}]
    original = copy.deepcopy(record)
    target = {**record["settings"], "intensity": 5, "movement": "beat"}
    expected = playback._rules_fallback(analysis, song, rig, target)
    import socket

    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: pytest.fail("rules used the network"))
    plan = playback.resolve(record, analysis, song, rig, "test-v1",
                            current_sections=record["sections"], settings=target)
    assert plan[0].head_light == expected[0].head_light
    assert plan[0].par_base == "off"
    assert record == original


def test_rules_fallback_failure_is_reported_without_changing_draft(prepared, monkeypatch):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"head_light": None}}]
    original = copy.deepcopy(record)

    def fail(*args):
        raise ValueError("Rules director failed")

    monkeypatch.setattr(playback, "_rules_fallback", fail)
    with pytest.raises(ValueError, match="Rules director failed"):
        resolve_show(record, analysis, song, rig, "test-v1")
    assert record == original


def test_shared_manual_choice_reaches_output(prepared):
    song, analysis, rig, record = prepared
    before = Engine(analysis, resolve_show(record, analysis, song, rig, "test-v1"), rig)
    record["edits"] = [{"section": 0, "role": "shared", "values": {"par_base": "full", "par_accent": "none"}}]
    after = Engine(analysis, resolve_show(record, analysis, song, rig, "test-v1"), rig)
    assert any(before.dmx(before.render(t)[1]) != after.dmx(after.render(t)[1]) for t in (1.0, 3.0, 5.0, 8.0))


def test_temporary_settings_preserve_manual_choices_and_saved_show(prepared, tmp_path):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"head_light": "off"}}]
    track = edits.identify(song)
    database = tmp_path / "shows.db"
    stored = saved.save(track, "rig", "shared", record, None, database=database)
    original = resolve_show(record, analysis, song, rig, "test-v1")
    target = {"intensity": 5, "movement": "beat", "sequencing": "boost", "ambience": "off"}
    adapted = playback.resolve(record, analysis, song, rig, "test-v1",
                               current_sections=record["sections"], settings=target)
    expected = arc.shape_plan([playback.Decision(**d) for d in record["source_generated"]],
                              (2, 1, True, False, target["intensity"], prefs.key(target)))
    assert adapted[0].head_light == "off"
    assert adapted[1:] == expected[1:]
    assert adapted != original
    assert resolve_show(record, analysis, song, rig, "test-v1") == original
    assert saved.load(track, "rig", "shared", database=database) == stored
    assert saved.history(track, "rig", "shared", database=database) == []


def test_temporary_ambience_and_legacy_shows(prepared):
    song, analysis, rig, record = prepared
    target = {**record["settings"], "ambience": "on"}
    ambient = playback.resolve(record, analysis, song, rig, "test-v1",
                               current_sections=record["sections"], settings=target)
    assert all(decision.ambience for decision in ambient)
    assert not any(decision.ambience for decision in resolve_show(record, analysis, song, rig, "test-v1"))
    version_two = {key: copy.deepcopy(value) for key, value in record.items() if key != "source_settings"}
    version_two["version"] = 2
    assert resolve_show(version_two, analysis, song, rig, "test-v1") == resolve_show(
        record, analysis, song, rig, "test-v1"
    )
    legacy = {key: copy.deepcopy(value) for key, value in record.items()
              if key not in ("source_generated", "source_settings")}
    legacy["version"] = 1
    assert resolve_show(legacy, analysis, song, rig, "test-v1")
    with pytest.raises(playback.ShowNotPlayable, match="older show needs regeneration"):
        playback.resolve(legacy, analysis, song, rig, "test-v1",
                         current_sections=legacy["sections"], settings=target)


def test_temporary_ambience_does_not_silently_discard_manual_edits(prepared):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"head_light": "off"}}]
    original = copy.deepcopy(record)
    target = {**record["settings"], "ambience": "on"}
    ambient = playback.resolve(record, analysis, song, rig, "test-v1",
                               current_sections=record["sections"], settings=target)
    assert all(d.ambience for d in ambient)
    assert ambient[0].head_light == "off"
    engine = Engine(analysis, ambient, rig)
    for t in (3.0, 7.0, 10.0):
        states = engine.render(t)[1]
        assert all(states[head["id"]].dimmer == 0 for head in engine.heads)
    assert record == original
    assert resolve_show(record, analysis, song, rig, "test-v1")[0].head_light == "off"


def test_corrupt_source_decisions_cannot_change_temporary_playback(prepared):
    song, analysis, rig, record = prepared
    record["source_generated"][0]["palette"] = (
        "cool" if record["source_generated"][0]["palette"] != "cool" else "warm"
    )
    with pytest.raises(playback.ShowNotPlayable, match="no longer matches"):
        resolve_show(record, analysis, song, rig, "test-v1")


def test_merging_saved_sections_keeps_the_first_sections_manual_lighting(prepared):
    song, analysis, rig, record = prepared
    record["edits"] = [
        {"section": 0, "role": "shared", "values": {"palette": "warm", "head_light": "off"}},
        {"section": 1, "role": "shared", "values": {"palette": "cool"}},
    ]
    before = copy.deepcopy(record)
    sections = [{**record["sections"][0], "end": record["sections"][1]["end"]}, *record["sections"][2:]]
    for phrase in analysis.phrases[:2]:
        phrase.manual_section = sections[0]["name"]
    adapted = playback.adapt(record, analysis, song, rig, "test-v1", sections)
    assert adapted["edits"] == [{"section": 0, "role": "shared",
                                 "values": {"palette": "warm", "head_light": "off"}}]
    resolved = playback.resolve(adapted, analysis, song, rig, "test-v1", current_sections=sections)
    assert resolved[0].palette == resolved[1].palette == "warm"
    assert resolved[0].head_light == resolved[1].head_light == "off"
    assert record == before


def test_moving_a_boundary_keeps_the_right_sections_lighting(prepared):
    song, analysis, rig, record = prepared
    record["edits"] = [
        {"section": 0, "role": "shared", "values": {"palette": "warm"}},
        {"section": 1, "role": "shared", "values": {"palette": "cool"}},
    ]
    first, second = record["sections"][:2]
    boundary = first["end"] - 3
    analysis.phrases[0:1] = [
        replace(analysis.phrases[0], end=boundary, manual_section=first["name"]),
        replace(analysis.phrases[0], start=boundary, manual_section=second["name"]),
    ]
    analysis.phrases[2].manual_section = second["name"]
    sections = [{**first, "end": boundary}, {**second, "start": boundary}, *record["sections"][2:]]
    adapted = playback.adapt(record, analysis, song, rig, "test-v1", sections)
    assert [entry["values"]["palette"] for entry in adapted["edits"]] == ["warm", "cool"]
    resolved = playback.resolve(adapted, analysis, song, rig, "test-v1", current_sections=sections)
    assert resolved[0].palette == "warm"
    assert resolved[1].palette == resolved[2].palette == "cool"


def test_relabelled_merge_keeps_original_start_lighting_and_archives_both_choices(prepared, tmp_path):
    song, analysis, rig, record = prepared
    record["edits"] = [
        {"section": 0, "role": "shared", "values": {"palette": "warm", "head_light": "off"}},
        {"section": 1, "role": "shared", "values": {"palette": "cool"}},
    ]
    first, second = record["sections"][:2]
    assert first["name"] != second["name"]
    sections = [{**first, "end": second["end"], "name": second["name"]}, *record["sections"][2:]]
    for phrase in analysis.phrases[:2]:
        phrase.manual_section = second["name"]
    adapted = playback.adapt(record, analysis, song, rig, "test-v1", sections)
    assert adapted["edits"] == [record["edits"][0]]
    plan = playback.resolve(adapted, analysis, song, rig, "test-v1", current_sections=sections)
    assert plan[0].palette == plan[1].palette == "warm"
    assert plan[0].head_light == plan[1].head_light == "off"
    track, database = edits.identify(song), tmp_path / "shows.sqlite3"
    original = saved.save(track, "rig", "shared", record, None, database=database)
    saved.save(track, "rig", "shared", adapted, original.revision, database=database)
    assert saved.history(track, "rig", "shared", database=database) == [original]


@pytest.mark.parametrize("name", ["verse", "chorus", "groove"])
def test_reanalysis_or_reset_remapping_preserves_manual_lighting_by_time_not_old_section_name(prepared, name):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"palette": "warm", "head_light": "off"}}]
    before = copy.deepcopy(record)
    sections = copy.deepcopy(record["sections"])
    sections[0]["name"] = name
    analysis.phrases[0].manual_section = name
    adapted = playback.adapt(record, analysis, song, rig, "test-v1", sections)
    resolved = playback.resolve(adapted, analysis, song, rig, "test-v1", current_sections=sections)
    assert resolved[0].palette == "warm" and resolved[0].head_light == "off"
    assert adapted["edits"] == record["edits"]
    assert record == before


def test_editor_section_spanning_phrases_applies_to_each_phrase(prepared):
    song, analysis, rig, record = prepared
    for phrase in analysis.phrases[1:3]:
        phrase.manual_section = "chorus"
    section = edits.Section(analysis.phrases[1].start, analysis.phrases[2].end, "chorus")
    song_edits = edits.LoadedEdits(edits.SongEdits(analysis.duration, (section,)), "shared")
    rows = song_preview.section_rows(analysis, song_edits)
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in rows]
    plan = direct(analysis, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    record = playback.prepare(analysis, song, rig, "test-v1", record["settings"], sections, plan)
    section_index = next(i for i, row in enumerate(rows) if row["manual"] and row["name"] == "chorus")
    record["edits"] = [{"section": section_index, "role": "shared", "values": {"head_light": "off"}}]
    result = playback.resolve(record, analysis, song, rig, "test-v1", current_sections=sections)
    assert sections[0]["start"] == 0 and sections[-1]["end"] == analysis.duration
    assert result[1].head_light == result[2].head_light == "off"
    assert result[0].head_light == record["generated"][0]["head_light"]
    assert result[3].head_light == record["generated"][3]["head_light"]
    split = saved.resection(record, section_index, "split", analysis.phrases[2].start)
    with pytest.raises(playback.ShowNotPlayable, match="visible song form changed"):
        playback.resolve(record, analysis, song, rig, "test-v1", current_sections=split["sections"])
    split_plan = playback.resolve(split, analysis, song, rig, "test-v1", current_sections=split["sections"])
    assert split_plan[1].head_light == split_plan[2].head_light == "off"


def test_displayed_song_part_can_differ_from_lighting_decision(prepared):
    song, analysis, rig, record = prepared
    analysis.phrases[2].part = "chorus"
    rows = song_preview.section_rows(analysis)
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in rows]
    plan = direct(analysis, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    assert sections[2]["name"] == "chorus" and plan[2].section == "buildup"
    show = playback.prepare(analysis, song, rig, "test-v1", record["settings"], sections, plan)
    assert playback.resolve(show, analysis, song, rig, "test-v1", current_sections=sections)[2].section == "buildup"


def test_sections_that_split_a_phrase_require_review(prepared):
    song, analysis, rig, record = prepared
    first = record["sections"][0]
    midpoint = (first["start"] + first["end"]) / 2
    record["sections"][0:1] = [
        {**first, "end": midpoint},
        {**first, "start": midpoint},
    ]
    with pytest.raises(playback.ShowNotPlayable, match="splits an analysed phrase"):
        resolve_show(record, analysis, song, rig, "test-v1")


@pytest.mark.parametrize("edge", ("before_start", "after_end"))
def test_preview_clips_phrases_at_song_edges(prepared, edge):
    song, analysis, rig, record = prepared
    if edge == "before_start":
        analysis.phrases[0].start = -0.5
    else:
        analysis.phrases[-1].end = analysis.duration + 1
    rows = song_preview.section_rows(analysis)
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in rows]
    plan = direct(analysis, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    show = playback.prepare(analysis, song, rig, "test-v1", record["settings"], sections, plan)
    assert len(playback.resolve(show, analysis, song, rig, "test-v1", current_sections=sections)) == len(plan)


def test_section_name_must_match_the_displayed_form(prepared):
    song, analysis, rig, record = prepared
    record["sections"][0]["name"] = "chorus"
    with pytest.raises(playback.ShowNotPlayable, match="section name"):
        resolve_show(record, analysis, song, rig, "test-v1")


def test_room_dj_priority_and_safety_survive_resolution(prepared):
    song, analysis, rig, record = prepared
    rig["fixtures"][0]["dj_spot"] = True
    rig["fixtures"][2]["lighting_role"] = "room"
    rig["safety"]["master"] = 0.25
    record["provenance"] = playback.provenance(analysis, song, rig, "test-v1", record["settings"])
    plan = resolve_show(record, analysis, song, rig, "test-v1")
    engine = Engine(analysis, plan, rig, real_output=True)
    assert engine.dj_spots
    assert rig["fixtures"][0]["id"] not in {f["id"] for f in engine.rig["fixtures"]}
    assert rig["fixtures"][2]["id"] not in {f["id"] for f in engine.rig["fixtures"]}
    room_ids = {e["id"] for e in rig["elements"] if e["fixture"] == rig["fixtures"][2]["id"]}
    for t in (1.0, 5.0, 20.0, 60.0):
        states = engine.render(t)[1]
        assert all(states[eid].lit == 0 for eid in room_ids)
        assert all(states[e["id"]].dimmer <= 0.25 for e in engine.heads)
        assert engine.dmx(states)


def test_role_edits_are_never_silently_discarded(prepared):
    song, analysis, rig, record = prepared
    rig["fixtures"][0]["lighting_role"] = "secondary_mover"
    record["provenance"] = playback.provenance(analysis, song, rig, "test-v1", record["settings"])
    record["edits"] = [{"section": 0, "role": "secondary_mover", "values": {"enabled": False}}]
    before = copy.deepcopy(record)
    plan = resolve_show(record, analysis, song, rig, "test-v1")
    assert plan[0].role_looks["secondary_mover"]["enabled"] is False
    engine = Engine(analysis, plan, rig)
    ids = {e["id"] for e in rig["elements"] if e["fixture"] == rig["fixtures"][0]["id"]}
    assert all(engine.render(3)[1][eid].lit == 0 for eid in ids)
    assert record == before
    record["edits"][0]["role"] = "tertiary_mover"
    assert resolve_show(record, analysis, song, rig, "test-v1")


def test_blank_for_a_missing_fixture_family_is_not_required(prepared):
    song, analysis, rig, record = prepared
    record["edits"] = [{"section": 0, "role": "shared", "values": {"laser_look": None}}]
    assert resolve_show(record, analysis, song, rig, "test-v1")


def test_changed_fixture_definition_requires_review(prepared, monkeypatch):
    song, analysis, rig, record = prepared
    get = fixtures.get
    key = rig["fixtures"][0]["fixture"]
    changed = copy.deepcopy(get(key))
    changed["physical"]["lumens"] = 1
    monkeypatch.setattr(fixtures, "get", lambda fixture: changed if fixture == key else get(fixture))
    with pytest.raises(playback.ShowNotPlayable, match="rig changed"):
        resolve_show(record, analysis, song, rig, "test-v1")


@pytest.mark.parametrize("changed", ("analysis", "beatgrid", "rig", "application", "audio", "settings"))
def test_provenance_detects_changes(prepared, changed):
    song, analysis, rig, record = prepared
    app = "test-v1"
    if changed == "analysis":
        analysis.phrases[0].loudness_pct += 1
    elif changed == "beatgrid":
        analysis.beats[0] += 0.1
    elif changed == "rig":
        rig["fixtures"][0]["lighting_role"] = "room"
    elif changed == "application":
        app = "test-v2"
    elif changed == "audio":
        song.write_bytes(b"changed")
    else:
        record["settings"]["intensity"] = 5
    category = "analysis" if changed == "audio" else "saved settings" if changed == "settings" else changed
    with pytest.raises(playback.ShowNotPlayable, match=f"{category} changed"):
        resolve_show(record, analysis, song, rig, app)


def test_moved_song_and_nan_arrays_have_stable_snapshots(prepared):
    song, analysis, rig, record = prepared
    analysis.rms_db[0] = np.nan
    before = playback.provenance(analysis, song, rig, "test-v1", record["settings"])
    moved = song.with_name("moved.wav")
    song.rename(moved)
    analysis.path = str(moved)
    analysis.original_path = str(moved)
    assert playback.provenance(analysis, moved, rig, "test-v1", record["settings"]) == before


def test_recovered_untagged_show_resolves_after_song_move(prepared, tmp_path):
    song, analysis, rig, record = prepared
    content, location = edits._identity(song)
    original = edits.Track(song, content, location)
    db = tmp_path / "shows.db"
    saved.save(original, "rig", "copy", record, None, database=db)
    moved = song.with_name("relocated.wav")
    song.rename(moved)
    analysis.path = str(moved)
    content, location = edits._identity(moved)
    target = edits.Track(moved, content, location)
    choices = saved.location_shows(target, str(song), database=db)
    recovered = saved.recover_location(target, str(song), choices, database=db)["rig"]
    plan = resolve_show(recovered.data, analysis, moved, rig, "test-v1")
    engine = Engine(analysis, plan, rig)
    assert engine.dmx(engine.render(3.0)[1])


def test_copied_show_still_requires_matching_rig_provenance(prepared, tmp_path):
    song, analysis, rig, record = prepared
    track = edits.identify(song)
    db = tmp_path / "shows.db"
    source = saved.save(track, "old-rig", "shared", record, None, database=db)
    copied = saved.copy_for_rig(track, "old-rig", "new-rig", "shared", source, database=db)
    rig["safety"]["master"] = 0.1
    with pytest.raises(playback.ShowNotPlayable, match="rig changed"):
        resolve_show(copied.data, analysis, song, rig, "test-v1")
    assert saved.load(track, "new-rig", "shared", database=db) == copied


@pytest.mark.parametrize("change", (
    lambda r: r["generated"][0].update(head_light="not-real"),
    lambda r: r["generated"][0].update(head_light=[]),
    lambda r: r["generated"][0].update(pace=99),
    lambda r: r["generated"][0].update(sequence="4x2 onoff 1/8 all extra"),
    lambda r: r["generated"][0].update(source="timecode-from-cache"),
    lambda r: r["generated"][0].update(source="lightshow-rules"),
    lambda r: r["generated"][0].update(ambience=True),
    lambda r: r["sections"][0].update(end=r["sections"][0]["end"] - 0.1),
    lambda r: r.update(duration=r["duration"] + 1),
    lambda r: r.update(generated=[]),
))
def test_invalid_or_incompatible_show_never_resolves(prepared, change):
    song, analysis, rig, record = prepared
    change(record)
    with pytest.raises(playback.ShowNotPlayable):
        resolve_show(record, analysis, song, rig, "test-v1")


def test_missing_audio_is_explicit(prepared):
    song, analysis, rig, record = prepared
    song.unlink()
    with pytest.raises(playback.ShowNotPlayable, match="unavailable"):
        resolve_show(record, analysis, song, rig, "test-v1")
