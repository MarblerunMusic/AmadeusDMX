"""What every DJ software integration has in common: decks, their events, and how alive the source is.

A source (VirtualDJ's plugin, a DJ laptop over Amadeus Link, Serato, StageLinQ, …) keeps `decks` up to
date from its own thread. Live mode only reads `decks`, `master`, `last`, `packets` and `alive()`; how a
source gets its numbers is its own business. `DeckBook` turns raw readings into decks the same way for all
of them: mirrored decks dropped, a "playing" deck whose position stopped moving counted as stopped, and
events (track loaded, started, stopped, seek, loop) derived from one reading to the next.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

STALE_S = 1.0  # no reading for this long: the DJ software (or its plugin) stopped
FROZEN_S = 0.5  # "playing" but the position hasn't moved for this long: treat as stopped
SEEK_S = 0.25  # the position is this far from where it should be: the DJ jumped
LOOP_MATCH_S = 0.05  # two backward jumps landing this close together: a loop


@dataclass
class Deck:
    deck: int
    file: str  # the track on this computer ("" while unknown: the deck is listed but not lit)
    pos: float  # seconds, at `received`
    length: float
    play: bool
    bpm: float
    bpm0: float
    vol: float  # what reaches the master: channel fader × crossfader, 0..1
    received: float  # time.monotonic() of the reading
    title: str = ""
    artist: str = ""
    track_id: str = ""  # the DJ software's own id for the track, when it has one
    rate: float = 0.0  # playback speed when the DJ software reports it (else from the tempo: bpm / bpm0)
    phase: float | None = None  # beat phase 0..1 at `received` from a shared clock (Ableton Link), when synced
    stream: str = ""  # the service the DJ software streams this track from ("spotify"), "" for a local file
    copy: str = ""  # a streamed track's local copy: "running" (being fetched), "done", "failed"
    stream_info: object = None  # a streamed track: what the DJ software knows of it (streamed.Stream)
    section: str = ""  # the part of the track playing, as the DJ software names it (djay: "Buildup", "Drop" …)
    upcoming: str = ""  # the part it says comes next
    bar_beat: float | None = None  # beats into the bar (0..4) at `received`, by the DJ software's beat grid
    load_generation: str = ""  # unique to this observed deck load, stable across position updates
    level: tuple[float, float] | None = None  # (position, the deck's sound level there in dB), when it is sent (djay)

    def now(self, t: float) -> float:
        """Track position right now: last reported position + time since, at the current playback speed."""
        if not self.play:
            return self.pos
        return self.pos + (t - self.received) * self.speed

    def bar_beat_at(self, t: float) -> float | None:
        """Beats into the bar right now (the DJ software's grid), or None."""
        if self.bar_beat is None:
            return None
        return (self.bar_beat + ((t - self.received) * self.bpm / 60.0 if self.play and self.bpm else 0.0)) % 4.0

    def phase_at(self, t: float) -> float | None:
        if self.phase is None:
            return None
        return (self.phase + (t - self.received) * self.bpm / 60.0) % 1.0 if self.play and self.bpm else self.phase

    @property
    def speed(self) -> float:
        if self.rate:
            return self.rate
        return self.bpm / self.bpm0 if self.bpm0 > 1 and self.bpm > 1 else 1.0


@dataclass
class Event:
    t: float  # time.monotonic()
    deck: int
    kind: str  # track_loaded | playback_started | playback_stopped | seek | loop
    data: dict = field(default_factory=dict)
    n: int = 0  # running number: a reader picks up where it left off


FEEDBACK_DUPLICATE = "AI feedback is unavailable while this song is loaded on more than one deck."
FEEDBACK_STALE = "This deck's song has changed. Select it again before sending feedback."


def _same_file(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


class DeckLoads:
    """Atomic current deck snapshot and independently generated deck-load identities."""

    def __init__(self):
        self.lock = threading.RLock()
        self.decks: dict[int, Deck] = {}
        self.identities: dict[int, tuple] = {}
        self.observed_files: dict[int, str] = {}
        self.duplicates: set[int] = set()

    def publish(
        self, decks: dict[int, Deck], reset: bool = False, observed: dict[int, str] | None = None,
    ) -> dict[int, Deck]:
        with self.lock:
            identities = {}
            for number, deck in decks.items():
                identity = (deck.track_id, deck.file, deck.stream,
                            (deck.artist, deck.title) if deck.stream or not deck.file else ())
                identities[number] = identity
                old = None if reset else self.decks.get(number)
                deck.load_generation = (old.load_generation if old and self.identities.get(number) == identity
                                        else uuid.uuid4().hex)
            files = dict(observed) if observed is not None else {n: d.file for n, d in decks.items()}
            if reset or files != self.observed_files or identities != self.identities:
                self.duplicates = {
                    number for number, file in files.items()
                    if any(other != number and _same_file(file, value) for other, value in files.items())
                }
                self.duplicates.update(
                    number for number, deck in decks.items()
                    if any(other != number and _same_file(deck.file, value.file) for other, value in decks.items())
                )
            self.identities, self.decks, self.observed_files = identities, decks, files
            return decks

    def guard(self, deck: int, generation: str, file: str, active=None) -> DeckLoadGuard:
        return DeckLoadGuard(self, deck, generation, file, active)


class DeckLoadGuard:
    """Locks the snapshot while checking and installing a revision."""

    def __init__(self, loads: DeckLoads, deck: int, generation: str, file: str, active=None):
        self.loads, self.deck, self.generation, self.file = loads, deck, generation, file
        self.active = active

    def __enter__(self):
        self.loads.lock.acquire()
        return self

    def __exit__(self, *_):
        self.loads.lock.release()

    def reason(self) -> str | None:
        with self.loads.lock:
            deck = self.loads.decks.get(self.deck)
            if (self.active is not None and not self.active() or not self.file or not self.generation
                    or deck is None or deck.file != self.file
                    or deck.load_generation != self.generation):
                return FEEDBACK_STALE
            if self.deck in self.loads.duplicates:
                return FEEDBACK_DUPLICATE
            return None

    def require(self):
        if reason := self.reason():
            raise ValueError(reason)

    def __call__(self) -> bool:
        return self.reason() is None


class DeckBook:
    """Readings → decks and events. `update` takes every deck of one reading (a packet, a poll)."""

    def __init__(self, dedupe_mirrors: bool = False):
        self.dedupe = dedupe_mirrors
        self.loads = DeckLoads()
        self.moved: dict[int, tuple] = {}  # deck → (last position, when it last changed, its reading's time)
        self.back: dict[int, float] = {}  # deck → where its last backward jump landed (loop detection)
        self.events: deque[Event] = deque(maxlen=256)
        self.count = 0

    @property
    def decks(self) -> dict[int, Deck]:
        return self.loads.decks

    def update(self, readings: list[Deck], now: float | None = None, reset: bool = False) -> dict[int, Deck]:
        now = time.monotonic() if now is None else now
        decks, seen = {}, set()
        for d in sorted(readings, key=lambda x: x.deck):
            if self.dedupe:
                sig = (d.file, round(d.pos, 2), round(d.vol, 3), d.play)
                if sig in seen:  # a non-existent deck mirroring a real one (VirtualDJ does this)
                    continue
                seen.add(sig)
            last_pos, changed, at = self.moved.get(d.deck, (None, now, None))
            if last_pos is None or abs(d.pos - last_pos) > 1e-3 or d.received == at:
                changed = now  # moved, or the same reading again (another deck's news): not frozen
            self.moved[d.deck] = (d.pos, changed, d.received)
            d.play = d.play and now - changed < FROZEN_S  # "playing" with a frozen position = stalled
            self._events(self.decks.get(d.deck), d)
            decks[d.deck] = d
        return self.loads.publish(decks, reset, {d.deck: d.file for d in readings})

    def _events(self, old: Deck | None, d: Deck):
        ident = d.track_id or d.file or f"{d.artist} - {d.title}"
        if old is None or ident != (old.track_id or old.file or f"{old.artist} - {old.title}"):
            if ident.strip(" -"):
                self.emit(d.deck, "track_loaded", file=d.file, title=d.title, artist=d.artist, length=d.length)
            self.back.pop(d.deck, None)
            if d.play:
                self.emit(d.deck, "playback_started", pos=round(d.pos, 3))
            return
        if d.play != old.play:
            self.emit(d.deck, "playback_started" if d.play else "playback_stopped", pos=round(d.pos, 3))
        expected = old.now(d.received)
        jump = d.pos - expected
        if abs(jump) > SEEK_S and (old.play or abs(d.pos - old.pos) > SEEK_S):
            self.emit(d.deck, "seek", frm=round(expected, 3), to=round(d.pos, 3))
            if jump < 0:
                landed = self.back.get(d.deck)
                if landed is not None and abs(landed - d.pos) < LOOP_MATCH_S:
                    self.emit(d.deck, "loop", start=round(d.pos, 3), length=round(expected - d.pos, 3))
                self.back[d.deck] = d.pos

    def emit(self, deck: int, kind: str, **data):
        self.count += 1
        self.events.append(Event(time.monotonic(), deck, kind, data, self.count))


class Source:
    """A DJ software integration. Subclasses fill `decks` (via a DeckBook) from their own thread."""

    label = "DJ software"  # for messages: "VirtualDJ silent: lights dark"
    # how good its position is: "exact" (the playhead itself), "beat" (tempo and phase, not where in the
    # track), "metadata" (which track only): live mode lights only decks with an exact position
    position = "exact"

    def __init__(self):
        self.book = DeckBook()
        self.master = 0
        self.last = 0.0
        self.packets = 0
        self.name = self.label
        self.latency = 0.0  # seconds: we are heard this much later than reported (positions are moved back)

    @property
    def decks(self) -> dict[int, Deck]:
        return self.book.decks

    def feedback_guard(self, deck: int, generation: str, file: str) -> DeckLoadGuard:
        return self.book.loads.guard(deck, generation, file, self.alive)

    @property
    def events(self) -> deque[Event]:
        return self.book.events

    def received(self, readings: list[Deck], master: int = 0, now: float | None = None):
        """One reading from the DJ software: every deck it reported."""
        now = time.monotonic() if now is None else now
        if self.latency:
            for d in readings:
                d.received += self.latency  # this position is heard `latency` later
        reset = bool(self.packets and now - self.last >= STALE_S)
        self.book.update(readings, now, reset)
        self.master = master or self._loudest()
        self.last = now
        self.packets += 1

    def _loudest(self) -> int:
        playing = [d for d in self.decks.values() if d.play]
        return max(playing, key=lambda d: d.vol).deck if playing else 0

    def alive(self) -> bool:
        return time.monotonic() - self.last < STALE_S

    def status(self) -> dict:
        return {"name": self.name, "source": self.label, "up": self.alive(), "packets": self.packets}

    def hint(self) -> str | None:
        """Why the show still waits, when the integration knows more than that nothing comes in: "silent" (the DJ
        software is open but sends nothing), "sending" (it can be followed), None (can't say). The apps explain it."""
        return None

    def close(self):
        pass


def snap(pos: float, beats, phase: float) -> float:
    """The position nearest `pos` where the track (its beats, in seconds) is at beat phase `phase`."""
    import numpy as np

    if beats is None or len(beats) < 2:
        return pos
    i = int(np.clip(np.searchsorted(beats, pos) - 1, 0, len(beats) - 2))
    near = [beats[j] + phase * (beats[j + 1] - beats[j]) for j in (i - 1, i, i + 1) if 0 <= j < len(beats) - 1]
    return float(min(near, key=lambda p: abs(p - pos)))


class PhaseLock:
    """A deck's position locked to a shared beat clock: the DJ software's own position picks the beat, the clock
    gives the exact phase. What the snap moves is mostly a fixed offset (audio latency): learnt from the last
    snaps and applied first, so the right beat is picked even when that offset nears half a beat."""

    KEEP = 50

    def __init__(self):
        self.moves: deque[float] = deque(maxlen=self.KEEP)
        self.track = None

    def at(self, deck: Deck, t: float, beats, track) -> float:
        pos = deck.now(t)
        phase = deck.phase_at(t)
        if track != self.track:
            self.track = track
            self.moves.clear()
        if phase is None or not deck.play:
            return pos
        offset = sorted(self.moves)[len(self.moves) // 2] if self.moves else 0.0
        locked = snap(pos + offset, beats, phase)
        self.moves.append(locked - pos)
        return locked
