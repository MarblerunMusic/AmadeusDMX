"""Durable user-made lighting shows, separate from generated plans and timecode shows.

The shared resolver in show/playback.py validates stored choices before returning decisions for the engine.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits
from amadeus.director import vocabulary as vocab
from amadeus.director.decision import ROLE_MOVEMENTS, ROLE_NAMES, Decision
from amadeus.rig.store import Selection, safe_name
from amadeus.show import prefs

VERSION = 6
DATABASE_VERSION = 2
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
    "zoom": {value for value, _ in vocab.ZOOM_CHOICES} | set(vocab.ZOOM_LEVELS),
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


@dataclass(frozen=True)
class DamagedShow:
    revision: str
    fingerprint: str


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def decision_fields_supported(names: set[str], version: int) -> bool:
    allowed = [_DECISION_FIELDS]
    if version < 5:
        allowed.append(_DECISION_FIELDS - {"zoom"})
    if version < 4:
        allowed.extend(fields - {"role_looks"} for fields in tuple(allowed))
    return names in allowed


def _validate_provenance(provenance: object) -> None:
    if not isinstance(provenance, dict) or set(provenance) != {"analysis", "beatgrid", "rig", "application"}:
        raise ValueError("Invalid lighting show provenance.")
    if any(not isinstance(provenance[k], str) or not provenance[k] for k in ("analysis", "rig", "application")):
        raise ValueError("Invalid lighting show provenance.")
    if provenance["beatgrid"] is not None and (
        not isinstance(provenance["beatgrid"], str) or not provenance["beatgrid"]
    ):
        raise ValueError("Invalid lighting beatgrid provenance.")


def _validate_settings(settings: object) -> None:
    if not isinstance(settings, dict) or set(settings) != {"intensity", *(p.name for p in prefs.PREFS)}:
        raise ValueError("Invalid lighting show settings.")
    if type(settings["intensity"]) is not int or not 1 <= settings["intensity"] <= 5:
        raise ValueError("Invalid lighting show intensity.")
    if any(settings[p.name] not in p.steps for p in prefs.PREFS):
        raise ValueError("Unsupported lighting show preference.")


def _validate_edit_value(role: str, name: str, value: object) -> None:
    from amadeus.director import role_looks

    if role != "shared" and name in role_looks.FIELDS and value == "inherit":
        valid = True
    elif name == "enabled":
        valid = role != "shared" and (value is None or type(value) is bool)
    elif name == "intensity":
        valid = value is None or type(value) is int and 0 <= value <= 3
    elif name == "featured":
        valid = value is None or isinstance(value, str) and len(value) <= 200
    elif name == "wall_cells":
        from amadeus.engine.uplights import PATTERNS

        valid = value is None or isinstance(value, str) and value in {"auto", *PATTERNS}
    elif name in _CHOICES:
        valid = value is None or isinstance(value, str) and value in _CHOICES[name]
    else:
        valid = False
    if not valid:
        raise ValueError(f"Invalid manual lighting value: {name}.")


def _validate(data: object) -> None:
    if not isinstance(data, dict):
        raise ValueError("A lighting show must be an object.")
    if type(data.get("version")) is not int or data["version"] not in (1, 2, 3, 4, 5, VERSION):
        raise UnsupportedShow("Unsupported lighting show version.")
    keys = {"version", "kind", "duration", "settings", "provenance", "sections", "generated", "edits"}
    if data["version"] >= 2:
        keys.add("source_generated")
    if data["version"] >= 3:
        keys.add("source_settings")
    if data["version"] >= 6 and "feedback" in data:
        keys.add("feedback")
    if set(data) != keys:
        raise ValueError("Invalid lighting show fields.")
    if data["kind"] != "preprogrammed":
        raise ValueError("This is not a pre-programmed lighting show.")
    duration = data["duration"]
    if not _number(duration) or duration <= 0:
        raise ValueError("Invalid lighting show duration.")
    _validate_settings(data["settings"])
    if data["version"] >= 3:
        _validate_settings(data["source_settings"])
        if data["source_settings"]["ambience"] != data["settings"]["ambience"]:
            raise ValueError("Retained lighting and saved ambience must match.")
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
    sources = [generated]
    if data["version"] >= 2:
        sources.append(data["source_generated"])
    if any(not isinstance(decisions, list) for decisions in sources):
        raise ValueError("Invalid generated lighting decisions.")
    if len(sources) == 2 and len(sources[0]) != len(sources[1]):
        raise ValueError("Generated and source lighting decisions must match.")
    for decisions in sources:
        for decision in decisions:
            if not isinstance(decision, dict) or not decision_fields_supported(set(decision), data["version"]):
                raise ValueError("Invalid generated lighting decision.")
            from amadeus.director import role_looks

            role_looks.validate(decision.get("role_looks", {}))
            zoom = decision.get("zoom", "auto")
            if not isinstance(zoom, str) or zoom not in _CHOICES["zoom"]:
                raise ValueError("Invalid generated zoom choice.")
            if (type(decision["phrase"]) is not int or decision["phrase"] < 0
                    or not _number(decision["start"]) or not _number(decision["end"])
                    or decision["start"] >= decision["end"] or not isinstance(decision["section"], str)
                    or decision["section"] not in edits.SECTION_NAMES):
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
            _validate_edit_value(role, name, value)
    feedback = data.get("feedback", [])
    if not isinstance(feedback, list):
        raise ValueError("Invalid saved feedback.")
    seen_phrases = set()
    for item in feedback:
        if not isinstance(item, dict) or set(item) != {"phrase", "values"}:
            raise ValueError("Invalid saved feedback.")
        index, values = item["phrase"], item["values"]
        if (type(index) is not int or not 0 <= index < len(generated) or index in seen_phrases
                or not isinstance(values, dict) or not values):
            raise ValueError("Invalid saved feedback phrase.")
        seen_phrases.add(index)
        for field, value in values.items():
            from amadeus.director import role_looks

            if not isinstance(field, str) or value is None:
                raise ValueError("Invalid saved feedback value.")
            role, name = role_looks.split(field)
            if (role not in _ROLES or role == "shared" and field != name
                    or role != "shared" and name not in role_looks.FIELDS):
                raise ValueError("Invalid saved feedback role.")
            _validate_edit_value(role, name, value)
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


def edit_values(data: dict, sections: list[int], role: str, values: dict, *, inherit: list[str] | None = None) -> dict:
    """Apply selected manual values to a draft without saving or changing unrelated choices."""
    _validate(data)
    if (
        not isinstance(sections, list) or not sections
        or any(type(index) is not int or not 0 <= index < len(data["sections"]) for index in sections)
        or len(set(sections)) != len(sections)
    ):
        raise ValueError("Choose distinct existing lighting sections.")
    if not isinstance(values, dict) or not isinstance(inherit if inherit is not None else [], list):
        raise ValueError("Invalid manual lighting changes.")
    inherit = [] if inherit is None else inherit
    if (
        any(not isinstance(field, str) for field in inherit)
        or len(set(inherit)) != len(inherit)
        or set(inherit) & values.keys()
        or not values and not inherit
    ):
        raise ValueError("Invalid manual lighting changes.")

    candidate = copy.deepcopy(data)
    candidate["edits"] = [{
        "section": sections[0], "role": role,
        "values": {**dict.fromkeys(inherit), **values},
    }]
    _validate(candidate)

    result = copy.deepcopy(data)
    if "feedback" in result:
        names = {field if role == "shared" else f"{role}__{field}" for field in [*inherit, *values]}
        for item in result["feedback"]:
            start = result["generated"][item["phrase"]]["start"]
            if any(result["sections"][index]["start"] <= start < result["sections"][index]["end"]
                   for index in sections):
                for name in names:
                    item["values"].pop(name, None)
        result["feedback"] = [item for item in result["feedback"] if item["values"]]
    for index in sections:
        item = next((entry for entry in result["edits"] if entry["section"] == index and entry["role"] == role), None)
        if item is None:
            item = {"section": index, "role": role, "values": {}}
            result["edits"].append(item)
        for field in inherit:
            item["values"].pop(field, None)
        item["values"].update(copy.deepcopy(values))
        if not item["values"]:
            result["edits"].remove(item)
    _validate(result)
    return result


def resection(data: dict, section: int, action: str, position: float | None = None) -> dict:
    """Return a draft whose manual choices follow a split, moved boundary or merge.

    Generated decisions and their provenance remain unchanged; callers must review compatibility
    with the new song analysis before playback.
    """
    _validate(data)
    if type(section) is not int or not 0 <= section < len(data["sections"]):
        raise ValueError("Choose an existing lighting section.")
    if action not in ("split", "move", "merge"):
        raise ValueError("Unknown lighting section operation.")
    if action == "merge":
        if position is not None:
            raise ValueError("A merge does not use a boundary position.")
    elif not _number(position):
        raise ValueError("The boundary position is invalid.")

    result = copy.deepcopy(data)
    sections = result["sections"]
    first = sections[section]
    if action == "split":
        if not first["start"] < position < first["end"]:
            raise ValueError("Place the boundary inside the section.")
        second = {**first, "start": position}
        first["end"] = position
        sections.insert(section + 1, second)
    else:
        if section + 1 >= len(sections) or first["end"] != sections[section + 1]["start"]:
            raise ValueError("The next lighting section is not adjacent.")
        second = sections[section + 1]
        if action == "move":
            if not first["start"] < position < second["end"] or position == first["end"]:
                raise ValueError("Place the boundary inside the neighbouring sections.")
            first["end"] = second["start"] = position
        else:
            first["end"] = second["end"]
            sections.pop(section + 1)

    mapped = []
    for edit in result["edits"]:
        old = edit["section"]
        if action == "split":
            if old > section:
                edit["section"] += 1
            mapped.append(edit)
            if old == section:
                mapped.append({**copy.deepcopy(edit), "section": section + 1})
        elif action == "merge":
            if old == section + 1:
                continue
            if old > section + 1:
                edit["section"] -= 1
            mapped.append(edit)
        else:
            mapped.append(edit)
    result["edits"] = mapped
    _validate(result)
    return result


def rig_identifier(selection: Selection) -> str:
    """Unambiguously identify a set on a rig, or a legacy combined rig file."""
    if not isinstance(selection, Selection):
        raise ValueError("A rig selection is required.")
    if selection.file is not None:
        if not isinstance(selection.file, Path) or selection.rig or selection.set:
            raise ValueError("A combined rig file cannot also name a set or rig.")
        return json.dumps(["file", os.path.normcase(str(selection.file.resolve()))], separators=(",", ":"))
    if (
        not isinstance(selection.rig, str) or not isinstance(selection.set, str)
        or not selection.rig or not selection.set
        or safe_name(selection.rig) != selection.rig or safe_name(selection.set) != selection.set
    ):
        raise ValueError("A valid set and rig selection is required.")
    names, _ = _rig_identities()
    return json.dumps(["set-rig", names.get(("set", selection.set), selection.set),
                       names.get(("rig", selection.rig), selection.rig)], separators=(",", ":"))


@lru_cache(maxsize=8)
def _identity_index(path: Path, modified: int, size: int) -> tuple[dict, dict]:
    with _database(path, write=False) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'rig_identity'").fetchone():
            return {}, {}
        rows = db.execute("SELECT kind, identity, label, name FROM rig_identity").fetchall()
    return ({(kind, name): identity for kind, identity, _, name in rows if name is not None},
            {(kind, identity): label if name is not None else f"{label} (archived)"
             for kind, identity, label, name in rows})


def _rig_identities() -> tuple[dict, dict]:
    if not _exists(DATABASE):
        return {}, {}
    state = DATABASE.stat()
    return _identity_index(DATABASE, state.st_mtime_ns, state.st_size)


def rig_label(values: list[str]) -> str:
    """Names remain presentation only once a venue or set has a durable identity."""
    _, labels = _rig_identities()
    return f"{labels.get(('set', values[1]), values[1])} on {labels.get(('rig', values[2]), values[2])}"


@contextmanager
def rig_name_change(kind: str, old: str, new: str | None):
    """Bind legacy records to an immutable ID, holding the transaction across the file operation."""
    if kind not in {"rig", "set"}:
        raise ValueError("Choose a set or rig to rename.")
    try:
        with _database(DATABASE, write=True) as db:
            row = db.execute("SELECT identity FROM rig_identity WHERE kind = ? AND name = ?", (kind, old)).fetchone()
            identity = row[0] if row else "@" + uuid.uuid4().hex
            try:
                if row:
                    db.execute("UPDATE rig_identity SET name = ?, label = ? WHERE kind = ? AND identity = ?",
                               (new, new or old, kind, identity))
                else:
                    db.execute("INSERT INTO rig_identity (kind, identity, label, name) VALUES (?, ?, ?, ?)",
                               (kind, identity, new or old, new))
                position = 1 if kind == "set" else 2
                for table in ("shows", "history", "damaged"):
                    if not db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
                        continue
                    for identifier, in db.execute(f"SELECT DISTINCT rig FROM {table}").fetchall():
                        if not identifier.startswith('["set-rig",'):
                            continue
                        values = json.loads(identifier)
                        if len(values) != 3 or values[position] != old:
                            continue
                        values[position] = identity
                        target = json.dumps(values, separators=(",", ":"))
                        db.execute(f"UPDATE {table} SET rig = ? WHERE rig = ?", (target, identifier))
            except sqlite3.IntegrityError as exc:
                raise ShowConflict(
                    "This set or rig name conflicts with existing saved lighting. Nothing was replaced."
                ) from exc
            yield
    finally:
        _identity_index.cache_clear()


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
            db.execute(f"PRAGMA user_version = {DATABASE_VERSION}")
        elif version not in (1, DATABASE_VERSION):
            raise UnsupportedShow(f"Unsupported lighting show database version {version}: {path}")
        if write:
            db.execute(
                "CREATE TABLE IF NOT EXISTS rig_identity (kind TEXT NOT NULL, identity TEXT NOT NULL, "
                "label TEXT NOT NULL, name TEXT, PRIMARY KEY (kind, identity), UNIQUE (kind, name))"
            )
            db.execute(f"PRAGMA user_version = {DATABASE_VERSION}")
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


def key(track: edits.Track, rig: str, scope: str) -> tuple[str, str, str]:
    return _key(track, rig, scope)


def keys(rig: str, *, database: Path | None = None) -> set[tuple[str, str]]:
    """The (song, location) of every show saved for this rig."""
    path = DATABASE if database is None else Path(database)
    if not _exists(path):
        return set()
    with _database(path, write=False) as db:
        return set(db.execute("SELECT song, location FROM shows WHERE rig = ?", (rig,)))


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


def load_for_song(track: edits.Track, rig: str, *, database: Path | None = None,
                  edits_directory: Path | None = None) -> SavedShow | None:
    """Use the song editor's current shared or independent scope when selecting a show."""
    with edits._guard(track, edits_directory):
        song_edits = edits.load(track, edits_directory)
        scope = "copy" if track.parent or song_edits is not None and song_edits.scope == "copy" else "shared"
        return load(track, rig, scope, database=database)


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


