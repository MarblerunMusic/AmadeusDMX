import json
import os
import socket
import subprocess
import sys

import numpy as np
import pytest
import soundfile as sf

from amadeus.audio import analysis, edits, genre, halftime, instruments, song_preview, song_section_edit
from amadeus.director import RuleDirector, direct
from tests.synthetic import synthetic_analysis


def test_waveform_keeps_stereo_peaks_in_the_correct_time_bins(tmp_path):
    song = tmp_path / "stereo.wav"
    samples = np.zeros((100_003, 2), dtype=np.float32)
    samples[0, 0] = 0.25
    samples[65_535, 1] = -0.75
    samples[-1, 0] = 0.5
    sf.write(song, samples, 10_000, subtype="FLOAT")
    duration, peaks = song_preview.waveform(song, max_peaks=17)
    expected = np.zeros(17)
    for frame, value in ((0, 0.25), (65_535, 0.75), (100_002, 0.5)):
        expected[frame * 17 // len(samples)] = value
    assert duration == pytest.approx(10.0003)
    assert peaks == pytest.approx(expected)


def test_unprepared_track_has_waveform_without_running_analysis(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, [0.0, 0.5, -0.25], 8_000, subtype="FLOAT")
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    result = song_preview.preview(song, tmp_path / "cache")
    assert result["source"] == str(song.resolve())
    assert result["form"] == "missing"
    assert result["sections"] == []
    assert result["peaks"] == pytest.approx([0, 0.5, 0.25])


def test_prepared_track_uses_offline_form_and_saved_sections(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sr = 22050
    t = np.arange(sr * 20) / sr
    sf.write(song, 0.5 * np.sin(2 * np.pi * 100 * t) * np.exp(-((t % 0.5) / 0.08)), sr)
    cache = tmp_path / "cache"
    monkeypatch.setattr(edits, "DIR", tmp_path / "saved")
    monkeypatch.setattr(instruments, "MODELS", tmp_path / "no-models")
    monkeypatch.setattr(instruments, "OLD_MODELS", tmp_path / "no-old-models")
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("preview attempted a connection"))
    automatic = analysis.analyze(song, cache_dir=cache, verbose=False, cache_only=True)
    phrase = automatic.phrases[0]
    saved = edits.SongEdits(automatic.duration, (edits.Section(phrase.start, phrase.end, "verse"),))
    edits.save(edits.identify(song), saved, scope="shared")
    analyze = analysis.analyze
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    calls = []

    def detect(a, ask_model=True, song=None):
        calls.append(ask_model)
        return genre.GenreCall("pop", "you")

    monkeypatch.setattr(genre, "detect", detect)
    result = song_preview.preview(song, cache)
    assert calls == [False]
    assert result["form"] == "ready"
    assert any(section["name"] == "verse" and section["manual"] for section in result["sections"])
    assert edits.load_file(song).edits == saved
    selected = next(section for section in result["sections"] if section["manual"])
    song_section_edit.change(song, result["snapshot"], selected, "chorus", cache)
    with pytest.raises(ValueError, match="changed since"):
        song_section_edit.change(song, result["snapshot"], selected, "bridge", cache)
    updated = song_preview.preview(song, cache)
    chosen = next(section for section in updated["sections"] if section["manual"])
    assert chosen["name"] == "chorus"
    live = analyze(song, cache_dir=cache, verbose=False)
    plan = direct(live, RuleDirector(), verbose=False)
    assert any(p.manual_section == "chorus" and d.section == "chorus" for p, d in zip(live.phrases, plan))
    song_section_edit.change(song, updated["snapshot"], chosen, None, cache)
    assert not edits.load_file(song).edits.sections


def test_preview_names_club_sections_and_preserves_song_and_manual_labels(tmp_path, monkeypatch):
    a = synthetic_analysis()
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    a.phrases[1].part = "instrumental"
    a.phrases[2].manual_section = "prechorus"
    monkeypatch.setattr(analysis, "_load", lambda *args: a)
    monkeypatch.setattr(analysis, "_finish", lambda *args, **kwargs: a)
    monkeypatch.setattr(halftime, "heard", lambda a: False)
    from amadeus.director.rules import RuleDirector

    monkeypatch.setattr(RuleDirector, "decide", lambda *args: pytest.fail("preview generated a lighting decision"))
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "ready"
    sections = result["sections"]
    assert [s["name"] for s in sections[:6]] == ["intro", "instrumental", "prechorus", "drop", "drop", "breakdown"]
    assert sections[2]["manual"]
    assert all(s["name"] for s in sections)


def test_bad_cache_keeps_waveform_and_reports_the_error(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.write_bytes(b"not an npz")
    metadata.write_text("{}", encoding="utf-8")
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "error"
    assert result["error"]
    assert len(result["peaks"]) == 100


def test_missing_half_time_cache_does_not_trigger_analysis(tmp_path, monkeypatch):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    npz, metadata = analysis.cache_paths(song, tmp_path)
    npz.touch()
    metadata.touch()
    monkeypatch.setattr(analysis, "_load", lambda *args: object())
    monkeypatch.setattr(halftime, "heard", lambda a: True)
    monkeypatch.setattr(analysis, "analyze", lambda *a, **k: pytest.fail("preview ran analysis"))
    result = song_preview.preview(song, tmp_path)
    assert result["form"] == "error"
    assert "half-time" in result["error"]
    assert len(result["peaks"]) == 100


def test_worker_returns_json_without_creating_analysis(tmp_path):
    song = tmp_path / "song.wav"
    sf.write(song, np.zeros(100), 8_000)
    data = tmp_path / "data"
    data.mkdir()
    env = {**os.environ, "AMADEUS_DATA": str(data), "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
    result = subprocess.run([sys.executable, "-B", "-m", "amadeus.audio.song_preview", str(song)],
                            env=env, capture_output=True, text=True, check=True, timeout=60)
    parsed = json.loads(result.stdout)
    assert parsed["form"] == "missing"
    assert parsed["duration"] == pytest.approx(0.0125)
    assert not list(data.rglob("*.analysis.*"))


def test_preview_and_section_workers_exchange_a_real_saved_edit(tmp_path):
    song = tmp_path / "song.wav"
    a = synthetic_analysis()
    sf.write(song, np.zeros(round(a.duration * 1000)), 1000)
    a.path = str(song)
    a.roll = np.zeros(len(a.beats))
    a.pauses = np.zeros((0, 2))
    data = tmp_path / "data"
    cache = data / ".cache"
    cache.mkdir(parents=True)
    analysis._save(a, *analysis.cache_paths(song, cache))
    env = {**os.environ, "AMADEUS_DATA": str(data), "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}

    def run(module, input=None, check=True):
        return subprocess.run([sys.executable, "-B", "-m", module, str(song)], env=env, input=input,
                              capture_output=True, text=True, check=check, timeout=60)

    preview = json.loads(run("amadeus.audio.song_preview").stdout)
    assert preview["form"] == "ready"
    selected = preview["sections"][1]
    request = json.dumps({"snapshot": preview["snapshot"], "selected": selected, "name": "chorus"})
    assert json.loads(run("amadeus.audio.song_section_edit", request).stdout) == {"ok": True}
    reopened = json.loads(run("amadeus.audio.song_preview").stdout)
    assert any(section["name"] == "chorus" and section["manual"] for section in reopened["sections"])
    stale = run("amadeus.audio.song_section_edit", request, check=False)
    assert stale.returncode != 0
    assert "changed since opening" in stale.stderr
