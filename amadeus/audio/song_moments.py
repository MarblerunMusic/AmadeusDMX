"""Read and save special moments for the Windows song-preview worker."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from amadeus import paths
from amadeus.audio import analysis, edits, song_preview, special_moments


def _context(path: str | Path, snapshot: object, cache_dir: Path):
    original = Path(path)
    if not isinstance(snapshot, dict) or set(snapshot) != {"content", "location", "duration", "saved"}:
        raise ValueError("Invalid song snapshot.")
    if not edits._number(snapshot["duration"]) or snapshot["duration"] <= 0:
        raise ValueError("Invalid song duration.")
    track = edits.identify(original)
    if (track.content, track.location) != (snapshot["content"], snapshot["location"]):
        raise ValueError("Song changed since it was opened. Reopen it and try again.")
    saved = edits.load(track)
    expected_scope = "copy" if saved is not None and saved.scope == "copy" or track.parent else "shared"
    saved_snapshot = snapshot["saved"]
    actual_scope = saved_snapshot.get("scope") if isinstance(saved_snapshot, dict) else None
    if actual_scope != expected_scope and not (saved_snapshot is None and saved is None):
        raise ValueError("Song sharing changed since it was opened. Reopen the song and try again.")
    source = analysis.readable_audio(original, cache_dir)
    prepared = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
    if prepared is None or abs(prepared.duration - snapshot["duration"]) > 0.1:
        raise ValueError("The prepared song analysis is missing or has changed.")
    sections = song_preview.section_rows(prepared, saved)
    return original, track, saved, expected_scope, sections, prepared.duration


def preview(path: str | Path, snapshot: object, *, cache_dir: Path = paths.CACHE) -> dict:
    _, track, _, scope, sections, duration = _context(path, snapshot, cache_dir)
    moments, revision = special_moments.load(track, duration, sections, scope=scope)
    return {"moments": special_moments.as_data(moments), "moment_revision": revision}


def replace(
    path: str | Path, snapshot: object, expected_revision: str, values: object, *,
    cache_dir: Path = paths.CACHE,
) -> dict:
    _, track, saved, scope, sections, duration = _context(path, snapshot, cache_dir)
    moments, revision = special_moments.save(
        track, expected_revision, values, duration, sections, scope=scope,
        expected_form=saved, check_form=True,
    )
    return {"moments": special_moments.as_data(moments), "moment_revision": revision}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    request = json.load(sys.stdin)
    if not isinstance(request, dict):
        raise ValueError("Invalid special-moment request.")
    with contextlib.redirect_stdout(sys.stderr):
        if set(request) == {"snapshot"}:
            result = preview(sys.argv[1], request["snapshot"])
        elif set(request) == {"snapshot", "revision", "moments"}:
            result = replace(sys.argv[1], request["snapshot"], request["revision"], request["moments"])
        else:
            raise ValueError("Invalid special-moment request.")
    json.dump({"ok": True, **result}, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
