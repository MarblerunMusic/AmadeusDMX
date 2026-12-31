"""Change one displayed section without modifying automatic analysis or other saved edits."""

from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, edits, song_preview

MIN_SECTION = 0.1
BOUNDARY_TOLERANCE = 1e-6


def _saved(value: object) -> edits.LoadedEdits | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"edits", "scope"} or value["scope"] not in ("shared", "copy"):
        raise ValueError("Invalid saved section snapshot.")
    data = value["edits"]
    if (not isinstance(data, dict) or set(data) not in ({"duration", "sections"}, {"duration", "sections", "labels"})
            or not isinstance(data["sections"], list)):
        raise ValueError("Invalid saved section snapshot.")
    sections = []
    for item in data["sections"]:
        if not isinstance(item, dict) or set(item) != {"start", "end", "name"}:
            raise ValueError("Invalid saved section snapshot.")
        sections.append(edits.Section(**item))
    labels = data.get("labels", [])
    if labels is None:
        labels = []
    if not isinstance(labels, list) or any(
        not isinstance(label, dict) or set(label) != {"start", "end", "text"} for label in labels
    ):
        raise ValueError("Invalid saved section snapshot.")
    result = edits.SongEdits(data["duration"], tuple(sections), tuple(edits.SectionLabel(**label) for label in labels))
    edits._validate(result)
    return edits.LoadedEdits(result, value["scope"])


def _context(path: str | Path, snapshot: dict, cache_dir: Path):
    original = Path(path)
    if not isinstance(snapshot, dict) or set(snapshot) != {"content", "location", "duration", "saved"}:
        raise ValueError("Invalid song snapshot.")
    if not edits._number(snapshot["duration"]) or snapshot["duration"] <= 0:
        raise ValueError("Invalid song duration.")
    track = edits.identify(original)
    if (track.content, track.location) != (snapshot["content"], snapshot["location"]):
        raise ValueError("Song changed since it was opened. Reopen it and try again.")
    saved = _saved(snapshot["saved"])
    return original, track, saved, snapshot["duration"], analysis.readable_audio(original, cache_dir)


def _selection(selected: dict) -> None:
    if not isinstance(selected, dict) or set(selected) not in (
        {"start", "end", "name", "manual"}, {"start", "end", "name", "manual", "label"},
    ):
        raise ValueError("Invalid selected section.")
    selected.setdefault("label", None)
    if (not isinstance(selected["manual"], bool) or not isinstance(selected["name"], str)
            or selected["label"] is not None and not isinstance(selected["label"], str)
            or not edits._number(selected["start"]) or not edits._number(selected["end"])
            or selected["start"] >= selected["end"]):
        raise ValueError("Invalid selected section.")


def _validator(original, source, cache_dir, saved, duration, selected, following=None):
    def validate(candidate: edits.SongEdits) -> None:
        current = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
        if current is None or abs(current.duration - duration) > 1e-6:
            raise ValueError("Song analysis changed. Reopen the song and try again.")
        rows = song_preview.section_rows(current, saved)
        if selected not in rows:
            raise ValueError("The selected section changed. Reopen the song and try again.")
        if following is not None:
            i = rows.index(selected)
            if i + 1 >= len(rows) or rows[i + 1] != following:
                raise ValueError("The following section changed. Reopen the song and try again.")
        new = edits.LoadedEdits(candidate, saved.scope if saved else "shared")
        if song_preview.prepared_form(source, original, cache_dir, saved=new, use_saved=True) is None:
            raise ValueError("The analysis cache disappeared. Prepare the song again.")

    return validate


def change(path: str | Path, snapshot: dict, selected: dict, name: str | None,
           cache_dir: Path = paths.CACHE) -> None:
    _selection(selected)
    if name is None and not selected["manual"]:
        raise ValueError("This section is already automatic.")
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    start = max(0.0, selected["start"])
    end = min(duration, selected["end"])
    validate = _validator(original, source, cache_dir, saved, duration, selected)
    edits.change_section(track, saved, duration, start, end, name, validate=validate)


