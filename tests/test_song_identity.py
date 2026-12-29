"""Prepared copies receive durable IDs and keep their saved choices."""

import json
import os
import sqlite3
import struct
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import analysis, edits, genre, song_genre, song_identity, stems
from amadeus.timecode import tape


def _change_wave_title(path):
    data = path.read_bytes()
    value = b"New title\x00"
    info = b"INFO" + b"INAM" + struct.pack("<I", len(value)) + value
    data += b"LIST" + struct.pack("<I", len(info)) + info
    path.write_bytes(data[:4] + struct.pack("<I", len(data) - 8) + data[8:])


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_saved_sections_and_genre_follow_id_after_metadata_change_and_move(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    monkeypatch.setattr(song_genre.paths, "CACHE", tmp_path / "cache")
    identity = song_identity.tag_for_preparation(song)
    before = edits.identify(song)
    saved = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "verse"),))
    edits.save(before, saved, scope="shared")
    genre.set_track_override(song, "techno")
    snapshot = song_genre.read(song)

    _change_wave_title(song)
    with pytest.raises(ValueError, match="changed since"):
        edits.save(before, saved, scope="shared")
    moved = song.with_name("renamed.wav")
    song.rename(moved)

    after = edits.identify(moved)
    assert after.song_id == identity
    assert after.content != before.content
    assert edits.load(after) == edits.LoadedEdits(saved, "shared")
    assert genre.track_override(moved) == ("techno", "manual")
    moved_snapshot = song_genre.read(moved)
    assert moved_snapshot["identity"] == snapshot["identity"]
    assert moved_snapshot["content"] != snapshot["content"]
    with pytest.raises(ValueError, match="changed"):
        song_genre.change(moved, "house", {key: snapshot[key] for key in ("content", "choice", "source")})
    audio = bytearray(moved.read_bytes())
    audio[audio.index(b"data") + 8] ^= 1
    moved.write_bytes(audio)
    assert edits.identify(moved).song_id == identity
    assert edits.load(edits.identify(moved)) == edits.LoadedEdits(saved, "shared")
    assert genre.track_override(moved) == ("techno", "manual")
    genre.set_track_override(moved, None)
    assert genre.track_override(moved) == (None, "auto")


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_shared_and_independent_sections_use_id_without_merging_different_ids(tmp_path, monkeypatch):
    song, copy = tmp_path / "song.wav", tmp_path / "copy.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    song_identity.tag_for_preparation(song)
    copy.write_bytes(song.read_bytes())
    shared = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "verse"),))
    independent = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "chorus"),))
    edits.save(edits.identify(song), shared, scope="shared")
    edits.save(edits.identify(copy), independent, scope="copy")
    genre.set_track_override(song, "techno")
    _change_wave_title(copy)
    moved = copy.with_name("moved.wav")
    copy.rename(moved)
    track = edits.identify(moved)
    assert edits.load(track) == edits.LoadedEdits(shared, "shared")
    candidates, unreadable = edits.recovery_candidates(track, edits.load(track))
    assert unreadable == 0
    assert [candidate.location for candidate in candidates] == [str(copy)]
    assert edits.recover_copy(track, edits.load(track), candidates[0], 1.0).edits == independent
    assert genre.track_override(moved) == ("techno", "manual")

    song_identity._run_tagger("write", str(moved), uuid.uuid4().hex)
    different = edits.identify(moved)
    assert edits.load(different) is None
    assert genre.track_override(moved) == (None, "auto")


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_byte_keyed_choices_remain_accessible_until_replaced(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    song_identity.tag_for_preparation(song)
    track = edits.identify(song)
    old_track = edits.Track(track.path, track.content, track.location)
    shared = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "verse"),))
    copy = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "chorus"),))
    edits.save(old_track, shared, scope="shared")
    edits.save(old_track, copy, scope="copy")
    genre.OVERRIDES.write_text(json.dumps({f"content:{track.content}": "rock"}), encoding="utf-8")
    assert edits.load(track) == edits.LoadedEdits(copy, "copy")
    assert genre.track_override(song) == ("rock", "manual")

    edits.change_scope(track, edits.load(track), 1.0, "shared")
    assert edits.load(track) == edits.LoadedEdits(shared, "shared")
    edits.save(track, shared, scope="shared")
    genre.set_track_override(song, None)
    _change_wave_title(song)
    assert edits.load(edits.identify(song)) == edits.LoadedEdits(shared, "shared")
    assert genre.track_override(song) == (None, "auto")


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_invalid_or_unavailable_embedded_id_is_not_silently_ignored(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    invalid = uuid.uuid3(uuid.NAMESPACE_DNS, "example.invalid").hex
    song_identity._run_tagger("write", str(song), invalid)
    with pytest.raises(ValueError, match="Invalid Amadeus song ID"):
        edits.identify(song)

    def missing():
        raise FileNotFoundError("Song tagging is unavailable")

    song_identity._close_reader()
    monkeypatch.setattr(song_identity, "_tagger", missing)
    with pytest.raises(FileNotFoundError, match="unavailable"):
        edits.identify(song)


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_tag_reader_is_reused_and_restarts_after_stopping(tmp_path):
    song_identity._close_reader()
    first, second = tmp_path / "first.wav", tmp_path / "second.wav"
    sf.write(first, np.zeros(100), 8000)
    sf.write(second, np.ones(100) * 0.1, 8000)
    assert edits.identify(first).song_id is None
    reader = song_identity._reader
    assert reader is not None and reader.poll() is None
    assert edits.identify(second).song_id is None
    assert song_identity._reader is reader
    reader.terminate()
    reader.wait(timeout=10)
    _change_wave_title(second)
    assert edits.identify(second).song_id is None
    assert song_identity._reader is not reader


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
@pytest.mark.parametrize(("extension", "format"), [(".wav", "WAV"), (".flac", "FLAC"), (".mp3", "MP3"),
                                                    (".ogg", "OGG"), (".aiff", "AIFF")])
def test_preparation_embeds_id_once_without_changing_samples(tmp_path, monkeypatch, extension, format):
    song = tmp_path / f"song{extension}"
    sf.write(song, np.sin(np.arange(8000) * 0.1) * 0.1, 8000, format=format)
    before, sample_rate = sf.read(song)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    identity = song_identity.tag_for_preparation(song)
    assert song_identity._run_tagger("read", str(song)) == identity
    assert edits.identify(song).song_id == identity
    content = song.read_bytes()
    moved = song.with_name(f"moved{extension}")
    song.rename(moved)
    assert song_identity.tag_for_preparation(moved) == identity
    assert edits.identify(moved).song_id == identity
    assert moved.read_bytes() == content
    after, actual_rate = sf.read(moved)
    assert actual_rate == sample_rate
    np.testing.assert_array_equal(before, after)


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_identical_untagged_copies_receive_the_same_id(tmp_path, monkeypatch):
    song, copy = tmp_path / "one.wav", tmp_path / "two.wav"
    sf.write(song, np.zeros(8000), 8000)
    copy.write_bytes(song.read_bytes())
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    identity = song_identity.tag_for_preparation(song)
    assert song_identity.tag_for_preparation(copy) == identity
    assert song_identity._run_tagger("read", str(copy)) == identity


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_failed_tag_write_leaves_the_original_untouched(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    before = song.read_bytes()
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    actual = song_identity._run_tagger

    def fail_write(action, *args):
        if action == "write":
            raise ValueError("tag write failed")
        return actual(action, *args)

    monkeypatch.setattr(song_identity, "_run_tagger", fail_write)
    assert song_identity.tag_for_preparation(song) is None
    assert song.read_bytes() == before
    assert not list(tmp_path.glob(".amadeus-*"))


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_independent_copy_gets_its_own_id_and_keeps_generated_data(tmp_path, monkeypatch):
    song, copy = tmp_path / "song.wav", tmp_path / "copy.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(edits, "DIR", tmp_path / "edits")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    monkeypatch.setattr(tape, "DIR", tmp_path / "shows")
    identity = song_identity.tag_for_preparation(song)
    copy.write_bytes(song.read_bytes())
    original = song.read_bytes()
    cached = analysis.cache_paths(song, tmp_path / "cache")[1]
    decoded = analysis.decoded_cache_path(song, tmp_path / "cache")
    separated = stems._dir(song)
    cached.parent.mkdir()
    cached.touch()
    shared = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "verse"),))
    edits.save(edits.identify(song), shared, scope="shared")
    genre.set_track_override(song, "techno")
    rig = {"fixtures": []}
    show = tape.path_for(song, rig)
    show.parent.mkdir()
    show.write_text("show", encoding="utf-8")

    def on_fork(old, new):
        genre.copy_choice(old, new)
        tape.copy_shows(old.song_id, new.song_id)

    track = edits.identify(copy)
    edits.change_scope(track, edits.load(track), 1.0, "copy", on_fork=on_fork)
    fork = edits.identify(copy)
    assert fork.song_id != identity and fork.parent == identity
    assert song.read_bytes() == original
    independent = edits.SongEdits(1.0, (edits.Section(0.1, 0.5, "chorus"),))
    edits.save(fork, independent, scope="copy")
    moved = copy.with_name("moved.wav")
    copy.rename(moved)
    assert edits.load(edits.identify(moved)) == edits.LoadedEdits(independent, "copy")
    assert edits.load(edits.identify(song)) == edits.LoadedEdits(shared, "shared")
    assert genre.track_override(moved) == ("techno", "manual")
    assert tape.path_for(moved, rig).read_text(encoding="utf-8") == "show"
    assert tape.path_for(moved, rig) != show
    assert analysis.cache_paths(moved, tmp_path / "cache")[1] == cached
    assert analysis.decoded_cache_path(moved, tmp_path / "cache").name.endswith(decoded.name[-21:])
    assert stems._dir(moved).name.endswith(separated.name[-13:])

    track = edits.identify(moved)
    edits.change_scope(track, edits.load(track), 1.0, "shared")
    assert edits.identify(moved).song_id == identity
    assert edits.load(edits.identify(moved)) == edits.LoadedEdits(shared, "shared")


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_parallel_preparations_do_not_rewrite_or_fail(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    with ThreadPoolExecutor(max_workers=2) as pool:
        identities = list(pool.map(lambda _: song_identity.tag_for_preparation(song), range(2)))
    assert identities[0] == identities[1] == song_identity._run_tagger("read", str(song))


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_id_is_kept_when_other_wave_metadata_changes(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    identity = song_identity.tag_for_preparation(song)
    _change_wave_title(song)
    assert song_identity.tag_for_preparation(song) == identity


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_external_replacement_is_blocked_during_tagging(tmp_path, monkeypatch):
    song, replacement = tmp_path / "song.wav", tmp_path / "replacement.wav"
    sf.write(song, np.zeros(8000), 8000)
    sf.write(replacement, np.ones(8000) * 0.1, 8000)
    replacement_bytes = replacement.read_bytes()
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    actual = song_identity._run_tagger

    def replace_while_staging(action, *args):
        result = actual(action, *args)
        if action == "write":
            with pytest.raises(PermissionError):
                os.replace(replacement, song)
        return result

    monkeypatch.setattr(song_identity, "_run_tagger", replace_while_staging)
    identity = song_identity.tag_for_preparation(song)
    assert actual("read", str(song)) == identity
    assert replacement.read_bytes() == replacement_bytes


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_invalid_existing_id_is_not_overwritten(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    song_identity._run_tagger("write", str(song), uuid.uuid3(uuid.NAMESPACE_DNS, "example.invalid").hex)
    before = song.read_bytes()
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    with pytest.raises(ValueError, match="Invalid Amadeus song ID"):
        song_identity.tag_for_preparation(song)
    assert song.read_bytes() == before


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_a_song_cannot_be_modified_in_place_while_tagging(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    with song_identity._protect_source(song), pytest.raises(PermissionError):
        song.open("r+b")


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_existing_mp3_custom_metadata_is_kept(tmp_path, monkeypatch):
    song = tmp_path / "song.mp3"
    sf.write(song, np.zeros(8000), 8000, format="MP3")
    frame_data = b"\x00DJ_OTHER_APP\x00keep-this"
    frame = b"TXXX" + len(frame_data).to_bytes(4, "big") + b"\x00\x00" + frame_data
    size = len(frame)
    header = b"ID3\x03\x00\x00" + bytes((size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127))
    song.write_bytes(header + frame + song.read_bytes())
    before, rate = sf.read(song)
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    song_identity.tag_for_preparation(song)
    assert b"DJ_OTHER_APP\x00keep-this" in song.read_bytes()
    after, actual_rate = sf.read(song)
    assert actual_rate == rate
    np.testing.assert_array_equal(before, after)


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
@pytest.mark.parametrize(("extension", "codec"), [(".m4a", "aac"), (".aac", "aac"), (".opus", "libopus")])
def test_preparation_embeds_id_in_encoded_formats(tmp_path, monkeypatch, extension, codec):
    ffmpeg = pytest.importorskip("imageio_ffmpeg").get_ffmpeg_exe()
    wave, song = tmp_path / "source.wav", tmp_path / f"song{extension}"
    sf.write(wave, np.sin(np.arange(16000) * 0.1) * 0.1, 16000)
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(wave), "-c:a", codec, str(song)], check=True)

    def decode():
        return subprocess.run([ffmpeg, "-loglevel", "error", "-i", str(song), "-f", "f32le", "-"],
                              check=True, capture_output=True).stdout

    before = decode()
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    identity = song_identity.tag_for_preparation(song)
    assert song_identity._run_tagger("read", str(song)) == identity
    assert edits.identify(song).song_id == identity
    assert decode() == before


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_unsupported_old_id3_tag_leaves_mp3_untouched(tmp_path, monkeypatch):
    song = tmp_path / "song.mp3"
    sf.write(song, np.zeros(8000), 8000, format="MP3")
    song.write_bytes(b"ID3\x02\x00\x00\x00\x00\x00\x00" + song.read_bytes())
    before = song.read_bytes()
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    assert song_identity.tag_for_preparation(song) is None
    assert song.read_bytes() == before


def test_identical_copies_and_renames_keep_an_id(tmp_path):
    catalog = tmp_path / "ids.sqlite3"
    first, copy = tmp_path / "one.wav", tmp_path / "two.wav"
    first.write_bytes(b"same audio and metadata")
    copy.write_bytes(first.read_bytes())
    original = first.read_bytes()

    identity = song_identity.register(first, catalog=catalog)
    assert song_identity.register(copy, catalog=catalog) == identity
    moved = first.with_name("renamed.wav")
    first.rename(moved)
    assert song_identity.register(moved, catalog=catalog) == identity
    assert moved.read_bytes() == copy.read_bytes() == original
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT COUNT(*) FROM songs").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM locations").fetchone()[0] == 3


def test_replaced_file_gets_a_new_id_without_deleting_the_old_one(tmp_path):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"first song")
    first = song_identity.register(song, catalog=catalog)
    song.write_bytes(b"another song")
    second = song_identity.register(song, catalog=catalog)
    assert second != first
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT COUNT(*) FROM songs").fetchone()[0] == 2
        assert db.execute("SELECT song_id FROM locations").fetchone() == (second,)


