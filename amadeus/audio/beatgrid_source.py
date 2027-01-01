"""Choose the DJ library used for waveform and lighting beatgrids."""

import json
from pathlib import Path

from amadeus import paths
from amadeus.audio import vdj_grid


def selected() -> str:
    try:
        settings = json.loads((paths.CONFIG / "beatgrid.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "virtualdj"
    if not isinstance(settings, dict) or settings.get("lighting") not in ("virtualdj", "amadeus"):
        raise ValueError("Invalid beatgrid setting")
    source = settings.get("source", "virtualdj")
    if source not in ("virtualdj", "mixxx", "djay"):
        raise ValueError("Invalid beatgrid source")
    return source


def find(source: Path, duration: float) -> vdj_grid.Result:
    try:
        choice = selected()
    except (OSError, ValueError) as exc:
        print(f"Beatgrid setting: {exc}", flush=True)
        return vdj_grid.Result("error")
    if choice == "mixxx":
        from amadeus.audio import mixxx_grid

        return mixxx_grid.find(source, duration)
    if choice == "djay":
        return vdj_grid.Result("djay")
    return vdj_grid.find(source, duration)
