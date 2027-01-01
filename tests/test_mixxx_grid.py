import json
import sqlite3
import struct

import numpy as np
import pytest
import soundfile as sf

from amadeus import paths, pipeline
from amadeus.audio import beatgrid_source, mixxx_grid, song_preview, vdj_grid
from amadeus.show.tracks import _grid_changed
from tests.synthetic import synthetic_analysis


def varint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    return bytes(result + bytes([value]))


def embedded(number, data):
    return bytes([number * 8 + 2]) + varint(len(data)) + data


def grid(bpm, frame):
    return embedded(1, b"\x09" + struct.pack("<d", bpm)) + embedded(2, b"\x08" + varint(frame))


def beatmap(frames):
    return b"".join(embedded(1, b"\x08" + varint(frame)) for frame in frames)


@pytest.fixture
def library(tmp_path, monkeypatch):
    source = tmp_path / "song.wav"
    sf.write(source, np.zeros(80_000), 8000)
    db = tmp_path / "mixxxdb.sqlite"
    with sqlite3.connect(db) as connection:
        connection.executescript("""
            CREATE TABLE track_locations (id INTEGER PRIMARY KEY, location TEXT, filesize INTEGER);
            CREATE TABLE library (id INTEGER PRIMARY KEY, location INTEGER, mixxx_deleted INTEGER,
                                  samplerate INTEGER, duration REAL, beats_version TEXT, beats BLOB);
        """)
        connection.execute("INSERT INTO track_locations VALUES (1, ?, ?)", (str(source), source.stat().st_size))
        connection.execute("INSERT INTO library VALUES (1, 1, 0, 8000, 10, ?, ?)",
                           ("BeatGrid-2.0", grid(120, 12000)))
    monkeypatch.setattr(mixxx_grid, "database_paths", lambda: [db])
    monkeypatch.setattr(paths, "CONFIG", tmp_path)
    return source, db


def update(db, version, data):
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE library SET beats_version = ?, beats = ?", (version, data))


def test_constant_and_legacy_grids_include_beats_before_the_first_saved_beat(library):
    source, db = library
    before = db.read_bytes()
    result = mixxx_grid.find(source, 10)
    assert db.read_bytes() == before
    assert result.status == "mixxx"
    beats, bars = result.grid.times(10)
    assert beats == pytest.approx(np.arange(0, 10.1, 0.5))
    assert beats[bars] == pytest.approx([1.5, 3.5, 5.5, 7.5, 9.5])
    update(db, "BeatGrid-1.0", struct.pack("=dd", 120, 12000))
    assert mixxx_grid.find(source, 10).grid == vdj_grid.Grid(1.5, 0.5)


def test_variable_tempo_beatmap_keeps_each_beat_and_extrapolates_ends(library):
    source, db = library
    update(db, "BeatMap-1.0", beatmap([8000, 12000, 16000, 20800, 25600]))
    result = mixxx_grid.find(source, 10)
    assert result.status == "mixxx"
    beats, bars = result.grid.times(5)
    assert beats == pytest.approx([0, 0.5, 1, 1.5, 2, 2.6, 3.2, 3.8, 4.4, 5])
    assert beats[bars] == pytest.approx([1, 3.2])
    disabled = embedded(1, b"\x08" + varint(10000) + b"\x10\x00")
    update(db, "BeatMap-1.0", beatmap([8000]) + disabled + beatmap([12000, 16000]))
    assert mixxx_grid.find(source, 10).grid.positions == pytest.approx([1, 1.5, 2])


def test_missing_invalid_stale_ambiguous_and_unknown_grids_are_reported(library, tmp_path, monkeypatch):
    source, db = library
    update(db, "future", b"future")
    assert mixxx_grid.find(source, 10).status == "mixxx_unsupported"
    update(db, "BeatGrid-2.0", b"\x0a\xff")
    assert mixxx_grid.find(source, 10).status == "mixxx_invalid"
    update(db, "BeatGrid-2.0", grid(120, 12000))
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE library SET duration = 20")
    assert mixxx_grid.find(source, 10).status == "mixxx_stale"
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE library SET duration = 10")
        connection.execute(
            "INSERT INTO library SELECT 2, location, mixxx_deleted, samplerate, duration, "
            "beats_version, beats FROM library"
        )
    assert mixxx_grid.find(source, 10).status == "mixxx_ambiguous"
    bad = tmp_path / "bad.sqlite"
    bad.write_text("invalid", encoding="utf-8")
    monkeypatch.setattr(mixxx_grid, "database_paths", lambda: [bad])
    assert mixxx_grid.find(source, 10).status == "mixxx_error"
    monkeypatch.setattr(mixxx_grid, "database_paths", lambda: [tmp_path / "absent"])
    assert mixxx_grid.find(source, 10).status == "mixxx_missing"


