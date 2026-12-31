"""Durable manual song sections, shared by identical files unless a copy has its own edits.

Sections are sparse: gaps remain automatic. Copy-specific edits are snapshots bound to a file's location;
shared edits follow embedded song IDs, or byte-identical copies without an ID.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from amadeus import paths, system
from amadeus.audio.model import DROP_THRESHOLD, Analysis

VERSION = 1
DIR = paths.CONFIG / "song-edits"
SECTION_NAMES = frozenset(
    (
        "intro",
        "verse",
        "verse2",
        "prechorus",
        "chorus",
        "bridge",
        "instrumental",
        "instrumental2",
        "middle",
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
class SectionLabel:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class SongEdits:
    duration: float
    sections: tuple[Section, ...]
    labels: tuple[SectionLabel, ...] = ()


@dataclass(frozen=True)
class LoadedEdits:
    edits: SongEdits
    scope: str  # "shared" or "copy"


@dataclass(frozen=True)
class Track:
    path: Path
    content: str
    location: str
    song_id: str | None = None
    parent: str | None = None  # set for an independent copy: the ID it was separated from


@dataclass(frozen=True)
class RecoveryCandidate:
    location: str
    edits: SongEdits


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
    previous_end = 0.0
    for label in edits.labels:
        if (not isinstance(label, SectionLabel) or not _number(label.start) or not _number(label.end)
                or not previous_end <= label.start < label.end <= edits.duration
                or not isinstance(label.text, str) or not label.text.strip() or len(label.text) > 200):
            raise ValueError("Invalid custom section name")
        previous_end = label.end


def _location(path: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.normcase(str(path)))).hexdigest()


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
    return digest.hexdigest(), _location(path)


def identify(track: str | Path) -> Track:
    """Take a snapshot of the file identity before displaying or editing its sections."""
    from amadeus.audio import song_identity

    path = Path(track).resolve(strict=True)
    content, location = _identity(path)
    song_id = song_identity.embedded_id(path, content)
    return Track(path, content, location, song_id, song_identity.parent_of(song_id) if song_id else None)


def _check(track: Track) -> None:
    if _identity(track.path) != (track.content, track.location):
        raise ValueError(f"Song changed since it was opened: {track.path}")


def _paths(directory: Path, content: str, location: str) -> tuple[Path, Path]:
    shared = directory / "shared" / f"{content}.json"
    copy_id = hashlib.sha256(f"{content}:{location}".encode("ascii")).hexdigest()
    return shared, directory / "copies" / f"{copy_id}.json"


def storage_content(track: Track) -> str:
    """Keep the saved identity separate from the byte-based revision snapshot."""
    if track.song_id is None:
        return track.content
    return hashlib.sha256(f"amadeus-song-id:{track.song_id}".encode("ascii")).hexdigest()


def storage_keys(track: Track) -> tuple[str, ...]:
    key = storage_content(track)
    return (key,) if key == track.content else (key, track.content)


def _guard(track: Track, directory: Path | None):
    if len(track.content) != 64 or any(c not in "0123456789abcdef" for c in track.content):
        raise ValueError("Invalid song identity")
    root = DIR if directory is None else Path(directory)
    return system.file_guard(root / "locks" / f"{storage_content(track)}.guard")


def _read(path: Path, track: Track, scope: str, *, content: str | None = None) -> SongEdits:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) not in (
        {"version", "content", "location", "duration", "sections"},
        {"version", "content", "location", "duration", "sections", "labels"},
    ):
        raise ValueError(f"Invalid song edits: {path}")
    if (
        type(data["version"]) is not int
        or data["version"] != VERSION
        or data["content"] != (storage_content(track) if content is None else content)
    ):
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
    labels = data.get("labels", [])
    if not isinstance(labels, list) or any(
        not isinstance(label, dict) or set(label) != {"start", "end", "text"} for label in labels
    ):
        raise ValueError(f"Invalid custom section names: {path}")
    edits = SongEdits(data["duration"], tuple(sections), tuple(SectionLabel(**label) for label in labels))
    _validate(edits)
    return edits


def load(track: Track, directory: Path | None = None) -> LoadedEdits | None:
    """Load this copy's edits, otherwise the shared edits. A changed or missing song raises an error."""
    _check(track)
    return _load(track, directory)


