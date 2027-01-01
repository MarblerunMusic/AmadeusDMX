"""Durable, per-song special moments, kept separate from analysis and lighting caches."""

from __future__ import annotations

import contextlib
import json
import math
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits

VERSION = 3
DATABASE = paths.CONFIG / "special-moments.sqlite3"
KINDS = frozenset({"hit", "prechorus_drop", "final_hit_fade", "hard_transition"})
MAX_MOMENTS = 256
_MIN_DURATION = {"hit": 0.05, "prechorus_drop": 0.25, "final_hit_fade": 0.25, "hard_transition": 0.0}
_MAX_DURATION = {"hit": 2.0, "final_hit_fade": 30.0, "hard_transition": 0.0}
_TOLERANCE = 1e-3


@dataclass(frozen=True)
class SpecialMoment:
    id: str
    kind: str
    time: float
    duration: float
    release: float | None = None
    lead_start: float | None = None
    lead_level: float | None = None


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _identity_key(track: edits.Track, scope: str) -> tuple[str, str, str]:
    if scope not in ("shared", "copy") or track.parent and scope != "copy":
        raise ValueError("Invalid special-moment sharing scope.")
    location = track.location if scope == "copy" and not track.parent else ""
    return edits.storage_content(track), location, scope


def _database(path: Path, *, write: bool):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() and not write:
        return None
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    if write:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2, VERSION):
            connection.rollback()
            connection.close()
            raise ValueError(f"Unsupported special-moment database version {version}.")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS moments ("
            "content TEXT NOT NULL, location TEXT NOT NULL, scope TEXT NOT NULL, "
            "duration REAL NOT NULL, revision TEXT NOT NULL, data TEXT NOT NULL, "
            "PRIMARY KEY(content, location, scope))"
        )
        connection.execute(f"PRAGMA user_version = {VERSION}")
    elif connection.execute("PRAGMA user_version").fetchone()[0] not in (1, 2, VERSION):
        connection.close()
        raise ValueError(f"Unsupported special-moment database: {path}")
    return connection


@contextlib.contextmanager
def _open_database(path: Path, *, write: bool):
    connection = _database(path, write=write)
    try:
        if connection is None:
            yield None
        else:
            yield connection
    except BaseException:
        if connection is not None and write:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()


def validate(
    values: object, duration: float, sections: list[dict],
) -> tuple[SpecialMoment, ...]:
    """Validate times against the current saved form; overlaps are allowed and composed safely."""
    if (not _number(duration) or duration <= 0 or not isinstance(values, (list, tuple))
            or len(values) > MAX_MOMENTS):
        raise ValueError("Invalid special-moment timeline.")
    if not isinstance(sections, list) or any(
        not isinstance(row, dict) or not _number(row.get("start")) or not _number(row.get("end"))
        or row["start"] < 0 or row["start"] >= row["end"] or row["end"] > duration + _TOLERANCE
        or not isinstance(row.get("name"), str)
        for row in sections
    ):
        raise ValueError("Invalid song sections for special moments.")
    moments = []
    seen = set()
    for item in values:
        if isinstance(item, SpecialMoment):
            moment = item
        else:
            if not isinstance(item, dict) or not {"id", "kind", "time", "duration"} <= set(item) <= {
                "id", "kind", "time", "duration", "release", "lead_start", "lead_level"
            }:
                raise ValueError("Invalid special moment.")
            if item["kind"] == "prechorus_drop" and "release" not in item:
                if not _number(item["time"]) or not _number(item["duration"]):
                    raise ValueError("Invalid special moment.")
                moment = SpecialMoment(item["id"], item["kind"], item["time"] - item["duration"],
                                       item["duration"], item["time"])
            else:
                moment = SpecialMoment(item["id"], item["kind"], item["time"], item["duration"], item.get("release"),
                                       item.get("lead_start"), item.get("lead_level"))
        if (not isinstance(moment.id, str) or len(moment.id) != 36 or
                str(uuid.UUID(moment.id)) != moment.id or moment.id in seen):
            raise ValueError("Invalid or duplicate special-moment ID.")
        seen.add(moment.id)
        if (moment.kind not in KINDS or not _number(moment.time) or not _number(moment.duration)
                or not 0 <= moment.time < duration
                or not _MIN_DURATION[moment.kind] <= moment.duration <= (
                    duration if moment.kind == "prechorus_drop" else _MAX_DURATION[moment.kind])):
            raise ValueError("Special-moment time or duration is outside its allowed range.")
        if moment.kind == "hard_transition":
            if not any(abs(row["start"] - moment.time) <= _TOLERANCE for row in sections[1:]):
                raise ValueError("A hard transition must sit on a song-section boundary.")
        elif moment.kind == "prechorus_drop":
            if (not _number(moment.release) or moment.time + moment.duration > moment.release + _TOLERANCE
                    or moment.release > duration):
                raise ValueError("The fade start, fade end and release must be in order within the song.")
        elif moment.kind == "final_hit_fade":
            if (abs(moment.time + moment.duration - duration) > _TOLERANCE
                    or not sections or moment.time < sections[-1]["start"] - _TOLERANCE):
                raise ValueError("The final hit and fade must finish at the end of the song.")
        elif moment.time + moment.duration > duration + _TOLERANCE:
            raise ValueError("A hit cannot continue past the end of the song.")
        if moment.kind == "hit":
            if moment.lead_start is not None and (
                not _number(moment.lead_start) or not 0 <= moment.lead_start <= moment.time
            ):
                raise ValueError("The hit lead-up must start between the beginning of the song and the hit.")
            if moment.lead_level is not None and (
                not _number(moment.lead_level) or not 0 <= moment.lead_level <= 1
            ):
                raise ValueError("The hit lead-up level must be between 0 and 1.")
        elif moment.lead_start is not None or moment.lead_level is not None:
            raise ValueError("Only a hit can have a lead-up.")
        moments.append(moment)
    moments.sort(key=lambda moment: (moment.time, moment.kind, moment.id))
    return tuple(moments)