def _damage(revision: str, raw: object) -> DamagedShow:
    try:
        _decode(revision, raw)
    except CorruptShow:
        encoded = repr((type(raw).__name__, raw)).encode("utf-8")
        return DamagedShow(revision, hashlib.sha256(encoded).hexdigest())
    raise ValueError("The current lighting show is not damaged.")


def inspect_damage(track: edits.Track, rig: str, scope: str, *, database: Path | None = None) -> DamagedShow:
    """Capture a damaged current revision for a later explicit, concurrency-checked recovery."""
    key = _key(track, rig, scope)
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        raise ValueError("The lighting show is no longer available.")
    with _database(path, write=False) as db:
        row = db.execute("SELECT revision, data FROM shows WHERE song = ? AND location = ? AND rig = ?", key).fetchone()
        if row is None:
            raise ValueError("The lighting show is no longer available.")
        damage = _damage(*row)
        edits._check(track)
    return damage


def restore_damaged(track: edits.Track, rig: str, scope: str, revision: str, expected: DamagedShow,
                    *, database: Path | None = None) -> SavedShow:
    """Restore a valid older revision, keeping the damaged bytes separately and never overwriting newer formats."""
    if not isinstance(expected, DamagedShow):
        raise ValueError("A damaged-show snapshot is required.")
    key = _key(track, rig, scope)
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        raise ShowConflict("The lighting show is no longer available.")
    with _database(path, write=True) as db:
        edits._check(track)
        row = db.execute("SELECT revision, data FROM shows WHERE song = ? AND location = ? AND rig = ?", key).fetchone()
        if row is None or row[0] != expected.revision:
            raise ShowConflict("Lighting show changed since it was opened.")
        try:
            actual = _damage(*row)
        except ValueError as error:
            if isinstance(error, UnsupportedShow):
                raise
            raise ShowConflict("Lighting show changed since it was opened.") from error
        if actual != expected:
            raise ShowConflict("Lighting show changed since it was opened.")
        previous = db.execute(
            "SELECT revision, data FROM history WHERE song = ? AND location = ? AND rig = ? AND revision = ?",
            (*key, revision),
        ).fetchone()
        if previous is None:
            raise ValueError("The chosen lighting show revision is no longer available.")
        restored = _decode(*previous)
        db.execute(
            "CREATE TABLE IF NOT EXISTS damaged (song TEXT NOT NULL, location TEXT NOT NULL, rig TEXT NOT NULL, "
            "revision TEXT NOT NULL, data BLOB NOT NULL, saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY (song, location, rig, revision))"
        )
        db.execute("INSERT INTO damaged (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?)", (*key, *row))
        new_revision = uuid.uuid4().hex
        db.execute(
            "UPDATE shows SET revision = ?, data = ? WHERE song = ? AND location = ? AND rig = ?",
            (new_revision, previous[1], *key),
        )
        edits._check(track)
    return SavedShow(new_revision, restored.data)


