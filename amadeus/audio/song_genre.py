"""Read or change a song's genre override and estimate its automatic genre from cached data."""

from __future__ import annotations

import contextlib
import json
import sys
import zipfile
import zlib
from pathlib import Path

import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, edits, form, genre


def _legacy_key(path: Path) -> str:
    try:
        sf.info(str(path))
    except (RuntimeError, OSError):
        return analysis.decoded_cache_path(path, paths.CACHE).stem
    return path.stem


def _estimate(path: Path) -> tuple[str | None, str, str | None]:
    try:
        try:
            sf.info(str(path))
            source = path
        except (RuntimeError, OSError):
            source = analysis.decoded_cache_path(path, paths.CACHE)
            if not source.is_file() or source.stat().st_size <= 44:
                return None, "missing", None
            sf.info(str(source))
        npz, metadata = analysis.cache_paths(source, paths.CACHE)
        if not npz.is_file() and not metadata.is_file():
            return None, "missing", None
        if not npz.is_file() or not metadata.is_file():
            raise ValueError("The cached audio analysis is incomplete.")
        a = analysis._load(npz, metadata)
        a.path = str(source)
        analysis._with_notes(a, source, cache_only=True)
        song = form.facts(a, source, cache_only=True)
        call = genre.detect(a, ask_model=False, song=song, use_override=False, cache_only=True)
        return (call.genre, "detected", None) if call.genre else (None, "unknown", None)
    except (
        OSError,
        ValueError,
        RuntimeError,
        EOFError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
        zipfile.BadZipFile,
        zlib.error,
    ) as error:
        return None, "error", str(error) or "Invalid cached audio analysis."


def read(path: str | Path) -> dict:
    track = edits.identify(path)
    choice, source = genre.track_override_for(track, _legacy_key(track.path))
    estimate, estimate_state, estimate_error = _estimate(track.path)
    if edits.identify(track.path) != track:
        raise ValueError(f"Song changed while reading its genre: {track.path}")
    return {
        "content": track.content,
        "identity": edits.storage_content(track),
        "choice": choice,
        "source": source,
        "genres": list(genre.GENRES),
        "estimate": estimate,
        "estimate_state": estimate_state,
        "estimate_error": estimate_error,
    }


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
    output = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        if sys.argv[1] == "--batch":
            if not isinstance(request, list) or not all(isinstance(path, str) for path in request):
                raise ValueError("Expected a list of song paths")
            for path in request:
                try:
                    result = {"path": path, "snapshot": read(path), "error": None}
                except (OSError, ValueError, RuntimeError, EOFError, KeyError, IndexError, TypeError, OverflowError,
                        zipfile.BadZipFile, zlib.error) as error:
                    result = {"path": path, "snapshot": None, "error": str(error) or error.__class__.__name__}
                print(json.dumps(result, ensure_ascii=False, allow_nan=False), file=output, flush=True)
            return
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