def load_file(track: str | Path, directory: Path | None = None) -> LoadedEdits | None:
    """Identify a file and load its edits."""
    return _load(identify(track), directory)


def _load(track: Track, directory: Path | None) -> LoadedEdits | None:
    root = DIR if directory is None else Path(directory)
    if track.parent:  # an independent copy: its own ID's record, wherever the file is
        content = storage_content(track)
        try:
            return LoadedEdits(_read(_paths(root, content, track.location)[0], track, "shared"), "copy")
        except FileNotFoundError:
            return None
    for scope in ("copy", "shared"):
        for content in storage_keys(track):
            paths = _paths(root, content, track.location)
            path = paths[1 if scope == "copy" else 0]
            try:
                return LoadedEdits(_read(path, track, scope, content=content), scope)
            except FileNotFoundError:
                continue
    return None


def save(track: Track, edits: SongEdits, *, scope: str, directory: Path | None = None) -> None:
    """Save shared edits, or an independent snapshot for this file location."""
    if scope not in ("shared", "copy"):
        raise ValueError(f"Unknown song edit scope: {scope!r}")
    _validate(edits)
    with _guard(track, directory):
        _check(track)
        _save(track, edits, scope, directory)


def _save(track: Track, edits: SongEdits, scope: str, directory: Path | None) -> None:
    content = storage_content(track)
    shared, copy = _paths(DIR if directory is None else Path(directory), content, track.location)
    if track.parent:  # its own ID is what makes it independent
        scope = "shared"
    path = shared if scope == "shared" else copy
    data = {
        "version": VERSION,
        "content": content,
        "location": None if scope == "shared" else str(track.path),
        "duration": edits.duration,
        "sections": [{"start": s.start, "end": s.end, "name": s.name} for s in edits.sections],
    }
    if edits.labels:
        data["labels"] = [asdict(label) for label in edits.labels]
    path.parent.mkdir(parents=True, exist_ok=True)
    system.write_text(path, json.dumps(data, indent=2, allow_nan=False) + "\n")


def use_shared(track: Track, directory: Path | None = None) -> None:
    """Discard this location's independent snapshot and return it to the shared edits."""
    with _guard(track, directory):
        _check(track)
        root = DIR if directory is None else Path(directory)
        for content in storage_keys(track):
            _paths(root, content, track.location)[1].unlink(missing_ok=True)