def test_changed_file_size_is_rejected_unless_it_has_an_amadeus_song_id(library, monkeypatch):
    source, db = library
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE track_locations SET filesize = filesize + 1")
    monkeypatch.setattr(mixxx_grid.song_identity, "cache_token", lambda _: None)
    assert mixxx_grid.find(source, 10).status == "mixxx_stale"
    monkeypatch.setattr(mixxx_grid.song_identity, "cache_token", lambda _: "prepared-id")
    assert mixxx_grid.find(source, 10).status == "mixxx"


@pytest.mark.parametrize("blob", [beatmap([0, 0]), beatmap([0, 800]), beatmap([8000, 0])])
def test_invalid_beatmap_positions_are_not_used(library, blob):
    source, db = library
    update(db, "BeatMap-1.0", blob)
    assert mixxx_grid.find(source, 10).status == "mixxx_invalid"


def test_selected_source_drives_editor_and_lighting_without_overwriting_analysis(library, monkeypatch):
    source, db = library
    setting = paths.CONFIG / "beatgrid.json"
    setting.write_text(json.dumps({"lighting": "virtualdj", "source": "mixxx"}), encoding="utf-8")
    preview = song_preview.preview(source, source.parent / "empty-cache")
    assert preview["grid_status"] == "mixxx"
    assert preview["beats"][:4] == pytest.approx([0, 0.5, 1, 1.5])
    analysis = synthetic_analysis()
    analysis.duration = 10
    analysis.roll = np.zeros(len(analysis.beats), dtype=np.int8)
    original = analysis.beats.copy()
    lit, *_ = pipeline._configure_analysis(source, "rules", analysis)
    assert lit.beats[:4] == pytest.approx([0, 0.5, 1, 1.5])
    assert np.array_equal(analysis.beats, original)
    assert not _grid_changed(str(source), lit)
    update(db, "BeatGrid-2.0", grid(100, 8000))
    assert _grid_changed(str(source), lit)
    setting.write_text(json.dumps({"lighting": "amadeus", "source": "mixxx"}), encoding="utf-8")
    assert song_preview.preview(source, source.parent / "empty-cache")["grid_status"] == "mixxx"
    restored, *_ = pipeline._configure_analysis(source, "rules", lit)
    assert np.array_equal(restored.beats, original)
    monkeypatch.setattr(vdj_grid, "find", lambda *_: vdj_grid.Result("virtualdj", vdj_grid.Grid(0, 0.5)))
    setting.write_text('{"lighting":"virtualdj"}', encoding="utf-8")
    assert beatgrid_source.find(source, 10).status == "virtualdj"


@pytest.mark.parametrize("lighting", ["virtualdj", "amadeus"])
def test_djay_uses_detected_timing_without_reading_other_dj_grids(library, monkeypatch, lighting):
    source, _ = library
    setting = paths.CONFIG / "beatgrid.json"
    setting.write_text(json.dumps({"lighting": lighting, "source": "djay"}), encoding="utf-8")
    monkeypatch.setattr(vdj_grid, "find", lambda *_: pytest.fail("read VirtualDJ's grid"))
    monkeypatch.setattr(mixxx_grid, "find", lambda *_: pytest.fail("read Mixxx's grid"))
    preview = song_preview.preview(source, source.parent / "empty-cache")
    assert preview["grid_status"] == "djay"
    assert preview["beats"] == []
    analysis = synthetic_analysis()
    analysis.duration = 10
    analysis.roll = np.zeros(len(analysis.beats), dtype=np.int8)
    original = analysis.beats.copy()
    imported = vdj_grid.for_lighting(analysis, vdj_grid.Grid(1, 0.5))
    assert _grid_changed(str(source), imported)
    restored, *_ = pipeline._configure_analysis(source, "rules", imported)
    assert np.array_equal(restored.beats, original)
    assert np.array_equal(analysis.beats, original)
    assert not _grid_changed(str(source), restored)