def boundary(path: str | Path, snapshot: dict, selected: dict, action: str, position: float | None,
             following: dict | None, cache_dir: Path = paths.CACHE) -> None:
    _selection(selected)
    if action not in ("split", "move", "merge"):
        raise ValueError("Unknown section operation.")
    if selected["name"] not in edits.SECTION_NAMES:
        raise ValueError("Choose a section type before changing its boundaries.")
    if action != "merge" and not edits._number(position):
        raise ValueError("The playhead position is invalid.")
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    start, end = max(0.0, selected["start"]), min(duration, selected["end"])
    if action == "split":
        if following is not None:
            raise ValueError("A split uses only the selected section.")
        if position - start < MIN_SECTION or end - position < MIN_SECTION:
            raise ValueError("Place the playhead inside the section, at least 0.1 seconds from each end.")
        replacement = (edits.Section(start, position, selected["name"]),
                       edits.Section(position, end, selected["name"]))
    else:
        _selection(following)
        if action == "move" and following["name"] not in edits.SECTION_NAMES:
            raise ValueError("Choose a type for the next section before moving its boundary.")
        if abs(end - max(0.0, following["start"])) > BOUNDARY_TOLERANCE:
            raise ValueError("The next section is not adjacent.")
        old_boundary = end
        end = min(duration, following["end"])
        if action == "merge":
            replacement = (edits.Section(start, end, selected["name"]),)
        else:
            if position - start < MIN_SECTION or end - position < MIN_SECTION:
                raise ValueError("Place the playhead at least 0.1 seconds inside each neighbouring section.")
            if abs(position - old_boundary) <= BOUNDARY_TOLERANCE:
                raise ValueError("The boundary is already at the playhead.")
            replacement = (edits.Section(start, position, selected["name"]),
                           edits.Section(position, end, following["name"]))
    validate = _validator(original, source, cache_dir, saved, duration, selected, following)
    edits.replace_sections(track, saved, duration, start, end, replacement, validate=validate)


def replace(path: str | Path, snapshot: dict, expected_rows: list, sections: list,
            cache_dir: Path = paths.CACHE, *, labels: list | None = None) -> dict:
    """Replace the editor's complete sparse form, checking both the saved and displayed snapshots."""
    if not isinstance(expected_rows, list) or not isinstance(sections, list):
        raise ValueError("Invalid section edit request.")
    for row in expected_rows:
        _selection(row)
    if any(not isinstance(s, dict) or set(s) != {"start", "end", "name"} for s in sections):
        raise ValueError("Invalid replacement sections.")
    if labels is not None and (not isinstance(labels, list) or any(
        not isinstance(label, dict) or set(label) != {"start", "end", "text"} for label in labels
    )):
        raise ValueError("Invalid custom section names.")
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    replacement = tuple(edits.Section(**s) for s in sections)
    result = {}

    def validate(candidate: edits.SongEdits) -> None:
        current = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
        if current is None or abs(current.duration - duration) > BOUNDARY_TOLERANCE:
            raise ValueError("Song analysis changed. Reopen the song and try again.")
        if song_preview.section_rows(current, saved) != expected_rows:
            raise ValueError("Song analysis changed. Reopen the song and try again.")
        new = edits.LoadedEdits(candidate, saved.scope if saved else "shared")
        updated = song_preview.prepared_form(source, original, cache_dir, saved=new, use_saved=True)
        if updated is None:
            raise ValueError("The analysis cache disappeared. Prepare the song again.")
        result["sections"] = song_preview.section_rows(updated, new)
        result["saved"] = {
            "scope": new.scope,
            "edits": {"duration": duration,
                      "sections": [{"start": s.start, "end": s.end, "name": s.name} for s in candidate.sections],
                      "labels": [{"start": label.start, "end": label.end, "text": label.text}
                                 for label in candidate.labels]},
        }

    new_labels = None if labels is None else tuple(edits.SectionLabel(**label) for label in labels)
    edits.replace_sections(track, saved, duration, 0.0, duration, replacement, validate=validate, labels=new_labels)
    return result


def _edit_data(value: edits.SongEdits) -> dict:
    return {"duration": value.duration, "sections": [asdict(section) for section in value.sections],
            "labels": [asdict(label) for label in value.labels]}


def _scope_preview(original, source, cache_dir, saved, target, duration, expected_rows) -> dict:
    if not isinstance(expected_rows, list):
        raise ValueError("Invalid section edit request.")
    for row in expected_rows:
        _selection(row)
    current = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
    if current is None or abs(current.duration - duration) > BOUNDARY_TOLERANCE:
        raise ValueError("Song analysis changed. Reopen the song and try again.")
    if song_preview.section_rows(current, saved) != expected_rows:
        raise ValueError("Song analysis changed. Reopen the song and try again.")
    updated = song_preview.prepared_form(source, original, cache_dir, saved=target, use_saved=True)
    if updated is None or abs(updated.duration - duration) > BOUNDARY_TOLERANCE:
        raise ValueError("The analysis cache disappeared or changed. Prepare the song again.")
    return {
        "sections": song_preview.section_rows(updated, target),
        "saved": None if target is None else {
            "scope": target.scope,
            "edits": _edit_data(target.edits),
        },
    }


