"""Manual-only fixed Room lights, independent of the generated show."""

from __future__ import annotations

import copy
import logging
import math

from amadeus.engine.spotlights import parse_look
from amadeus.engine.state import State
from amadeus.library import fixtures as fxlib
from amadeus.rig.group_settings import element_groups, settings

log = logging.getLogger(__name__)
FADE_SECONDS = 2.0
DEFAULT_LOOK = ((1.0, 0.9, 0.8), 0.5)


def room_fixture(fixture: dict) -> bool:
    return fixture.get("lighting_role") == "room" and not fixture.get("dj_spot")


def without_room(rig: dict) -> dict:
    ids = {f["id"] for f in rig.get("fixtures", []) if room_fixture(f)}
    if not ids:
        return rig
    result = dict(rig)
    result["fixtures"] = [f for f in rig["fixtures"] if f["id"] not in ids]
    if "elements" in rig:
        result["elements"] = [e for e in rig["elements"] if e["fixture"] not in ids]
    return result


def _supported_definition(definition: dict, mode: str) -> bool:
    parts = definition.get("parts", {}).get(mode) or []
    attrs = [c.get("attr", "") for c in fxlib.channels(definition, mode)]
    return (
        definition.get("kind") in ("par", "par_bar")
        and not fxlib.inert(definition)
        and not fxlib.effect_light(definition)
        and not fxlib.party_laser(definition)
        and not fxlib.EFFECT_WORDS.search(f"{definition.get('model', '')} {definition.get('name', '')}")
        and not any("laser" in a or a.startswith(("pan", "tilt", "fog")) for a in attrs)
        and all(part.get("kind") == "par" for part in parts)
    )


def _supported(fixture: dict, elements: list[dict]) -> bool:
    definition = fxlib.get(fixture["fixture"])
    parent = definition.get("part", {}).get("of")
    return (
        not fixture.get("_unplaced")
        and _supported_definition(definition, fixture["mode"])
        and (not parent or _supported_definition(fxlib.get(parent), fixture["mode"]))
        and all(element["kind"] == "par" for element in elements)
        and bool(elements)
    )


