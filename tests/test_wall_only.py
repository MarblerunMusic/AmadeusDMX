"""LED wall mode follows the music without separating tracks or driving fixtures."""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest

from amadeus import pipeline
from amadeus.cli import show as show_cli
from amadeus.engine.realism import Realism
from amadeus.rig.loader import load_rig
from amadeus.show import feed, live, player, tracks
from amadeus.show.sources.base import Deck
from amadeus.show.standin import build
from amadeus.timecode import build as timecode_build


def test_wall_only_prepares_rules_then_selected_director_without_separating(tmp_path, monkeypatch):
    song = tmp_path / "track.wav"
    song.touch()
    rig = load_rig("tests/sets/small.json")
    shows = tracks.TrackShows(rig, "openai", tmp_path, wall_only=True)
    analysis = SimpleNamespace(genre="techno", style="", beats=[])
    calls = []
    prepared = threading.Event()

    def get_plan(path, director, redo, **kwargs):
        calls.append((director, kwargs["rig"]))
        return analysis, [SimpleNamespace(source=director)]

    def install(file, a, plan, director):
        shows.shows[file] = (a, plan, None, director)
        if director == "openai":
            prepared.set()

    monkeypatch.setattr(pipeline, "get_plan", get_plan)
    monkeypatch.setattr(shows, "_install", install)
    monkeypatch.setattr(shows, "_separate", lambda file: pytest.fail("separation must not run"))
    shows._build(str(song))
    assert prepared.wait(timeout=5)
    assert calls == [("rules", rig), ("openai", rig)]
    assert shows.progress(str(song))["stems"] == "n/a"
    assert shows.progress(str(song))["ai"] == "done"
    assert shows.shows[str(song)][3] == "openai"
    assert isinstance(shows._engine(str(song), analysis, [], tracks.SHOW_PIECE), tracks.WallEngine)


def test_fixture_free_wall_feed_keeps_beat_plan_and_music():
    original = load_rig("tests/sets/small.json")
    rig = tracks.wall_rig({**original, "screen": False})
    a, plan, engine, _ = build(rig, 120, 64, wall_only=True)
    i, states = engine.render(1.0)
    real = Realism(rig)
    hello = json.loads(feed.hello(a, plan, rig, real, title="test", director="rules"))
    fields = feed.Feed(rig, real, 0.025).fixture_fields(states)
    assert original["fixtures"]
    assert states == {} and hello["fixtures"] == [] and fields["fx"] == []
    assert hello["screen"] and hello["plan"][i]["screen"]
    assert engine.beat_info(1.0)[0] >= 0
    assert any(live.Bands().at([(1, states, None, (a, plan, engine, "rules"), 1.0, i)]))


def test_live_wall_only_sends_music_and_director_frames_without_dmx(tmp_path, monkeypatch):
    from websockets.asyncio import server

    rig = load_rig("tests/sets/small.json")
    song = str(tmp_path / "track.wav")
    show = build(tracks.wall_rig(rig), 120, 64, wall_only=True)
    deck = Deck(1, song, 1, 64, True, 120, 120, 1, time.monotonic())
    listener = SimpleNamespace(decks={1: deck}, alive=lambda: True, label="test DJ")
    frames, hellos = [], []
    feed_type = feed.Feed

    class Feed:
        watched = True

        def __init__(self, rig, real, period):
            self.inner = feed_type(rig, real, period)

        async def handler(self, ws):
            pass

        def set_hello(self, msg):
            hellos.append(json.loads(msg))

        def set_compared(self, compared):
            self.inner.set_compared(compared)

        def set_songs(self, songs):
            self.inner.set_songs(songs)

        def fixture_fields(self, states, lasers):
            return self.inner.fixture_fields(states, lasers)

        def send(self, status, fixtures, states):
            frames.append({**status, **fixtures()})

    class Server:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class StopLoop(Exception):
        pass

    async def stop(_):
        raise StopLoop()

    monkeypatch.setattr(live, "RunLog", lambda cache: None)
    monkeypatch.setattr(live, "open_listener", lambda *args: listener)
    monkeypatch.setattr(live, "open_output", lambda *args: pytest.fail("DMX opened"))
    monkeypatch.setattr(live, "serve_http", lambda *args: SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(live.feedlib, "Feed", Feed)
    monkeypatch.setattr(server, "serve", lambda *args: Server())
    monkeypatch.setattr(live.asyncio, "sleep", stop)
    monkeypatch.setattr(live.ShowArc, "save", lambda *args: None)
    monkeypatch.setattr(tracks.TrackShows, "get", lambda self, file: show)
    with pytest.raises(StopLoop):
        asyncio.run(live.run(rig, "rules", None, cache=tmp_path, show=object(), wall_only=True))
    assert hellos[0]["screen"] and hellos[0]["plan"]
    assert frames[0]["fx"] == [] and frames[0]["bands"]
    assert frames[0]["decks"][0]["track"] == "track"


def test_wall_only_single_track_timecode_never_separates_or_builds_lighting(tmp_path, monkeypatch):
    song = tmp_path / "track.wav"
    rig = load_rig("tests/sets/small.json")
    args = SimpleNamespace(
        cmd="play", wav=song, director="timecode", redo=False, tempo=None, show=object(), wall_only=True,
        artnet=None, style=None, mute=True, start=0, port=8080, ws_port=8765,
    )
    played = []
    analysis = SimpleNamespace(style="", genre="")
    monkeypatch.setattr("amadeus.rig.loader.load_rig", lambda show: rig)
    monkeypatch.setattr(pipeline, "separate_now", lambda *args: pytest.fail("separation must not run"))
    monkeypatch.setattr(timecode_build, "run", lambda *args, **kwargs: pytest.fail("lighting cues must not be built"))
    monkeypatch.setattr(pipeline, "get_plan", lambda *args, **kwargs: (analysis, []))

    async def play(*args, **kwargs):
        played.append(kwargs)

    monkeypatch.setattr(player, "play", play)
    show_cli.direct_or_play(args)
    assert played[0]["wall_only"] is True and played[0]["artnet_ip"] is None


@pytest.mark.parametrize("run", [live.run, player.play])
def test_wall_only_rejects_dmx_before_opening_output(run, monkeypatch):
    monkeypatch.setattr(live, "open_output", lambda *a, **k: pytest.fail("DMX opened"))
    monkeypatch.setattr(player, "open_output", lambda *a, **k: pytest.fail("DMX opened"))
    with pytest.raises(ValueError, match="cannot be combined"):
        if run is live.run:
            asyncio.run(run({}, None, "rig", wall_only=True))
        else:
            asyncio.run(run(None, [], {}, director="rules", artnet_ip="rig", wall_only=True))
