"""Stage spotlight roles, separate from the dedicated DJ spots."""

from __future__ import annotations

import logging
import math

import numpy as np

from amadeus.rig import geometry

log = logging.getLogger(__name__)
ROLES = ("primary_spot", "secondary_spot", "tertiary_spot")
DEFAULTS = {
    "primary_spot": ((1.0, 0.9, 0.8), 0.7),
    "secondary_spot": ((1.0, 0.9, 0.8), 0.5),
    "tertiary_spot": ((1.0, 0.9, 0.8), 0.3),
}


def _number(value, low: float, high: float) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value) and low <= value <= high
    )


def parse_look(raw, default):
    if not isinstance(raw, dict):
        return None
    color, brightness = raw.get("color", default[0]), raw.get("brightness", default[1])
    if (
        not isinstance(color, (list, tuple)) or len(color) != 3
        or not all(_number(v, 0, 1) for v in color) or not _number(brightness, 0, 1)
    ):
        return None
    return tuple(float(v) for v in color), float(brightness)


class Spotlights:
    def __init__(self, rig: dict):
        self.rig = rig
        self.fixtures = {f["id"]: f for f in rig["fixtures"]}
        self.elements = {
            e["id"]: e for e in rig.get("elements", [])
            if e["kind"] in ("head", "par")
            and self.fixtures[e["fixture"]].get("lighting_role") in ROLES
            and not self.fixtures[e["fixture"]].get("dj_spot")
        }
        self.looks = {}
        self.targets = {}
        self.invalid = set()
        settings = rig.get("spotlight_roles", {})
        if not isinstance(settings, dict):
            log.warning("Invalid spotlight role settings: expected an object")
            self.invalid.update(self.elements)
            return
        for eid, element in self.elements.items():
            fixture = self.fixtures[element["fixture"]]
            role = fixture["lighting_role"]
            look = parse_look(settings.get(role, {}), DEFAULTS[role])
            override = fixture.get("spotlight", {})
            if look is None or not isinstance(override, dict):
                log.warning("Invalid spotlight settings for %s", fixture["id"])
                self.invalid.add(eid)
                continue
            look = parse_look(override, look)
            if look is None:
                log.warning("Invalid spotlight look for %s", fixture["id"])
                self.invalid.add(eid)
                continue
            target = override.get("target", [rig.get("stage", {}).get("width_m", 6.0) / 2, -1.3, 1.0])
            if (
                not isinstance(target, (list, tuple)) or len(target) != 3
                or not all(_number(v, -100, 100) for v in target) or target[2] < 0
            ):
                log.warning("Invalid spotlight target for %s", fixture["id"])
                self.invalid.add(eid)
                continue
            if element["kind"] == "head":
                position = np.asarray(geometry.position(rig, element, fixture))
                if np.linalg.norm(np.asarray(target) - position) < 1e-6:
                    log.warning("Spotlight target coincides with fixture %s", fixture["id"])
                    self.invalid.add(eid)
                    continue
                self.targets[eid] = np.asarray(target, dtype=float)
            self.looks[eid] = (role, *look)
        invalid_fixtures = {self.elements[eid]["fixture"] for eid in self.invalid}
        for eid, element in self.elements.items():
            if element["fixture"] in invalid_fixtures:
                self.invalid.add(eid)
                self.looks.pop(eid, None)
                self.targets.pop(eid, None)

    def target(self, eid: str, position) -> np.ndarray | None:
        if eid not in self.targets:
            return None
        direction = self.targets[eid] - position
        distance = float(np.linalg.norm(direction))
        return direction / distance

    def prepare(self, engine, d, t: float, states) -> None:
        """A steady ordinary look, before the show's effects, blackout and safety controls."""
        heads = {e["id"]: j for j, e in enumerate(engine.heads)}
        for eid, (role, color, brightness) in self.looks.items():
            state = states.get(eid)
            if state is None:
                continue
            custom = d.role_looks.get(role, {}) if not d.role_scope else (
                engine.plan[d.phrase].role_looks.get(role, {}) if d.role_scope == role else {}
            )
            j = heads.get(eid)
            if j is not None:
                if d.head_light == "off" or (engine._grouping(d) == "solo" and not engine._featured(d, j)):
                    continue
                if engine._grouping(d) == "chase":
                    beat, _, _ = engine.beat_info(t)
                    if beat % max(len(engine.groups), 1) != engine.hgroup[j]["g"]:
                        brightness *= 0.12
            elif d.par_base == "off" and d.par_accent == "none":
                continue
            if not set(custom) & {"head_light", "par_base", "par_accent", "trigger", "head_trigger", "dynamics"}:
                state.dimmer, state.white, state.gate, state.strobe_hz = brightness, 0.0, 1.0, 0.0
            if role == "secondary_spot" and d.phrase % 2:
                colors = engine._colours(d)
                accent = colors[2 % len(colors)]
                color = tuple((a + b) / 2 for a, b in zip(color, accent, strict=True))
            if role == "tertiary_spot" and d.phrase % 4 == 3:
                state.zoom, state.iris = 1.0, 0.0
            if not custom.get("palette") and not custom.get("head_color"):
                state.r, state.g, state.b = color
            if "beam_fx" not in custom:
                state.fx, state.layer = "open", ""

    def limit(
        self, states, safety: float, decision=None, *, preserve_color: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        """Never relight a dark cue or exceed the role's level after show effects."""
        for eid in self.invalid:
            if eid in states:
                states[eid].dimmer = states[eid].white = 0.0
        for eid, (role, color, brightness) in self.looks.items():
            state = states.get(eid)
            if state is None:
                continue
            state.dimmer = min(state.dimmer, brightness * safety)
            state.white = 0.0
            custom = decision.role_looks.get(role, {}) if decision is not None else {}
            if (eid not in preserve_color and role == "primary_spot"
                    and not custom.get("palette") and not custom.get("head_color")):
                state.r, state.g, state.b = color
            state.strobe_hz = 0.0
            if "beam_fx" not in custom:
                state.fx, state.layer = "open", ""
