"""Read-only cache status for the song browser. This never decodes, analyses, separates or contacts a service."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from amadeus import paths
from amadeus.audio import analysis, edits, stems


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


class _Shows:
    """Which songs have a regular and a timecode show for this set and rig."""

    def __init__(self, selection: dict):
        from amadeus.rig import store
        from amadeus.rig.loader import load_rig
        from amadeus.show import saved

        self.rig = self.rig_id = self.keys = None
        self.has_timecode = False
        try:
            chosen = store.current(selection["rig"], selection["set"])
            self.rig = load_rig(chosen)
            self.rig_id = saved.rig_identifier(chosen)
            self.keys = saved.keys(self.rig_id)
            from amadeus.timecode import tape

            self.has_timecode = tape.DIR.is_dir() and any(tape.DIR.glob(f"*.{tape.rig_id(self.rig)}*.timecode.json"))
        except (Exception, SystemExit) as error:  # noqa: BLE001 - the other columns still work
            print(f"Shows: {error}", file=sys.stderr)

    def status(self, path: str) -> dict[str, str]:
        from amadeus.show import saved
        from amadeus.timecode import tape

        show = timecode = "missing"
        track = None
        try:
            if self.keys is None:
                show = "error"
            elif self.keys:  # (hashing the song is only worth it once this rig has a show at all)
                track = edits.identify(Path(path))
                song_edits = edits.load(track)
                scope = "copy" if track.parent or song_edits is not None and song_edits.scope == "copy" else "shared"
                if saved.key(track, self.rig_id, scope)[:2] in self.keys:
                    show = "saved" if saved.load(track, self.rig_id, scope) is not None else "missing"
        except (OSError, ValueError):
            show = "error"
        try:
            if self.rig is None:
                timecode = "error"
            elif self.has_timecode and Path(path).is_file():
                track = track or edits.identify(Path(path))
                candidates = [tape.path_for(path, self.rig, by, identity=track) for by in ("", "astra")]
                present = [file for file in candidates if file.is_file()]
                if present:
                    timecode = "saved" if any(tape.load(file) is not None for file in present) else "error"
        except (OSError, ValueError):
            timecode = "error"
        return {"show": show, "timecode": timecode}


def main() -> None:
    requested = json.load(sys.stdin)
    selection = None
    stream = False
    if isinstance(requested, dict):
        stream = requested.get("stream") is True
        selection, requested = requested.get("selection"), requested.get("paths")
    if not isinstance(requested, list) or not all(isinstance(p, str) for p in requested):
        raise ValueError("Expected a list of song paths")
    listing = _AnalysisCacheFiles(paths.CACHE)
    output = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        shows = _Shows(selection) if selection else None
        results = []
        for path in requested:
            result = {"path": path, **status(path, listing), **(shows.status(path) if shows else {})}
            if stream:
                print(json.dumps(result, ensure_ascii=False), file=output, flush=True)
            else:
                results.append(result)
    if not stream:
        json.dump(results, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
