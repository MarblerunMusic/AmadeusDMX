import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from amadeus import pipeline
from amadeus.audio import analysis, edits, form, genre, instruments, song_genre, sound, stems
from amadeus.director import direct
from amadeus.director.style import SetGenre
from amadeus.director.timecode import TimecodeDirector
from amadeus.engine.timecode import TimecodeMixin
from tests.synthetic import synthetic_analysis


@pytest.fixture
def songs(tmp_path, monkeypatch):
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "config" / "genres.json")
    first = tmp_path / "one" / "song.wav"
    second = tmp_path / "two" / "song.wav"
    duplicate = tmp_path / "three" / "other.wav"
    for path in (first, second, duplicate):
        path.parent.mkdir()
    sf.write(first, np.zeros(100), 8000)
    sf.write(second, np.ones(100) * 0.5, 8000)
    duplicate.write_bytes(first.read_bytes())
    return first, second, duplicate


def expected(state):
    return {key: state[key] for key in ("content", "choice", "source")}


def test_choices_are_shared_by_identical_content_not_filename(songs):
    first, second, duplicate = songs
    before = song_genre.read(first)
    song_genre.change(first, "techno", expected(before))
    assert song_genre.read(first)["choice"] == "techno"
    assert song_genre.read(duplicate)["choice"] == "techno"
    assert song_genre.read(second)["choice"] is None

    a = synthetic_analysis()
    a.path = str(first)
    a.original_path = str(first)
    assert (genre.detect(a, ask_model=False).genre, genre.detect(a, ask_model=False).source) == ("techno", "you")
    assert SetGenre().genre_for(str(first), "techno", "you") == "techno"


def test_legacy_choice_remains_and_automatic_reset_is_per_recording(songs):
    first, second, _ = songs
    genre.OVERRIDES.parent.mkdir(parents=True)
    genre.OVERRIDES.write_text(json.dumps({"song": "house"}), encoding="utf-8")
    legacy = song_genre.read(first)
    assert (legacy["choice"], legacy["source"]) == ("house", "legacy")
    song_genre.change(first, None, expected(legacy))
    assert (song_genre.read(first)["choice"], song_genre.read(first)["source"]) == (None, "auto")
    assert song_genre.read(second)["choice"] == "house"
    assert json.loads(genre.OVERRIDES.read_text(encoding="utf-8"))["song"] == "house"
    a = synthetic_analysis()
    a.path = a.original_path = str(first)
    assert genre.detect(a, ask_model=False).source != "you"


def test_legacy_decoded_filename_is_recognized(tmp_path, monkeypatch):
    song = tmp_path / "song.m4a"
    song.write_bytes(b"not readable directly")
    monkeypatch.setattr(genre, "OVERRIDES", tmp_path / "genres.json")
    key = analysis.decoded_cache_path(song, song_genre.paths.CACHE).stem
    genre.OVERRIDES.write_text(json.dumps({key: "house"}), encoding="utf-8")
    assert (song_genre.read(song)["choice"], song_genre.read(song)["source"]) == ("house", "legacy")


def test_automatic_estimate_uses_cached_analysis_not_the_manual_override(songs, tmp_path, monkeypatch):
    first, _, _ = songs
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(song_genre.paths, "CACHE", cache)
    monkeypatch.setattr(sound, "CACHE", cache / "styles")
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "stems")
    a = synthetic_analysis()
    a.path = str(first)
    a.roll, a.pauses = np.zeros(len(a.beats)), np.zeros((0, 2))
    analysis._save(a, *analysis.cache_paths(first, cache))
    stem_dir = stems._dir(first)
    stem_dir.mkdir(parents=True)
    np.savez(stem_dir / "notes.npz", t=np.array([]), s=np.array([]), p=np.array([]))
    frames = int(np.ceil(a.duration * 2))
    np.savez(stem_dir / "vocal_presence.npz", sung=np.ones(frames, bool), alive=np.ones(frames, bool), fps=2.0)
    sound.CACHE.mkdir()
    sound._cached(first).write_text('{"cached_example": 0.5}', encoding="utf-8")
    monkeypatch.setattr(genre, "tags", lambda path: {"genre": "rock"})
    monkeypatch.setattr(genre, "plausible", lambda name, facts: True)
    monkeypatch.setattr(genre, "from_model", lambda *args: pytest.fail("the model was contacted"))
    monkeypatch.setattr(instruments, "available", lambda: pytest.fail("instrument models were loaded"))
    monkeypatch.setattr(stems, "cached_part", lambda *args: pytest.fail("stems were computed"))
    monkeypatch.setattr(analysis, "analyze", lambda *args, **kwargs: pytest.fail("audio was analysed"))
    genre.set_track_override(first, "pop")

    assert form.facts(a, first, cache_only=True)["vocal_share"] == 1.0
    snapshot = song_genre.read(first)
    assert (snapshot["choice"], snapshot["source"]) == ("pop", "manual")
    assert (snapshot["estimate"], snapshot["estimate_state"], snapshot["estimate_error"]) == ("rock", "detected", None)
    assert sound.facts(first, cache_only=True) == {"cached_example": 0.5}
    assert {file.name for file in stem_dir.iterdir()} == {"notes.npz", "vocal_presence.npz"}
    reset = song_genre.change(first, None, expected(snapshot))
    assert (reset["choice"], reset["estimate"], reset["estimate_state"]) == (None, "rock", "detected")