def change_scope(
    track: Track,
    expected: LoadedEdits | None,
    duration: float,
    scope: str,
    *,
    directory: Path | None = None,
    validate: Callable[[LoadedEdits | None], None] | None = None,
    on_fork: Callable[[Track, Track], None] | None = None,
    on_untagged_copy: Callable[[Track], None] | None = None,
) -> LoadedEdits | None:
    """Make an independent snapshot or discard it in favour of the current shared edits.

    A file with a song ID gets its own ID (and gives it back to share again), rewriting its tag;
    `on_fork` copies what else belongs to the song before that."""
    from amadeus.audio import song_identity

    if scope not in ("copy", "shared"):
        raise ValueError(f"Unknown song edit scope: {scope!r}")
    _validate(SongEdits(duration, ()))
    with _guard(track, directory):
        _check(track)
        current = _load(track, directory)
        if current != expected:
            raise ValueError("Song sections changed since opening. Reopen the song and try again.")
        if (scope == "copy") == (current is not None and current.scope == "copy"):
            raise ValueError("Song sections already use this scope.")
        root = DIR if directory is None else Path(directory)
        if scope == "copy":
            result = LoadedEdits(current.edits if current else SongEdits(duration, ()), "copy")
        elif track.parent:
            parent = track.parent
            result = _load(Track(track.path, track.content, track.location, parent,
                                 song_identity.parent_of(parent)), directory)
        else:
            result = None
            for content in storage_keys(track):
                shared = _paths(root, content, track.location)[0]
                try:
                    result = LoadedEdits(_read(shared, track, "shared", content=content), "shared")
                    break
                except FileNotFoundError:
                    continue
        if result is not None:
            _validate(result.edits)
            if abs(result.edits.duration - duration) > 0.1:
                raise ValueError("Song edit duration does not match the current analysis")
        if validate is not None:
            validate(result)
        _check(track)
        if scope == "copy" and track.song_id:
            new_id = song_identity.add_fork(track.song_id)
            fork = Track(track.path, track.content, track.location, new_id, track.song_id)
            # Saved under the new ID first: a failure leaves the file and the shared edits as they were.
            _save(fork, result.edits, "copy", directory)
            if on_fork is not None:
                on_fork(track, fork)
            song_identity.set_id(track, new_id)
        elif scope == "copy":
            if on_untagged_copy is not None:
                on_untagged_copy(track)
            _save(track, result.edits, "copy", directory)
        elif track.parent:
            song_identity.set_id(track, track.parent)
        else:
            for content in storage_keys(track):
                _paths(root, content, track.location)[1].unlink(missing_ok=True)
        return result


def _recovery_track(content: str, location: str) -> Track:
    if not isinstance(location, str) or not location or not Path(location).is_absolute():
        raise ValueError("Invalid original song location.")
    path = Path(location)
    if os.path.normcase(os.path.normpath(str(path))) != os.path.normcase(str(path)):
        raise ValueError("Invalid original song location.")
    return Track(path, content, _location(path))


def recovery_candidates(
    track: Track, expected: LoadedEdits | None, *, directory: Path | None = None,
) -> tuple[list[RecoveryCandidate], int]:
    """Find independent edits for the same saved identity; report records that could not be checked."""
    root = DIR if directory is None else Path(directory)
    candidates = []
    unreadable = 0
    with _guard(track, directory):
        _check(track)
        if _load(track, directory) != expected:
            raise ValueError("Song sections changed since opening. Reopen the song and try again.")
        folder = root / "copies"
        try:
            records = list(folder.iterdir())
        except FileNotFoundError:
            records = []
        for path in records:
            if path.suffix != ".json":
                continue
            try:
                if path.is_symlink():
                    raise ValueError("Song edit record is a symbolic link")
                data = json.loads(path.read_text(encoding="utf-8"))
                if (not isinstance(data, dict) or not isinstance(data.get("content"), str)
                        or len(data["content"]) != 64 or any(c not in "0123456789abcdef" for c in data["content"])):
                    raise ValueError("Invalid song edits")
                source = _recovery_track(data["content"], data.get("location"))
                if path != _paths(root, source.content, source.location)[1]:
                    raise ValueError("Mismatched song edit record")
                saved = _read(path, source, "copy")
                if source.content == storage_content(track) and source.location != track.location:
                    candidates.append(RecoveryCandidate(str(source.path), saved))
            except (OSError, ValueError, TypeError, KeyError):
                unreadable += 1
        _check(track)
    return sorted(candidates, key=lambda item: os.path.normcase(item.location)), unreadable


