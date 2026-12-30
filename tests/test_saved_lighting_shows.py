"""User-made shows remain separate from disposable plans and preserve earlier work."""

import copy
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest

from amadeus.audio import edits
from amadeus.director.decision import Decision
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
    with pytest.raises(saved.ShowConflict):
        saved.copy_for_fork(shared, fork, database=db)
    moved = track.path.with_name("moved.wav")
    track.path.rename(moved)
    content, location = edits._identity(moved)
    assert saved.load(replace(fork, path=moved, content=content, location=location), "rig", "copy",
                      database=db) == forked
    assert saved.load(replace(shared, path=moved, content=content, location=location), "rig", "shared",
                      database=db) == first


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
        connection.execute("UPDATE shows SET data = ?", ('{"version":2}',))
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
