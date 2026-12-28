"""Read and change a song's existing genre override without running analysis."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, edits, genre


def _legacy_key(path: Path) -> str:
    try:
        sf.info(str(path))
    except (RuntimeError, OSError):
        return analysis.decoded_cache_path(path, paths.CACHE).stem
    return path.stem


def read(path: str | Path) -> dict:
    track = edits.identify(path)
    choice, source = genre.track_override(track.path, _legacy_key(track.path))
    if edits.identify(track.path) != track:
        raise ValueError(f"Song changed while reading its genre: {track.path}")
    return {"content": track.content, "choice": choice, "source": source, "genres": list(genre.GENRES)}


def change(path: str | Path, choice: str | None, expected: dict) -> dict:
    track = Path(path)
    genre.set_track_override(track, choice, expected=expected, legacy_key=_legacy_key(track))
    result = read(track)
    if result["content"] != expected["content"] or result["choice"] != choice:
        raise ValueError("The song or its genre changed while saving. Reopen the genre picker.")
    return result


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    request = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        if request == {"action": "read"}:
            result = read(sys.argv[1])
        elif (isinstance(request, dict) and set(request) == {"action", "choice", "expected"}
              and request["action"] == "change"):
            result = change(sys.argv[1], request["choice"], request["expected"])
        else:
            raise ValueError("Invalid genre request")
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
