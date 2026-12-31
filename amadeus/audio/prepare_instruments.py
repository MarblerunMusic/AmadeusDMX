"""Prepare separated instruments without generating a show or downloading models."""

from __future__ import annotations

import sys

from amadeus import paths, system
from amadeus.audio import song_identity, stems
from amadeus.audio.analysis import analyze, cache_paths, readable_audio
from amadeus.audio.preparation_progress import report


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    system.lower_priority()
    if song_identity.tag_for_preparation(sys.argv[1]) is None:
        report("untagged")
    report("instruments_loading")
    source = readable_audio(sys.argv[1], paths.CACHE)
    try:
        prepared = stems.prepare(source, offline=True, progress=report)
    except stems.OfflineModelUnavailable as error:
        raise SystemExit(str(error)) from None
    if prepared is None:
        raise SystemExit("Instrument analysis is not installed. Install it in Settings before preparing instruments.")
    if not stems.cache_complete(source):
        raise SystemExit("Instrument separation did not produce a complete cache.")
    if all(path.is_file() for path in cache_paths(source, paths.CACHE)):
        # drums in half time change the grid: made now, so the performance has nothing left to analyse
        analyze(sys.argv[1], paths.CACHE, verbose=False, cache_only=True)


if __name__ == "__main__":
    main()
