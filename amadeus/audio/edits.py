"""Durable manual song sections, shared by identical files unless a copy has its own edits.

Sections are sparse: gaps remain automatic. Copy-specific edits are snapshots bound to a file's location;
shared edits follow byte-identical copies. These records are not yet applied to analysis or shows.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

from amadeus import paths, system

VERSION = 1
DIR = paths.CONFIG / "song-edits"
SECTION_NAMES = frozenset(
    (
        "intro",
        "verse",
        "prechorus",
        "chorus",
        "bridge",
        "instrumental",
        "drop",
        "outro",
        "groove",
        "buildup",
        "breakdown",
    )
)


@dataclass(frozen=True)
class Section:
    start: float
    end: float
    name: str


@dataclass(frozen=True)
class SongEdits:
    duration: float
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class LoadedEdits:
    edits: SongEdits
    scope: str  # "shared" or "copy"


@dataclass(frozen=True)
class Track:
    path: Path
    content: str
    location: str


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate(edits: SongEdits) -> None:
    if not _number(edits.duration) or edits.duration <= 0:
        raise ValueError("Song duration must be a positive finite number")
    previous_end = 0.0
    for section in edits.sections:
        if not isinstance(section, Section):
            raise ValueError("Each song section must be a Section")
        if not _number(section.start) or not _number(section.end):
            raise ValueError("Section times must be finite numbers")
        if not previous_end <= section.start < section.end <= edits.duration:
            raise ValueError("Sections must be ordered, non-overlapping and within the song")
        if not isinstance(section.name, str) or section.name not in SECTION_NAMES:
            raise ValueError(f"Unknown song section: {section.name!r}")
        previous_end = section.end


def _identity(track: str | Path) -> tuple[str, str]:
    path = Path(track).resolve(strict=True)
    digest = hashlib.sha256()
    with path.open("rb") as source:
        before = os.fstat(source.fileno())
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
        after = os.fstat(source.fileno())
    current = path.stat()
    signature = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)  # noqa: E731
    if signature(before) != signature(after) or signature(after) != signature(current):
        raise OSError(f"Song changed while reading it: {path}")
    location = os.path.normcase(str(path))
    return digest.hexdigest(), hashlib.sha256(os.fsencode(location)).hexdigest()


def identify(track: str | Path) -> Track:
    """Take a snapshot of the file identity before displaying or editing its sections."""
    path = Path(track).resolve(strict=True)
    content, location = _identity(path)
    return Track(path, content, location)


def _check(track: Track) -> None:
    if _identity(track.path) != (track.content, track.location):
        raise ValueError(f"Song changed since it was opened: {track.path}")


def _paths(directory: Path, content: str, location: str) -> tuple[Path, Path]:
    shared = directory / "shared" / f"{content}.json"
    copy_id = hashlib.sha256(f"{content}:{location}".encode("ascii")).hexdigest()
    return shared, directory / "copies" / f"{copy_id}.json"


def _read(path: Path, track: Track, scope: str) -> SongEdits:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"version", "content", "location", "duration", "sections"}:
        raise ValueError(f"Invalid song edits: {path}")
    if type(data["version"]) is not int or data["version"] != VERSION or data["content"] != track.content:
        raise ValueError(f"Unsupported or mismatched song edits: {path}")
    location = data["location"]
    if (scope == "shared" and location is not None) or (
        scope == "copy"
        and (not isinstance(location, str) or os.path.normcase(location) != os.path.normcase(str(track.path)))
    ):
        raise ValueError(f"Mismatched song edit location: {path}")
    if not isinstance(data["sections"], list):
        raise ValueError(f"Invalid song sections: {path}")
    sections = []
    for section in data["sections"]:
        if not isinstance(section, dict) or set(section) != {"start", "end", "name"}:
            raise ValueError(f"Invalid song section: {path}")
        sections.append(Section(**section))
    edits = SongEdits(data["duration"], tuple(sections))
    _validate(edits)
    return edits


def load(track: Track, directory: Path | None = None) -> LoadedEdits | None:
    """Load this copy's edits, otherwise the shared edits. A changed or missing song raises an error."""
    _check(track)
    shared, copy = _paths(DIR if directory is None else Path(directory), track.content, track.location)
    for path, scope in ((copy, "copy"), (shared, "shared")):
        try:
            return LoadedEdits(_read(path, track, scope), scope)
        except FileNotFoundError:
            continue
    return None


def save(track: Track, edits: SongEdits, *, scope: str, directory: Path | None = None) -> None:
    """Save shared edits, or an independent snapshot for this file location."""
    if scope not in ("shared", "copy"):
        raise ValueError(f"Unknown song edit scope: {scope!r}")
    _validate(edits)
    _check(track)
    shared, copy = _paths(DIR if directory is None else Path(directory), track.content, track.location)
    path = shared if scope == "shared" else copy
    data = {
        "version": VERSION,
        "content": track.content,
        "location": None if scope == "shared" else str(track.path),
        "duration": edits.duration,
        "sections": [{"start": s.start, "end": s.end, "name": s.name} for s in edits.sections],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    system.write_text(path, json.dumps(data, indent=2, allow_nan=False) + "\n")


def use_shared(track: Track, directory: Path | None = None) -> None:
    """Discard this location's independent snapshot and return it to the shared edits."""
    _check(track)
    _, copy = _paths(DIR if directory is None else Path(directory), track.content, track.location)
    copy.unlink(missing_ok=True)
