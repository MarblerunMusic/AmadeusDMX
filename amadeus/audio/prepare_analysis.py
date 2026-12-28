"""Prepare one track's automatic audio cache without genre detection or show generation."""

from __future__ import annotations

import sys

from amadeus import paths, system
from amadeus.audio.analysis import analyze
from amadeus.audio.preparation_progress import report


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    system.lower_priority()
    analyze(sys.argv[1], paths.CACHE, verbose=False, cache_only=True, progress=report)


if __name__ == "__main__":
    main()
