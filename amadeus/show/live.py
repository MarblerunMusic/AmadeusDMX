"""Live mode: follow a DJ's mix: VirtualDJ on this computer or on a DJ laptop (Amadeus Link), or another DJ
software through its integration (`--source NAME`, see amadeus/show/sources).

VirtualDJ's AmadeusLink plugin streams every deck's track, position, play state, tempo and volume. Every
track that appears is analysed and planned (rules immediately, the AI director in the background), and each
deck plays its own light show at exactly the position VirtualDJ reports, so seeks, loops, pitch changes and
cuts are followed. When several decks are audible, colours and brightness blend by volume; the moving heads
follow the dominant deck.
"""

from __future__ import annotations

import asyncio
import errno
import json
import math
import sys
import threading
import time
from pathlib import Path

from amadeus import aikey, paths
from amadeus.audio import astra
from amadeus.dmx.outputs import drives_real_lights, open_output
from amadeus.dmx.persistent import BrokerClient
from amadeus.engine import State
from amadeus.engine.ambience import NAME as AMBIENCE
from amadeus.engine.djspot import DjSpots
from amadeus.engine.realism import Realism
from amadeus.library import fixtures as fxlib
from amadeus.rig import group_settings
from amadeus.show import feed as feedlib
from amadeus.show import prefs
from amadeus.show.arc import ShowArc
from amadeus.show.clock import light_lead
from amadeus.show.helper import Helpers
from amadeus.show.lineup import Lineup
from amadeus.show.looklog import LookLog
from amadeus.show.mixer import Mixer
from amadeus.show.padlive import PadTaps
from amadeus.show.room import RoomLights
from amadeus.show.runlog import RunLog, Tee, memory_mb
from amadeus.show.sources.base import PhaseLock
from amadeus.show.standin import NAME as STANDIN
from amadeus.show.standin import StandIns
from amadeus.show.tracks import SHOW_PIECE, TrackShows
from amadeus.show.vdj import UDP_PORT, Listener
from amadeus.web.server import serve as serve_http

DEFAULT_LINK_PORT = 7123
SILENT_GRACE_S = 4.0  # the DJ software's readings late this long (a busy computer): the decks play on, never dark
HANDOVER_S = 1.5  # a deck's stand-in groove crossfades into its own show this long (a new plan: its heads glide)
# A new plan for the playing track (a level, a knob, a preference, the AI's, separated instruments) waits for the
# next phrase and takes over as it starts: the phrase change is the transition. A phrase this close is too close
# (the next one then); the DJ jumping back this far past where it waited from: the new plan at once.
SWITCH_AHEAD_S = 0.5
SWITCH_SEEK_S = 1.0
AMBIENCE_HANDOVER_S = 6.0  # in or out of the ambience program: the light melts over too
DJ_LOOKUP_TRIES = 5  # × 3 s: how long to look for a DJ laptop by name before giving up


def _new_audible_music(previous: dict[int, tuple[str, str, str]], current: dict[int, tuple[str, str, str]]) -> bool:
    for deck, identity in current.items():
        if deck not in previous:
            return True
        for before, after in zip(previous[deck], identity):
            if before and after:
                if before != after:
                    return True
                break
    return False


def port_in_use_message() -> str:
    """Why the plugin's port is taken, and what to do: the Amadeus Link app on this computer, or another engine."""
    from amadeus.system import running

    if running("AmadeusLink.app", "Amadeus Link.app", "AmadeusLink.exe"):
        return (
            f"VirtualDJ's port ({UDP_PORT}) is taken by the Amadeus Link app on this computer. Amadeus Link is for "
            "a DJ laptop that isn't this computer: quit it here and start the live show again. (If VirtualDJ runs on "
            "another laptop, start with that laptop instead: --remote auto --code NNNN.)"
        )
    if running("amadeus live", "-m amadeus live"):
        return f"VirtualDJ's port ({UDP_PORT}) is taken by another live show already running: stop that one first."
    return f"VirtualDJ's port ({UDP_PORT}) is taken by another program on this computer: close it and try again."


