import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import download_separation_model, prepare_instruments, stems


def _song(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "stems")
    monkeypatch.setattr(prepare_instruments.song_identity, "CATALOG", tmp_path / "ids.sqlite3")
    monkeypatch.setattr(prepare_instruments.song_identity.paths, "CONFIG", tmp_path / "config")
    return song


def _cache(song):
    folder = stems._dir(song)
    folder.mkdir(parents=True, exist_ok=True)
    for name in stems.NAMES:
        np.save(folder / f"{name}.npy", np.zeros(20))
    np.savez(folder / "notes.npz", t=[], s=[], p=[])
    return folder


def test_complete_cache_is_reused_and_partial_cache_is_rebuilt(tmp_path, monkeypatch):
    song = _song(tmp_path, monkeypatch)
    folder = _cache(song)
    monkeypatch.setattr(stems, "separate_and_save", lambda *args, **kwargs: pytest.fail("already cached"))
    assert stems.prepare(song, offline=True) is not None
    (folder / "bass.npy").unlink()
    calls = []
    monkeypatch.setattr(stems, "separate_and_save", lambda *args, **kwargs: calls.append((args, kwargs)))
    stems.prepare(song, offline=True)
    assert calls == [((song,), {"verbose": False, "offline": True})]


def test_corrupt_cache_is_reported_instead_of_claiming_success(tmp_path, monkeypatch):
    song = _song(tmp_path, monkeypatch)
    folder = _cache(song)
    (folder / "drums.npy").write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        stems.prepare(song, offline=True)


def test_worker_uses_decoded_source_and_reports_missing_packages(tmp_path, monkeypatch):
    song = _song(tmp_path, monkeypatch)
    decoded = tmp_path / "decoded.wav"
    seen = []
    monkeypatch.setattr(sys, "argv", ["prepare_instruments", str(song)])
    monkeypatch.setattr(prepare_instruments.system, "lower_priority", lambda: None)
    monkeypatch.setattr(prepare_instruments, "readable_audio", lambda path, cache: decoded)
    monkeypatch.setattr(stems, "prepare", lambda path, *, offline, progress: seen.append((path, offline)))
    with pytest.raises(SystemExit, match="Instrument analysis is not installed"):
        prepare_instruments.main()
    assert seen == [(decoded, True)]


def test_offline_preparation_writes_reusable_stems_and_notes(tmp_path, monkeypatch, capsys):
    torch = pytest.importorskip("torch")
    song = _song(tmp_path, monkeypatch)
    sf.write(song, np.sin(np.arange(3 * 8000) * 0.1) * 0.1, 8000)

    class Separator:
        samplerate = 8000
        _device = "cpu"
        _shifts = 1
        callback = None

        def update_parameter(self, *, callback):
            self.callback = callback

        def separate_tensor(self, wav, sr):
            assert self.callback is not None
            self.callback({"state": "end", "audio_length": 100, "segment_offset": 50,
                           "models": 1, "model_idx_in_bag": 0, "shift_idx": 0})
            return wav, {name: wav for name in stems.NAMES}

    monkeypatch.setattr(stems, "available", lambda: True)
    monkeypatch.setattr(stems, "_separator", Separator())
    monkeypatch.setattr(torch, "set_num_threads", lambda count: None)
    monkeypatch.setattr(sys, "argv", ["prepare_instruments", str(song)])
    monkeypatch.setattr(prepare_instruments.system, "lower_priority", lambda: None)
    prepare_instruments.main()
    assert stems.cache_complete(song)
    if sys.platform == "win32":
        assert prepare_instruments.song_identity.CATALOG.is_file()
    assert stems._separator.callback is None
    assert "AMADEUS_PREPARATION instruments 50" in capsys.readouterr().out
    assert stems.load_notes(song) is not None
    monkeypatch.setattr(stems, "separate_and_save", lambda *args, **kwargs: pytest.fail("already cached"))
    prepare_instruments.main()


