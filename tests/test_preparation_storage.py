import io
import json
import os
import socket
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import analysis, preparation_status, preparation_storage, stems
from tests.test_preparation_status import stem_cache


def test_estimates_only_uncached_stems_and_never_decodes(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setattr(preparation_status.paths, "CACHE", cache)
    monkeypatch.setattr(stems, "STEMS_DIR", cache / "stems")
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("storage check attempted a connection"))
    monkeypatch.setattr(analysis, "readable_audio", lambda *args: pytest.fail("storage check decoded audio"))
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(16000), 8000)
    listing = preparation_status._AnalysisCacheFiles(cache)
    expected = 2 * stems.STEM_SR * len(stems.NAMES) * 2
    assert preparation_storage.estimate(str(song), listing) == {
        "path": str(song), "stem_bytes": expected, "error": None,
    }
    stem_cache(song)
    assert preparation_storage.estimate(str(song), listing)["stem_bytes"] == 0

    encoded = tmp_path / "song.m4a"
    encoded.write_bytes(b"not readable directly")
    unknown = preparation_storage.estimate(str(encoded), listing)
    assert unknown == {"path": str(encoded), "stem_bytes": None, "error": None}
    decoded = analysis.decoded_cache_path(encoded, cache)
    assert not decoded.exists()
    sf.write(decoded, np.zeros(8000), 8000)
    assert preparation_storage.estimate(str(encoded), listing)["stem_bytes"] == expected // 2


def test_reports_unavailable_files_and_disk_space_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(preparation_status.paths, "CACHE", tmp_path / "cache")
    missing = tmp_path / "missing.wav"
    result = preparation_storage.estimate(str(missing), preparation_status._AnalysisCacheFiles(tmp_path / "cache"))
    assert result["stem_bytes"] is None
    assert result["error"]

    def no_disk(path):
        raise OSError("disk unavailable")

    monkeypatch.setattr(preparation_storage.shutil, "disk_usage", no_disk)
    monkeypatch.setattr(sys, "stdin", io.StringIO("[]"))
    monkeypatch.setattr(sys, "stdout", output := io.StringIO())
    preparation_storage.main()
    assert json.loads(output.getvalue()) == {"files": [], "free_bytes": None, "free_error": "disk unavailable"}


def test_available_space_is_checked_on_the_cache_volume(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(preparation_storage.paths, "CACHE", cache)
    monkeypatch.setattr(preparation_storage.paths, "DATA", tmp_path)
    locations = []
    actual_usage = preparation_storage.shutil.disk_usage
    monkeypatch.setattr(preparation_storage.shutil, "disk_usage",
                        lambda path: (locations.append(path), actual_usage(path))[1])
    monkeypatch.setattr(sys, "stdin", io.StringIO("[]"))
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    preparation_storage.main()
    assert locations == [cache]


def test_storage_worker_uses_the_workspace_data_directory(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    data = tmp_path / "data"
    data.mkdir()
    result = subprocess.run(
        [sys.executable, "-B", "-m", "amadeus.audio.preparation_storage"],
        input=json.dumps([str(song)]), text=True, capture_output=True,
        env={**os.environ, "AMADEUS_DATA": str(data)}, check=True,
    )
    estimate = json.loads(result.stdout)
    assert estimate["files"][0]["stem_bytes"] == stems.STEM_SR * len(stems.NAMES) * 2
    assert estimate["free_bytes"] > 0
    assert estimate["free_error"] is None
    assert not (data / ".cache").exists()