def change_scope(path: str | Path, snapshot: dict, expected_rows: list, scope: str,
                 cache_dir: Path = paths.CACHE) -> dict:
    """Switch sharing only if the saved edits and displayed form are still current."""
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    result = {}

    def validate(target: edits.LoadedEdits | None) -> None:
        result.update(_scope_preview(original, source, cache_dir, saved, target, duration, expected_rows))
        if scope == "copy" and result["sections"] != expected_rows:
            raise ValueError("The displayed form changed. Reopen the song and try again.")

    def on_fork(shared: edits.Track, fork: edits.Track) -> None:
        from amadeus.audio import genre, special_moments
        from amadeus.show import saved
        from amadeus.timecode import tape

        genre.copy_choice(shared, fork)
        saved.copy_for_fork(shared, fork)
        tape.copy_shows(shared.song_id, fork.song_id)
        special_moments.copy_for_fork(shared, fork)

    def on_untagged_copy(track: edits.Track) -> None:
        from amadeus.audio import special_moments
        from amadeus.show import saved

        saved.copy_for_location(track)
        special_moments.copy_for_location(track)

    edits.change_scope(track, saved, duration, scope, validate=validate, on_fork=on_fork,
                       on_untagged_copy=on_untagged_copy)
    result["content"] = edits.identify(original).content  # (changes when the file's ID was rewritten)
    from amadeus.audio import special_moments

    current_track = edits.identify(original)
    loaded, revision = special_moments.load(
        current_track, duration, result["sections"], scope=scope,
    )
    result["moments"] = special_moments.as_data(loaded)
    result["moment_revision"] = revision
    return result


def recovery_candidates(path: str | Path, snapshot: dict, cache_dir: Path = paths.CACHE) -> dict:
    """List saved independent edits for byte-identical copies, without changing either file."""
    _, track, saved, _, _ = _context(path, snapshot, cache_dir)
    candidates, unreadable = edits.recovery_candidates(track, saved)
    from amadeus.show import saved as lighting

    rows = []
    for candidate in candidates:
        revisions, error = {}, None
        if not track.song_id:
            try:
                originals = lighting.location_shows(track, candidate.location)
                revisions = {rig: show.revision for rig, show in originals.items()}
            except (OSError, ValueError) as exc:
                error = str(exc)
        rows.append({"location": candidate.location, "edits": _edit_data(candidate.edits),
                     "lighting_revisions": revisions, "lighting_error": error})
    return {"candidates": rows, "unreadable": unreadable}


def recover_copy(path: str | Path, snapshot: dict, expected_rows: list, candidate: dict,
                 cache_dir: Path = paths.CACHE) -> dict:
    """Restore a chosen snapshot after checking the song, source edits and displayed form."""
    if not isinstance(candidate, dict) or set(candidate) not in (
        {"location", "edits"}, {"location", "edits", "lighting_revisions", "lighting_error"}
    ):
        raise ValueError("Invalid recovery selection.")
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    selected = _saved({"scope": "copy", "edits": candidate["edits"]})
    assert selected is not None
    choice = edits.RecoveryCandidate(candidate["location"], selected.edits)
    result = {}

    def validate(target: edits.LoadedEdits) -> None:
        result.update(_scope_preview(original, source, cache_dir, saved, target, duration, expected_rows))

    edits.recover_copy(track, saved, choice, duration, validate=validate)
    from amadeus.audio import special_moments

    special_moments.recover_location(track, candidate["location"])
    current_track = edits.identify(original)
    loaded, revision = special_moments.load(
        current_track, duration, result["sections"], scope="copy",
    )
    result["moments"] = special_moments.as_data(loaded)
    result["moment_revision"] = revision
    return result