def test_model_download_is_explicit_and_requires_packages(monkeypatch):
    calls = []
    package = ModuleType("demucs")
    pretrained = ModuleType("demucs.pretrained")
    pretrained.get_model = lambda name: calls.append(name)
    monkeypatch.setitem(sys.modules, "demucs", package)
    monkeypatch.setitem(sys.modules, "demucs.pretrained", pretrained)
    monkeypatch.setattr(download_separation_model, "find_spec", lambda name: None)
    with pytest.raises(SystemExit, match="Install Instrument analysis"):
        download_separation_model.main()
    monkeypatch.setattr(download_separation_model, "find_spec", lambda name: object())
    download_separation_model.main()
    assert calls == ["htdemucs"]


def test_offline_loader_forces_local_hugging_face_and_blocks_legacy_download(monkeypatch):
    huggingface_hub = pytest.importorskip("huggingface_hub")
    torch = pytest.importorskip("torch")

    original_hf = huggingface_hub.hf_hub_download
    original_torch = torch.hub.download_url_to_file
    seen = []
    monkeypatch.setattr(stems, "device", lambda torch: "cpu")

    def fake_download(*args, **kwargs):
        seen.append(kwargs)
        return "cached"

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)

    def separator(**kwargs):
        assert huggingface_hub.hf_hub_download("model", local_files_only=False) == "cached"
        with pytest.raises(RuntimeError, match="not available locally"):
            torch.hub.download_url_to_file("https://example.invalid", "ignored")
        return "loaded"

    assert stems._offline_separator(separator, torch) == "loaded"
    assert seen == [{"local_files_only": True}]
    assert huggingface_hub.hf_hub_download is fake_download
    assert torch.hub.download_url_to_file is original_torch
    assert original_hf is not fake_download


def test_offline_loader_can_use_legacy_torch_cache(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("huggingface_hub")
    monkeypatch.setenv("TORCH_HOME", str(tmp_path))
    monkeypatch.setattr(stems, "device", lambda torch: "cpu")
    checkpoint = Path(torch.hub.get_dir()) / "checkpoints" / "model.th"
    checkpoint.parent.mkdir(parents=True)
    torch.save({"value": torch.tensor([42])}, checkpoint)

    def separator(**kwargs):
        return torch.hub.load_state_dict_from_url("https://example.invalid/model.th", weights_only=True)

    assert stems._offline_separator(separator, torch)["value"].item() == 42


def test_missing_model_never_connects_to_the_network(tmp_path):
    pytest.importorskip("demucs")
    pytest.importorskip("torch")
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(8000), 8000)
    code = (
        "import os, runpy, socket, sys; "
        "socket.socket.connect = lambda *a, **k: os._exit(91); "
        "socket.socket.connect_ex = lambda *a, **k: os._exit(92); "
        "socket.getaddrinfo = lambda *a, **k: os._exit(93); "
        "sys.argv = ['prepare_instruments', sys.argv[1]]; "
        "runpy.run_module('amadeus.audio.prepare_instruments', run_name='__main__')"
    )
    env = {**os.environ, "AMADEUS_DATA": str(tmp_path / "data"), "HF_HOME": str(tmp_path / "hf"),
           "TORCH_HOME": str(tmp_path / "torch")}
    result = subprocess.run([sys.executable, "-B", "-c", code, str(song)], env=env, text=True,
                            capture_output=True, timeout=90)
    assert result.returncode not in (0, 91, 92, 93)
    assert "instrument separation model is not available locally" in result.stderr