def recover_copy(
    track: Track, expected: LoadedEdits | None, candidate: RecoveryCandidate, duration: float, *,
    directory: Path | None = None, validate: Callable[[LoadedEdits], None] | None = None,
) -> LoadedEdits:
    """Copy a selected independent record to a new location without overwriting either record."""
    _validate(SongEdits(duration, ()))
    _validate(candidate.edits)
    source = _recovery_track(storage_content(track), candidate.location)
    if source.location == track.location:
        raise ValueError("Choose a different original song location.")
    root = DIR if directory is None else Path(directory)
    with _guard(track, directory):
        _check(track)
        current = _load(track, directory)
        if current != expected:
            raise ValueError("Song sections changed since opening. Reopen the song and try again.")
        if current is not None and current.scope == "copy":
            raise ValueError("This file already has independent section edits.")
        source_path = _paths(root, source.content, source.location)[1]
        try:
            source_edits = _read(source_path, source, "copy")
        except FileNotFoundError as error:
            raise ValueError("The original section edits are no longer available. Search again.") from error
        if source_edits != candidate.edits:
            raise ValueError("The original section edits changed. Search again.")
        if abs(candidate.edits.duration - duration) > 0.1:
            raise ValueError("Song edit duration does not match the current analysis")
        restored = LoadedEdits(candidate.edits, "copy")
        if validate is not None:
            validate(restored)
        _check(track)
        _save(track, restored.edits, "copy", directory)
        return restored


def change_section(
    track: Track,
    expected: LoadedEdits | None,
    duration: float,
    start: float,
    end: float,
    name: str | None,
    *,
    directory: Path | None = None,
    validate: Callable[[SongEdits], None] | None = None,
) -> None:
    """Replace one interval, without overwriting newer edits or neighbouring intervals."""
    if name is not None and (not isinstance(name, str) or name not in SECTION_NAMES):
        raise ValueError(f"Unknown song section: {name!r}")
    replacement = () if name is None else (Section(start, end, name),)
    replace_sections(track, expected, duration, start, end, replacement, directory=directory, validate=validate)


def replace_sections(
    track: Track,
    expected: LoadedEdits | None,
    duration: float,
    start: float,
    end: float,
    replacement: tuple[Section, ...],
    *,
    directory: Path | None = None,
    validate: Callable[[SongEdits], None] | None = None,
    labels: tuple[SectionLabel, ...] | None = None,
) -> None:
    """Atomically replace edits in a span while preserving everything outside it."""
    _validate(SongEdits(duration, (Section(start, end, "intro"),)))
    _validate(SongEdits(duration, replacement))
    if any(section.start < start or section.end > end for section in replacement):
        raise ValueError("Replacement sections must stay inside the selected span")
    with _guard(track, directory):
        _check(track)
        current = _load(track, directory)
        if current != expected:
            raise ValueError("Song sections changed since opening. Reopen the song and try again.")
        if current is not None and abs(current.edits.duration - duration) > 0.1:
            raise ValueError("Song edit duration does not match the current analysis")
        previous = current.edits.sections if current else ()
        pieces = []
        for section in previous:
            if section.end <= start or section.start >= end:
                pieces.append(section)
                continue
            if section.start < start:
                pieces.append(Section(section.start, start, section.name))
            if section.end > end:
                pieces.append(Section(end, section.end, section.name))
        pieces.extend(replacement)
        updated = SongEdits(duration, tuple(sorted(pieces, key=lambda section: section.start)),
                            labels if labels is not None else current.edits.labels if current else ())
        _validate(updated)
        if validate is not None:
            validate(updated)
        _check(track)
        _save(track, updated, current.scope if current else "shared", directory)


def plan_signature(analysis: Analysis) -> str:
    """The manual form and its measured inputs, for plans and timecode shows."""
    digest = hashlib.sha256()
    values = (
        "manual-measurements-2",
        analysis.form,
        analysis.form_facts,
        analysis.genre,
        analysis.genre_source,
        analysis.genre_facts,
        [asdict(p) for p in analysis.phrases],
    )
    digest.update(repr(values).encode())
    for notes in analysis.synth_notes or ():
        array = np.asarray(notes)
        digest.update(repr((array.dtype.str, array.shape)).encode())
        digest.update(array.tobytes())
    return digest.hexdigest()[:16]