def reanalyse(path: str | Path, snapshot: dict, selected: list, cache_dir: Path = paths.CACHE, *,
              expected_rows: list | None = None, sections: list | None = None,
              labels: list | None = None) -> list[str]:
    """Analyse only each selected audio span, without altering the song's analysis cache."""
    if not isinstance(selected, list) or not selected:
        raise ValueError("Select sections to analyse.")
    for row in selected:
        _selection(row)
    original, track, saved, duration, source = _context(path, snapshot, cache_dir)
    if edits.load(track) != saved:
        raise ValueError("Song sections changed since opening. Reopen the song and try again.")
    current = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
    if current is None or abs(current.duration - duration) > BOUNDARY_TOLERANCE:
        raise ValueError("Song analysis changed. Reopen the song and try again.")
    rows = song_preview.section_rows(current, saved)
    if expected_rows is not None:
        if not isinstance(expected_rows, list):
            raise ValueError("Invalid section edit request.")
        for row in expected_rows:
            _selection(row)
        if rows != expected_rows:
            raise ValueError("Song analysis changed. Reopen the song and try again.")
        draft = _saved({"scope": saved.scope if saved else "shared",
                        "edits": {"duration": duration, "sections": sections, "labels": labels}})
        current = song_preview.prepared_form(source, original, cache_dir, saved=draft, use_saved=True)
        if current is None:
            raise ValueError("The analysis cache disappeared. Prepare the song again.")
        rows = song_preview.section_rows(current, draft)
    def identity(row):
        return row["start"], row["end"], row["manual"], row["label"]

    def matches(selected_row, row):
        if expected_rows is None:
            return selected_row == row
        return (identity(selected_row) == identity(row)
                and (not selected_row["manual"] or selected_row["name"] == row["name"]))

    if (len({identity(s) for s in selected}) != len(selected)
            or any(not any(matches(s, row) for row in rows) for s in selected)):
        raise ValueError("The selected sections changed. Reopen the song and try again.")
    names = []
    with tempfile.TemporaryDirectory(prefix="amadeus-section-") as directory, sf.SoundFile(source) as audio:
        root = Path(directory)
        for i, section in enumerate(selected):
            start = max(0, round(section["start"] * audio.samplerate))
            end = min(len(audio), round(section["end"] * audio.samplerate))
            if end <= start:
                raise ValueError("The selected section contains no audio.")
            segment = root / f"section-{i}.wav"
            audio.seek(start)
            with sf.SoundFile(segment, mode="w", samplerate=audio.samplerate,
                              channels=audio.channels, subtype="FLOAT") as output:
                remaining = end - start
                while remaining:
                    chunk = audio.read(min(65536, remaining), dtype="float32", always_2d=True)
                    if not len(chunk):
                        raise OSError("The song changed while analysing the section.")
                    output.write(chunk)
                    remaining -= len(chunk)
            measured = analysis.analyze(segment, cache_dir=root, verbose=False, cache_only=True)
            measured = analysis._finish(measured, segment, segment, root, False, None,
                                        offline_preview=True, saved_edits=None, use_saved_edits=True)
            lengths: dict[str, float] = {}
            for row in song_preview.section_rows(measured):
                if row["name"] in edits.SECTION_NAMES:
                    lengths[row["name"]] = lengths.get(row["name"], 0) + row["end"] - row["start"]
            if not lengths:
                raise ValueError("The selected audio could not be classified as a section.")
            names.append(max(lengths, key=lengths.get))
    if edits.load(track) != saved:
        raise ValueError("Song sections changed during analysis. Reopen the song and try again.")
    return names


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    request = json.load(sys.stdin)
    if not isinstance(request, dict):
        raise ValueError("Invalid section change request.")
    result = {"ok": True}
    with contextlib.redirect_stdout(sys.stderr):
        if set(request) == {"snapshot", "selected", "name"}:
            change(sys.argv[1], request["snapshot"], request["selected"], request["name"])
        elif set(request) == {"snapshot", "selected", "action", "position", "following"}:
            boundary(sys.argv[1], request["snapshot"], request["selected"], request["action"],
                     request["position"], request["following"])
        elif set(request) == {"snapshot", "expected_rows", "sections"}:
            result.update(replace(sys.argv[1], request["snapshot"], request["expected_rows"], request["sections"]))
        elif set(request) == {"snapshot", "expected_rows", "sections", "labels"}:
            result.update(replace(sys.argv[1], request["snapshot"], request["expected_rows"], request["sections"],
                                  labels=request["labels"]))
        elif set(request) == {"snapshot", "expected_rows", "scope"}:
            result.update(change_scope(sys.argv[1], request["snapshot"], request["expected_rows"], request["scope"]))
        elif set(request) == {"snapshot", "recovery"} and request["recovery"] == "list":
            result.update(recovery_candidates(sys.argv[1], request["snapshot"]))
        elif set(request) == {"snapshot", "expected_rows", "candidate"}:
            result.update(recover_copy(sys.argv[1], request["snapshot"],
                                       request["expected_rows"], request["candidate"]))
        elif set(request) == {"snapshot", "selected", "analyse"} and request["analyse"] is True:
            result["names"] = reanalyse(sys.argv[1], request["snapshot"], request["selected"])
        elif (set(request) == {"snapshot", "selected", "analyse", "expected_rows", "sections", "labels"}
              and request["analyse"] is True):
            result["names"] = reanalyse(sys.argv[1], request["snapshot"], request["selected"],
                                        expected_rows=request["expected_rows"], sections=request["sections"],
                                        labels=request["labels"])
        else:
            raise ValueError("Invalid section change request.")
    json.dump(result, sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
