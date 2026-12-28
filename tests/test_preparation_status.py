import json
import os
import subprocess
import sys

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
    assert preparation_status.status(song) == {"analysis": "cached", "stems": "missing"}
    sf.write(song, np.zeros(1600), 8000)
    assert preparation_status.status(song) == {"analysis": "missing", "stems": "missing"}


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
