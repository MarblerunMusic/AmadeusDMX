"""User-made shows remain separate from disposable plans and preserve earlier work."""

import copy
import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest

from amadeus.audio import edits
from amadeus.director.decision import Decision
from amadeus.rig.store import Selection
from amadeus.show import saved


@pytest.fixture
def track(tmp_path):
    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    content, location = edits._identity(song)
    return edits.Track(song, content, location)


@pytest.fixture
def show():
    decision = Decision(
        phrase=0, start=0, end=10, section="intro", palette="warm", par_base="dim", par_accent="none",
        trigger="kick", head_light="steady", movement="sweep", formation="mirror", aim="stage",
        head_color="base", dynamics="steady", beam_fx="open", gobo_style="dots", intensity=1, source="rules",
    )
    return {
        "version": 1,
        "kind": "preprogrammed",
        "duration": 10,
        "settings": {"intensity": 2, "movement": "auto", "sequencing": "auto", "ambience": "off"},
        "provenance": {"analysis": "analysis-a", "beatgrid": None, "rig": "rig-a", "application": "v1"},
        "sections": [{"start": 0, "end": 10, "name": "intro"}],
        "generated": [asdict(decision)],
        "edits": [{"section": 0, "role": "secondary_mover",
                   "values": {"enabled": False, "head_light": "off", "movement": None}}],
    }


def test_revision_checked_saves_and_recovery_preserve_manual_edits(track, show, tmp_path):
    db = tmp_path / "shows.db"
    assert saved.load(track, "set on rig", "shared", database=db) is None
    assert not db.exists()
    first = saved.save(track, "set on rig", "shared", show, None, database=db)
    changed = copy.deepcopy(show)
    changed["edits"][0]["values"]["head_light"] = "pulse"
    second = saved.save(track, "set on rig", "shared", changed, first.revision, database=db)
    assert saved.load(track, "set on rig", "shared", database=db) == second
    assert saved.history(track, "set on rig", "shared", database=db) == [first]
    with pytest.raises(saved.ShowConflict):
        saved.save(track, "set on rig", "shared", show, first.revision, database=db)
    restored = saved.restore(track, "set on rig", "shared", first.revision, second.revision, database=db)
    assert restored.data == show and restored.revision not in (first.revision, second.revision)
    assert saved.history(track, "set on rig", "shared", database=db) == [second, first]
    assert restored.data["edits"][0]["values"] == {"enabled": False, "head_light": "off", "movement": None}