def open_listener(remote: str | None, code: str | None, cache: Path, source: str | None = None, opts=None):
    """The decks: from the plugin on this computer, or (`remote`) from a DJ laptop's Amadeus Link app:
    'dj:NAME' (its Bonjour name, as the Mac app lists it), 'auto' (the first one found) or HOST[:PORT];
    or (`source`) from another DJ software's integration, with its options."""
    if source and source != "vdj":
        from amadeus.show.sources import open_source

        return open_source(source, **(opts or {}))
    if not remote:
        try:
            return Listener()
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE)):  # (Windows)
                raise
            raise SystemExit(port_in_use_message()) from None
    from amadeus.show.link import RemoteListener, browse, resolve

    if remote.startswith("dj:"):
        found = None
        for _ in range(DJ_LOOKUP_TRIES):  # the DJ laptop's app may still be starting up
            found = resolve(remote[3:])
            if found:
                break
        if not found:
            raise SystemExit(f"Can't find the DJ laptop '{remote[3:]}' on the network")
        host, port = found
    elif remote == "auto":
        found = browse()
        if not found:
            raise SystemExit("No Amadeus Link found on the network. Is it switched on on the DJ laptop?")
        name, host, port = found[0]
        print(f"Amadeus Link: found {name} at {host}:{port}")
    else:
        host, _, p = remote.rpartition(":")
        host, port = (host, int(p)) if host else (remote, DEFAULT_LINK_PORT)
    if not code:
        raise SystemExit("--code: the 4-digit pairing code the Amadeus Link app shows on the DJ laptop")
    return RemoteListener(host, port, code, cache)


class DirectorFollower:
    """Follows what the apps save while the show runs: each group's ceiling on the rig, and without --director the
    set's decision model."""

    def __init__(self, show, shows: TrackShows, director: bool = True):
        self.show, self.shows, self.director = show, shows, director
        self.mtime = show.mtime()
        self.checked = 0.0

    def poll(self, now: float):
        if now - self.checked < 0.3:
            return
        self.checked = now
        try:
            m = self.show.mtime()
            if m != self.mtime:
                self.mtime = m
                doc = self.show.load()
                if self.director:
                    self.shows.set_director(doc.get("director", "rules"))
                group_settings.follow(
                    doc.get("groups"), doc.get("main_character")
                )  # each group's ceiling, set by eye while the show runs
        except (OSError, json.JSONDecodeError):
            pass


class Bands:
    """The spectrum of what is playing (the visualiser's meters): each deck's bands, weighted by volume."""

    def __init__(self):
        self.cache: dict[int, list] = {}  # per analysis

    def at(self, parts) -> list[float]:
        total, acc = 0.0, None
        for w, _, _, show, t, _ in parts:
            a = show[0]
            arrs = self.cache.get(id(a))
            if arrs is None:
                arrs = self.cache[id(a)] = [a.band_norm(k) for k in a.bands_db]
            f = min(max(int(t * a.fps), 0), len(arrs[0]) - 1)
            vals = [float(b[f]) for b in arrs]
            acc = [x * w for x in vals] if acc is None else [p + x * w for p, x in zip(acc, vals)]
            total += w
        return [round(x / total, 3) for x in acc] if acc and total > 0 else [0, 0, 0, 0, 0]


def _copy_offset(a, deck) -> float:
    """A streamed track's copy against the stream (streamed.copy_offset), said once in the log."""
    from amadeus.show.sources.streamed import copy_offset

    off = copy_offset(a.beats, a.duration, deck.stream_info)
    name = deck.stream_info.name
    if off is None:
        print(f"  ⇥ {name}: the copy's beats don't line up clearly with {deck.stream.title()}'s grid: played as is")
        return 0.0
    if abs(off) >= 0.002:
        print(f"  ⇥ {name}: the copy runs {abs(off) * 1000:.0f} ms {'behind' if off > 0 else 'ahead of'} the "
              f"{deck.stream.title()} stream: lit at the stream's beat")  # fmt: skip
    return off


def _health_line(hs: dict, listener: Listener, shows: TrackShows):
    """One line of vital signs (live --health)."""
    from amadeus.system import peak_memory_mb

    now = time.monotonic()
    dt = now - hs["t0"]
    pkts = listener.packets - hs["packets"]
    decks = " ".join(
        f"{d.deck}:{'▶' if d.play else '■'}{d.pos:.1f}s" for d in sorted(listener.decks.values(), key=lambda d: d.deck)
    )
    silent = now - listener.last if listener.last else float("inf")
    rss = peak_memory_mb()
    dj = getattr(listener, "label", "VirtualDJ")
    flag = f"  ⚠ {dj} sends nothing" if pkts == 0 else ("  ⚠ light loop late" if hs["worst"] > 0.1 else "")
    print(
        f"  ♥ {time.strftime('%H:%M:%S')} {dj} {pkts / dt:4.1f} pkt/s (last {min(silent, 999):.1f}s ago) "
        f"decks [{decks}] · loop {hs['frames'] / dt:4.1f} fps, worst late {hs['worst'] * 1000:.0f} ms · "
        f"shows {len(shows.shows)} · threads {threading.active_count()} · "
        f"mem {memory_mb():.0f} MB (peak {rss:.0f}){flag}",
        flush=True,
    )
    if hasattr(listener, "health"):  # VirtualDJ on another computer: the link's own vital signs
        print(f"    {listener.health()}", flush=True)
    hs.update(t0=now, frames=0, worst=0.0, packets=listener.packets)


