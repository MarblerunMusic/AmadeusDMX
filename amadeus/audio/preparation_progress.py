"""Progress messages for the offline preparation workers."""

from __future__ import annotations

import math


def report(stage: str, fraction: float | None = None) -> None:
    if fraction is not None and (not math.isfinite(fraction) or not 0 <= fraction <= 1):
        raise ValueError("Invalid preparation progress")
    percent = "-" if fraction is None else str(round(fraction * 100))
    print(f"AMADEUS_PREPARATION {stage} {percent}", flush=True)
