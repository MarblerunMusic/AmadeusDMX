"""Durable user-made lighting shows, separate from generated plans and timecode shows.

These records are not yet a playback format. Callers must check their provenance and validate every
decision against the active rig before using them to drive lights.
"""

from __future__ import annotations

import json
import math
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits
from amadeus.director import vocabulary as vocab
from amadeus.director.decision import ROLE_MOVEMENTS, ROLE_NAMES, Decision
from amadeus.show import prefs

VERSION = 1
DATABASE = paths.CONFIG / "lighting-shows.sqlite3"
_DECISION_FIELDS = {field.name for field in fields(Decision)}
_ROLES = {
    "shared", "primary_mover", "secondary_mover", "tertiary_mover",
    "primary_wash", "secondary_wash", "tertiary_wash",
    "primary_spot", "secondary_spot", "tertiary_spot",
}
_CHOICES = {name: {value for value, _ in choices} for name, choices, _ in vocab.LAYERS}
_CHOICES.update({
    "palette": set(vocab.PALETTES),
    "move_clock": {value for value, _ in vocab.MOVE_CLOCKS} | {"auto"},
    "grouping": {value for value, _ in vocab.GROUPINGS},
    "movement2": {value for value, _ in vocab.MOVEMENTS},
    "formation2": {value for value, _ in vocab.FORMATIONS},
    "layer_split": {value for value, _ in vocab.LAYER_SPLITS},
    "base_glow": {value for value, _ in vocab.BASE_GLOWS},
    "laser_look": {value for value, _ in vocab.LASER_LOOKS},
    "laser_move": {value for value, _ in vocab.LASER_MOVES},
    "laser_color": {value for value, _ in vocab.LASER_COLORS},
    "screen": {value for value, _ in vocab.SCREEN_MODES},
    "special": {value for value, _ in vocab.SPECIALS},
    "fog": {value for value, _ in vocab.FOG_LEVELS},
    **{name: set(ROLE_MOVEMENTS) for name in ROLE_NAMES},
})


class ShowConflict(ValueError):
    """A show was changed after the caller opened it."""


class UnsupportedShow(ValueError):
    """The saved show was written by an unsupported format."""


class CorruptShow(ValueError):
    """A saved show cannot be read safely."""


@dataclass(frozen=True)
class SavedShow:
    revision: str
    data: dict


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_provenance(provenance: object) -> None:
    if not isinstance(provenance, dict) or set(provenance) != {"analysis", "beatgrid", "rig", "application"}:
        raise ValueError("Invalid lighting show provenance.")
    if any(not isinstance(provenance[k], str) or not provenance[k] for k in ("analysis", "rig", "application")):
        raise ValueError("Invalid lighting show provenance.")
    if provenance["beatgrid"] is not None and (
        not isinstance(provenance["beatgrid"], str) or not provenance["beatgrid"]
    ):
        raise ValueError("Invalid lighting beatgrid provenance.")