def next_phrase(plan: list, t: float, *, allow_last: bool = False) -> float:
    """When a new plan takes over from track time t: the next phrase's start at least SWITCH_AHEAD_S away (never,
    in the last phrase: the next track brings its new plan)."""
    return next((d.start for d in plan if d.start >= t + SWITCH_AHEAD_S),
                min(plan[-1].end, t + SWITCH_AHEAD_S) if allow_last and plan else math.inf)


def handover_s(old: tuple | None, new: tuple) -> float:
    """How long a deck's new show takes over from the old one: gently when either is the ambience program's."""
    slow = old is not None and AMBIENCE in (old[2].program, new[2].program)
    return AMBIENCE_HANDOVER_S if slow else HANDOVER_S


def plan_change_at(shows: TrackShows, file: str, old: tuple, new: tuple, t: float) -> float:
    """Direct phrase edits must take over before the phrase they edit has ended."""
    if getattr(old[2], "live_lighting_key", ()) != getattr(new[2], "live_lighting_key", ()):
        return t
    return next_phrase(new[1], t, allow_last=file in shows.genre_versions)


def deck_track(deck) -> str:
    """The track on a deck as the apps show it."""
    if deck.file and not deck.stream and not (deck.artist and feedlib.COPY_ID.search(deck.file)):
        return feedlib.shown(Path(deck.file).stem)
    return f"{deck.artist} – {deck.title}".strip(" –")


def _render_show(engine, t: float, special_moments: bool):
    engine.special_moments_enabled = special_moments
    return engine.render(t)


def replan_status(shows: TrackShows, waiting: dict, deck: int | None, t: float) -> dict:
    """For the night card: tracks being planned again ("planning"), or the playing track's new plan waiting for the
    next phrase ("waiting", `in` seconds of the track; None: in the last phrase)."""
    w = waiting.get(deck) if deck is not None else None
    if w is not None and w[1] is not None:
        return {"replan": {"state": "waiting", "in": None if math.isinf(w[1]) else round(max(w[1] - t, 0.0), 1)}}
    if shows.replanning() or w is not None:
        return {"replan": {"state": "planning"}}
    return {}


def settings_control(m: dict, arc: ShowArc, shows: TrackShows, decks: dict, current) -> bool:
    """Scope preference/intensity changes to the deck the operator saw, rejecting a replaced song."""
    if "token" in m and "deck" not in m:
        raise ValueError("A song settings token needs its deck and track.")
    if "deck" in m or "track" in m:
        current = decks.get(m.get("deck"))
        if current is None or not current.file or deck_track(current) != m.get("track"):
            print("  ⚠ ignored settings for a song no longer on that deck", flush=True)
            return False
        if "token" in m and shows.settings_tokens.get(current.file) != m["token"]:
            print("  ⚠ ignored settings from an older song load", flush=True)
            return False
    if "use_song_settings" in m and not isinstance(m["use_song_settings"], bool):
        raise ValueError("use_song_settings must be true or false")
    if "restore_song_settings" in m and not isinstance(m["restore_song_settings"], bool):
        raise ValueError("restore_song_settings must be true or false")
    if (current is not None and current.file and shows._timecode(current.file)
            and ("prefs" in m or "level" in m or m.get("restore_song_settings"))):
        print("  ⚠ ignored regular show settings while this song uses timecode", flush=True)
        return False
    if current is not None and current.file and ("prefs" in m or "level" in m or m.get("restore_song_settings")):
        target = shows.settings(current.file)
        if m.get("restore_song_settings"):
            base = shows.bases.get(current.file)
            if base is None or shows._timecode(current.file):
                raise ValueError("There is no regular saved show to restore on this deck.")
            target = base.record["settings"]
            m = {**m, "level": target["intensity"], "prefs": prefs.clean(target)}
        arc.control({"level": target["intensity"], "prefs": prefs.clean(target)})
    arc.control(m)
    shows.set_song_settings(arc.use_song_settings)
    if current is not None and current.file and ("prefs" in m or "level" in m):
        shows.change_settings(current.file, {"intensity": arc.level, **arc.prefs})
    shows.set_shape(arc.plan_shape(), {"intensity": arc.level, **arc.prefs})
    return True


