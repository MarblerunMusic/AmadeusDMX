"""Rig-specific movement settings and leadership for assigned mover roles."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

log = logging.getLogger(__name__)

ROLES = ("primary_mover", "secondary_mover", "tertiary_mover")
STYLES = ("auto", "follow", "mirror", "opposite", "complement", "independent")
DEFAULTS = {
    "primary_mover": (1.0, 1.0, 0.0),
    "secondary_mover": (0.75, 1.0, 0.5),
    "tertiary_mover": (0.5, 0.75, 1.0),
}


@dataclass(frozen=True)
class Settings:
    range: float
    speed: float
    phase: float
    style: str = "auto"


def settings(rig: dict) -> dict[str, Settings]:
    """Read settings shared by each role on this rig. Missing settings use the role's defaults."""
    raw = rig.get("mover_roles", {})
    if not isinstance(raw, dict):
        log.warning("Invalid mover role settings: expected an object")
        raw = {}
    out = {}
    for role, defaults in DEFAULTS.items():
        value = raw.get(role, {})
        if not isinstance(value, dict):
            log.warning("Invalid settings for %s: expected an object", role)
            value = {}
        numbers = []
        for key, default, lo, hi in zip(
            ("range", "speed", "phase"), defaults, (0.25, 0.25, 0.0), (1.5, 2.0, 8.0), strict=True
        ):
            n = value.get(key, default)
            if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or not lo <= n <= hi:
                log.warning("Invalid %s for %s; using the default", key, role)
                n = default
            numbers.append(float(n))
        style = value.get("style", "auto")
        if style not in STYLES:
            log.warning("Invalid movement style for %s; using automatic", role)
            style = "auto"
        out[role] = Settings(*numbers, style)
    return out


def leader(roles: set[str], configured: dict[str, Settings], phrase: int) -> str | None:
    """The main role normally leads; automatic secondary movers lead an occasional phrase."""
    present = [role for role in ROLES if role in roles]
    if not present:
        return None
    if (
        "primary_mover" in roles
        and "secondary_mover" in roles
        and configured["secondary_mover"].style == "auto"
        and phrase % 8 == 7
    ):
        return "secondary_mover"
    return present[0]


def style(config: Settings, phrase: int) -> str:
    if config.style != "auto":
        return config.style
    return ("follow", "mirror", "opposite", "complement")[(phrase // 2) % 4]