def test_stopping_a_just_started_live_worker_stops_the_actual_interpreter(tmp_path, monkeypatch):
    song = _song(tmp_path, monkeypatch)
    monkeypatch.setenv("AMADEUS_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "data" / ".cache" / "stems")
    proc = stems.start_background(song)
    try:
        stems.stop(proc, song)
        assert proc.poll() is not None
        assert not stems.cache_complete(song)
        assert not proc.amadeus_control.with_suffix(".pid").exists()
    finally:
        if proc.poll() is None:
            stems.stop(proc, song)
        if proc.stderr is not None:
            proc.stderr.close()


def test_waiting_worker_can_be_killed_without_removing_owner_or_blocking_retry(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    ready = tmp_path / "ready"
    release = tmp_path / "release"
    code = (
        "import os, sys, time; from pathlib import Path; from amadeus.audio import stems; "
        "song, ready, release, started = map(Path, sys.argv[1:]); "
        "started.write_text(str(os.getpid())); "
        "guard = stems.separation_guard(song); guard.__enter__(); "
        "ready.write_text('ready'); "
        "exec('while not release.exists():\\n time.sleep(0.05)'); "
        "guard.__exit__(None, None, None)"
    )
    env = {**os.environ, "AMADEUS_DATA": str(tmp_path / "data")}
    monkeypatch.setenv("AMADEUS_DATA", env["AMADEUS_DATA"])
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "data" / ".cache" / "stems")
    owner_started = tmp_path / "owner-started"
    owner = subprocess.Popen(
        [sys.executable, "-B", "-c", code, str(song), str(ready), str(release), str(owner_started)], env=env
    )
    waiting = None
    try:
        deadline = time.monotonic() + 20
        while not ready.exists() and time.monotonic() < deadline:
            assert owner.poll() is None
            time.sleep(0.05)
        assert ready.exists()
        lock_dir = tmp_path / "data" / ".cache" / "stems"
        lock = next(lock_dir.glob("*.lock"))
        assert lock.read_text() == owner_started.read_text()
        waiting = stems.start_background(song)
        waiting_started = waiting.amadeus_control.with_suffix(".pid")
        deadline = time.monotonic() + 20
        while not waiting_started.exists() and time.monotonic() < deadline:
            assert waiting.poll() is None
            time.sleep(0.05)
        assert waiting_started.exists()
        assert waiting.poll() is None
        stems.stop(waiting, song)
        assert waiting.poll() is not None
        assert lock.read_text() == owner_started.read_text()
        os.kill(int(owner_started.read_text()), signal.SIGTERM)
        owner.wait(timeout=10)
        release.touch()
        waiting_ready = tmp_path / "waiting-ready"
        retry = subprocess.run([sys.executable, "-B", "-c", code, str(song), str(waiting_ready), str(release),
                                str(waiting_started)],
                               env=env, timeout=20)
        assert retry.returncode == 0 and waiting_ready.exists() and not lock.exists()
    finally:
        if waiting is not None and waiting.poll() is None:
            stems.stop(waiting, song)
        if owner.poll() is None:
            release.touch()
            if owner_started.exists():
                owner.wait(timeout=10)
            else:
                owner.kill()
            owner.wait()


def test_concurrent_workers_separate_only_once(tmp_path):
    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    runs = tmp_path / "runs"
    code = """
import sys, time
from pathlib import Path
import numpy as np
from amadeus.audio import stems
song, runs = map(Path, sys.argv[1:])
def separate(path, verbose, offline):
    with runs.open("a") as out:
        out.write("run\\n")
    time.sleep(0.5)
    folder = stems._dir(path)
    folder.mkdir(parents=True, exist_ok=True)
    for name in stems.NAMES:
        np.save(folder / (name + ".npy"), np.zeros(20))
    np.savez(folder / "notes.npz", t=[], s=[], p=[])
    return (), (), ()
stems.separate_and_save = separate
stems.prepare(song, offline=True)
"""
    env = {**os.environ, "AMADEUS_DATA": str(tmp_path / "data")}
    workers = [subprocess.Popen([sys.executable, "-B", "-c", code, str(song), str(runs)], env=env) for _ in range(2)]
    try:
        assert [worker.wait(timeout=30) for worker in workers] == [0, 0]
        assert runs.read_text().splitlines() == ["run"]
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
                worker.wait()


def test_live_worker_starts_after_an_interrupted_existing_preparation(tmp_path, monkeypatch):
    from amadeus.audio import analysis
    from amadeus.show.tracks import TrackShows

    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    shows = TrackShows.__new__(TrackShows)
    shows.cache = tmp_path
    shows.status = {}
    seen = []
    running = iter([123, None])
    monkeypatch.setattr(analysis, "readable_audio", lambda path, cache: path)
    monkeypatch.setattr(stems, "available", lambda: True)
    monkeypatch.setattr(stems, "running", lambda path: next(running, None))
    monkeypatch.setattr(stems, "load_notes", lambda path: ([], [], []) if seen else None)

    class Process:
        stderr = None

        def poll(self):
            return 0

    monkeypatch.setattr(stems, "start_background",
                        lambda path, beside_show: seen.append((path, beside_show)) or Process())
    assert shows._separate(str(song))
    assert seen == [(song, True)]
    assert shows.status[str(song)]["stems"] == "done"
