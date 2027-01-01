import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from amadeus import paths, pipeline, system
from amadeus.audio import song_preview, vdj_grid
from amadeus.director import RuleDirector, direct
from amadeus.engine import Engine
from amadeus.engine.timecode import TimecodeMixin
from amadeus.rig.loader import load_rig
from tests.synthetic import synthetic_analysis


def database(path, source, scan=None, points=(), size=None, length="10"):
    root = ET.Element("VirtualDJ_Database")
    file_size = source.stat().st_size if size is None else size
    song = ET.SubElement(root, "Song", FilePath=str(source), FileSize=str(file_size))
    ET.SubElement(song, "Infos", SongLength=length)
    if scan is not None:
        ET.SubElement(song, "Scan", **scan)
    for point in points:
        ET.SubElement(song, "Poi", **point)
    ET.ElementTree(root).write(path, encoding="utf-8")


@pytest.fixture
def library(tmp_path, monkeypatch):
    source = tmp_path / "song.wav"
    sf.write(source, np.zeros(80_000), 8000)
    db = tmp_path / "database.xml"
    monkeypatch.setattr(paths, "CONFIG", tmp_path)
    monkeypatch.setattr(vdj_grid, "database_paths", lambda _: [db])
    return source, db


def test_current_and_legacy_grids_and_late_downbeat(library):
    source, db = library
    database(db, source, {"Phase": "5.5", "Bpm": "0.5"}, [{"Type": "beatgrid", "Pos": "2"}])
    result = vdj_grid.find(source, 10)
    assert result.status == "virtualdj"
    beats, bars = result.grid.times(10)
    assert beats == pytest.approx(np.arange(0, 10.1, 0.5))
    assert beats[bars] == pytest.approx([1.5, 3.5, 5.5, 7.5, 9.5])
    database(db, source, {"Bpm": "0.5"}, [{"Type": "beatgrid", "Pos": "1", "Bpm": "100"}])
    legacy = vdj_grid.find(source, 10)
    assert legacy.grid == vdj_grid.Grid(1, 0.6)
    database(db, source, points=[{"Type": "beatgrid", "Pos": "1", "Bpm": "100"}])
    assert vdj_grid.find(source, 10).grid == vdj_grid.Grid(1, 0.6)


def test_fluid_grid_follows_tempo_changes_and_lights_a_late_downbeat_intro(library):
    source, db = library
    # 0.5 s beats from 1 s, 0.6 s from 3 s (length repeated, then stated), 0.4 s to the end.
    grid = "9644[1:2,0.5][2:2][3:5,0.61][6:4,0.5,1/4][8:0,0.4,0.39]"
    database(db, source, {"Phase": "3", "Bpm": "0.5", "BeatGrid": grid})
    result = vdj_grid.find(source, 10)
    assert result.status == "virtualdj_fluid"
    beats, bars = result.grid.times(10)
    expected = [0, .5, 1, 1.5, 2, 2.5, 3, 3.6, 4.2, 4.8, 5.4, 6, 6.5, 7, 7.5, 8, 8.4, 8.8, 9.2, 9.6, 10]
    assert beats == pytest.approx(expected)
    # Bars count back from the downbeat at 3 s into the intro, and restart at the 1/4 mark.
    assert beats[bars] == pytest.approx([1, 3, 5.4, 6, 8, 9.6])
    a = synthetic_analysis()
    a.duration, a.roll = 10, np.zeros(len(a.beats), dtype=np.int8)
    lit = vdj_grid.for_lighting(a, result.grid)
    assert lit.beats == pytest.approx(expected) and len(lit.roll) == len(expected)