def test_version_one_database_retains_legacy_records_when_writing_new_records(track, show, tmp_path):
    db = tmp_path / "shows.db"
    legacy = saved.save(track, "rig", "shared", show, None, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("DROP TABLE rig_identity")
        connection.execute("PRAGMA user_version = 1")
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
    upgraded = copy.deepcopy(show)
    upgraded["version"] = 2
    upgraded["source_generated"] = copy.deepcopy(upgraded["generated"])
    current = saved.save(track, "rig", "shared", upgraded, legacy.revision, database=db)
    assert saved.load(track, "rig", "shared", database=db) == current
    assert saved.history(track, "rig", "shared", database=db) == [legacy]
    restored = saved.restore(track, "rig", "shared", legacy.revision, current.revision, database=db)
    assert restored.data == show
    with sqlite3.connect(db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2


def test_newer_database_format_is_never_modified(track, show, tmp_path):
    db = tmp_path / "shows.db"
    original = saved.save(track, "rig", "shared", show, None, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA user_version = 3")
    with pytest.raises(saved.UnsupportedShow, match="database version 3"):
        saved.save(track, "rig", "shared", show, original.revision, database=db)
    with pytest.raises(saved.UnsupportedShow, match="database version 3"):
        saved.load(track, "rig", "shared", database=db)
    with sqlite3.connect(db) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        assert connection.execute("SELECT revision FROM shows").fetchone()[0] == original.revision


@pytest.fixture
def sectioned_show(show):
    show["sections"] = [
        {"start": 0, "end": 3, "name": "intro"},
        {"start": 3, "end": 7, "name": "chorus"},
        {"start": 7, "end": 10, "name": "outro"},
    ]
    show["edits"] = [
        {"section": 0, "role": "shared", "values": {"head_light": "off", "movement": None}},
        {"section": 0, "role": "secondary_mover", "values": {"enabled": False}},
        {"section": 1, "role": "shared", "values": {"head_light": "pulse"}},
        {"section": 1, "role": "primary_wash", "values": {"enabled": True}},
        {"section": 2, "role": "shared", "values": {"head_light": "steady"}},
    ]
    return show


def test_multi_section_edits_preserve_unselected_values_and_distinguish_inherit(sectioned_show, track, tmp_path):
    original = copy.deepcopy(sectioned_show)
    changed = saved.edit_values(
        sectioned_show, [0, 1], "shared", {"head_light": "off", "palette": None}, inherit=["movement"]
    )
    assert sectioned_show == original
    assert changed["edits"][0]["values"] == {"head_light": "off", "palette": None}
    assert changed["edits"][2]["values"] == {"head_light": "off", "palette": None}
    assert changed["edits"][1] == original["edits"][1]
    assert changed["edits"][3:] == original["edits"][3:]
    reset = saved.edit_values(changed, [0, 1], "shared", {}, inherit=["head_light", "palette"])
    assert not any(e["role"] == "shared" and e["section"] in (0, 1) for e in reset["edits"])
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", original, None, database=db)
    updated = saved.save(track, "rig", "shared", changed, first.revision, database=db)
    with pytest.raises(saved.ShowConflict):
        saved.save(track, "rig", "shared", reset, first.revision, database=db)
    assert saved.load(track, "rig", "shared", database=db) == updated
    assert saved.history(track, "rig", "shared", database=db) == [first]


@pytest.mark.parametrize(("sections", "role", "values", "inherit"), [
    ([], "shared", {"palette": "warm"}, []),
    ([0, 0], "shared", {"palette": "warm"}, []),
    ([True], "shared", {"palette": "warm"}, []),
    ([3], "shared", {"palette": "warm"}, []),
    ([0], "room", {"enabled": False}, []),
    ([0], "shared", {"enabled": False}, []),
    ([0], "shared", {"palette": "not-a-palette"}, []),
    ([0], "shared", {}, ["not-a-field"]),
    ([0], "shared", {"palette": None}, ["palette"]),
    ([0], "shared", {}, []),
])
def test_invalid_manual_edits_leave_original_unchanged(sectioned_show, sections, role, values, inherit):
    original = copy.deepcopy(sectioned_show)
    with pytest.raises(ValueError):
        saved.edit_values(sectioned_show, sections, role, values, inherit=inherit)
    assert sectioned_show == original


def test_splitting_section_copies_all_manual_choices_and_preserves_original(sectioned_show, track, tmp_path):
    original = copy.deepcopy(sectioned_show)
    split = saved.resection(sectioned_show, 0, "split", 1.5)
    assert sectioned_show == original
    assert [(s["start"], s["end"]) for s in split["sections"]] == [(0, 1.5), (1.5, 3), (3, 7), (7, 10)]
    assert split["edits"] == [
        {"section": 0, "role": "shared", "values": {"head_light": "off", "movement": None}},
        {"section": 1, "role": "shared", "values": {"head_light": "off", "movement": None}},
        {"section": 0, "role": "secondary_mover", "values": {"enabled": False}},
        {"section": 1, "role": "secondary_mover", "values": {"enabled": False}},
        {"section": 2, "role": "shared", "values": {"head_light": "pulse"}},
        {"section": 2, "role": "primary_wash", "values": {"enabled": True}},
        {"section": 3, "role": "shared", "values": {"head_light": "steady"}},
    ]
    assert split["generated"] == original["generated"] and split["provenance"] == original["provenance"]
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", original, None, database=db)
    updated = saved.save(track, "rig", "shared", split, first.revision, database=db)
    assert saved.history(track, "rig", "shared", database=db) == [first]
    restored = saved.restore(track, "rig", "shared", first.revision, updated.revision, database=db)
    assert restored.data == original


def test_moved_boundary_keeps_each_sections_choices(sectioned_show):
    moved = saved.resection(sectioned_show, 0, "move", 4)
    assert [(s["start"], s["end"]) for s in moved["sections"]] == [(0, 4), (4, 7), (7, 10)]
    assert moved["edits"] == sectioned_show["edits"]
    moved["edits"][0]["values"]["head_light"] = "pulse"
    assert sectioned_show["edits"][0]["values"]["head_light"] == "off"


def test_merge_keeps_first_sections_choices_and_reindexes_later_sections(sectioned_show):
    merged = saved.resection(sectioned_show, 0, "merge")
    assert merged["sections"] == [
        {"start": 0, "end": 7, "name": "intro"},
        {"start": 7, "end": 10, "name": "outro"},
    ]
    assert merged["edits"] == [
        {"section": 0, "role": "shared", "values": {"head_light": "off", "movement": None}},
        {"section": 0, "role": "secondary_mover", "values": {"enabled": False}},
        {"section": 1, "role": "shared", "values": {"head_light": "steady"}},
    ]


@pytest.mark.parametrize(("section", "action", "position"), [
    (-1, "split", 1), (0, "split", 0), (0, "split", float("nan")), (0, "split", True),
    (0, "move", 3), (0, "move", 7), (2, "move", 8), (2, "merge", None),
    (0, "merge", 1), (0, "unknown", None),
])
def test_invalid_section_operations_never_change_original(sectioned_show, section, action, position):
    original = copy.deepcopy(sectioned_show)
    with pytest.raises(ValueError):
        saved.resection(sectioned_show, section, action, position)
    assert sectioned_show == original


def test_concurrent_writers_do_not_overwrite_each_other(track, show, tmp_path):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)

    def write(value):
        data = copy.deepcopy(show)
        data["edits"][0]["values"]["head_light"] = value
        try:
            return saved.save(track, "rig", "shared", data, first.revision, database=db)
        except saved.ShowConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ("pulse", "off")))
    assert sum(result is not None for result in results) == 1
    assert saved.history(track, "rig", "shared", database=db) == [first]