def damaged_history(
    track: edits.Track, rig: str, scope: str, *, database: Path | None = None
) -> list[tuple[str, object]]:
    """Return quarantined raw revisions for explicit inspection, without interpreting them."""
    key = _key(track, rig, scope)
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        return []
    with _database(path, write=False) as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'damaged'"
        ).fetchone()
        rows = [] if not exists else db.execute(
            "SELECT revision, data FROM damaged WHERE song = ? AND location = ? AND rig = ? ORDER BY rowid DESC", key
        ).fetchall()
        edits._check(track)
    return rows


def location_shows(track: edits.Track, source_path: str, *, database: Path | None = None) -> dict[str, SavedShow]:
    """List an untagged copy's shows at an explicitly selected previous location."""
    if track.song_id:
        raise ValueError("Location recovery is only for untagged songs.")
    source = edits._recovery_track(track.content, source_path)
    if source.location == track.location:
        raise ValueError("Choose a different original song location.")
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        return {}
    with _database(path, write=False) as db:
        rows = db.execute(
            "SELECT rig, revision, data FROM shows WHERE song = ? AND location = ? ORDER BY rig",
            (track.content, source.location),
        ).fetchall()
        result = {rig: _decode(revision, raw) for rig, revision, raw in rows}
        edits._check(track)
    return result


