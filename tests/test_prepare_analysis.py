import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import analysis, edits, genre, halftime, instruments


def test_offline_cache_is_reused_by_live_analysis_and_preserves_edits(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("offline analysis attempted a connection"))

    def no_genre(*args, **kwargs):
        raise AssertionError("offline analysis must not detect genre")

    monkeypatch.setattr(genre, "detect", no_genre)
    automatic = analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    npz, metadata = analysis.cache_paths(song, cache)
    assert npz.is_file() and metadata.is_file()
    phrase = automatic.phrases[0]
    saved = edits.SongEdits(automatic.duration, (edits.Section(phrase.start, phrase.end, "verse"),))
    edits.save(edits.identify(song), saved, scope="shared")
    analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    assert edits.load_file(song).edits == saved

    def no_reanalysis(*args, **kwargs):
        raise AssertionError("the live analysis should reuse the prepared cache")

    monkeypatch.setattr(analysis, "spectral_features", no_reanalysis)
    monkeypatch.setattr(genre, "detect", lambda a, song: genre.GenreCall("techno", "you"))
    live = analysis.analyze(song, cache_dir=cache, verbose=False)
    assert live.genre == "techno"
    assert [(p.start, p.end, p.manual_section) for p in live.phrases if p.manual_section] == [
        (phrase.start, phrase.end, "verse")
    ]


def test_cache_only_is_preserved_when_half_time_is_selected(tmp_path, monkeypatch):
    from tests.synthetic import synthetic_analysis

    song = tmp_path / "song.wav"
    song.write_bytes(b"audio")
    for tempo in ("full", "half"):
        (tmp_path / f"{tempo}.npz").touch()
        (tmp_path / f"{tempo}.json").write_text(f'{{"grid": {analysis.GRID}}}')
    monkeypatch.setattr(analysis, "readable_audio", lambda path, cache: song)
    monkeypatch.setattr(analysis, "cache_paths", lambda path, cache, tempo=None:
                        (tmp_path / f"{tempo or 'full'}.npz", tmp_path / f"{tempo or 'full'}.json"))
    monkeypatch.setattr(analysis, "_load", lambda npz, meta: synthetic_analysis(bpm=140 if npz.stem == "full" else 70))
    monkeypatch.setattr(halftime, "heard", lambda a: a.bpm == 140)
    monkeypatch.setattr(analysis, "_finish", lambda *args: pytest.fail("offline analysis must not finish genre"))
    result = analysis.analyze(song, cache_dir=tmp_path, verbose=False, cache_only=True)
    assert result.bpm == 70


def test_off_tempo_refresh_keeps_cache_and_offline_options(tmp_path, monkeypatch):
    from tests.synthetic import synthetic_analysis

    original = tmp_path / "song.m4a"
    decoded = tmp_path / "decoded.wav"
    npz, metadata = tmp_path / "saved.npz", tmp_path / "saved.json"
    npz.write_bytes(b"old audio analysis")
    metadata.write_text("old metadata")
    monkeypatch.setattr(analysis, "readable_audio", lambda path, cache: decoded)
    monkeypatch.setattr(analysis, "cache_paths", lambda *args: (npz, metadata))
    monkeypatch.setattr(analysis, "_load", lambda *args: synthetic_analysis())
    monkeypatch.setattr(analysis, "_off_tempo", lambda *args: True)
    progress = lambda *args: None  # noqa: E731
    real_analyze = analysis.analyze

    def refresh(path, cache, verbose, tempo, **kwargs):
        assert path == original and cache == tmp_path and not verbose and tempo is None
        assert kwargs == {"_refresh": True, "cache_only": True, "progress": progress}
        assert npz.read_bytes() == b"old audio analysis" and metadata.read_text() == "old metadata"
        raise RuntimeError("refresh failed")

    monkeypatch.setattr(analysis, "analyze", refresh)
    with pytest.raises(RuntimeError, match="refresh failed"):
        real_analyze(original, tmp_path, verbose=False, cache_only=True, progress=progress)
    assert npz.exists() and metadata.exists()


@pytest.mark.parametrize("interrupted", [False, True])
def test_ffmpeg_failure_never_leaves_a_partial_decoded_cache(tmp_path, monkeypatch, interrupted):
    song = tmp_path / "song.m4a"
    song.write_bytes(b"requires decoding")
    monkeypatch.setattr(analysis.sf, "info", lambda path: (_ for _ in ()).throw(RuntimeError("not readable")))
    monkeypatch.setattr(analysis, "ffmpeg", lambda: "ffmpeg")

    def fail(cmd, **kwargs):
        assert cmd[-3:-1] == ["-f", "wav"]
        Path(cmd[-1]).write_bytes(b"partial audio" * 10)
        if interrupted:
            raise KeyboardInterrupt
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(KeyboardInterrupt if interrupted else subprocess.CalledProcessError):
        analysis.readable_audio(song, tmp_path / "cache")
    assert not analysis.decoded_cache_path(song, tmp_path / "cache").exists()
    assert not list((tmp_path / "cache").iterdir())


def test_ffmpeg_publishes_only_the_complete_decode(tmp_path, monkeypatch):
    song = tmp_path / "song.m4a"
    song.write_bytes(b"requires decoding")
    monkeypatch.setattr(analysis.sf, "info", lambda path: (_ for _ in ()).throw(RuntimeError("not readable")))
    monkeypatch.setattr(analysis, "ffmpeg", lambda: "ffmpeg")
    output = analysis.decoded_cache_path(song, tmp_path / "cache")

    def decode(cmd, **kwargs):
        assert not output.exists()
        Path(cmd[-1]).write_bytes(b"decoded audio" * 10)

    monkeypatch.setattr(subprocess, "run", decode)
    assert analysis.readable_audio(song, tmp_path / "cache") == output
    assert output.read_bytes() == b"decoded audio" * 10
    assert list((tmp_path / "cache").iterdir()) == [output]


def test_worker_uses_cache_only(monkeypatch, tmp_path):
    from amadeus.audio import prepare_analysis

    calls = []
    monkeypatch.setattr(sys, "argv", ["prepare_analysis", str(tmp_path / "song.wav")])
    monkeypatch.setattr(prepare_analysis.system, "lower_priority", lambda: None)
    monkeypatch.setattr(prepare_analysis, "analyze", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(prepare_analysis.song_identity, "tag_for_preparation",
                        lambda path: calls.append(("tag", path)))
    prepare_analysis.main()
    assert calls == [
        ("tag", str(tmp_path / "song.wav")),
        ((str(tmp_path / "song.wav"), prepare_analysis.paths.CACHE),
         {"verbose": False, "cache_only": True, "progress": prepare_analysis.report}),
    ]


def test_worker_prepares_a_real_file_in_its_data_folder(tmp_path):
    song = tmp_path / "track.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    data = tmp_path / "data"
    data.mkdir()
    env = {**os.environ, "AMADEUS_DATA": str(data), "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
    result = subprocess.run([sys.executable, "-B", "-m", "amadeus.audio.prepare_analysis", str(song)],
                            env=env, capture_output=True, text=True, check=True, timeout=120)
    assert "AMADEUS_PREPARATION audio_scan 100" in result.stdout
    assert "AMADEUS_PREPARATION audio_finishing -" in result.stdout
    npz, meta = analysis.cache_paths(song, data / ".cache")
    assert npz.is_file() and meta.is_file()
    assert analysis._load(npz, meta).duration == pytest.approx(20)
    if sys.platform == "win32":
        with sqlite3.connect(data / "config" / "song-identities.sqlite3") as db:
            assert db.execute("SELECT path FROM locations").fetchone() == (str(song.resolve()),)
