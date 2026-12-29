"""Read-only cache status for the song browser. This never decodes, analyses, separates or contacts a service."""

from __future__ import annotations

import json
import os
import sys
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, stems


class _AnalysisCacheFiles:
    def __init__(self, directory: Path):
        self.directory = directory
        self.names: set[str] | None = None

    def _list(self) -> set[str]:
        if self.names is None:
            try:
                self.names = {os.path.normcase(path.name) for path in self.directory.iterdir()
                              if path.name.endswith(".analysis.json")}
            except FileNotFoundError:
                self.names = set()
        return self.names

    def has_previous(self, source: Path) -> bool:
        if not self._list():
            return False
        return any(os.path.normcase(meta.name) in self.names and meta.is_file() and npz.is_file()
                   for npz, meta in analysis.previous_cache_paths(source, self.directory))

    def has_changed(self, source: Path) -> bool:
        """Was this path analysed when its file was different?"""
        wanted = os.path.normcase(str(source))
        for name in self._list():
            if name.removesuffix(".analysis.json").rpartition(".")[0] != os.path.normcase(source.stem):
                continue
            try:
                info = json.loads((self.directory / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (isinstance(info, dict) and os.path.normcase(str(info.get("path"))) == wanted
                    and (self.directory / f"{name.removesuffix('.analysis.json')}.analysis.npz").is_file()):
                return True
        return False


def status(path: str | Path, listing: _AnalysisCacheFiles | None = None) -> dict[str, str]:
    path = Path(path)
    try:
        with path.open("rb") as file:  # a locked or protected file must not look merely unprepared
            file.read(1)
    except PermissionError as error:
        return {"analysis": "unreadable", "stems": "unreadable", "error": str(error)}
    except OSError as error:
        return {"analysis": "error", "stems": "error", "error": str(error)}
    try:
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
    changed = False
    listing = listing or _AnalysisCacheFiles(paths.CACHE)
    try:
        has_npz, has_meta = npz.is_file(), meta.is_file()
        if has_npz and has_meta:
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
        elif has_npz or has_meta:
            analysed = "incomplete"
        elif listing.has_previous(source):
            analysed = "stale"
        elif listing.has_changed(source):
            analysed, changed = "stale", True
        else:
            analysed = "missing"
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as error:
        analysed = "error"
        errors.append(f"Analysis: {error}")
    try:
        if stems.cache_complete(source):
            split = "cached"
        else:
            folder = stems._dir(source)
            if not folder.is_dir():
                split = "missing"
            else:
                partial = [folder / f"{name}{suffix}" for name in stems.NAMES for suffix in (".npy", ".part.npy")]
                partial.append(folder / "notes.npz")
                split = "incomplete" if any(path.is_file() for path in partial) else "missing"
        if split == "missing" and changed and stems.STEMS_DIR.is_dir() and any(
            old.name.rpartition(".")[0] == source.stem for old in stems.STEMS_DIR.iterdir()
        ):
            split = "stale"
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as error:
        split = "error"
        errors.append(f"Stems: {error}")
    return {"analysis": analysed, "stems": split, **({"error": "; ".join(errors)} if errors else {})}


def main() -> None:
    requested = json.load(sys.stdin)
    if not isinstance(requested, list) or not all(isinstance(p, str) for p in requested):
        raise ValueError("Expected a list of song paths")
    listing = _AnalysisCacheFiles(paths.CACHE)
    json.dump([{"path": path, **status(path, listing)} for path in requested], sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