def _validate(data: object) -> None:
    if not isinstance(data, dict):
        raise ValueError("A lighting show must be an object.")
    if type(data.get("version")) is not int or data["version"] != VERSION:
        raise UnsupportedShow("Unsupported lighting show version.")
    if set(data) != {"version", "kind", "duration", "settings", "provenance", "sections", "generated", "edits"}:
        raise ValueError("Invalid lighting show fields.")
    if data["kind"] != "preprogrammed":
        raise ValueError("This is not a pre-programmed lighting show.")
    duration = data["duration"]
    if not _number(duration) or duration <= 0:
        raise ValueError("Invalid lighting show duration.")
    settings = data["settings"]
    if not isinstance(settings, dict) or set(settings) != {"intensity", *(p.name for p in prefs.PREFS)}:
        raise ValueError("Invalid lighting show settings.")
    if type(settings["intensity"]) is not int or not 1 <= settings["intensity"] <= 5:
        raise ValueError("Invalid lighting show intensity.")
    if any(settings[p.name] not in p.steps for p in prefs.PREFS):
        raise ValueError("Unsupported lighting show preference.")
    _validate_provenance(data["provenance"])
    sections = data["sections"]
    if not isinstance(sections, list):
        raise ValueError("Invalid lighting show sections.")
    parsed = []
    for section in sections:
        if not isinstance(section, dict) or set(section) != {"start", "end", "name"}:
            raise ValueError("Invalid lighting show section.")
        parsed.append(edits.Section(**section))
    edits._validate(edits.SongEdits(duration, tuple(parsed)))
    generated = data["generated"]
    if not isinstance(generated, list):
        raise ValueError("Invalid generated lighting decisions.")
    for decision in generated:
        if not isinstance(decision, dict) or set(decision) != _DECISION_FIELDS:
            raise ValueError("Invalid generated lighting decision.")
        if (type(decision["phrase"]) is not int or decision["phrase"] < 0
                or not _number(decision["start"]) or not _number(decision["end"])
                or decision["start"] >= decision["end"] or decision["section"] not in edits.SECTION_NAMES):
            raise ValueError("Invalid generated lighting decision timing or section.")
    manual = data["edits"]
    if not isinstance(manual, list):
        raise ValueError("Invalid manual lighting edits.")
    seen = set()
    for item in manual:
        if not isinstance(item, dict) or set(item) != {"section", "role", "values"}:
            raise ValueError("Invalid manual lighting edit.")
        index, role, values = item["section"], item["role"], item["values"]
        if (type(index) is not int or not 0 <= index < len(sections)
                or not isinstance(role, str) or role not in _ROLES
                or not isinstance(values, dict) or (index, role) in seen):
            raise ValueError("Invalid or duplicate manual lighting edit.")
        seen.add((index, role))
        for name, value in values.items():
            if name == "enabled":
                valid = role != "shared" and (value is None or type(value) is bool)
            elif name == "intensity":
                valid = value is None or type(value) is int and 0 <= value <= 3
            elif name == "featured":
                valid = value is None or isinstance(value, str) and len(value) <= 200
            elif name in _CHOICES:
                valid = value is None or isinstance(value, str) and value in _CHOICES[name]
            else:
                valid = False
            if not valid:
                raise ValueError(f"Invalid manual lighting value: {name}.")
    try:
        if json.loads(json.dumps(data, allow_nan=False)) != data:
            raise ValueError("Lighting show contains non-JSON values.")
    except (TypeError, ValueError) as error:
        raise ValueError("Lighting show contains invalid data.") from error


def _key(track: edits.Track, rig: str, scope: str) -> tuple[str, str, str]:
    if not isinstance(rig, str) or not rig.strip():
        raise ValueError("A lighting show needs a rig identifier.")
    if scope not in ("shared", "copy") or track.parent and scope != "copy":
        raise ValueError("Invalid lighting show sharing scope.")
    location = track.location if scope == "copy" and not track.parent else ""
    return edits.storage_content(track), location, rig


@contextmanager
def _database(path: Path, *, write: bool):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    target = str(path) if write else path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(target, timeout=30, uri=not write)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and write:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone():
                raise UnsupportedShow(f"Unrecognized lighting show database: {path}")
            db.execute(
                "CREATE TABLE shows (song TEXT NOT NULL, location TEXT NOT NULL, rig TEXT NOT NULL, "
                "revision TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (song, location, rig))"
            )
            db.execute(
                "CREATE TABLE history (song TEXT NOT NULL, location TEXT NOT NULL, rig TEXT NOT NULL, "
                "revision TEXT NOT NULL, data TEXT NOT NULL, saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "PRIMARY KEY (song, location, rig, revision))"
            )
            db.execute(f"PRAGMA user_version = {VERSION}")
        elif version != VERSION:
            raise UnsupportedShow(f"Unsupported lighting show database version {version}: {path}")
        yield db


def _exists(path: Path) -> bool:
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise ValueError(f"Lighting show database is not a file: {path}")
    return True


def _decode(revision: str, raw: str) -> SavedShow:
    try:
        data = json.loads(raw)
        _validate(data)
    except UnsupportedShow:
        raise
    except (ValueError, TypeError, KeyError) as error:
        raise CorruptShow(f"Invalid saved lighting show: {error}") from error
    return SavedShow(revision, data)


