"""Read-only cache status for the song browser. This never decodes, analyses, separates or contacts a service."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, stems


def status(path: str | Path) -> dict[str, str]:
    path = Path(path)
    try:
        path.stat()
        try:
            sf.info(str(path))
            source = path
        except RuntimeError:
            source = analysis.decoded_cache_path(path, paths.CACHE)
            if not source.is_file() or source.stat().st_size <= 44:
                return {"analysis": "missing", "stems": "missing"}
            sf.info(str(source))

        npz, meta = analysis.cache_paths(source, paths.CACHE)
    except (OSError, ValueError, RuntimeError) as error:
        return {"analysis": "error", "stems": "error", "error": str(error)}

    errors = []
    try:
        if npz.is_file() and meta.is_file():
            with meta.open(encoding="utf-8") as file:
                info = json.load(file)
            if (not isinstance(info, dict) or not isinstance(info.get("phrases"), list)
                    or not {"path", "duration", "sr", "fps", "bpm"}.issubset(info)):
                raise ValueError("Invalid analysis cache metadata")
            with np.load(npz, allow_pickle=False) as data:
                required = {"rms", "beats", "downbeats", "lead_pitch", "lead_pc", "lead_tonal",
                            "stutter_gate", "stutter_strength", "roll", "pauses"}
                required |= {f"band_{name}" for name in analysis.BANDS}
                required |= {f"on_{name}_{suffix}" for name in ("kick", "snare", "hat", "accent", "lead")
                             for suffix in ("t", "s")}
                if not required.issubset(data.files):
                    raise ValueError("Incomplete analysis cache")
            analysed = "cached"
        else:
            analysed = "missing"
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as error:
        analysed = "error"
        errors.append(f"Analysis: {error}")
    try:
        split = "cached" if stems.cache_complete(source) else "missing"
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as error:
        split = "error"
        errors.append(f"Stems: {error}")
    return {"analysis": analysed, "stems": split, **({"error": "; ".join(errors)} if errors else {})}


def main() -> None:
    requested = json.load(sys.stdin)
    if not isinstance(requested, list) or not all(isinstance(p, str) for p in requested):
        raise ValueError("Expected a list of song paths")
    json.dump([{"path": path, **status(path)} for path in requested], sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
