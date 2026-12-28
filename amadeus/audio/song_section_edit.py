"""Change one displayed section without modifying automatic analysis or other saved edits."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from amadeus import paths
from amadeus.audio import analysis, edits, song_preview


def _saved(value: object) -> edits.LoadedEdits | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"edits", "scope"} or value["scope"] not in ("shared", "copy"):
        raise ValueError("Invalid saved section snapshot.")
    data = value["edits"]
    if not isinstance(data, dict) or set(data) != {"duration", "sections"} or not isinstance(data["sections"], list):
        raise ValueError("Invalid saved section snapshot.")
    sections = []
    for item in data["sections"]:
        if not isinstance(item, dict) or set(item) != {"start", "end", "name"}:
            raise ValueError("Invalid saved section snapshot.")
        sections.append(edits.Section(**item))
    result = edits.SongEdits(data["duration"], tuple(sections))
    edits._validate(result)
    return edits.LoadedEdits(result, value["scope"])


def change(path: str | Path, snapshot: dict, selected: dict, name: str | None,
           cache_dir: Path = paths.CACHE) -> None:
    original = Path(path)
    if not isinstance(snapshot, dict) or set(snapshot) != {"content", "location", "duration", "saved"}:
        raise ValueError("Invalid song snapshot.")
    if not isinstance(selected, dict) or set(selected) != {"start", "end", "name", "manual"}:
        raise ValueError("Invalid selected section.")
    if not isinstance(selected["manual"], bool) or not isinstance(selected["name"], str):
        raise ValueError("Invalid selected section.")
    if name is None and not selected["manual"]:
        raise ValueError("This section is already automatic.")
    track = edits.identify(original)
    if (track.content, track.location) != (snapshot["content"], snapshot["location"]):
        raise ValueError("Song changed since it was opened. Reopen it and try again.")
    saved = _saved(snapshot["saved"])
    duration = snapshot["duration"]
    start = max(0.0, selected["start"])
    end = min(duration, selected["end"])
    source = analysis.readable_audio(original, cache_dir)

    def validate(candidate: edits.SongEdits) -> None:
        current = song_preview.prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
        if current is None or abs(current.duration - duration) > 1e-6:
            raise ValueError("Song analysis changed. Reopen the song and try again.")
        if selected not in song_preview.section_rows(current):
            raise ValueError("The selected section changed. Reopen the song and try again.")
        new = edits.LoadedEdits(candidate, saved.scope if saved else "shared")
        if song_preview.prepared_form(source, original, cache_dir, saved=new, use_saved=True) is None:
            raise ValueError("The analysis cache disappeared. Prepare the song again.")

    edits.change_section(track, saved, duration, start, end, name, validate=validate)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    request = json.load(sys.stdin)
    if not isinstance(request, dict) or set(request) != {"snapshot", "selected", "name"}:
        raise ValueError("Invalid section change request.")
    with contextlib.redirect_stdout(sys.stderr):
        change(sys.argv[1], request["snapshot"], request["selected"], request["name"])
    json.dump({"ok": True}, sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
