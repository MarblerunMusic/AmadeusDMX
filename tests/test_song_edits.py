"""Manual song edits survive cache changes and can be shared or independent per copy."""

import json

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


def test_moved_copy_uses_shared_edits_without_deleting_its_snapshot(songs):
    first, second, directory = songs
    edits.save(edits.identify(first), _edit(), scope="shared", directory=directory)
    edits.save(edits.identify(second), _edit("chorus"), scope="copy", directory=directory)
    moved = second.with_name("renamed.mp3")
    second.rename(moved)
    assert edits.load(edits.identify(moved), directory) == edits.LoadedEdits(_edit(), "shared")
    moved.rename(second)
    assert edits.load(edits.identify(second), directory) == edits.LoadedEdits(_edit("chorus"), "copy")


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
