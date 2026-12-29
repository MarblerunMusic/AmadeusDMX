"""Estimate preparation storage without decoding, separating, or contacting a service."""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, preparation_status, stems


def estimate(path: str, listing: preparation_status._AnalysisCacheFiles) -> dict:
    source = Path(path)
    state = preparation_status.status(source, listing)
    result = {"path": path, "stem_bytes": None, "error": state.get("error")}
    if state["stems"] == "cached":
        result["stem_bytes"] = 0
        return result
    try:
        try:
            info = sf.info(str(source))
        except RuntimeError:
            decoded = analysis.decoded_cache_path(source, paths.CACHE)
            if not decoded.is_file() or decoded.stat().st_size <= 44:
                return result
            info = sf.info(str(decoded))
        if info.samplerate <= 0 or info.frames < 0:
            raise ValueError("Invalid audio duration")
        # Four mono float16 parts; notes, temporary files and decoded audio are additional.
        result["stem_bytes"] = math.ceil(info.frames / info.samplerate * stems.STEM_SR * len(stems.NAMES) * 2)
    except (OSError, ValueError, RuntimeError) as error:
        result["error"] = "; ".join(filter(None, (result["error"], str(error))))
    return result


def main() -> None:
    requested = json.load(sys.stdin)
    if not isinstance(requested, list) or not all(isinstance(p, str) for p in requested):
        raise ValueError("Expected a list of song paths")
    listing = preparation_status._AnalysisCacheFiles(paths.CACHE)
    files = [estimate(path, listing) for path in requested]
    try:
        try:
            paths.CACHE.stat()
            location = paths.CACHE
        except FileNotFoundError:
            if paths.CACHE.is_symlink():
                raise
            location = paths.DATA
        free, free_error = shutil.disk_usage(location).free, None
    except OSError as error:
        free, free_error = None, str(error)
    json.dump({"files": files, "free_bytes": free, "free_error": free_error}, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
