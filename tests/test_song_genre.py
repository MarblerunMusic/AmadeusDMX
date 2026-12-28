import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from amadeus import pipeline
from amadeus.audio import analysis, edits, form, genre, song_genre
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
