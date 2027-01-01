"""Read Mixxx's stored beatgrids without modifying its library."""

from __future__ import annotations

import math
import os
import sqlite3
import struct
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

from amadeus.audio import song_identity, vdj_grid


def _messages():
    file = descriptor_pb2.FileDescriptorProto(name="amadeus_mixxx_beats.proto", syntax="proto2")
    beat = file.message_type.add(name="Beat")
    beat.field.add(name="frame_position", number=1, label=1, type=5)
    beat.field.add(name="enabled", number=2, label=1, type=8, default_value="true")
    bpm = file.message_type.add(name="Bpm")
    bpm.field.add(name="bpm", number=1, label=1, type=1)
    grid = file.message_type.add(name="BeatGrid")
    grid.field.add(name="bpm", number=1, label=1, type=11, type_name=".Bpm")
    grid.field.add(name="first_beat", number=2, label=1, type=11, type_name=".Beat")
    beatmap = file.message_type.add(name="BeatMap")
    beatmap.field.add(name="beat", number=1, label=3, type=11, type_name=".Beat")
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    return tuple(message_factory.GetMessageClass(pool.FindMessageTypeByName(name)) for name in ("BeatGrid", "BeatMap"))


_BeatGrid, _BeatMap = _messages()


@dataclass(frozen=True)
class BeatMap:
    positions: tuple[float, ...]
    period: float

    def times(self, duration: float) -> tuple[np.ndarray, np.ndarray]:
        beats = np.asarray(self.positions)
        first_step, last_step = beats[1] - beats[0], beats[-1] - beats[-2]
        before = beats[0] - first_step * np.arange(math.floor(beats[0] / first_step + 1e-10), 0, -1)
        after = beats[-1] + last_step * np.arange(1, max(1, math.floor((duration - beats[-1]) / last_step + 1e-10) + 1))
        combined = np.concatenate((before, beats, after))
        combined[np.abs(combined) < 1e-10] = 0.0
        indices = np.arange(len(combined)) - len(before)
        visible = (combined >= 0) & (combined <= duration + 1e-10)
        return combined[visible], np.flatnonzero(indices[visible] % 4 == 0)


def database_paths() -> list[Path]:
    from amadeus.show.sources.mixxx import SETTINGS

    return list(dict.fromkeys(folder / "mixxxdb.sqlite" for folder in SETTINGS))


def _parse(row, source: Path, duration: float) -> vdj_grid.Result:
    version, blob, rate, length, size = row
    if not version or blob is None or len(blob) == 0:
        return vdj_grid.Result("mixxx_missing")
    if version not in ("BeatGrid-1.0", "BeatGrid-2.0", "BeatMap-1.0"):
        return vdj_grid.Result("mixxx_unsupported")
    try:
        if not math.isfinite(duration) or duration <= 0 or not isinstance(rate, int) or rate <= 0:
            return vdj_grid.Result("mixxx_invalid")
        if length is None or not math.isfinite(length) or length <= 0 or abs(length - duration) > 2:
            return vdj_grid.Result("mixxx_stale")
        if size is not None and (size < 0 or size > 0 and size != source.stat().st_size
                                 and not song_identity.cache_token(source)):
            return vdj_grid.Result("mixxx_stale")
        if not isinstance(blob, bytes) or len(blob) > 8 * 1024 * 1024:
            return vdj_grid.Result("mixxx_invalid")
        if version.startswith("BeatGrid-"):
            message = _BeatGrid()
            try:
                message.ParseFromString(blob)
                if not (message.HasField("bpm") and message.bpm.HasField("bpm")
                        and message.HasField("first_beat") and message.first_beat.HasField("frame_position")):
                    return vdj_grid.Result("mixxx_invalid")
                bpm, anchor = message.bpm.bpm, message.first_beat.frame_position / rate
            except DecodeError:
                if version != "BeatGrid-1.0" or len(blob) != 16:
                    return vdj_grid.Result("mixxx_invalid")
                bpm, frame = struct.unpack("=dd", blob)
                anchor = frame / rate
            if not math.isfinite(bpm) or bpm <= 0 or not math.isfinite(anchor):
                return vdj_grid.Result("mixxx_invalid")
            period = 60.0 / bpm
            if not 1 / 6 <= period <= 2 or not 0 <= anchor < duration:
                return vdj_grid.Result("mixxx_invalid")
            result = vdj_grid.Grid(anchor, period)
        else:
            message = _BeatMap()
            message.ParseFromString(blob)
            enabled = [beat for beat in message.beat if beat.enabled]
            if len(enabled) < 2 or any(not beat.HasField("frame_position") for beat in enabled):
                return vdj_grid.Result("mixxx_invalid")
            positions = tuple(beat.frame_position / rate for beat in enabled)
            steps = np.diff(positions)
            if positions[0] < 0 or positions[-1] > duration + 0.1 or np.any((steps < 1 / 6) | (steps > 2)):
                return vdj_grid.Result("mixxx_invalid")
            result = BeatMap(positions, (positions[-1] - positions[0]) / (len(positions) - 1))
        if len(result.times(duration)[0]) < 2:
            return vdj_grid.Result("mixxx_invalid")
        return vdj_grid.Result("mixxx", result)
    except (DecodeError, OSError, TypeError, ValueError, OverflowError, ZeroDivisionError, struct.error):
        return vdj_grid.Result("mixxx_invalid")


def find(source: Path, duration: float) -> vdj_grid.Result:
    """Find an exact local-file match; ambiguous and unreadable libraries are not guessed."""
    matches = []
    for path in database_paths():
        try:
            try:
                path.stat()
            except FileNotFoundError:
                continue
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                comparison = " COLLATE NOCASE" if os.name == "nt" else ""
                rows = db.execute(
                    "SELECT t.beats_version, t.beats, t.samplerate, t.duration, p.filesize "
                    "FROM library t JOIN track_locations p ON p.id = t.location "
                    f"WHERE p.location = ?{comparison} AND COALESCE(t.mixxx_deleted, 0) = 0",
                    (str(source.absolute()),),
                ).fetchall()
                matches.extend(rows)
        except (OSError, sqlite3.Error) as exc:
            print(f"Mixxx beatgrid: could not read {path}: {exc}", flush=True)
            return vdj_grid.Result("mixxx_error")
    if len(matches) > 1:
        return vdj_grid.Result("mixxx_ambiguous")
    return _parse(matches[0], source, duration) if matches else vdj_grid.Result("mixxx_missing")