def recover_location(track: edits.Track, source_path: str, expected: dict[str, SavedShow],
                     *, database: Path | None = None) -> dict[str, SavedShow]:
    """Copy all selected location's shows atomically, retaining both source and existing destination work."""
    if track.song_id:
        raise ValueError("Location recovery is only for untagged songs.")
    source = edits._recovery_track(track.content, source_path)
    if source.location == track.location:
        raise ValueError("Choose a different original song location.")
    if not isinstance(expected, dict) or not expected or any(
        not isinstance(rig, str) or not isinstance(show, SavedShow) for rig, show in expected.items()
    ):
        raise ValueError("Choose available lighting shows to recover.")
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        raise ShowConflict("The original lighting shows are no longer available.")
    recovered = {}
    with _database(path, write=True) as db:
        edits._check(track)
        rows = db.execute(
            "SELECT rig, revision, data FROM shows WHERE song = ? AND location = ? ORDER BY rig",
            (track.content, source.location),
        ).fetchall()
        if {rig: _decode(revision, raw) for rig, revision, raw in rows} != expected:
            raise ShowConflict("The original lighting shows changed. Search again.")
        for rig, _, raw in rows:
            if _current(db, (track.content, track.location, rig)) is not None:
                raise ShowConflict(f"This song already has an independent lighting show for {rig}.")
            revision = uuid.uuid4().hex
            db.execute(
                "INSERT INTO shows (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?)",
                (track.content, track.location, rig, revision, raw),
            )
            recovered[rig] = _decode(revision, raw)
        edits._check(track)
    return recovered


