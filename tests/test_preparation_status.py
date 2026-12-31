import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from amadeus.audio import analysis, preparation_status, stems


def analysis_cache(source, cache):
    npz, meta = analysis.cache_paths(source, cache)
    cache.mkdir(parents=True, exist_ok=True)
    arrays = {name: np.zeros(1) for name in (
        "rms", "beats", "downbeats", "lead_pitch", "lead_pc", "lead_tonal",
        "stutter_gate", "stutter_strength", "roll", "pauses",
    )}
    arrays.update({f"band_{name}": np.zeros(1) for name in analysis.BANDS})
    arrays.update({f"on_{name}_{suffix}": np.zeros(1)
                   for name in ("kick", "snare", "hat", "accent", "lead") for suffix in ("t", "s")})
    np.savez(npz, **arrays)
    meta.write_text(json.dumps(dict(path=str(source), duration=1, sr=8000, fps=1, bpm=120, phrases=[])))
    return npz, meta


def stem_cache(source):
    folder = stems._dir(source)
    folder.mkdir(parents=True)
    for name in stems.NAMES:
        np.save(folder / f"{name}.npy", np.zeros(4))
    np.savez(folder / "notes.npz", t=[], s=[], p=[])
    return folder


def test_current_and_partial_caches_are_distinct(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(800), 8000)
    assert preparation_status.status(song) == {"analysis": "missing", "stems": "missing"}

    analysis_cache(song, cache)
    folder = stem_cache(song)
    assert preparation_status.status(song) == {"analysis": "cached", "stems": "cached"}
    (folder / "bass.npy").unlink()
    assert preparation_status.status(song) == {"analysis": "cached", "stems": "incomplete"}
    sf.write(song, np.zeros(1600), 8000)
    assert preparation_status.status(song) == {"analysis": "stale", "stems": "stale"}


def test_corrupt_caches_report_errors_independently(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(800), 8000)
    npz, _ = analysis_cache(song, cache)
    folder = stem_cache(song)
    npz.write_bytes(b"bad")
    result = preparation_status.status(song)
    assert (result["analysis"], result["stems"]) == ("error", "cached")
    (folder / "drums.npy").write_bytes(b"bad")
    result = preparation_status.status(song)
    assert (result["analysis"], result["stems"]) == ("error", "error")
    assert "Analysis:" in result["error"] and "Stems:" in result["error"]