def test_concurrent_registration_reuses_the_same_id(tmp_path):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"song")
    with ThreadPoolExecutor(max_workers=8) as pool:
        identities = list(pool.map(lambda _: song_identity.register(song, catalog=catalog), range(16)))
    assert len(set(identities)) == 1


def test_unknown_catalogue_is_not_modified(tmp_path):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"song")
    with sqlite3.connect(catalog) as db:
        db.execute("CREATE TABLE other (value TEXT)")
        db.execute("INSERT INTO other VALUES ('keep')")
    with pytest.raises(ValueError, match="Unrecognized"):
        song_identity.register(song, catalog=catalog)
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT value FROM other").fetchone() == ("keep",)


def test_unknown_version_is_not_modified(tmp_path):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"song")
    with sqlite3.connect(catalog) as db:
        db.execute("PRAGMA user_version = 999")
    with pytest.raises(ValueError, match="Unsupported"):
        song_identity.register(song, catalog=catalog)
    with sqlite3.connect(catalog) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (999,)


def test_changed_song_does_not_get_registered(tmp_path, monkeypatch):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"song")
    identify = song_identity.edits.identify
    track = identify(song)
    changed = song_identity.edits.Track(track.path, "0" * 64, track.location)
    results = iter((track, changed))
    monkeypatch.setattr(song_identity.edits, "identify", lambda _: next(results))
    with pytest.raises(ValueError, match="changed"):
        song_identity.register(song, catalog=catalog)
    with sqlite3.connect(catalog) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []


def test_invalid_saved_id_is_reported(tmp_path):
    catalog, song = tmp_path / "ids.sqlite3", tmp_path / "song.wav"
    song.write_bytes(b"song")
    song_identity.register(song, catalog=catalog)
    with sqlite3.connect(catalog) as db:
        db.execute("UPDATE songs SET id = 'not-an-id'")
    with pytest.raises(ValueError, match="Invalid song ID"):
        song_identity.register(song, catalog=catalog)