def copy_for_rig(track: edits.Track, source_rig: str, target_rig: str, scope: str, expected: SavedShow,
                 *, data: dict | None = None, database: Path | None = None) -> SavedShow:
    """Explicitly copy a show to a renamed rig identifier without replacing either rig's existing work."""
    source, target = _key(track, source_rig, scope), _key(track, target_rig, scope)
    if source == target:
        raise ValueError("Choose a different destination rig.")
    if not isinstance(expected, SavedShow):
        raise ValueError("A source lighting show snapshot is required.")
    if data is not None:
        _validate(data)
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        raise ShowConflict("The original lighting show is no longer available.")
    with _database(path, write=True) as db:
        edits._check(track)
        row = db.execute(
            "SELECT revision, data FROM shows WHERE song = ? AND location = ? AND rig = ?", source
        ).fetchone()
        if row is None or _decode(*row) != expected:
            raise ShowConflict("The original lighting show changed. Search again.")
        if _current(db, target) is not None:
            raise ShowConflict("The destination rig already has a lighting show for this song.")
        raw = row[1] if data is None else json.dumps(data, ensure_ascii=False, allow_nan=False)
        revision = uuid.uuid4().hex
        db.execute(
            "INSERT INTO shows (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?)",
            (*target, revision, raw),
        )
        edits._check(track)
    return _decode(revision, raw)