def test_song_changing_during_save_rolls_back_both_show_and_history(track, show, tmp_path, monkeypatch):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    check = edits._check
    calls = 0

    def changed(item):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise ValueError("Song changed during save.")
        check(item)

    changed_show = copy.deepcopy(show)
    changed_show["edits"][0]["values"]["head_light"] = "pulse"
    with monkeypatch.context() as context:
        context.setattr(edits, "_check", changed)
        with pytest.raises(ValueError, match="Song changed"):
            saved.save(track, "rig", "shared", changed_show, first.revision, database=db)
    assert saved.load(track, "rig", "shared", database=db) == first
    assert saved.history(track, "rig", "shared", database=db) == []


def test_song_identity_scopes_and_rigs_are_separate(track, show, tmp_path):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig-a", "shared", show, None, database=db)
    other_path = tmp_path / "copy.wav"
    other_path.write_bytes(track.path.read_bytes())
    content, location = edits._identity(other_path)
    other = edits.Track(other_path, content, location)
    assert saved.load(other, "rig-a", "shared", database=db) == first
    assert saved.load(other, "rig-b", "shared", database=db) is None
    assert saved.load(other, "rig-a", "copy", database=db) is None
    own = saved.save(other, "rig-a", "copy", show, None, database=db)
    assert saved.load(other, "rig-a", "copy", database=db) == own
    assert saved.load(track, "rig-a", "shared", database=db) == first
    assert saved.load(track, "rig-a", "copy", database=db) is None