def follow_settings(arc: ShowArc, shows: TrackShows, deck, listener=None) -> dict | None:
    """Display the active song's settings; remember them as the fallback for the next unprepared song."""
    if deck is None or not deck.file:
        return None
    target = shows.settings(deck.file)
    if arc.level != target["intensity"] or arc.prefs != prefs.clean(target):
        arc.control({"level": target["intensity"], "prefs": prefs.clean(target)})
    base = shows.bases.get(deck.file)
    generation = getattr(deck, "load_generation", "")
    feedback_supported = bool(listener is not None and generation and shows.feedback_supported(deck.file))
    blocked = False
    if feedback_supported:
        from amadeus.show.sources.base import FEEDBACK_DUPLICATE

        guard = listener.feedback_guard(deck.deck, generation, deck.file)
        reason = guard.reason()
        blocked = reason == FEEDBACK_DUPLICATE
        feedback_supported = reason is None
    return {
        "deck": deck.deck, "track": deck_track(deck), "saved": base is not None,
        "temporary": base is not None and target != base.record["settings"],
        "error": shows.settings_errors.get(deck.file),
        "genre_choice": shows.live_genres.get(deck.file),
        "lighting_temporary": any(shows.live_controls.get(deck.file, {}).values()),
        "token": shows.settings_token(deck.file),
        "timecode": shows._timecode(deck.file),
        "feedback_supported": feedback_supported,
        "feedback_pending": bool(getattr(shows, "feedback_pending", {}).get(deck.file)),
        "feedback_temporary": bool(getattr(shows, "feedback_controls", {}).get(deck.file)),
        "feedback_generation": generation or None,
        "feedback_blocked": blocked,
        "feedback_can_save": bool(not blocked and shows.feedback_can_save(deck.file, arc.enabled)),
    }


def director_control(message: dict, shows: TrackShows, decks: dict, listener=None, arc=None) -> bool:
    """All corrections belong to a particular displayed deck/load, never a title alone."""
    deck = (listener.decks if listener is not None else decks).get(message.get("deck"))
    if (type(message.get("deck")) is not int or deck is None or not deck.file
            or deck_track(deck) != message.get("track")
            or not isinstance(message.get("token"), str)
            or shows.settings_tokens.get(deck.file) != message["token"]):
        print("  ⚠ ignored director controls for a replaced song or older load", flush=True)
        return False
    try:
        command = set(message) - {"type", "deck", "track", "token"}
        if command == {"genre", "remember"}:
            shows.change_genre(deck.file, message["genre"], message.get("remember"), message["token"])
        elif command == {"restore"} and message["restore"] is True:
            shows.restore_lighting(deck.file)
        elif command == {"phrase", "start", "end", "field", "value"}:
            shows.change_lighting(deck.file, message["phrase"], message["start"], message["end"],
                                  message["field"], message["value"])
        elif command == {"feedback", "load_generation"} or (
            command == {"restore_feedback", "load_generation"} and message["restore_feedback"] is True
        ) or (
            command == {"save_feedback", "load_generation"} and message["save_feedback"] is True
        ):
            if listener is None or not isinstance(message["load_generation"], str):
                raise ValueError("Select the current deck before sending feedback.")
            guard = listener.feedback_guard(deck.deck, message["load_generation"], deck.file)
            if "feedback" in message:
                shows.change_feedback(deck.file, message["feedback"], message["token"], guard)
            elif "save_feedback" in message:
                if arc is None:
                    raise ValueError("The show arc status is unavailable.")
                shows.save_feedback(deck.file, message["token"], guard, arc)
            else:
                shows.restore_feedback(deck.file, guard)
        else:
            raise ValueError("Choose a live lighting or genre correction.")
    except ValueError as exc:
        shows.settings_errors[deck.file] = str(exc)
        print(f"  ⚠ {exc}", flush=True)
        return False
    return True


