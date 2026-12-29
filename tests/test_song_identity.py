"""Prepared copies receive a durable ID without modifying the music files."""

import os
import sqlite3
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import song_identity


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
    content = song.read_bytes()
    moved = song.with_name(f"moved{extension}")
    song.rename(moved)
    assert song_identity.tag_for_preparation(moved) == identity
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
    with pytest.raises(ValueError, match="tag write failed"):
        song_identity.tag_for_preparation(song)
    assert song.read_bytes() == before
    assert not list(tmp_path.glob(".amadeus-*"))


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
    data = song.read_bytes()
    value = b"New title\x00"
    info = b"INFO" + b"INAM" + struct.pack("<I", len(value)) + value
    data += b"LIST" + struct.pack("<I", len(info)) + info
    song.write_bytes(data[:4] + struct.pack("<I", len(data) - 8) + data[8:])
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
    before = song.read_bytes()
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(song_identity, "_run_tagger", lambda *args: "invalid")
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
    assert decode() == before


@pytest.mark.skipif(sys.platform != "win32", reason="Embedded song IDs are Windows-first")
def test_unsupported_old_id3_tag_leaves_mp3_untouched(tmp_path, monkeypatch):
    song = tmp_path / "song.mp3"
    sf.write(song, np.zeros(8000), 8000, format="MP3")
    song.write_bytes(b"ID3\x02\x00\x00\x00\x00\x00\x00" + song.read_bytes())
    before = song.read_bytes()
    monkeypatch.setattr(song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(song_identity.paths, "CONFIG", tmp_path / "config")
    with pytest.raises(ValueError, match="ID3v2.2"):
        song_identity.tag_for_preparation(song)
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