def test_decoded_path_is_checked_without_creating_or_decoding(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.m4a"
    song.write_bytes(b"requires decoder")
    assert preparation_status.status(song) == {"analysis": "missing", "stems": "missing"}
    assert not cache.exists()
    decoded = analysis.decoded_cache_path(song, cache)
    cache.mkdir()
    sf.write(decoded, np.zeros(800), 8000)
    analysis_cache(decoded, cache)
    assert preparation_status.status(song) == {"analysis": "cached", "stems": "missing"}


def test_older_decoded_analysis_is_reported_without_redecoding(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.m4a"
    song.write_bytes(b"requires decoder")
    cache.mkdir()
    decoded = analysis.decoded_cache_path(song, cache)
    sf.write(decoded, np.zeros(800), 8000)
    version = analysis.ANALYSIS_VERSION
    monkeypatch.setattr(analysis, "ANALYSIS_VERSION", version - 1)
    analysis_cache(decoded, cache)
    monkeypatch.setattr(analysis, "ANALYSIS_VERSION", version)
    assert preparation_status.status(song) == {"analysis": "stale", "stems": "missing"}
    decoded.unlink()
    assert preparation_status.status(song) == {"analysis": "missing", "stems": "missing"}


def test_a_file_changed_since_it_was_analysed_is_out_of_date(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    other = tmp_path / "other" / "song.wav"
    other.parent.mkdir()
    sf.write(song, np.zeros(800), 8000)
    sf.write(other, np.zeros(800), 8000)
    analysis_cache(song, cache)
    stem_cache(song)
    sf.write(song, np.zeros(1600), 8000)
    assert preparation_status.status(song) == {"analysis": "stale", "stems": "stale"}
    assert preparation_status.status(other) == {"analysis": "missing", "stems": "missing"}


def test_a_file_that_cannot_be_opened_is_an_error(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(800), 8000)

    def locked(self, *args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "open", locked)
    assert preparation_status.status(song) == {"analysis": "unreadable", "stems": "unreadable", "error": "locked"}


def test_partial_analysis_and_instrument_caches_are_reported(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(800), 8000)
    npz, meta = analysis_cache(song, cache)
    meta.unlink()
    folder = stems._dir(song)
    folder.mkdir(parents=True)
    (folder / "drums.part.npy").write_bytes(b"partial")
    assert preparation_status.status(song) == {"analysis": "incomplete", "stems": "incomplete"}
    npz.unlink()
    (folder / "drums.part.npy").unlink()
    assert preparation_status.status(song) == {"analysis": "missing", "stems": "missing"}
    _, meta = analysis_cache(song, cache)
    npz.unlink()
    assert meta.is_file()
    assert preparation_status.status(song)["analysis"] == "incomplete"


def test_older_version_is_identified_only_for_the_same_file_and_metadata(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    other = tmp_path / "other" / "song.wav"
    other.parent.mkdir()
    sf.write(song, np.zeros(800), 8000)
    sf.write(other, np.zeros(800), 8000)
    current_version = analysis.ANALYSIS_VERSION
    monkeypatch.setattr(analysis, "ANALYSIS_VERSION", current_version - 1)
    old_npz, _ = analysis_cache(song, cache)
    monkeypatch.setattr(analysis, "ANALYSIS_VERSION", current_version)
    assert preparation_status.status(song) == {"analysis": "stale", "stems": "missing"}
    assert preparation_status.status(other) == {"analysis": "missing", "stems": "missing"}
    analysis_cache(song, cache)
    assert preparation_status.status(song)["analysis"] == "cached"
    npz, meta = analysis.cache_paths(song, cache)
    npz.unlink()
    meta.unlink()
    old_npz.unlink()
    assert preparation_status.status(song)["analysis"] == "missing"


def test_status_batch_lists_analysis_cache_only_once(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "other.analysis.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    songs = [tmp_path / "first.wav", tmp_path / "second.wav"]
    for song in songs:
        sf.write(song, np.zeros(800), 8000)
    original = Path.iterdir
    calls = []

    def iterdir(path):
        if path == cache:
            calls.append(path)
        return original(path)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    listing = preparation_status._AnalysisCacheFiles(cache)
    assert [preparation_status.status(song, listing)["analysis"] for song in songs] == ["missing", "missing"]
    assert len(calls) == 1


def test_status_command_uses_isolated_data_and_reports_missing_files(tmp_path):
    missing = tmp_path / "missing.wav"
    env = {**os.environ, "AMADEUS_DATA": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-B", "-m", "amadeus.audio.preparation_status"],
        input=json.dumps([str(missing)]), text=True, capture_output=True, env=env, check=True,
    )
    status = json.loads(result.stdout)[0]
    assert status["path"] == str(missing)
    assert status["analysis"] == status["stems"] == "error"
    assert not (tmp_path / ".cache").exists()


def test_status_command_streams_each_row_without_analysis_imports(tmp_path):
    files = [str(tmp_path / f"{name}.wav") for name in ("first", "second")]
    result = subprocess.run(
        [sys.executable, "-B", "-m", "amadeus.audio.preparation_status"],
        input=json.dumps({"paths": files, "stream": True}), text=True, capture_output=True,
        env={**os.environ, "AMADEUS_DATA": str(tmp_path)}, check=True, timeout=60,
    )
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert [row["path"] for row in rows] == files
    assert all(row["analysis"] == "error" for row in rows)
    cold = subprocess.run(
        [sys.executable, "-c",
         "import sys; import amadeus.audio.preparation_status; import amadeus.show.edit_song; "
         "assert 'scipy.signal' not in sys.modules"],
        capture_output=True, text=True, check=True, timeout=60,
    )
    assert not cold.stdout


def test_status_command_reports_older_and_incomplete_caches(tmp_path, monkeypatch):
    cache = tmp_path / ".cache"
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(800), 8000)
    monkeypatch.setattr(analysis, "ANALYSIS_VERSION", analysis.ANALYSIS_VERSION - 1)
    analysis_cache(song, cache)
    folder = stems._dir(song)
    folder.mkdir(parents=True)
    (folder / "drums.npy").write_bytes(b"partial")
    result = subprocess.run(
        [sys.executable, "-B", "-m", "amadeus.audio.preparation_status"],
        input=json.dumps([str(song)]), text=True, capture_output=True,
        env={**os.environ, "AMADEUS_DATA": str(tmp_path)}, check=True,
    )
    assert json.loads(result.stdout) == [{"path": str(song), "analysis": "stale", "stems": "incomplete"}]