def test_tagged_song_moves_and_fork_gets_an_independent_snapshot(track, show, tmp_path):
    db = tmp_path / "shows.db"
    shared = replace(track, song_id=uuid.uuid4().hex)
    first = saved.save(shared, "rig", "shared", show, None, database=db)
    fork = replace(shared, song_id=uuid.uuid4().hex, parent=shared.song_id)
    saved.copy_for_fork(shared, fork, database=db)
    forked = saved.load(fork, "rig", "copy", database=db)
    assert forked.data == first.data and forked.revision != first.revision
    assert saved.load_for_song(fork, "rig", database=db, edits_directory=tmp_path / "edits") == forked
    with pytest.raises(saved.ShowConflict):
        saved.copy_for_fork(shared, fork, database=db)
    moved = track.path.with_name("moved.wav")
    track.path.rename(moved)
    content, location = edits._identity(moved)
    assert saved.load(replace(fork, path=moved, content=content, location=location), "rig", "copy",
                      database=db) == forked
    assert saved.load(replace(shared, path=moved, content=content, location=location), "rig", "shared",
                      database=db) == first


def test_untagged_independent_copy_starts_from_shared_show_without_losing_its_own(track, show, tmp_path):
    db = tmp_path / "shows.db"
    directory = tmp_path / "edits"
    shared = saved.save(track, "rig", "shared", show, None, database=db)
    copy_show = lambda item: saved.copy_for_location(item, database=db)  # noqa: E731
    assert saved.load_for_song(track, "rig", database=db, edits_directory=directory) == shared
    edits.change_scope(track, None, 10, "copy", directory=directory, on_untagged_copy=copy_show)
    independent = saved.load(track, "rig", "copy", database=db)
    assert independent.data == shared.data and independent.revision != shared.revision
    assert saved.load_for_song(track, "rig", database=db, edits_directory=directory) == independent
    changed = copy.deepcopy(show)
    changed["edits"][0]["values"]["head_light"] = "pulse"
    independent = saved.save(track, "rig", "copy", changed, independent.revision, database=db)
    edits.change_scope(track, edits.load(track, directory), 10, "shared", directory=directory)
    assert saved.load_for_song(track, "rig", database=db, edits_directory=directory) == shared
    edits.change_scope(track, None, 10, "copy", directory=directory, on_untagged_copy=copy_show)
    assert saved.load(track, "rig", "copy", database=db) == independent
    assert saved.load(track, "rig", "shared", database=db) == shared


def test_changed_provenance_is_reported_without_replacing_show(track, show, tmp_path):
    db = tmp_path / "shows.db"
    current = saved.save(track, "rig", "shared", show, None, database=db)
    provenance = {**show["provenance"], "beatgrid": "imported", "rig": "rig-b"}
    assert saved.outdated(current, provenance) == ("beatgrid", "rig")
    assert saved.load(track, "rig", "shared", database=db) == current
    with pytest.raises(ValueError):
        saved.outdated(current, {**provenance, "analysis": ""})


@pytest.mark.parametrize("change", (
    lambda s: s["settings"].update(movement="unknown"),
    lambda s: s["settings"].update(intensity=True),
    lambda s: s["sections"][0].update(end=float("nan")),
    lambda s: s["edits"][0]["values"].update(head_light="not-a-look"),
    lambda s: s["edits"][0]["values"].update(head_light=False),
    lambda s: s["edits"][0]["values"].update(enabled="off"),
    lambda s: s["edits"].append(copy.deepcopy(s["edits"][0])),
    lambda s: s["edits"][0].update(role="room"),
    lambda s: s["generated"][0].pop("movement"),
    lambda s: s["generated"][0].update(section=[]),
    lambda s: s["generated"][0]["confidence"].update({1: 0.5}),
))
def test_invalid_show_is_never_saved(track, show, tmp_path, change):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    invalid = copy.deepcopy(show)
    change(invalid)
    with pytest.raises(ValueError):
        saved.save(track, "rig", "shared", invalid, first.revision, database=db)
    assert saved.load(track, "rig", "shared", database=db) == first


