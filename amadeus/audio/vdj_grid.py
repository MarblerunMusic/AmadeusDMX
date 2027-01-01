"""Read a local VirtualDJ beatgrid, rigid or fluid, without changing its database."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from amadeus import paths
from amadeus.audio import song_identity


@dataclass(frozen=True)
class Grid:
    anchor: float
    period: float

    def times(self, duration: float) -> tuple[np.ndarray, np.ndarray]:
        first = math.ceil(-self.anchor / self.period - 1e-10)
        last = math.floor((duration - self.anchor) / self.period + 1e-10)
        indices = np.arange(first, last + 1, dtype=np.int64)
        beats = self.anchor + indices * self.period
        beats[np.abs(beats) < 1e-10] = 0.0
        return beats, np.flatnonzero(indices % 4 == 0)


@dataclass(frozen=True)
class FluidGrid:
    """A variable-tempo grid: runs of evenly spaced beats, each ending where the next starts."""

    runs: tuple[tuple[float, int], ...]  # (start, beats until the next run); the last run has 0
    tail: float  # beat length from the last run to the end of the song
    downbeat: float
    resets: tuple[tuple[float, int], ...]  # (time, that beat's number in its bar, 1-4)
    period: float  # average beat length

    def times(self, duration: float) -> tuple[np.ndarray, np.ndarray]:
        (start, count), (following, _) = self.runs[0], self.runs[1]
        lead = (following - start) / count
        last = self.runs[-1][0]
        beats = np.concatenate([
            start - lead * np.arange(math.floor(start / lead + 1e-10), 0, -1),
            *(np.linspace(t, u, n, endpoint=False) for (t, n), (u, _) in zip(self.runs, self.runs[1:])),
            last + self.tail * np.arange(max(0, math.floor((duration - last) / self.tail + 1e-10) + 1)),
        ])
        beats[np.abs(beats) < 1e-10] = 0.0
        indices = np.arange(len(beats))
        number = (indices - np.argmin(np.abs(beats - self.downbeat))) % 4
        for t, beat in self.resets:
            at = int(np.argmin(np.abs(beats - t)))
            number[at:] = (indices[at:] - at + beat - 1) % 4
        inside = (beats >= 0) & (beats <= duration + 1e-10)
        return beats[inside], np.flatnonzero(number[inside] == 0)


class BeatGrid(Protocol):
    period: float

    def times(self, duration: float) -> tuple[np.ndarray, np.ndarray]: ...


@dataclass(frozen=True)
class Result:
    status: str
    grid: BeatGrid | None = None


def _fluid(text: str, phase: str | None) -> FluidGrid:
    """VirtualDJ's `<number>[start:beats,beat length(,n/4)]...[start:0,beat length,...]`.

    A run without a length repeats the one before. Only the run starts are used for timing: the
    stated lengths are a smoothed tempo that does not always reach the next run.
    """
    if not re.fullmatch(r"\d+(\[[^\[\]]*\])+", text):
        raise ValueError("Unknown fluid beatgrid")
    blocks = []
    for block in re.findall(r"\[([^\[\]]*)\]", text):
        start, _, rest = block.partition(":")
        fields = rest.split(",")
        blocks.append((float(start), int(fields[0]), fields[1:]))
    if len(blocks) < 2 or blocks[-1][1] != 0 or len(blocks[-1][2]) not in (1, 2):
        raise ValueError("Unknown fluid beatgrid")
    resets = []
    for (start, count, fields), (following, _, _) in zip(blocks, blocks[1:]):
        if count < 1 or len(fields) > 2 or not 1 / 6 <= (following - start) / count <= 2:
            raise ValueError("Unknown fluid beatgrid")
        if len(fields) == 2:
            if not re.fullmatch(r"[1-4]/4", fields[1]):
                raise ValueError("Unknown fluid beatgrid")
            resets.append((start, int(fields[1][0])))
    first, last, tail = blocks[0][0], blocks[-1][0], float(blocks[-1][2][0])
    downbeat = first if phase is None else float(phase)
    if not all(math.isfinite(x) for x in (first, last, tail, downbeat)) or not 1 / 6 <= tail <= 2:
        raise ValueError("Unknown fluid beatgrid")
    return FluidGrid(tuple((t, n) for t, n, _ in blocks), tail, downbeat, tuple(resets),
                     (last - first) / sum(n for _, n, _ in blocks))


def _key(path: Path) -> str:
    key = os.path.normcase(os.path.abspath(path))
    # A Mac file name can reach us with its accents decomposed, while the database has them composed.
    return unicodedata.normalize("NFC", key) if sys.platform == "darwin" else key


def database_paths(source: Path) -> list[Path]:
    from amadeus.show.sources.streamed import vdj_homes

    candidates = [home / "database.xml" for home in vdj_homes()]
    if source.anchor:  # VirtualDJ keeps a database at the top of each other drive
        drive = Path(source.anchor)
        if sys.platform == "darwin" and source.parts[1:2] == ("Volumes",) and len(source.parts) > 3:
            drive = Path(*source.parts[:3])
        candidates.append(drive / "VirtualDJ" / "database.xml")
    return list(dict.fromkeys(candidates))


@lru_cache(maxsize=2)
def _read_database(path: Path, data: bytes) -> dict[str, list[ET.Element]]:
    result: dict[str, list[ET.Element]] = {}
    parser = ET.iterparse(io.BytesIO(data), events=("start", "end"))
    event, root = next(parser)
    if event != "start" or root.tag != "VirtualDJ_Database":
        raise ValueError("Not a VirtualDJ database")
    for event, song in parser:
        if event != "end" or song.tag != "Song":
            continue
        raw = song.get("FilePath", "")
        if raw and "://" not in raw:
            if os.name == "nt" and raw.startswith("\\") and not raw.startswith("\\\\"):
                raw = str(Path(path.anchor) / raw.lstrip("\\"))
            candidate = Path(raw)
            if candidate.is_absolute():
                song.attrib = {k: v for k, v in song.attrib.items() if k in ("FilePath", "FileSize")}
                for child in list(song):
                    if child.tag not in ("Infos", "Scan", "Poi") or (
                        child.tag == "Poi" and child.get("Type", "").lower() != "beatgrid"
                    ):
                        song.remove(child)
                        continue
                    fields = {"Infos": {"SongLength"}, "Scan": {"Bpm", "Phase", "BeatGrid"},
                              "Poi": {"Type", "Pos", "Bpm"}}[child.tag]
                    child.attrib = {k: v for k, v in child.attrib.items() if k in fields}
                result.setdefault(_key(candidate), []).append(song)
        root.clear()
    return result


def _parse(song: ET.Element, source: Path, duration: float) -> Result:
    try:
        size = song.get("FileSize")
        resized = False
        if size is not None:
            if int(size) < 0:
                return Result("invalid")
            resized = int(size) > 0 and int(size) != source.stat().st_size
        info = song.find("Infos")
        length = info.get("SongLength") if info is not None else None
        if length is not None:
            length = float(length)
            if not math.isfinite(length) or length <= 0 or abs(length - duration) > 2:
                return Result("stale")
        # Writing our song ID changes the size; the audio is the same if the length still matches.
        if resized and (length is None or not song_identity.cache_token(source)):
            return Result("stale")
        scan = song.find("Scan")
        if scan is not None and scan.get("BeatGrid"):
            try:
                grid = _fluid(scan.get("BeatGrid"), scan.get("Phase"))
            except ValueError:
                return Result("unsupported")
            if not math.isfinite(duration) or duration <= 0 or grid.runs[0][0] >= duration:
                return Result("invalid")
            return Result("virtualdj_fluid", grid)
        points = [p for p in song.findall("Poi") if p.get("Type", "").lower() == "beatgrid"]
        if len(points) > 1:
            return Result("unsupported")
        if scan is not None and scan.get("Phase") is not None:
            anchor = float(scan.get("Phase"))
            period = float(scan.get("Bpm"))
        elif len(points) == 1:
            anchor = float(points[0].get("Pos", "0"))
            bpm = points[0].get("Bpm")
            period = 60.0 / float(bpm) if bpm is not None else float(scan.get("Bpm") if scan is not None else None)
        else:
            return Result("missing")
        if not math.isfinite(anchor) or not math.isfinite(period) or not 1 / 6 <= period <= 2:
            return Result("invalid")
        if not math.isfinite(duration) or duration <= 0 or anchor >= duration:
            return Result("invalid")
        grid = Grid(anchor, period)
        if len(grid.times(duration)[0]) < 2:
            return Result("invalid")
        return Result("virtualdj", grid)
    except (OSError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return Result("invalid")


def find(source: Path, duration: float) -> Result:
    """Find an exact local-file match. An unreadable database cannot be ruled out as a conflicting match."""
    matches = []
    for db in database_paths(source.absolute()):
        try:
            try:
                stat = db.stat()
            except FileNotFoundError:
                continue
            data = db.read_bytes()
            after = db.stat()
            if (after.st_mtime_ns, after.st_size) != (stat.st_mtime_ns, stat.st_size) or len(data) != stat.st_size:
                raise OSError("VirtualDJ database changed while it was being read")
            matches.extend(_read_database(db, data).get(_key(source), ()))
        except (OSError, ET.ParseError, ValueError, StopIteration) as exc:
            print(f"VirtualDJ beatgrid: could not read {db}: {exc}", flush=True)
            return Result("error")
    if len(matches) > 1:
        return Result("ambiguous")
    return _parse(matches[0], source, duration) if matches else Result("missing")


def lighting_enabled() -> bool:
    path = paths.CONFIG / "beatgrid.json"
    try:
        setting = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(setting, dict) or setting.get("lighting") not in ("virtualdj", "amadeus"):
            raise ValueError("invalid lighting beatgrid setting")
        return setting["lighting"] == "virtualdj"
    except FileNotFoundError:
        return True
    except (OSError, ValueError) as exc:
        print(f"Beatgrid setting: {exc}; using Amadeus analysis", flush=True)
        return False


def signature(beats: np.ndarray, bars: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(beats, dtype="<f8").tobytes())
    digest.update(np.asarray(bars, dtype="<i8").tobytes())
    return digest.hexdigest()[:16]


def detected(analysis):
    """Recover the detected timing when an already-directed track is planned again."""
    saved = getattr(analysis, "_detected_timing", None)
    if saved is None:
        return analysis
    a = copy.copy(analysis)
    a.beats, a.downbeats, a.bpm, a.roll, a.onsets = saved
    del a._detected_timing
    del a.lighting_grid_signature
    return a


def for_lighting(analysis, grid: BeatGrid):
    """Keep the original form; map beat-indexed measurements onto the selected timing grid."""
    analysis = detected(analysis)
    beats, bars = grid.times(analysis.duration)
    old = np.asarray(analysis.beats, float)
    if len(beats) < 2 or len(old) < 2:
        raise ValueError("The beatgrid has too few beats for lighting")
    a = copy.copy(analysis)
    a._detected_timing = (analysis.beats, analysis.downbeats, analysis.bpm, analysis.roll, analysis.onsets)
    a.beats, a.downbeats, a.bpm = beats, bars, 60.0 / grid.period
    a.lighting_grid_signature = signature(beats, bars)
    if analysis.roll is not None:
        if len(analysis.roll) != len(old):
            raise ValueError("The analysed roll does not match the analysed beatgrid")
        centers = beats + np.append(np.diff(beats), grid.period) / 2
        slots = np.searchsorted(old, centers, side="right") - 1
        valid = (slots >= 0) & (centers < old[-1] + np.median(np.diff(old)))
        mapped = np.zeros(len(beats), dtype=np.asarray(analysis.roll).dtype)
        mapped[valid] = np.asarray(analysis.roll)[slots[valid]]
        a.roll = mapped
    kick_t, kick_s = (np.asarray(x) for x in analysis.onsets.get("kick", (np.array([]), np.array([]))))
    if len(kick_t):
        valid = (kick_t >= 0) & (kick_t <= analysis.duration)
        kick_t, kick_s = kick_t[valid], kick_s[valid]
        indices = np.clip(np.searchsorted(beats, kick_t), 0, len(beats) - 1)
        previous = np.maximum(indices - 1, 0)
        indices = np.where(np.abs(beats[previous] - kick_t) < np.abs(beats[indices] - kick_t), previous, indices)
        levels = np.zeros(len(beats), dtype=np.float32)
        np.maximum.at(levels, indices, kick_s)
        present = levels > 0
        a.onsets = dict(analysis.onsets)
        a.onsets["kick"] = (beats[present], levels[present])
    return a
