"""Edit supported shared lighting choices without replacing a generated show."""

from __future__ import annotations

import contextlib
import copy
import json
import sys
from importlib.metadata import version
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits
from amadeus.director import vocabulary
from amadeus.rig.loader import load_rig
from amadeus.show import playback, prepare_song, saved

_FIELDS = (
    "intensity", "palette", "par_base", "par_accent", "trigger",
    "head_light", "movement", "formation", "aim", "head_color", "beam_fx", "gobo_style",
    "dynamics", "move_clock", "head_trigger",
    "grouping", "featured", "movement2", "formation2", "layer_split", "base_glow",
    "wall_cells", "fog",
)


def _choices(field: str, groups: list[dict], show: dict) -> list[str]:
    if field == "intensity":
        return ["0", "1", "2", "3"]
    if field == "palette":
        return list(vocabulary.PALETTES)
    if field == "featured":
        values = ["", *(group[key] for group in groups for key in ("name", "cls"))]
        values.extend(decision["featured"] for decision in show["generated"])
        values.extend(entry["values"]["featured"] for entry in show["edits"]
                      if entry["role"] == "shared" and isinstance(entry["values"].get("featured"), str))
        return list(dict.fromkeys(values))
    if field == "wall_cells":
        return ["auto", *playback.uplights.PATTERNS]
    additional = {
        "grouping": vocabulary.GROUPINGS,
        "movement2": vocabulary.MOVEMENTS,
        "formation2": vocabulary.FORMATIONS,
        "layer_split": vocabulary.LAYER_SPLITS,
        "base_glow": vocabulary.BASE_GLOWS,
        "fog": vocabulary.FOG_LEVELS,
    }
    if field in additional:
        return [value for value, _ in additional[field]]
    values = next([value for value, _ in choices] for name, choices, _ in vocabulary.LAYERS if name == field)
    return ["auto", *values] if field == "move_clock" else values


def _load(path: str | Path, snapshot: dict, selection: dict, cache: Path):
    original, track, song_edits, _, source = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    rig_id = saved.rig_identifier(chosen)
    rig = load_rig(chosen)
    scope = prepare_song._scope(track, song_edits)
    show = saved.load(track, rig_id, scope)
    if show is None:
        raise ValueError("Generate lighting for this song and rig before editing it.")
    analysis, sections = playback._current_form(original, source, cache, song_edits)
    show = playback.refresh(track, rig_id, scope, show, analysis, original, rig, version("amadeus-dmx"), sections)
    plan = playback.resolve(show.data, analysis, original, rig, version("amadeus-dmx"), current_sections=sections,
                            strict=False)
    if show.data["settings"]["ambience"] == "on":
        raise ValueError("Editing ambience shows is not supported yet.")
    kinds, _, groups = playback._rig_features(rig)
    fields = [
        name for name in _FIELDS if playback._applicable(name, kinds)
        and (name != "trigger" or bool(kinds & {"par", "head"}))
    ]
    if not fields:
        raise ValueError("This rig has no supported show fixtures to edit.")
    mapping = playback._validate_timeline(analysis, sections, plan, groups)
    return original, track, song_edits, source, chosen, rig_id, rig, scope, show, analysis, sections, fields, mapping


def open_editor(path: str | Path, snapshot: dict, selection: dict, cache: Path = paths.CACHE) -> dict:
    """Open a compatible saved show and describe supported controls and current choices."""
    original, _, _, _, chosen, rig_id, rig, _, show, analysis, sections, fields, mapping = _load(
        path, snapshot, selection, cache
    )
    baseline = copy.deepcopy(show.data)
    baseline["edits"] = []
    generated = playback.resolve(baseline, analysis, original, rig, version("amadeus-dmx"), current_sections=sections,
                                 strict=False)
    manual = {
        entry["section"]: entry["values"] for entry in show.data["edits"] if entry["role"] == "shared"
    }
    groups = playback._rig_features(rig)[2]
    return {
        "rig": rig_id,
        "rig_label": chosen.label,
        "revision": show.revision,
        "fields": [{"name": field, "choices": _choices(field, groups, show.data)} for field in fields],
        "sections": [{
            field: {
                "manual": field in manual.get(index, {}),
                "value": None if manual.get(index, {}).get(field) is None else str(manual[index][field]),
                "generated": list(dict.fromkeys(str(getattr(generated[phrase], field)) for phrase in phrases)),
            } for field in fields
        } for index, phrases in enumerate(mapping)],
    }