def test_corrupt_and_newer_shows_are_not_silently_overwritten(track, show, tmp_path):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = ?", ("not json",))
    with pytest.raises(saved.CorruptShow):
        saved.load(track, "rig", "shared", database=db)
    with pytest.raises(saved.CorruptShow):
        saved.save(track, "rig", "shared", show, first.revision, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = ?", (json.dumps({"version": saved.VERSION + 1}),))
    with pytest.raises(saved.UnsupportedShow):
        saved.load(track, "rig", "shared", database=db)
    with pytest.raises(saved.UnsupportedShow):
        saved.save(track, "rig", "shared", show, first.revision, database=db)


def test_changed_or_missing_audio_is_an_error_not_an_empty_show(track, show, tmp_path):
    db = tmp_path / "shows.db"
    saved.save(track, "rig", "shared", show, None, database=db)
    track.path.write_bytes(b"other song")
    with pytest.raises(ValueError, match="Song changed"):
        saved.load(track, "rig", "shared", database=db)
    with pytest.raises(ValueError, match="Song changed"):
        saved.save(track, "rig", "shared", show, None, database=db)


def test_restore_damaged_current_preserves_raw_and_valid_history(track, show, tmp_path):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    edited = copy.deepcopy(show)
    edited["edits"][0]["values"]["head_light"] = "pulse"
    current = saved.save(track, "rig", "shared", edited, first.revision, database=db)
    raw = b"\xffdamaged\x00bytes"
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = ?", (raw,))
    damaged = saved.inspect_damage(track, "rig", "shared", database=db)
    assert damaged.revision == current.revision
    assert saved.history(track, "rig", "shared", database=db) == [first]
    restored = saved.restore_damaged(track, "rig", "shared", first.revision, damaged, database=db)
    assert restored.data == show and restored.revision not in (first.revision, current.revision)
    assert saved.load(track, "rig", "shared", database=db) == restored
    assert saved.history(track, "rig", "shared", database=db) == [first]
    assert saved.damaged_history(track, "rig", "shared", database=db) == [(current.revision, raw)]
    with pytest.raises(saved.ShowConflict):
        saved.restore_damaged(track, "rig", "shared", first.revision, damaged, database=db)


def test_damaged_recovery_rejects_stale_bytes_missing_history_and_newer_format(track, show, tmp_path):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    saved.save(track, "rig", "shared", show, first.revision, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = 'bad one'")
    damaged = saved.inspect_damage(track, "rig", "shared", database=db)
    with pytest.raises(ValueError, match="no longer available"):
        saved.restore_damaged(track, "rig", "shared", "missing", damaged, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = 'bad two'")
    with pytest.raises(saved.ShowConflict):
        saved.restore_damaged(track, "rig", "shared", first.revision, damaged, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = ?", (json.dumps({"version": saved.VERSION + 1}),))
    with pytest.raises(saved.UnsupportedShow):
        saved.inspect_damage(track, "rig", "shared", database=db)
    with pytest.raises(saved.UnsupportedShow):
        saved.restore_damaged(track, "rig", "shared", first.revision, damaged, database=db)
    assert saved.damaged_history(track, "rig", "shared", database=db) == []


def test_song_changing_during_damaged_restore_rolls_back_quarantine(track, show, tmp_path, monkeypatch):
    db = tmp_path / "shows.db"
    first = saved.save(track, "rig", "shared", show, None, database=db)
    saved.save(track, "rig", "shared", show, first.revision, database=db)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE shows SET data = 'damaged'")
    damaged = saved.inspect_damage(track, "rig", "shared", database=db)
    check = edits._check
    calls = 0

    def changed(item):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise ValueError("Song changed during recovery.")
        check(item)

    with monkeypatch.context() as context:
        context.setattr(edits, "_check", changed)
        with pytest.raises(ValueError, match="Song changed"):
            saved.restore_damaged(track, "rig", "shared", first.revision, damaged, database=db)
    assert saved.inspect_damage(track, "rig", "shared", database=db) == damaged
    assert saved.damaged_history(track, "rig", "shared", database=db) == []


def test_recover_moved_untagged_shows_preserves_source_and_shared_records(track, show, tmp_path):
    db = tmp_path / "shows.db"
    shared = saved.save(track, "rig-a", "shared", show, None, database=db)
    first = saved.save(track, "rig-a", "copy", show, None, database=db)
    second = saved.save(track, "rig-b", "copy", show, None, database=db)
    old_path = str(track.path)
    moved = track.path.with_name("moved.wav")
    track.path.rename(moved)
    content, location = edits._identity(moved)
    target = edits.Track(moved, content, location)
    candidates = saved.location_shows(target, old_path, database=db)
    assert candidates == {"rig-a": first, "rig-b": second}
    recovered = saved.recover_location(target, old_path, candidates, database=db)
    assert set(recovered) == {"rig-a", "rig-b"}
    assert all(recovered[rig].data == original.data and recovered[rig].revision != original.revision
               for rig, original in candidates.items())
    assert saved.load(target, "rig-a", "shared", database=db) == shared
    assert saved.load(target, "rig-a", "copy", database=db) == recovered["rig-a"]
    assert saved.location_shows(target, old_path, database=db) == candidates
    with pytest.raises(saved.ShowConflict, match="already has"):
        saved.recover_location(target, old_path, candidates, database=db)


def test_location_recovery_checks_all_source_revisions_and_rolls_back_on_destination_collision(track, show, tmp_path):
    db = tmp_path / "shows.db"
    saved.save(track, "a", "copy", show, None, database=db)
    second = saved.save(track, "b", "copy", show, None, database=db)
    target_path = track.path.with_name("copy.wav")
    target_path.write_bytes(track.path.read_bytes())
    content, location = edits._identity(target_path)
    target = edits.Track(target_path, content, location)
    candidates = saved.location_shows(target, str(track.path), database=db)
    saved.save(track, "b", "copy", show, second.revision, database=db)
    with pytest.raises(saved.ShowConflict, match="original lighting shows changed"):
        saved.recover_location(target, str(track.path), candidates, database=db)
    assert saved.load(target, "a", "copy", database=db) is None
    candidates = saved.location_shows(target, str(track.path), database=db)
    existing = saved.save(target, "b", "copy", show, None, database=db)
    with pytest.raises(saved.ShowConflict, match="already has"):
        saved.recover_location(target, str(track.path), candidates, database=db)
    assert saved.load(target, "a", "copy", database=db) is None
    assert saved.load(target, "b", "copy", database=db) == existing


def test_rig_identifier_distinguishes_set_rig_pairs_and_combined_files(tmp_path):
    first = saved.rig_identifier(Selection(set="a", rig="b-on-c"))
    second = saved.rig_identifier(Selection(set="a-on-b", rig="c"))
    combined = saved.rig_identifier(Selection(file=tmp_path / "rig.json"))
    assert len({first, second, combined}) == 3
    with pytest.raises(ValueError):
        saved.rig_identifier(Selection(set="a"))
    with pytest.raises(ValueError):
        saved.rig_identifier(Selection(set="a", rig="b", file=tmp_path / "rig.json"))


def test_explicit_rig_recovery_never_replaces_existing_work(track, show, tmp_path):
    db = tmp_path / "shows.db"
    old_rig = saved.rig_identifier(Selection(set="band", rig="old"))
    new_rig = saved.rig_identifier(Selection(set="band", rig="new"))
    source = saved.save(track, old_rig, "shared", show, None, database=db)
    restored = saved.copy_for_rig(track, old_rig, new_rig, "shared", source, database=db)
    assert restored.data == source.data and restored.revision != source.revision
    assert saved.load(track, old_rig, "shared", database=db) == source
    assert saved.load(track, new_rig, "shared", database=db) == restored
    with pytest.raises(saved.ShowConflict, match="destination"):
        saved.copy_for_rig(track, old_rig, new_rig, "shared", source, database=db)
    updated = saved.save(track, old_rig, "shared", show, source.revision, database=db)
    with pytest.raises(saved.ShowConflict, match="original"):
        saved.copy_for_rig(track, old_rig, "another-rig", "shared", source, database=db)
    assert saved.load(track, old_rig, "shared", database=db) == updated
    assert saved.load(track, "another-rig", "shared", database=db) is None
