"""Optional phrase looks for fixture roles; physical groups and rig safety remain shared."""

from __future__ import annotations

from dataclasses import replace

from amadeus.director import vocabulary
from amadeus.director.decision import Decision

ROLES = tuple(f"{rank}_{family}" for family in ("mover", "wash", "spot")
              for rank in ("primary", "secondary", "tertiary"))
MOMENT = ("intensity", "palette")
PARS = ("par_base", "par_accent", "trigger")
HEADS = ("head_light", "movement", "formation", "aim", "head_color", "beam_fx",
         "gobo_style", "dynamics", "move_clock", "head_trigger")
FIELDS = {"enabled", *MOMENT, *PARS, *HEADS}
SEP = "__"


def split(name: str) -> tuple[str, str]:
    if SEP in name:
        role, field = name.split(SEP, 1)
        return role, field
    return "shared", name


def choices(field: str) -> list[str]:
    if field == "enabled":
        return ["true", "false"]
    if field == "intensity":
        return ["0", "1", "2", "3"]
    if field == "palette":
        return list(vocabulary.PALETTES)
    options = next(options for name, options, _ in vocabulary.LAYERS if name == field)
    return (["auto"] if field == "move_clock" else []) + [value for value, _ in options]


def validate(looks: object) -> None:
    if not isinstance(looks, dict):
        raise ValueError("Invalid role lighting looks.")
    for role, values in looks.items():
        if role not in ROLES or not isinstance(values, dict):
            raise ValueError("Invalid lighting role.")
        for name, value in values.items():
            if name not in FIELDS:
                raise ValueError(f"Unsupported role lighting field: {name}.")
            valid = type(value) is bool if name == "enabled" else (
                type(value) is int and 0 <= value <= 3 if name == "intensity"
                else isinstance(value, str) and value in choices(name)
            )
            if not valid:
                raise ValueError(f"Invalid role lighting value: {name}.")


def effective(d: Decision, role: str) -> Decision:
    values = d.role_looks.get(role, {})
    result = replace(d, role_looks={}, **{name: value for name, value in values.items() if name != "enabled"})
    result.role_scope = role
    return result


def describe(rig: dict) -> dict[str, dict[str, list[str]]]:
    from amadeus.engine.djspot import without
    from amadeus.library import fixtures
    from amadeus.show.room import without_room

    played = without_room(without(rig))
    playable_ids = {e["fixture"] for e in played["elements"] if e["kind"] in ("par", "head")}
    colour_attributes = {"red", "green", "blue", "cyan", "magenta", "yellow", "color", "color_wheel"}
    result = {}
    for role in ROLES:
        assigned = [f for f in played["fixtures"] if f.get("lighting_role") == role and f["id"] in playable_ids]
        ids = {f["id"] for f in assigned}
        kinds = {e["kind"] for e in played["elements"] if e["fixture"] in ids}
        if not kinds & {"par", "head"}:
            continue
        fields = ["enabled", *MOMENT, *(PARS if "par" in kinds else ()), *(HEADS if "head" in kinds else ())]
        if role.endswith("_spot"):
            fields = [name for name in fields if name not in ("movement", "formation", "aim", "move_clock")]
        options = {name: choices(name) for name in fields}
        channels_by_fixture = {
            f["id"]: fixtures.channels(fixtures.get(f["fixture"]), f["mode"]) for f in assigned
        }
        if not any(channel["attr"] in colour_attributes for channels in channels_by_fixture.values()
                   for channel in channels):
            options.pop("palette")
        if "head" in kinds:
            head_ids = {e["fixture"] for e in played["elements"] if e["fixture"] in ids and e["kind"] == "head"}
            effects, attributes = {"open"}, set()
            for f in assigned:
                if f["id"] not in head_ids:
                    continue
                definition = fixtures.get(f["fixture"])
                channels = channels_by_fixture[f["id"]]
                attributes.update(channel["attr"] for channel in channels)
                effects.update(value for value, _ in vocabulary.BEAM_FX
                               if fixtures.beam_effect(definition, channels, value) == value)
            if effects == {"open"}:
                options.pop("beam_fx")
            else:
                options["beam_fx"] = [value for value in options["beam_fx"] if value in effects]
            if not any(effect.startswith("gobo") for effect in effects):
                options.pop("gobo_style")
            if not attributes & colour_attributes:
                options.pop("head_color")
            if role.endswith("_spot"):
                options["head_light"] = [value for value in options["head_light"] if value not in ("strobe", "hammer")]
        result[role] = options
    return result


def rule_looks(d: Decision, described: dict[str, dict[str, list[str]]]) -> dict:
    result = {}
    for role, fields in described.items():
        rank = ("primary", "secondary", "tertiary").index(role.split("_", 1)[0])
        values = {"enabled": True, "intensity": min(d.intensity, 3 - rank)}
        if rank:
            if "head_light" in fields:
                values["head_light"] = "steady" if d.head_light != "off" else "off"
            if "head_color" in fields and not role.endswith("_spot"):
                values["head_color"] = "accent" if rank == 1 else "base"
            if "par_accent" in fields:
                values["par_accent"] = d.par_accent if rank == 1 else "none"
            supporting = getattr(d, f"{role.split('_', 1)[0]}_movement", "inherit")
            if ("movement" in fields and supporting != "inherit"
                    and d.movement not in ("bed", "pour", "interleave", "twister", "tilt_wave")):
                values["movement"] = supporting
            if rank == 2 and "move_clock" in fields and d.movement not in ("bed", "pour", "interleave", "twister"):
                values["move_clock"] = "flow"
        result[role] = {name: value for name, value in values.items() if name in fields}
    return result


def questions(described: dict[str, dict[str, list[str]]]) -> list[dict]:
    from amadeus.director.prompt import _choice

    return [_choice(
        f"{role}{SEP}{name}",
        [("inherit", "Use this phrase's shared choice."), *[(value, f"Use {value}.") for value in values]],
        f"Choose {name.replace('_', ' ')} independently for {role.replace('_', ' ')}. "
        "Keep physical groups, spotlight targets, blackout timing and rig safety. Prefer inheritance when suitable.",
    ) for role, fields in described.items() for name, values in fields.items()]


def value(d: Decision, role: str, field: str):
    if field == "enabled":
        return d.role_looks.get(role, {}).get(field, True)
    return d.role_looks.get(role, {}).get(field, getattr(d, field))


def text(value) -> str:
    return str(value).lower() if type(value) is bool else str(value)