def as_data(values: tuple[SpecialMoment, ...] | list[SpecialMoment]) -> list[dict]:
    return [{"id": item.id, "kind": item.kind, "time": item.time, "duration": item.duration,
             "release": item.release, "lead_start": item.lead_start, "lead_level": item.lead_level}
            for item in values]


def load(
    track: edits.Track, duration: float, sections: list[dict], *,
    scope: str = "shared", database: Path | None = None,
) -> tuple[tuple[SpecialMoment, ...], str]:
    """Read validated moments and a revision token (empty when there is no saved record)."""
    edits._check(track)
    key = _identity_key(track, scope)
    path = DATABASE if database is None else Path(database)
    if not path.is_file():
        return (), ""
    with _open_database(path, write=False) as db:
        if db is None:
            return (), ""
        row = db.execute(
            "SELECT duration, revision, data FROM moments WHERE content=? AND location=? AND scope=?", key
        ).fetchone()
    edits._check(track)
    if row is None:
        return (), ""
    if abs(row["duration"] - duration) > 0.1:
        raise ValueError("Special moments do not match the song duration.")
    try:
        values = json.loads(row["data"])
        moments = validate(values, duration, sections)
    except (TypeError, KeyError, json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"Saved special moments are invalid: {error}") from error
    return moments, row["revision"]


def save(
    track: edits.Track, expected_revision: str, values: object, duration: float, sections: list[dict], *,
    scope: str = "shared", expected_form: edits.LoadedEdits | None = None, check_form: bool = False,
    database: Path | None = None,
) -> tuple[tuple[SpecialMoment, ...], str]:
    """Optimistically replace the complete saved moment set without touching the lighting show."""
    path = DATABASE if database is None else Path(database)
    parsed = validate(values, duration, sections)
    payload = json.dumps(as_data(parsed), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    key = _identity_key(track, scope)
    if not isinstance(expected_revision, str):
        raise ValueError("Invalid special-moment revision.")
    with edits._guard(track, None):
        edits._check(track)
        if check_form and edits.load(track) != expected_form:
            raise ValueError("Song sections changed since opening. Reopen the song and try again.")
        with _open_database(path, write=True) as db:
            current = db.execute(
                "SELECT revision FROM moments WHERE content=? AND location=? AND scope=?", key
            ).fetchone()
            revision = "" if current is None else current["revision"]
            if revision != expected_revision:
                raise ValueError("Special moments changed since opening. Reopen the song and try again.")
            edits._check(track)
            updated = uuid.uuid4().hex
            db.execute(
                "INSERT INTO moments(content, location, scope, duration, revision, data) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(content, location, scope) DO UPDATE SET "
                "duration=excluded.duration, revision=excluded.revision, data=excluded.data",
                (*key, duration, updated, payload),
            )
            db.commit()
    return parsed, updated


def _copy_record(
    source: edits.Track, source_scope: str, target: edits.Track, target_scope: str, database: Path | None = None,
) -> None:
    path = DATABASE if database is None else Path(database)
    source_key, target_key = _identity_key(source, source_scope), _identity_key(target, target_scope)
    if source_key == target_key or not path.is_file():
        return
    with _open_database(path, write=True) as db:
        old = db.execute(
            "SELECT duration, data FROM moments WHERE content=? AND location=? AND scope=?", source_key
        ).fetchone()
        if old is not None:
            exists = db.execute(
                "SELECT 1 FROM moments WHERE content=? AND location=? AND scope=?", target_key
            ).fetchone()
            if exists is None:
                db.execute(
                    "INSERT INTO moments(content, location, scope, duration, revision, data) VALUES(?,?,?,?,?,?)",
                    (*target_key, old["duration"], uuid.uuid4().hex, old["data"]),
                )
        db.commit()


def copy_for_fork(shared: edits.Track, fork: edits.Track, *, database: Path | None = None) -> None:
    """Seed a newly independent song ID from its shared moments; future saves are isolated."""
    _copy_record(shared, "shared", fork, "copy", database)


def copy_for_location(track: edits.Track, *, database: Path | None = None) -> None:
    """Seed a newly independent untagged copy from its shared moments."""
    _copy_record(track, "shared", track, "copy", database)


def recover_location(
    track: edits.Track, source_path: str, *, database: Path | None = None,
) -> None:
    """Restore moments from the selected former location of an independent untagged copy."""
    if track.parent:
        return
    location = Path(source_path)
    source = edits.Track(location, edits.storage_content(track), edits._location(location))
    _copy_record(source, "copy", track, "copy", database)


def current_scope(track: edits.Track, directory: Path | None = None) -> str:
    if track.parent:
        return "copy"
    saved = edits.load(track, directory)
    return "copy" if saved is not None and saved.scope == "copy" else "shared"


def for_engine(
    track: edits.Track, duration: float, sections: list[dict], *, database: Path | None = None,
) -> tuple[SpecialMoment, ...]:
    """Load moments for a regular engine; timecode/program exclusion is enforced by Engine."""
    scope = current_scope(track)
    return load(track, duration, sections, scope=scope, database=database)[0]