def test_matching_is_exact_and_checks_metadata_and_database_changes(library, monkeypatch):
    source, db = library
    other = source.parent / "other" / source.name
    other.parent.mkdir()
    other.write_bytes(source.read_bytes())
    database(db, other, {"Phase": "0", "Bpm": "0.5"})
    assert vdj_grid.find(source, 10).status == "missing"
    database(db, source, {"Phase": "0", "Bpm": "0.5"}, size=source.stat().st_size + 1)
    assert vdj_grid.find(source, 10).status == "stale"
    database(db, source, {"Phase": "0", "Bpm": "0.5"}, length="20")
    assert vdj_grid.find(source, 10).status == "stale"
    # A tagged file grew when its ID was written: its length still says it is the same song.
    monkeypatch.setattr(vdj_grid.song_identity, "cache_token", lambda _: "tagged")
    database(db, source, {"Phase": "0", "Bpm": "0.5"}, size=source.stat().st_size - 100)
    assert vdj_grid.find(source, 10).status == "virtualdj"
    database(db, source, {"Phase": "0", "Bpm": "0.5"}, size=source.stat().st_size - 100, length="20")
    assert vdj_grid.find(source, 10).status == "stale"
    database(db, source, {"Phase": "0", "Bpm": "0.5"})
    assert vdj_grid.find(source, 10).grid.period == 0.5
    before = db.stat()
    database(db, source, {"Phase": "0", "Bpm": "0.6"})
    os.utime(db, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert vdj_grid.find(source, 10).grid.period == 0.6


def test_fluid_invalid_ambiguous_and_corrupt_databases_are_reported(library, monkeypatch):
    source, db = library
    for unknown in ("1[0:4,0.5]", "9[0:4,0.5][2:4,0.5]", "9[0:4,0.5,x][2:0,0.5]", "9[2:4,0.5][1:0,0.5]",
                    "9[0:4,0.5]junk[2:0,0.5]"):
        database(db, source, {"Phase": "0", "Bpm": "0.5", "BeatGrid": unknown})
        assert vdj_grid.find(source, 10).status == "unsupported", unknown
    database(db, source, {"Phase": "nan", "Bpm": "0.5"})
    assert vdj_grid.find(source, 10).status == "invalid"
    database(db, source, {"Bpm": "0.5"}, [{"Type": "beatgrid", "Pos": "1"}, {"Type": "beatgrid", "Pos": "2"}])
    assert vdj_grid.find(source, 10).status == "unsupported"
    database(db, source, {"Phase": "0", "Bpm": "0.5"})
    second = source.parent / "other.xml"
    second.write_bytes(db.read_bytes())
    monkeypatch.setattr(vdj_grid, "database_paths", lambda _: [db, second])
    assert vdj_grid.find(source, 10).status == "ambiguous"
    second.write_text("<broken", encoding="utf-8")
    assert vdj_grid.find(source, 10).status == "error"
    second.write_text("<other/>", encoding="utf-8")
    assert vdj_grid.find(source, 10).status == "error"


def test_unreadable_database_is_reported(library, monkeypatch):
    source, db = library
    database(db, source, {"Phase": "0", "Bpm": "0.5"})
    read = Path.read_bytes

    def blocked(path):
        if path == db:
            raise PermissionError("locked")
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", blocked)
    assert vdj_grid.find(source, 10).status == "error"


def test_editor_uses_grid_even_without_amadeus_analysis(library):
    source, db = library
    database(db, source, {"Phase": "1", "Bpm": "0.5"})
    preview = song_preview.preview(source, source.parent / "empty-cache")
    assert preview["form"] == "missing"
    assert preview["grid_status"] == "virtualdj"
    assert preview["beats"][:3] == pytest.approx([0, 0.5, 1])
    assert [preview["beats"][i] for i in preview["bars"]][:2] == pytest.approx([1, 3])


def test_preference_and_lighting_remap_preserve_cached_analysis(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "CONFIG", tmp_path)
    assert vdj_grid.lighting_enabled()
    setting = tmp_path / "beatgrid.json"
    setting.write_text(json.dumps({"lighting": "amadeus"}), encoding="utf-8")
    assert not vdj_grid.lighting_enabled()
    setting.write_text(json.dumps({"lighting": "virtualdj"}), encoding="utf-8")
    assert vdj_grid.lighting_enabled()
    a = synthetic_analysis()
    a.roll = np.zeros(len(a.beats), dtype=np.int8)
    a.roll[10:20] = 4
    original_beats, original_kicks = a.beats.copy(), a.onsets["kick"][0].copy()
    updated = vdj_grid.for_lighting(a, vdj_grid.Grid(1.0, 0.5))
    assert np.array_equal(a.beats, original_beats)
    assert np.array_equal(a.onsets["kick"][0], original_kicks)
    assert len(updated.roll) == len(updated.beats)
    assert 4 in updated.roll
    assert np.isin(updated.onsets["kick"][0], updated.beats).all()
    assert updated.phrases is a.phrases
    assert pipeline._sections_key(updated) != pipeline._sections_key(a)
    other = vdj_grid.for_lighting(a, vdj_grid.Grid(1.1, 0.5))
    assert pipeline._sections_key(other) != pipeline._sections_key(updated)
    setting.write_text("invalid", encoding="utf-8")
    assert not vdj_grid.lighting_enabled()


def test_pipeline_engine_and_timecode_use_the_selected_grid(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "WINDOWS", True)
    a = synthetic_analysis()
    a.path = ""
    a.roll = np.zeros(len(a.beats), dtype=np.int8)
    a.roll[10:20] = 4
    monkeypatch.setattr(paths, "CONFIG", tmp_path)
    monkeypatch.setattr(vdj_grid, "find", lambda *args: vdj_grid.Result("virtualdj", vdj_grid.Grid(1, 0.5)))
    monkeypatch.setattr(pipeline, "plan_path", lambda wav, director, tempo=None, layout=None:
                        tmp_path / f"{layout or 'base'}.{director}.plan.json")
    imported, plan = pipeline.get_plan(tmp_path / "song.wav", "rules", False, analysis=a)
    rig = load_rig(Path(__file__).parent / "sets" / "showcase.json")
    engine = Engine(imported, plan, rig, real_output=False)
    assert engine.beats[:5] == pytest.approx([0, 0.5, 1, 1.5, 2])
    assert np.array_equal(engine.roll_div, imported.roll)
    key_engine = SimpleNamespace(rig={"elements": []}, a=imported, tc_calm=False, tc_feel=0, tc_drive=0,
                                 plan=direct(a, RuleDirector(), verbose=False), head_pos=[], tc_hz=1, tc_gap=0,
                                 lead_ids=(), tc_reading=None, tc_wobbles=[], tc_struck=None)
    imported_key = TimecodeMixin.tc_key(key_engine)
    (tmp_path / "beatgrid.json").write_text('{"lighting":"amadeus"}', encoding="utf-8")
    detected, _ = pipeline.get_plan(tmp_path / "song.wav", "rules", False, analysis=imported)
    assert np.array_equal(detected.beats, a.beats)
    assert np.array_equal(detected.roll, a.roll)
    assert np.array_equal(detected.onsets["kick"][0], a.onsets["kick"][0])
    key_engine.a = detected
    assert TimecodeMixin.tc_key(key_engine) != imported_key
    (tmp_path / "beatgrid.json").write_text('{"lighting":"virtualdj"}', encoding="utf-8")
    monkeypatch.setattr(vdj_grid, "find", lambda *args: vdj_grid.Result("fluid"))
    fallback, _ = pipeline.get_plan(tmp_path / "song.wav", "rules", False, analysis=imported)
    assert np.array_equal(fallback.beats, a.beats)
    monkeypatch.setattr(vdj_grid, "find", lambda *args: vdj_grid.Result("virtualdj", vdj_grid.Grid(1.1, 0.5)))
    changed, _ = pipeline.get_plan(tmp_path / "song.wav", "rules", False, analysis=imported)
    expected = vdj_grid.for_lighting(a, vdj_grid.Grid(1.1, 0.5))
    assert np.array_equal(changed.beats, expected.beats)
    assert np.array_equal(changed.roll, expected.roll)
    assert np.array_equal(changed.onsets["kick"][0], expected.onsets["kick"][0])