def apply(analysis: Analysis, edits: SongEdits, *, vocal=None) -> None:
    """Overlay manual intervals on the analysed phrases, keeping automatic phrases in the gaps."""
    from amadeus.audio.form import vocal_share
    from amadeus.audio.phrases import SpanMeasurements, instruments_in_span

    _validate(edits)
    if not edits.sections:
        return
    if abs(edits.duration - analysis.duration) > 0.1 or edits.sections[-1].end > analysis.duration:
        raise ValueError("Song edit duration does not match the current analysis")
    original_phrases = analysis.phrases
    phrases = original_phrases
    if not phrases:
        raise ValueError("Cannot apply song edits without analysed phrases")
    for left, right in zip(phrases, phrases[1:]):
        if abs(left.end - right.start) > 1e-6:
            raise ValueError("Cannot apply song edits to non-contiguous analysed phrases")

    # The engine uses the first and last phrase outside the analysed grid, too.
    first, last = phrases[0], phrases[-1]
    phrases = list(phrases)
    if first.start > 0 and edits.sections[0].start <= first.start:
        phrases[0] = replace(first, start=0.0)
    if last.end < analysis.duration and edits.sections[-1].end >= last.end:
        phrases[-1] = replace(phrases[-1], end=analysis.duration)

    boundaries = sorted({t for section in edits.sections for t in (section.start, section.end)})
    result = []
    measurer = None
    measured_fields = (
        "bars",
        "bpm",
        "loudness_pct",
        "loudness_slope_db",
        "low_pct",
        "mid_pct",
        "high_pct",
        "kick_ratio",
        "hat_density",
        "snare_density",
        "snare_trend",
        "brightness_trend",
        "ramp",
        "lead_density",
        "stutter",
        "lead_presence",
    )
    song_parts = {"intro", "verse", "prechorus", "chorus", "bridge", "instrumental", "drop", "outro"}
    for original, phrase in zip(original_phrases, phrases):
        cuts = [phrase.start, *(t for t in boundaries if phrase.start < t < phrase.end), phrase.end]
        for start, end in zip(cuts, cuts[1:]):
            continued = start > phrase.start
            piece = replace(phrase, index=len(result), start=start, end=end)
            if start != original.start or end != original.end:
                if measurer is None:
                    measurer = SpanMeasurements(analysis)
                measured = measurer.measure(start, end)
                for field in measured_fields:
                    setattr(piece, field, getattr(measured, field))
                if not measured.bpm:
                    piece.bpm = original.bpm
                if original.vocal >= 0:
                    if vocal is None:
                        raise ValueError("Cannot measure split vocal sections without vocal analysis")
                    piece.vocal = vocal_share(*vocal, start, end)
                if analysis.instruments is not None:
                    piece.instruments = instruments_in_span(analysis.instruments, start, end) or ""
            if continued:
                piece.drop_score = piece.lift = 0.0
                piece.pickup_beats, piece.pickup_kind, piece.pickup_start = 0, "", start
                piece.melody_change = False
            section = next((s for s in edits.sections if s.start <= start and end <= s.end), None)
            if section is not None:
                piece.manual_section = section.name
                piece.pickup_beats, piece.pickup_kind, piece.pickup_start = 0, "", start
                song_only = {"verse", "prechorus", "chorus", "bridge", "instrumental"}
                piece.part = (
                    section.name
                    if (section.name in song_parts and (analysis.form == "song" or section.name in song_only))
                    else ""
                )
                piece.drop_score = (
                    max(piece.drop_score, DROP_THRESHOLD)
                    if (section.name == "drop" and start == section.start)
                    else 0.0
                )
                if section.name != "chorus":
                    piece.lift = 0.0
            result.append(piece)
    analysis.phrases = result
    # where the user's sections begin and end, for the live timeline (two alike in a row stay two)
    analysis.section_edges = boundaries