def for_song(track: edits.Track, scope: str, *, database: Path | None = None) -> dict[str, SavedShow]:
    """Available venue records for an explicit copy; reading never chooses a source."""
    song, location, _ = _key(track, "lookup", scope)
    path = DATABASE if database is None else Path(database)
    edits._check(track)
    if not _exists(path):
        return {}
    with _database(path, write=False) as db:
        rows = db.execute("SELECT rig, revision, data FROM shows WHERE song = ? AND location = ? ORDER BY rig",
                          (song, location)).fetchall()
        result = {rig: _decode(revision, raw) for rig, revision, raw in rows}
        edits._check(track)
    return result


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


def copy_for_location(track: edits.Track, *, database: Path | None = None) -> None:
    """Seed an untagged independent copy without replacing any previous independent work."""
    if track.song_id:
        raise ValueError("A tagged independent copy needs its own song ID.")
    edits._check(track)
    path = DATABASE if database is None else Path(database)
    if not _exists(path):
        return
    song = edits.storage_content(track)
    with _database(path, write=True) as db:
        edits._check(track)
        rows = db.execute("SELECT rig, revision, data FROM shows WHERE song = ? AND location = ''", (song,))
        for rig, revision, raw in rows.fetchall():
            _decode(revision, raw)
            if _current(db, (song, track.location, rig)) is None:
                db.execute("INSERT INTO shows (song, location, rig, revision, data) VALUES (?, ?, ?, ?, ?)",
                           (song, track.location, rig, uuid.uuid4().hex, raw))
        edits._check(track)