def save_editor(path: str | Path, snapshot: dict, selection: dict, rig_id: str, revision: str,
                operations: list, cache: Path = paths.CACHE) -> saved.SavedShow:
    """Apply validated shared edits only to the exact song, rig and revision opened."""
    if not isinstance(revision, str) or not revision:
        raise ValueError("A saved lighting revision is required.")
    if not isinstance(operations, list) or not operations:
        raise ValueError("Choose lighting values to change.")
    original, track, song_edits, source, chosen, actual_rig, rig, scope, show, analysis, sections, fields, _ = _load(
        path, snapshot, selection, cache
    )
    groups = playback._rig_features(rig)[2]
    if rig_id != actual_rig or show.revision != revision:
        raise saved.ShowConflict("The set, rig or lighting show changed. Reopen the editor.")
    candidate = show.data
    for operation in operations:
        if not isinstance(operation, dict) or set(operation) != {"sections", "field", "inherit", "value"}:
            raise ValueError("Invalid lighting edit.")
        field, value, inherit = operation["field"], operation["value"], operation["inherit"]
        if not isinstance(field, str) or field not in fields or type(inherit) is not bool:
            raise ValueError("This lighting control is not available on the selected rig.")
        if inherit:
            if value is not None:
                raise ValueError("An inherited lighting value cannot also be set.")
            candidate = saved.edit_values(candidate, operation["sections"], "shared", {}, inherit=[field])
        else:
            if value is not None and (not isinstance(value, str) or value not in _choices(field, groups, show.data)):
                raise ValueError(f"Invalid lighting value: {field}.")
            converted = int(value) if field == "intensity" and value is not None else value
            candidate = saved.edit_values(candidate, operation["sections"], "shared", {field: converted})
    playback.resolve(candidate, analysis, original, rig, version("amadeus-dmx"), current_sections=sections,
                     strict=False)
    latest, latest_sections = playback._current_form(original, source, cache, song_edits)
    playback.resolve(candidate, latest, original, rig, version("amadeus-dmx"), current_sections=latest_sections,
                     strict=False)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits:
            raise ValueError("Song sections changed while saving.")
        if prepare_song._selection(selection) != chosen or load_rig(chosen) != rig:
            raise ValueError("The set or rig changed while saving.")
        return saved.save(track, rig_id, scope, candidate, revision)


def history(path: str | Path, snapshot: dict, selection: dict, cache: Path = paths.CACHE) -> dict:
    """List valid prior versions even if the current version is damaged."""
    _, track, song_edits, _, _ = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    rig_id = saved.rig_identifier(chosen)
    scope = prepare_song._scope(track, song_edits)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits:
            raise ValueError("Song sections changed. Reopen the song and try again.")
        try:
            current = saved.load(track, rig_id, scope)
        except saved.CorruptShow:
            damage = saved.inspect_damage(track, rig_id, scope)
            revision, fingerprint = damage.revision, damage.fingerprint
        else:
            if current is None:
                raise ValueError("There is no saved lighting show for this song and rig.")
            revision, fingerprint = current.revision, None
        previous = saved.history(track, rig_id, scope)
    return {
        "rig": rig_id,
        "rig_label": chosen.label,
        "revision": revision,
        "fingerprint": fingerprint,
        "versions": [{
            "revision": item.revision,
            "settings": item.data["settings"],
            "manual_sections": len({entry["section"] for entry in item.data["edits"]}),
        } for item in previous],
    }


def restore(path: str | Path, snapshot: dict, selection: dict, rig_id: str, expected: str,
            fingerprint: str | None, revision: str, cache: Path = paths.CACHE) -> saved.SavedShow:
    """Restore a chosen version, retaining the current record or damaged bytes."""
    if not isinstance(expected, str) or not expected or not isinstance(revision, str) or not revision:
        raise ValueError("Choose a valid lighting show version.")
    if fingerprint is not None and (not isinstance(fingerprint, str) or len(fingerprint) != 64):
        raise ValueError("Invalid damaged lighting show snapshot.")
    _, track, song_edits, _, _ = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    if saved.rig_identifier(chosen) != rig_id:
        raise saved.ShowConflict("The set or rig changed. Reopen lighting recovery.")
    scope = prepare_song._scope(track, song_edits)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits or prepare_song._selection(selection) != chosen:
            raise saved.ShowConflict("The song, set or rig changed. Reopen lighting recovery.")
        if fingerprint is None:
            return saved.restore(track, rig_id, scope, revision, expected)
        return saved.restore_damaged(track, rig_id, scope, revision, saved.DamagedShow(expected, fingerprint))


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file.")
    request = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        if set(request) == {"action", "snapshot", "selection"} and request["action"] == "open":
            result = open_editor(sys.argv[1], request["snapshot"], request["selection"])
        elif set(request) == {"action", "snapshot", "selection", "rig", "revision", "operations"} \
                and request["action"] == "save":
            show = save_editor(sys.argv[1], request["snapshot"], request["selection"], request["rig"],
                               request["revision"], request["operations"])
            result = {"revision": show.revision}
        elif set(request) == {"action", "snapshot", "selection"} and request["action"] == "history":
            result = history(sys.argv[1], request["snapshot"], request["selection"])
        elif set(request) == {"action", "snapshot", "selection", "rig", "expected", "fingerprint", "revision"} \
                and request["action"] == "restore":
            show = restore(sys.argv[1], request["snapshot"], request["selection"], request["rig"], request["expected"],
                           request["fingerprint"], request["revision"])
            result = {"revision": show.revision}
        else:
            raise ValueError("Invalid lighting editor request.")
    json.dump({"ok": True, **result}, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