def _current(db, key: tuple[str, str, str]) -> SavedShow | None:
    row = db.execute("SELECT revision, data FROM shows WHERE song = ? AND location = ? AND rig = ?", key).fetchone()
    return _decode(*row) if row else None


def load(track: edits.Track, rig: str, scope: str, *, database: Path | None = None) -> SavedShow | None:
    """Read the selected song/rig show; missing is distinct from invalid or unsupported."""
    key = _key(track, rig, scope)
    edits._check(track)
    path = DATABASE if database is None else Path(database)
    if not _exists(path):
        return None
    with _database(path, write=False) as db:
        result = _current(db, key)
        edits._check(track)
        return result


def save(track: edits.Track, rig: str, scope: str, data: dict, expected: str | None,
         *, database: Path | None = None) -> SavedShow:
    """Replace only the revision opened by the caller, preserving the previous revision atomically."""
    key = _key(track, rig, scope)
    _validate(data)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    with _database(path, write=True) as db:
        edits._check(track)
        current = _current(db, key)
        if (current.revision if current else None) != expected:
            raise ShowConflict("Lighting show changed since it was opened.")
        if current:
            db.execute("INSERT INTO history (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?)",
                       (*key, current.revision, json.dumps(current.data, ensure_ascii=False, allow_nan=False)))
        revision = uuid.uuid4().hex
        db.execute(
            "INSERT INTO shows (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(song, location, rig) DO UPDATE SET revision = excluded.revision, data = excluded.data",
            (*key, revision, raw),
        )
        edits._check(track)
    return _decode(revision, raw)


def history(track: edits.Track, rig: str, scope: str, *, database: Path | None = None) -> list[SavedShow]:
    """List prior revisions for explicit recovery without changing the current show."""
    key = _key(track, rig, scope)
    edits._check(track)
    path = DATABASE if database is None else Path(database)
    if not _exists(path):
        return []
    with _database(path, write=False) as db:
        rows = db.execute(
            "SELECT revision, data FROM history WHERE song = ? AND location = ? AND rig = ? ORDER BY rowid DESC", key
        ).fetchall()
        result = [_decode(*row) for row in rows]
        edits._check(track)
        return result


def restore(track: edits.Track, rig: str, scope: str, revision: str, expected: str,
            *, database: Path | None = None) -> SavedShow:
    """Restore a chosen older revision as a new one, without discarding the current revision."""
    previous = next((item for item in history(track, rig, scope, database=database) if item.revision == revision), None)
    if previous is None:
        raise ValueError("The chosen lighting show revision is no longer available.")
    return save(track, rig, scope, previous.data, expected, database=database)


def outdated(show: SavedShow, provenance: dict) -> tuple[str, ...]:
    """Report changed inputs; a mismatch never modifies or replaces the saved show."""
    _validate_provenance(provenance)
    return tuple(name for name, value in show.data["provenance"].items() if provenance[name] != value)


def copy_for_fork(original: edits.Track, fork: edits.Track, *, database: Path | None = None) -> None:
    """Copy shared shows to a newly independent song ID before its audio tag is changed."""
    if (not original.song_id or not fork.song_id or fork.parent != original.song_id
            or (original.path, original.content, original.location) != (fork.path, fork.content, fork.location)):
        raise ValueError("Invalid independent song copy.")
    edits._check(original)
    path = DATABASE if database is None else Path(database)
    if not _exists(path):
        return
    source, target = edits.storage_content(original), edits.storage_content(fork)
    with _database(path, write=True) as db:
        edits._check(original)
        rows = db.execute("SELECT rig, revision, data FROM shows WHERE song = ? AND location = ''", (source,))
        for rig, revision, raw in rows.fetchall():
            _decode(revision, raw)
            if _current(db, (target, "", rig)) is not None:
                raise ShowConflict("An independent lighting show already exists for this song and rig.")
            db.execute("INSERT INTO shows (song, location, rig, revision, data) VALUES (?, '', ?, ?, ?)",
                       (target, rig, uuid.uuid4().hex, raw))
        edits._check(original)
