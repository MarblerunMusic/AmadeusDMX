"""Manual song edits survive cache changes and can be shared or independent per copy."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from amadeus.audio import edits


@pytest.fixture
def songs(tmp_path):
    first = tmp_path / "chill" / "song.mp3"
    second = tmp_path / "party" / "song.mp3"
    for path in (first, second):
        path.parent.mkdir()
        path.write_bytes(b"the same song")
    return first, second, tmp_path / "edits"


def _edit(name="verse"):
    return edits.SongEdits(120.0, (edits.Section(10.0, 30.0, name),))


def test_identical_copies_share_edits_even_after_a_move(songs):
    first, second, directory = songs
    edits.save(edits.identify(first), _edit(), scope="shared", directory=directory)
    assert edits.load(edits.identify(second), directory) == edits.LoadedEdits(_edit(), "shared")

    moved = first.with_name("renamed.mp3")
    first.rename(moved)
    assert edits.load(edits.identify(moved), directory) == edits.LoadedEdits(_edit(), "shared")
    with pytest.raises(FileNotFoundError):
        edits.identify(first)


def test_copy_override_is_independent_and_can_return_to_shared(songs):
    first, second, directory = songs
    first, second = edits.identify(first), edits.identify(second)
    edits.save(first, _edit(), scope="shared", directory=directory)
    edits.save(second, _edit("chorus"), scope="copy", directory=directory)
    edits.save(first, _edit("bridge"), scope="shared", directory=directory)

    assert edits.load(first, directory) == edits.LoadedEdits(_edit("bridge"), "shared")
    assert edits.load(second, directory) == edits.LoadedEdits(_edit("chorus"), "copy")
    edits.use_shared(second, directory)
    assert edits.load(second, directory) == edits.LoadedEdits(_edit("bridge"), "shared")


def test_scope_change_rejects_stale_or_invalid_shared_data_without_losing_copy(songs):
    first, second, directory = songs
    track, other = edits.identify(first), edits.identify(second)
    edits.save(track, _edit(), scope="shared", directory=directory)
    stale = edits.load(track, directory)
    edits.save(other, _edit("chorus"), scope="shared", directory=directory)
    with pytest.raises(ValueError, match="changed since"):
        edits.change_scope(track, stale, 120, "copy", directory=directory)
    independent = edits.change_scope(track, edits.load(track, directory), 120, "copy", directory=directory)
    shared = next((directory / "shared").iterdir())
    shared.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        edits.change_scope(track, independent, 120, "shared", directory=directory)
    assert edits.load(track, directory) == independent


def test_moved_copy_uses_shared_edits_without_deleting_its_snapshot(songs):
    first, second, directory = songs
    edits.save(edits.identify(first), _edit(), scope="shared", directory=directory)
    edits.save(edits.identify(second), _edit("chorus"), scope="copy", directory=directory)
    moved = second.with_name("renamed.mp3")
    second.rename(moved)
    assert edits.load(edits.identify(moved), directory) == edits.LoadedEdits(_edit(), "shared")
    moved.rename(second)
    assert edits.load(edits.identify(second), directory) == edits.LoadedEdits(_edit("chorus"), "copy")


def test_recover_moved_copy_selects_one_of_multiple_matching_locations(songs):
    first, second, directory = songs
    edits.save(edits.identify(first), _edit(), scope="shared", directory=directory)
    edits.save(edits.identify(first), _edit("bridge"), scope="copy", directory=directory)
    edits.save(edits.identify(second), _edit("chorus"), scope="copy", directory=directory)
    moved = second.with_name("renamed.mp3")
    second.rename(moved)
    track = edits.identify(moved)
    shared = edits.load(track, directory)
    candidates, unreadable = edits.recovery_candidates(track, shared, directory=directory)
    assert unreadable == 0
    assert {candidate.location for candidate in candidates} == {str(first), str(second)}
    choice = next(candidate for candidate in candidates if candidate.location == str(second))
    restored = edits.recover_copy(track, shared, choice, 120, directory=directory)
    assert restored == edits.LoadedEdits(_edit("chorus"), "copy")
    assert edits.load(track, directory) == restored
    assert edits.load(edits.identify(first), directory) == edits.LoadedEdits(_edit("bridge"), "copy")
    moved.rename(second)
    assert edits.load(edits.identify(second), directory) == restored
    assert edits._read(next((directory / "shared").iterdir()), track, "shared") == _edit()


def test_recovery_rejects_stale_source_target_and_existing_copy(songs):
    first, second, directory = songs
    source, target = edits.identify(first), edits.identify(second)
    edits.save(source, _edit("chorus"), scope="copy", directory=directory)
    choice = edits.recovery_candidates(target, None, directory=directory)[0][0]
    edits.save(source, _edit("bridge"), scope="copy", directory=directory)
    with pytest.raises(ValueError, match="original section edits changed"):
        edits.recover_copy(target, None, choice, 120, directory=directory)
    assert edits.load(target, directory) is None
    choice = edits.recovery_candidates(target, None, directory=directory)[0][0]
    edits.save(source, _edit(), scope="shared", directory=directory)
    with pytest.raises(ValueError, match="changed since"):
        edits.recover_copy(target, None, choice, 120, directory=directory)
    shared = edits.load(target, directory)
    edits.save(target, _edit("verse"), scope="copy", directory=directory)
    with pytest.raises(ValueError, match="changed since"):
        edits.recover_copy(target, shared, choice, 120, directory=directory)
    with pytest.raises(ValueError, match="already has independent"):
        edits.recover_copy(target, edits.load(target, directory), choice, 120, directory=directory)
    assert edits.load(target, directory) == edits.LoadedEdits(_edit("verse"), "copy")
    assert edits.load(source, directory) == edits.LoadedEdits(_edit("bridge"), "copy")


def test_recovery_reports_bad_records_and_only_matches_identical_bytes(songs):
    first, second, directory = songs
    source, target = edits.identify(first), edits.identify(second)
    edits.save(source, _edit("chorus"), scope="copy", directory=directory)
    folder = directory / "copies"
    (folder / "bad.json").write_text("{", encoding="utf-8")
    record = next(path for path in folder.iterdir() if path.name != "bad.json")
    (folder / "wrong-name.json").write_text(record.read_text(encoding="utf-8"), encoding="utf-8")
    candidates, unreadable = edits.recovery_candidates(target, None, directory=directory)
    assert len(candidates) == 1
    assert unreadable == 2
    second.write_bytes(b"the same song with changed tags")
    changed = edits.identify(second)
    assert edits.recovery_candidates(changed, None, directory=directory) == ([], 2)
    with pytest.raises(ValueError):
        edits.recover_copy(changed, None, candidates[0], 120, directory=directory)
    assert edits.load(changed, directory) is None


def test_recovery_checks_duration_and_preview_before_writing(songs):
    first, second, directory = songs
    source, target = edits.identify(first), edits.identify(second)
    edits.save(source, _edit("chorus"), scope="copy", directory=directory)
    choice = edits.recovery_candidates(target, None, directory=directory)[0][0]
    with pytest.raises(ValueError, match="duration"):
        edits.recover_copy(target, None, choice, 121, directory=directory)
    def reject(_candidate):
        raise ValueError("preview changed")
    with pytest.raises(ValueError, match="preview changed"):
        edits.recover_copy(target, None, choice, 120, directory=directory, validate=reject)
    assert edits.load(target, directory) is None


def test_recovery_reports_an_unreadable_record_directory(songs):
    first, _, directory = songs
    directory.mkdir()
    (directory / "copies").write_text("not a directory", encoding="utf-8")
    with pytest.raises(OSError):
        edits.recovery_candidates(edits.identify(first), None, directory=directory)


def test_a_replaced_song_does_not_inherit_the_previous_songs_edits(songs):
    first, second, directory = songs
    opened = edits.identify(first)
    edits.save(opened, _edit(), scope="shared", directory=directory)
    edits.save(opened, _edit("chorus"), scope="copy", directory=directory)
    first.write_bytes(b"a different song")
    with pytest.raises(ValueError, match="changed since"):
        edits.save(opened, _edit("bridge"), scope="shared", directory=directory)
    assert edits.load(edits.identify(first), directory) is None
    assert edits.load(edits.identify(second), directory) == edits.LoadedEdits(_edit(), "shared")


@pytest.mark.parametrize(
    "song",
    [
        edits.SongEdits(0, ()),
        edits.SongEdits(float("nan"), ()),
        edits.SongEdits(120, (edits.Section(-1, 10, "intro"),)),
        edits.SongEdits(120, (edits.Section(10, 10, "intro"),)),
        edits.SongEdits(120, (edits.Section(10, 121, "intro"),)),
        edits.SongEdits(120, (edits.Section(0, 20, "intro"), edits.Section(19, 30, "verse"))),
        edits.SongEdits(120, (edits.Section(0, 10, "not-a-section"),)),
    ],
)
def test_invalid_edits_do_not_replace_saved_edits(songs, song):
    first, _, directory = songs
    first = edits.identify(first)
    edits.save(first, _edit(), scope="shared", directory=directory)
    with pytest.raises(ValueError):
        edits.save(first, song, scope="shared", directory=directory)
    assert edits.load(first, directory) == edits.LoadedEdits(_edit(), "shared")


def test_invalid_copy_file_does_not_silently_fall_back_to_shared(songs):
    first, second, directory = songs
    first, second = edits.identify(first), edits.identify(second)
    edits.save(first, _edit(), scope="shared", directory=directory)
    edits.save(second, _edit("chorus"), scope="copy", directory=directory)
    copy = next((directory / "copies").iterdir())
    data = json.loads(copy.read_text(encoding="utf-8"))
    data["version"] = 999
    copy.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        edits.load(second, directory)


def test_changing_and_resetting_a_part_preserves_neighbouring_edits(songs):
    first, second, directory = songs
    track = edits.identify(first)
    original = edits.SongEdits(120, (edits.Section(10, 40, "verse"), edits.Section(50, 60, "drop")))
    edits.save(track, original, scope="copy", directory=directory)
    snapshot = edits.load(track, directory)
    edits.change_section(track, snapshot, 120, 20, 30, "chorus", directory=directory)
    changed = edits.load(track, directory)
    assert changed.scope == "copy"
    assert changed.edits.sections == (
        edits.Section(10, 20, "verse"), edits.Section(20, 30, "chorus"),
        edits.Section(30, 40, "verse"), edits.Section(50, 60, "drop"),
    )
    assert edits.load(edits.identify(second), directory) is None
    edits.change_section(track, changed, 120, 20, 30, None, directory=directory)
    assert edits.load(track, directory).edits.sections == (
        edits.Section(10, 20, "verse"), edits.Section(30, 40, "verse"), edits.Section(50, 60, "drop"),
    )


def test_custom_names_are_independent_and_survive_section_changes(songs):
    first, second, directory = songs
    track, other = edits.identify(first), edits.identify(second)
    original = edits.SongEdits(120, (), (edits.SectionLabel(10, 40, "My intro"),))
    edits.save(track, original, scope="copy", directory=directory)
    edits.change_section(track, edits.load(track, directory), 120, 10, 40, "chorus", directory=directory)
    updated = edits.load(track, directory)
    assert updated.scope == "copy"
    assert updated.edits.labels == original.labels
    assert updated.edits.sections == (edits.Section(10, 40, "chorus"),)
    assert edits.load(other, directory) is None
    with pytest.raises(ValueError, match="custom section name"):
        edits.save(track, edits.SongEdits(120, (), (edits.SectionLabel(0, 10, " "),)),
                   scope="copy", directory=directory)
    assert edits.load(track, directory) == updated


def test_stale_snapshot_and_invalid_result_never_overwrite_edits(songs):
    first, second, directory = songs
    track, other = edits.identify(first), edits.identify(second)
    edits.change_section(track, None, 120, 10, 30, "verse", directory=directory)
    stale = edits.load(track, directory)
    edits.change_section(other, stale, 120, 10, 30, "chorus", directory=directory)
    with pytest.raises(ValueError, match="changed since"):
        edits.change_section(track, stale, 120, 30, 40, "bridge", directory=directory)
    current = edits.load(track, directory)
    with pytest.raises(ValueError, match="cannot apply"):
        edits.change_section(track, current, 120, 30, 40, "bridge", directory=directory,
                             validate=lambda _: (_ for _ in ()).throw(ValueError("cannot apply")))
    assert edits.load(track, directory) == current
    first.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed since"):
        edits.change_section(track, current, 120, 30, 40, "bridge", directory=directory)


def test_simultaneous_changes_from_same_snapshot_do_not_overwrite(songs):
    first, second, directory = songs
    tracks = [edits.identify(first), edits.identify(second)]
    barrier = Barrier(2)

    def change(track):
        barrier.wait()
        try:
            edits.change_section(track, None, 120, 10, 30, "verse", directory=directory)
            return "saved"
        except ValueError as error:
            assert "changed since" in str(error)
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change, tracks)) == ["saved", "stale"]