async def run(
    rig: dict,
    director: str | None,
    artnet_ip: str | None,
    http_port: int = 8080,
    ws_port: int = 8765,
    cache: Path = paths.CACHE,
    show=None,
    health: float = 0.0,
    remote: str | None = None,
    code: str | None = None,
    source: str | None = None,
    source_opts: dict | None = None,
    wall_only: bool = False,
):
    """`artnet_ip`: None = visualiser only, "rig" = the set's output, an IP = that network node.
    `health`: every that many seconds print one line: packets from VirtualDJ, deck positions, how well the
    light loop keeps time, threads and memory (to tell a VirtualDJ stall from one of ours)."""
    from websockets.asyncio.server import serve

    from amadeus.rig import store

    if wall_only and artnet_ip:
        raise ValueError("LED wall mode cannot be combined with DMX output")
    runlog = None if isinstance(sys.stdout, Tee) else RunLog(cache)
    if runlog and runlog.previous:
        print(f"The last run's log: {runlog.previous}")
    show = show or store.current()
    listener = open_listener(remote, code, cache, source, source_opts)
    follow_set = director is None  # no --director: the set's decision model, following changes to it
    director = director or rig.get("director", "rules")
    if wall_only:
        from amadeus.show.tracks import wall_rig

        rig = {**rig, "screen": rig.get("screen") or True}
    sender = open_output(rig, None if artnet_ip == "rig" else artnet_ip) if artnet_ip else None
    helpers = Helpers()  # the tracks are prepared beside the light loop, not in it
    shows = TrackShows(
        rig, director, cache, real_output=drives_real_lights(sender, rig), wall_only=wall_only, helpers=helpers,
        selection=show,
    )
    follower = DirectorFollower(show, shows) if follow_set else None
    if wall_only:
        rig = wall_rig(rig)
    standins = StandIns(
        rig,
        shows.real_output,
        lambda: shows.named or shows.set_genre.current or "",
        wall_only=wall_only,
        ambient=lambda: not arc.lightshow and not arc.timecode and prefs.ambient(arc.prefs),
        helpers=helpers,
    )
    handover: dict[int, tuple] = {}  # per deck: (when its new show took over, the show it fades out of, a stand-in?)
    waiting: dict[int, tuple] = {}  # per deck: (its new plan's show, the track time it takes over, from when)
    own: dict[int, tuple] = {}  # per deck: (file, its own show last played)
    on_standin: set[int] = set()  # decks playing their stand-in groove
    grooves: dict[int, tuple] = {}  # per deck: the stand-in it played last (another part of the track: a fade)
    universes = sorted({f["universe"] for f in rig["fixtures"]})
    ids = [e["id"] for e in rig["elements"]]
    period = 1.0 / rig["artnet"].get("fps", 40)
    lead = light_lead(rig)
    real = Realism(rig)
    feed = feedlib.Feed(rig, real, period)
    mixer, bands = Mixer(rig), Bands()
    arc = ShowArc(rig)  # the night: its stages and the operator's knobs
    shows.set_song_settings(arc.use_song_settings)
    shows.set_shape(arc.plan_shape(), {"intensity": arc.level, **arc.prefs})
    settings_deck = None
    room = RoomLights(rig)
    if not wall_only:
        room.start(fade_on_music=False)
        if isinstance(sender, BrokerClient):
            room.restore(sender.room_state)
        feed.set_hello(feedlib.hello(None, [], rig, real, title="", director=director))
    dj_spots = DjSpots(rig)  # the lights on the DJ (engine/djspot.py)
    pad_taps = PadTaps(shows)  # the expressive pads: taps that train the song's show (show/padlive.py)
    looks = LookLog(listener=shows.repertoire.played)  # every phrase played, written down; the repertoire counts

    def on_message(m: dict):
        if m.get("type") == "director":
            director_control(m, shows, listener.decks, listener, arc)
        elif m.get("type") == "arc":
            was_running = arc.started is not None
            if not settings_control(m, arc, shows, listener.decks, settings_deck):
                return
            if not was_running and arc.started is not None:
                room.start()
            elif was_running and arc.started is None:
                room.end(time.monotonic())
            if "room" in m:
                room.control(m["room"], time.monotonic())
            if isinstance(sender, BrokerClient):
                sender.remember_room(room.snapshot())
        elif not wall_only and m.get("type") in ("pad", "feel"):
            pad_taps.message(m)
        elif m.get("type") == "timecode":  # a song as a timecode show or not: the one on a deck, or one off the list
            if "song" in m:
                threading.Thread(target=shows.drop_song, args=(str(m["song"]),), daemon=True).start()
                return
            deck = listener.decks.get(m.get("deck"))
            if deck is not None and deck.file and deck_track(deck) == m.get("track"):  # (another one loaded meanwhile)
                shows.set_timecode(deck.file, bool(m.get("on")))

    feed.on_message = on_message
    locks: dict[int, PhaseLock] = {}  # per deck: its position locked to Ableton Link's beat, when it sends one
    aligned: dict[str, float] = {}  # per streamed track's copy: how much later in it the music comes (s)
    lineup = Lineup()
    listening = astra.Listener()  # GPT-6.3 Astra beside our analysis, when switched on: only shown
    showing = None  # (deck, file, director, plan) the visualiser's hello describes
    phrase_of: dict[int, tuple] = {}  # per deck: (file, phrase) last logged
    dj_hint = getattr(listener, "hint", lambda: None)  # why it still waits, for the apps (sources/base.py)

    threading.Thread(target=shows.list_songs, daemon=True).start()
    httpd = serve_http(http_port, show)
    if remote:
        print(f"Live mode: following the DJ software on {listener.name}, via Amadeus Link.")
    elif source and source != "vdj":
        print(f"Live mode: following {listener.name}.")
    else:
        print(f"Live mode: waiting for VirtualDJ (AmadeusLink plugin as master effect, UDP {UDP_PORT}).")
    print(f"Visualiser: http://localhost:{http_port}   Director: {director}   (Ctrl+C to stop)")
    if sender:
        print(f"{sender.describe()}, universes {universes}")
    hs = {"t0": time.monotonic(), "frames": 0, "worst": 0.0, "packets": 0}
    next_tick, was_alive, last_up = time.monotonic(), False, -1e9
    audible_tracks: dict[int, tuple[str, str, str]] = {}
    async with serve(feed.handler, "127.0.0.1", ws_port):
        try:
            while True:
                next_tick += period
                if runlog:
                    runlog.alive(time.monotonic())
                if health:
                    late = time.monotonic() - next_tick + period  # > 0: this frame started late
                    hs["worst"], hs["frames"] = max(hs["worst"], late), hs["frames"] + 1
                    if time.monotonic() - hs["t0"] >= health:
                        _health_line(hs, listener, shows)
                now = time.monotonic()
                if now - next_tick > period:  # fell behind: skip the missed frames instead of a burst to catch up
                    next_tick = now
                if follower:
                    follower.poll(now)
                up = listener.alive()
                if up:
                    last_up = now
                # readings late for a moment: the decks play on where they would be (Deck.now) instead of a blackout
                alive = up or (was_alive and now - last_up < SILENT_GRACE_S)
                if alive != was_alive:
                    dj = getattr(listener, "label", "VirtualDJ")  # (over Amadeus Link: known from its first packet)
                    print(f"  {dj} connected" if alive else f"  {dj} silent: lights dark")
                    was_alive = alive

                # the tracks heard now are prepared, and their copies fetched, before the ones only loaded
                heard = [d for d in listener.decks.values() if d.play and d.vol > 0.01] if alive else []
                audible = {d.deck: (d.file, d.track_id, d.title) for d in heard
                           if d.file or d.bpm > 1 or d.title or d.stream}
                if _new_audible_music(audible_tracks, audible):
                    room.music(now, force=True)
                audible_tracks = audible
                heard.sort(key=lambda d: -d.vol)
                on_deck = [d.file for d in listener.decks.values() if d.file] if alive else []
                shows.follow((d.file for d in heard if d.file), on_deck)
                shows.apply_saved(set(on_deck), {d.file for d in heard if d.file})
                if fetcher := getattr(listener, "fetcher", None):
                    fetcher.prefer(d.title for d in heard)

                # every audible deck renders its own show at its own position
                parts, decks = [], []
                for deck in sorted(listener.decks.values(), key=lambda d: d.deck) if alive else []:
                    show = shows.get(deck.file) if deck.file else None  # no file: a track not on this computer
                    # not prepared yet (loaded late, a streamed copy on its way): a groove on its tempo meanwhile
                    # (any track on the deck: no copy of a streamed one either; its tempo, else the night's: standin.py)
                    known = deck.file or deck.bpm > 1 or deck.title or deck.stream
                    standin = standins.get(deck) if show is None and known else None
                    if show is not None and deck.deck in on_standin:  # its own show is ready: fade over to it
                        handover[deck.deck] = (now, standins.get(deck), True)
                    elif show is not None and own.get(deck.deck, (None, show))[0] == deck.file:
                        before = own[deck.deck][1]
                        if before is not show and deck.play:  # a new plan for the playing track: at the next phrase
                            was = waiting.get(deck.deck)
                            waiting[deck.deck] = (show, *(was[1:] if was and was[0] is show else (None, None)))
                            show = before  # (the old one plays on till then)
                    if deck.deck in waiting and (show is None or own.get(deck.deck, (None,))[0] != deck.file):
                        waiting.pop(deck.deck)  # (another track on the deck)
                    if show is None and standin is None:
                        handover.pop(deck.deck, None)
                    else:
                        own[deck.deck] = (deck.file, show)
                    on_standin.discard(deck.deck)
                    decks.append(
                        {
                            "deck": deck.deck,
                            "track": deck_track(deck),
                            "vol": round(deck.vol, 2),
                            "play": deck.play,
                            "ready": show is not None,
                            "timecode": shows.timecoded.get(deck.file, False) if deck.file else None,
                            "status": {
                                **(shows.progress(deck.file) if deck.file else {"missing": True}),
                                **({"stream": deck.stream, "copy": deck.copy} if deck.stream else {}),
                                **({"lights": STANDIN} if standin else {}),
                            },
                            "genre": show[0].genre if show else "",
                            "genre_source": show[0].genre_source if show else "",
                            "style": show[0].style if show else "",
                        }
                    )
                    weight = deck.vol if deck.play else 0.0
                    show = show or standin
                    if show is None or weight <= 0.01:
                        continue
                    a, _, engine, _ = show
                    engine.colour_variety, engine.drop_strength = arc.colour_variety(), arc.drop_strength()
                    engine.uncle_joe = arc.uncle_joe  # (the uplighting never dark: engine/uplights.py)
                    pos = locks.setdefault(deck.deck, PhaseLock()).at(deck, now, a.beats, deck.file)
                    bar_beat = deck.bar_beat_at(now + lead)  # the DJ software's bars (djay), for a groove
                    if standin:  # the groove loops on the track's beat grid
                        on_standin.add(deck.deck)
                        t = standins.position(show, pos + lead, bar_beat)
                        before = grooves.get(deck.deck)
                        if before is not None and before is not show and deck.play:  # another part: fade over
                            handover[deck.deck] = (now, before, True)
                        grooves[deck.deck] = show
                    else:
                        grooves.pop(deck.deck, None)
                        if deck.stream_info is not None:  # a copy of a streamed track: lined up with the stream
                            if deck.file not in aligned and getattr(deck.stream_info, "grid", None):
                                aligned[deck.file] = _copy_offset(a, deck)
                            pos += aligned.get(deck.file, 0.0)
                        elif deck.stream:  # …djay's: by the level it sends (show/lineup.py)
                            pos = lineup.at(deck, a, pos)
                        t = min(max(pos + lead, 0.0), a.duration - 0.05)  # the lights a little ahead (clock.py)
                        if deck.play:
                            shows.at[deck.file] = t
                        if deck.deck in waiting:
                            new, at, since_t = waiting[deck.deck]
                            if at is None:
                                at, since_t = plan_change_at(shows, deck.file, show, new, t), t
                                waiting[deck.deck] = (new, at, since_t)
                            if t >= at or t < since_t - SWITCH_SEEK_S:
                                del waiting[deck.deck]
                                handover[deck.deck] = (now, show, False, True)  # (the heads glide over, no jump)
                                show = new
                                own[deck.deck] = (deck.file, show)
                                a, _, engine, _ = show
                                engine.colour_variety, engine.drop_strength = arc.colour_variety(), arc.drop_strength()
                                engine.uncle_joe = arc.uncle_joe
                                print(f"  ♪ deck {deck.deck}: its new plan took over as the phrase began ({t:.1f}s)")
                    i, states = _render_show(engine, t, arc.special_moments_enabled)
                    since, old, groove, *aim_only = handover.get(deck.deck, (0.0, None, False))
                    fade = handover_s(old, show)
                    if old is not None and now - since < fade:  # still fading out of the show before
                        x = (now - since) / fade
                        k = x * x * (3 - 2 * x)  # eased: no step as the fade starts or ends
                        end = old[0].duration - 0.05
                        was_t = standins.position(old, pos + lead, bar_beat) if groove else min(t, end)
                        _, was = _render_show(old[2], was_t, arc.special_moments_enabled)
                        if (
                            aim_only and aim_only[0] and fade == HANDOVER_S
                        ):  # a new plan at the phrase: its light at once, the heads glide
                            for eid, s in states.items():
                                if eid in was:
                                    b = was[eid].blend(s, k)
                                    s.pan, s.tilt, s.dmx_pan, s.dmx_tilt = b.pan, b.tilt, b.dmx_pan, b.dmx_tilt
                        else:
                            states = {eid: was[eid].blend(s, k) if eid in was else s for eid, s in states.items()}
                    elif old is not None:
                        del handover[deck.deck]
                        came = f"the {old[0].bpm:.1f} BPM groove" if groove else f"its {old[3]} show before"
                        if not standin:
                            print(f"  ♪ deck {deck.deck}: its new show took over from {came}")
                    if standin:
                        parts.append((weight, states, deck, show, t, i))
                        continue
                    if phrase_of.get(deck.deck) != (deck.file, i):  # the log: where the show is vs the DJ software
                        phrase_of[deck.deck] = (deck.file, i)
                        d = show[1][i]
                        print(
                            f"  · deck {deck.deck} phrase {i} {d.section} ({d.start:.1f}s): show at {t:.2f}s, "
                            f"the deck was at {deck.pos:.2f}s {1000 * (now - deck.received):.0f} ms ago, "
                            f"speed {deck.speed:.3f}, lead {lead * 1000:.0f} ms",
                            flush=True,
                        )
                    parts.append((weight, states, deck, show, t, i))

                engine = None
                if parts:
                    states, dom = mixer.mix(parts)
                    _, _, deck, show, t, i = dom
                    a, plan, engine, used = show
                    pad_taps.playing(deck.file if used != STANDIN else None, t - lead, deck.speed, i, now)
                    looks.playing(  # the look counter (`amadeus looks`): a stand-in's groove is no director's pick
                        (deck.deck, deck.file, id(plan), i),
                        lambda deck=deck: feedlib.track_title(deck.file, deck.deck),
                        used,
                        plan[i] if used != STANDIN and 0 <= i < len(plan) and engine.program != AMBIENCE else None,
                    )
                    read = engine.tc_read
                    live_token = shows.settings_token(deck.file)
                    moments = getattr(engine, "special_moments", ())
                    key = (deck.deck, deck.file, used, id(plan), read is not None, live_token, moments)
                    if key != showing:
                        showing = key
                        title = feedlib.track_title(deck.file, deck.deck)
                        if used == SHOW_PIECE:
                            title = "[T-CODE] " + title
                        cd = (
                            None
                            if used == STANDIN or engine.program == AMBIENCE
                            else arc.countdown(deck.file, a, plan, time.time())
                        )
                        engine.surprise = cd  # the night's surprise: the wall uplighters lean in (engine/uplights.py)
                        feed.set_hello(
                            feedlib.hello(a, plan, rig, real, title=title, director=used, countdown=cd, read=read,
                                          live_token=live_token, special_moments=moments)
                        )
                        listening.playing(a, None if used == STANDIN else plan)
                        name = Path(deck.file).name or f"{deck.artist} – {deck.title}".strip(" –")
                        print(f"  ▶ heads follow deck {deck.deck}: {name}")
                else:
                    states, i, t = {eid: State() for eid in ids}, 0, 0.0
                    pad_taps.playing(None, 0.0, 1.0, 0, now)
                    looks.playing(None, "", "", None)
                settings_deck = deck if parts else next((d for d in heard if d.file), None)
                if settings_deck is None and alive:
                    settings_deck = next(
                        (d for d in sorted(listener.decks.values(), key=lambda d: d.deck) if d.file), None
                    )
                settings_song = follow_settings(arc, shows, settings_deck, listener)
                wall = time.time()
                shows.repertoire.set_night(arc.started)  # Start Night: the repertoire's memory starts again
                shows.set_shape(arc.plan_shape(), {"intensity": arc.level, **arc.prefs})
                shows.set_lightshow(arc.lightshow)
                shows.set_named(arc.named)  # the DJ's named show (every track rebuilt in its style, in the background)
                arc.timecode = bool(parts) and used == SHOW_PIECE
                if parts:
                    was_running = arc.started is not None
                    bpm = deck.bpm or a.bpm * deck.speed
                    if used != STANDIN and bpm > 1:
                        standins.last_bpm = bpm  # a track nobody knows the tempo of grooves on this one
                    arc.observe(wall, *((plan[i], bpm) if used != STANDIN else ()))  # a stand-in tells nothing
                    if was_running and arc.started is None:
                        room.end(now)
                    if not wall_only:
                        arc.apply(states, engine, t, period)
                else:
                    arc.observe(wall)
                if not wall_only:
                    arc.haze(states, engine, t, period)  # the operator's haze push, with or without music
                    arc.joe(states)  # Uncle Joe: the uplighting stays lit, whatever plays (or nothing)
                    if engine is not None:
                        engine.spotlights.limit(
                            states, engine.rig["safety"]["master"], engine.decision_at(t)[1],
                            preserve_color=engine._moment_flashed_ids,
                        )
                        engine._caps(states)  # (again: nothing the night adds may lift a group past its ceiling)
                    arc.blackout(states)
                    room.light(states, now)
                    dj_spots.light(states, wall)  # the DJ lit, whatever played or the night added (engine/djspot.py)

                if sender:
                    if isinstance(sender, BrokerClient):
                        sender.remember_room(room.snapshot())
                    unis: dict[int, bytearray] = {}
                    for f in rig["fixtures"]:
                        fxlib.patch(unis.setdefault(f["universe"], bytearray(512)), f, states)
                    sender.send(unis)
                feed.set_compared(listening.take())
                feed.set_songs(shows.songs)
                if feed.watched:
                    b, ph, _ = engine.beat_info(t) if engine else (0, 0.0, 0.5)
                    guard = feedlib.guard_notes(engine) if engine else {}
                    status = {
                        "t": round(t, 3),
                        "phrase": i,
                        "decks": decks,
                        "bp": round(b + ph, 3),
                        "arc": {**arc.snapshot(wall), "settings_song": settings_song, "room": room.snapshot(),
                                **replan_status(shows, waiting, deck.deck if parts else None, t)},
                        **({"link": listener.status()} if remote else {}),
                        **({"guard": guard} if guard else {}),
                        **({"ai_key": aikey.problem()} if aikey.problem() else {}),
                        **({"dj": hint} if (hint := dj_hint()) else {}),
                    }
                    if parts and used == SHOW_PIECE and not wall_only:  # the timecode show's pads and feel dial
                        status["pads"] = pad_taps.status(deck.file, engine)

                    def fixtures(engine=engine, states=states, t=t, parts=parts):
                        lasers = engine.laser_beams(states, t) if engine and engine.lasers else None
                        return {"bands": bands.at(parts), **feed.fixture_fields(states, lasers)}

                    feed.send(status, fixtures, states)
                await asyncio.sleep(max(0.0, next_tick - time.monotonic()))
        finally:
            helpers.close()
            looks.close()
            arc.save(time.time())
            if sender:
                if isinstance(sender, BrokerClient):
                    sender.remember_room(room.snapshot())
                sender.blackout(universes)
                sender.close()
            httpd.shutdown()
            print("Stopped" + (" (DMX blacked out)" if sender else ""))
            if runlog:
                runlog.close()
