"""Playing a track with a set whose decision model is the OpenAI director, without a key: the rules light it (as in
a live show), instead of the engine stopping. A --director openai on the command line still asks for the key."""

from argparse import Namespace

import pytest

from amadeus import pipeline
from amadeus.cli import show as cli


class Stop(Exception):
    pass


class Show:
    def load(self):
        return {"director": "openai"}


def _director(monkeypatch, tmp_path, director="auto"):
    monkeypatch.setattr("amadeus.rig.loader.load_rig", lambda show: {})
    monkeypatch.setattr("amadeus.show.playback.load_live", lambda *args: None)
    chosen = []

    def pick(name, *a, **k):
        chosen.append(name)
        raise Stop

    monkeypatch.setattr(pipeline, "pick_director", pick)
    args = Namespace(cmd="play", director=director, show=Show(), wav=tmp_path / "t.wav", redo=False, tempo=None,
                     timecode=None, wall_only=False, artnet=None)  # fmt: skip
    with pytest.raises(Stop):
        cli.direct_or_play(args)
    return chosen[0]


def test_a_set_on_openai_without_a_key_plays_with_the_rules(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(pipeline, "plan_path", lambda *a, **k: tmp_path / "none.plan.json")  # no AI plan made before
    assert _director(monkeypatch, tmp_path) == "rules"


def test_with_a_key_the_set_keeps_its_ai_director(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    assert _director(monkeypatch, tmp_path) == "openai"


def test_an_ai_plan_made_before_still_plays_without_a_key(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(pipeline, "plan_path", lambda *a, **k: tmp_path)  # exists
    assert _director(monkeypatch, tmp_path) == "openai"


def test_the_command_line_choice_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert _director(monkeypatch, tmp_path, director="openai") == "openai"


@pytest.mark.parametrize("timecode", [None, "off"])
def test_file_playback_prefers_saved_show_without_separation_or_directing(monkeypatch, tmp_path, timecode):
    from types import SimpleNamespace

    from amadeus.show import playback, player
    from amadeus.timecode import songs

    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    analysis = SimpleNamespace(style="", path=str(song))
    rig, plan = {"name": "second rig"}, [object()]
    monkeypatch.setattr("amadeus.rig.loader.load_rig", lambda show: rig)
    calls = []
    monkeypatch.setattr(playback, "load_live", lambda path, selection, chosen, *args:
                        calls.append((path, selection, chosen)) or playback.LiveShow("saved", analysis, plan, 4))
    monkeypatch.setattr(pipeline, "separate_now", lambda *args: pytest.fail("saved show was separated"))
    monkeypatch.setattr(pipeline, "get_plan", lambda *args, **kwargs: pytest.fail("saved show was directed"))
    monkeypatch.setattr(pipeline, "pick_director", lambda *args: pytest.fail("saved show chose a director"))
    monkeypatch.setattr(songs, "put", lambda *args: None)
    monkeypatch.setattr(songs, "known", lambda *args: False)
    played = []

    async def play(a, decisions, chosen, **kwargs):
        played.append((a, decisions, chosen, kwargs))

    monkeypatch.setattr(player, "play", play)
    selection = object()
    args = Namespace(cmd="play", director="auto", wav=song, show=selection, timecode=timecode,
                     wall_only=False, artnet=None, mute=True, start=0, port=0, ws_port=0)
    cli.direct_or_play(args)
    assert calls == [(song, selection, rig)]
    assert played[0][:3] == (analysis, plan, rig)
    assert played[0][3]["director"] == "saved"
    assert played[0][3]["level"] == 4


def test_timecode_file_playback_does_not_construct_the_show_twice(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from amadeus.show import playback, player
    from amadeus.timecode import build, reading, songs

    song = tmp_path / "song.wav"
    song.write_bytes(b"song")
    analysis, plan, rig = SimpleNamespace(style=""), [object()], {}
    monkeypatch.setattr("amadeus.rig.loader.load_rig", lambda show: rig)
    monkeypatch.setattr(reading, "chosen", lambda: False)
    monkeypatch.setattr(songs, "put", lambda *args: None)
    monkeypatch.setattr(playback, "load_live", lambda *args: pytest.fail("timecode read the regular show"))
    monkeypatch.setattr(pipeline, "separate_now", lambda *args: None)
    monkeypatch.setattr(pipeline, "pick_director", lambda name, *args: name)
    monkeypatch.setattr(pipeline, "get_plan", lambda *args, **kwargs: (analysis, plan))
    monkeypatch.setattr(build, "run", lambda *args, **kwargs: pytest.fail("constructed a redundant timecode engine"))
    played = []

    async def play(*args, **kwargs):
        played.append(kwargs["director"])

    monkeypatch.setattr(player, "play", play)
    args = Namespace(cmd="play", director="auto", wav=song, show=object(), timecode="on", wall_only=False,
                     redo=False, tempo=None, style=None, artnet=None, mute=True, start=0, port=0, ws_port=0)
    cli.direct_or_play(args)
    assert played == ["timecode"]