def test_automatic_estimate_distinguishes_missing_unknown_and_bad_analysis(songs, tmp_path, monkeypatch):
    first, _, _ = songs
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(song_genre.paths, "CACHE", cache)
    monkeypatch.setattr(sound, "CACHE", cache / "styles")
    monkeypatch.setattr(stems, "STEMS_DIR", tmp_path / "stems")
    assert song_genre.read(first)["estimate_state"] == "missing"

    a = synthetic_analysis()
    a.path = str(first)
    a.roll, a.pauses = np.zeros(len(a.beats)), np.zeros((0, 2))
    npz, meta = analysis.cache_paths(first, cache)
    analysis._save(a, npz, meta)
    monkeypatch.setattr(genre, "detect", lambda *args, **kwargs: genre.GenreCall("", "unknown"))
    snapshot = song_genre.read(first)
    assert (snapshot["estimate"], snapshot["estimate_state"], snapshot["estimate_error"]) == (None, "unknown", None)

    meta.write_text("{", encoding="utf-8")
    snapshot = song_genre.read(first)
    assert snapshot["estimate"] is None and snapshot["estimate_state"] == "error"
    assert snapshot["estimate_error"]


def test_finish_applies_genre_without_losing_manual_sections(songs, tmp_path, monkeypatch):
    first, _, _ = songs
    a = synthetic_analysis()
    a.path = str(first)
    phrase = a.phrases[2]
    saved = edits.LoadedEdits(
        edits.SongEdits(a.duration, (edits.Section(phrase.start, phrase.end, "verse"),)), "shared"
    )
    monkeypatch.setattr(analysis, "_with_notes", lambda a, path: a)
    monkeypatch.setattr(analysis, "_with_vocal_pickups", lambda a, path: None)
    monkeypatch.setattr(form, "facts", lambda a, path: {"song": False})
    genre.set_track_override(first, "rock")
    result = analysis._finish(a, first, first, tmp_path, False, None, offline_preview=True,
                              saved_edits=saved, use_saved_edits=True)
    assert (result.genre, result.genre_source) == ("rock", "you")
    assert [(p.start, p.end, p.manual_section) for p in result.phrases if p.manual_section] == [
        (phrase.start, phrase.end, "verse")
    ]


def test_changed_song_or_choice_is_not_overwritten(songs):
    first, _, _ = songs
    old = song_genre.read(first)
    song_genre.change(first, "pop", expected(old))
    with pytest.raises(ValueError, match="changed"):
        song_genre.change(first, "rock", expected(old))
    current = song_genre.read(first)
    first.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        song_genre.change(first, "rock", expected(current))


def test_malformed_overrides_are_reported_and_not_replaced(songs):
    first, _, _ = songs
    genre.OVERRIDES.parent.mkdir(parents=True)
    genre.OVERRIDES.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        song_genre.read(first)
    with pytest.raises(ValueError):
        genre.set_track_override(first, "pop")
    assert genre.OVERRIDES.read_text(encoding="utf-8") == "{"


def test_concurrent_genre_choices_preserve_both_recordings(songs):
    first, second, _ = songs
    with ThreadPoolExecutor(max_workers=2) as workers:
        list(workers.map(lambda pair: genre.set_track_override(*pair), [(first, "pop"), (second, "techno")]))
    assert song_genre.read(first)["choice"] == "pop"
    assert song_genre.read(second)["choice"] == "techno"


def test_batch_streams_each_result_and_keeps_going_after_a_file_error(monkeypatch):
    output = io.StringIO()
    calls = []

    def read(path):
        calls.append(path)
        if path == "bad":
            assert json.loads(output.getvalue().splitlines()[0])["path"] == "first"
            raise OSError("file unavailable")
        return {"choice": path}

    monkeypatch.setattr(song_genre, "read", read)
    monkeypatch.setattr(sys, "argv", ["song_genre", "--batch"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(["first", "bad", "last"])))
    monkeypatch.setattr(sys, "stdout", output)
    song_genre.main()
    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    assert calls == ["first", "bad", "last"]
    assert rows == [
        {"path": "first", "snapshot": {"choice": "first"}, "error": None},
        {"path": "bad", "snapshot": None, "error": "file unavailable"},
        {"path": "last", "snapshot": {"choice": "last"}, "error": None},
    ]


def test_manual_genre_changes_plan_and_timecode_keys():
    a = synthetic_analysis()
    a.path = ""
    plan = direct(a, TimecodeDirector(), verbose=False)
    engine = SimpleNamespace(rig={"elements": []}, a=a, tc_calm=False, tc_feel=0, tc_drive=0,
                             plan=plan, head_pos=[], tc_hz=1, tc_gap=0, lead_ids=())
    original = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    a.genre, a.genre_source = "rock", "you"
    rock = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    a.genre = "techno"
    techno = pipeline._sections_key(a), TimecodeMixin.tc_key(engine)
    assert all(before != after for before, after in zip(original, rock))
    assert all(before != after for before, after in zip(rock, techno))
    a.genre, a.genre_source = "", "unknown"
    assert (pipeline._sections_key(a), TimecodeMixin.tc_key(engine)) == original