class RoomLights:
    def __init__(self, rig: dict):
        self.rig = rig
        self.fixtures = {f["id"]: f for f in rig["fixtures"] if room_fixture(f)}
        self.elements = {
            fid: [e for e in rig["elements"] if e["fixture"] == fid] for fid in self.fixtures
        }
        self.groups = element_groups(rig)
        self.valid = {}
        self.config = parse_look(rig.get("room_lighting", {}), DEFAULT_LOOK)
        if self.config is None:
            log.warning("Invalid shared Room settings; Room lights remain dark")
        for fid, fixture in self.fixtures.items():
            override = fixture.get("room_lighting", {})
            valid = self.config is not None and _supported(fixture, self.elements[fid])
            if not isinstance(override, dict) or (
                self.config is not None and parse_look(override, self.config) is None
            ):
                valid = False
            self.valid[fid] = valid
            if not valid:
                log.warning("Room fixture %s has incompatible hardware or invalid settings; it remains dark", fid)
        self.shared = {"color": list(DEFAULT_LOOK[0]), "brightness": 0.0}
        self.overrides: dict[str, dict] = {fid: {} for fid in self.fixtures}
        self.armed = False
        self.fade_seconds = FADE_SECONDS
        self.fade: tuple[float, float, dict[str, float]] | None = None

    def start(self, *, fade_on_music: bool = True) -> None:
        self.shared = {
            "color": list(self.config[0] if self.config else DEFAULT_LOOK[0]),
            "brightness": self.config[1] if self.config else 0.0,
        }
        self.overrides = {
            fid: {k: v for k, v in fixture.get("room_lighting", {}).items() if k in ("color", "brightness")}
            if self.valid[fid] else {}
            for fid, fixture in self.fixtures.items()
        }
        self.fade, self.armed = None, fade_on_music

    def music(self, now: float, *, force: bool = False) -> None:
        if self.armed or force:
            self.advance(now)
            self.armed = False
            self.fade = (
                now,
                self.shared["brightness"],
                {fid: value["brightness"] for fid, value in self.overrides.items() if "brightness" in value},
            )

    def end(self, now: float) -> None:
        self.advance(now)
        self.fade, self.armed = None, False

    def advance(self, now: float) -> None:
        if self.fade is None:
            return
        started, shared, individual = self.fade
        factor = 0.0 if self.fade_seconds == 0 else max(0.0, min(1.0, 1.0 - (now - started) / self.fade_seconds))
        self.shared["brightness"] = shared * factor
        for fid, level in individual.items():
            self.overrides[fid]["brightness"] = level * factor
        if factor == 0:
            self.fade = None

    def control(self, change: dict, now: float) -> None:
        if not isinstance(change, dict):
            raise ValueError("Room control must be an object")
        fid = change.get("fixture")
        if fid is not None and (not isinstance(fid, str) or not self.valid.get(fid, False)):
            raise ValueError("Unknown or incompatible Room fixture")
        keys = set(change) - {"fixture"}
        if keys == {"fade_seconds"} and fid is None:
            value = change["fade_seconds"]
            if (not isinstance(value, (int, float)) or isinstance(value, bool)
                    or not math.isfinite(value) or not 0 <= value <= 30):
                raise ValueError("Invalid Room fade time")
            self.advance(now)
            fading = self.fade is not None
            self.fade = None
            self.fade_seconds = float(value)
            if fading:
                self.music(now, force=True)
            return
        if not keys or not keys <= {"brightness", "color"}:
            raise ValueError("Unknown Room control")
        for key in keys:
            value = change[key]
            if value is None and fid is not None:
                continue
            values = [value] if key == "brightness" else value
            if (not isinstance(values, (tuple, list)) or len(values) != (1 if key == "brightness" else 3)
                or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)
                       or not 0 <= v <= 1 for v in values)):
                raise ValueError(f"Invalid Room {key}")
        self.advance(now)
        self.fade, self.armed = None, False
        target = self.shared if fid is None else self.overrides[fid]
        for key in keys:
            if change[key] is None:
                target.pop(key, None)
            else:
                target[key] = list(change[key]) if key == "color" else float(change[key])

    def light(self, states: dict[str, State], now: float) -> None:
        self.advance(now)
        caps = settings(self.rig)
        master = float(self.rig.get("safety", {}).get("master", 1.0))
        for fid, fixture in self.fixtures.items():
            if not self.valid[fid]:
                states.update({element["id"]: State() for element in self.elements[fid]})
                continue
            look = self.overrides[fid]
            color = look.get("color", self.shared["color"])
            level = look.get("brightness", self.shared["brightness"])
            definition = fxlib.get(fixture["fixture"])
            if fxlib.has_wheel(definition):
                color = fxlib.nearest_slot(definition, color)["rgb"]
            for element in self.elements[fid]:
                cap = caps.get(self.groups.get(element["id"], ""), {}).get("max", 1.0)
                states[element["id"]] = State(dimmer=min(level * master, cap), r=color[0], g=color[1], b=color[2])

    def snapshot(self) -> dict:
        return {
            "shared": dict(self.shared),
            "fade_seconds": self.fade_seconds,
            "fixtures": [
                {"id": fid, "valid": self.valid[fid], **self.overrides[fid]} for fid in self.fixtures
            ],
        }

    def restore(self, snapshot: dict) -> None:
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("fixtures"), list):
            raise ValueError("Invalid Room snapshot")
        draft = copy.copy(self)
        draft.shared, draft.overrides = copy.deepcopy(self.shared), copy.deepcopy(self.overrides)
        draft.fade, draft.armed = None, False
        draft.control({"fade_seconds": snapshot.get("fade_seconds", FADE_SECONDS)}, 0.0)
        draft.control(snapshot.get("shared"), 0.0)
        seen = set()
        for fixture in snapshot["fixtures"]:
            if not isinstance(fixture, dict) or fixture.get("id") not in self.fixtures or fixture["id"] in seen:
                raise ValueError("Invalid Room fixture snapshot")
            fid = fixture["id"]
            seen.add(fid)
            changes = {k: fixture.get(k) for k in ("color", "brightness")}
            if self.valid[fid]:
                draft.control({"fixture": fid, **changes}, 0.0)
            elif any(value is not None for value in changes.values()):
                raise ValueError("Incompatible Room fixture must remain dark")
        if seen != set(self.fixtures):
            raise ValueError("Incomplete Room fixture snapshot")
        self.shared, self.overrides = draft.shared, draft.overrides
        self.fade_seconds = draft.fade_seconds
        self.fade, self.armed = None, False
