"""Edit supported shared lighting choices without replacing a generated show."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import json
import sys
from importlib.metadata import version
from pathlib import Path

from amadeus import aikey, paths
from amadeus.audio import edits
from amadeus.director import role_looks, vocabulary
from amadeus.director.decision import Decision
from amadeus.rig.loader import load_rig
from amadeus.show import playback, prepare_song, saved

_FIELDS = (
    "intensity", "palette", "par_base", "par_accent", "trigger",
    "head_light", "movement", "formation", "aim", "head_color", "beam_fx", "gobo_style", "zoom",
    "dynamics", "move_clock", "head_trigger",
    "grouping", "featured", "movement2", "formation2", "layer_split", "base_glow",
    "wall_cells", "fog",
    "laser_look", "laser_move", "laser_color", "screen", "special",
)


def _head_capabilities(rig: dict) -> tuple[set[str], set[str]]:
    stage = playback.room.without_room(playback.djspot.without(rig))
    heads = {element["fixture"] for element in stage["elements"] if element["kind"] == "head"}
    effects, attributes = {"open"}, set()
    for fixture in stage["fixtures"]:
        if fixture["id"] not in heads:
            continue
        definition = playback.fixtures.get(fixture["fixture"])
        channels = playback.fixtures.channels(definition, fixture["mode"])
        attributes.update(channel["attr"] for channel in channels)
        effects.update(value for value, _ in vocabulary.BEAM_FX
                       if playback.fixtures.beam_effect(definition, channels, value) == value)
    return effects, attributes


def _choices(field: str, groups: list[dict], show: dict, rig: dict | None = None,
             roles: dict | None = None) -> list[str]:
    role, name = role_looks.split(field)
    if role == "shared" and show.get("settings", {}).get("ambience") == "on":
        if field == "head_light":
            return ["steady", "off"]
        if field == "par_base":
            return ["fade", "off"]
    if role != "shared":
        if rig is None:
            raise ValueError("A rig is required for role lighting controls.")
        return ["inherit", *(roles if roles is not None else role_looks.describe(rig))[role][name]]
    if field == "beam_fx" and rig is not None:
        effects, _ = _head_capabilities(rig)
        return [value for value, _ in vocabulary.BEAM_FX if value in effects]
    if field == "intensity":
        return ["0", "1", "2", "3"]
    if field == "zoom":
        return [*(value for value, _ in vocabulary.ZOOM_CHOICES), *vocabulary.ZOOM_LEVELS]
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
        "laser_look": vocabulary.LASER_LOOKS,
        "laser_move": vocabulary.LASER_MOVES,
        "laser_color": vocabulary.LASER_COLORS,
        "screen": vocabulary.SCREEN_MODES,
        "special": vocabulary.SPECIALS,
    }
    if field in additional:
        return [value for value, _ in additional[field]]
    values = next([value for value, _ in choices] for name, choices, _ in vocabulary.LAYERS if name == field)
    return ["auto", *values] if field == "move_clock" else values


def _load(path: str | Path, snapshot: dict, selection: dict, cache: Path, *, review: list[str] | None = None):
    original, track, song_edits, _, source = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    rig_id = saved.rig_identifier(chosen)
    rig = load_rig(chosen)
    scope = prepare_song._scope(track, song_edits)
    show = saved.load(track, rig_id, scope)
    if show is None:
        raise ValueError("Generate lighting for this song and rig before editing it.")
    analysis, sections = playback._current_form(original, source, cache, song_edits)
    if review is not None:
        review.extend(saved.outdated(show, playback.provenance(
            analysis, original, rig, version("amadeus-dmx"), show.data["settings"]
        )))
        if show.data["sections"] != sections:
            review.append("sections")
    show = playback.refresh(track, rig_id, scope, show, analysis, original, rig, version("amadeus-dmx"), sections)
    plan = playback.resolve(show.data, analysis, original, rig, version("amadeus-dmx"), current_sections=sections,
                            strict=False)
    fields = editable_fields(rig)
    if show.data["settings"]["ambience"] == "on":
        fields = [field for field in fields if playback.ambient_field(*role_looks.split(field))]
    groups = playback._rig_features(rig)[2]
    if not fields:
        raise ValueError("This rig has no supported show fixtures to edit.")
    mapping = playback._validate_timeline(analysis, sections, plan, groups)
    return original, track, song_edits, source, chosen, rig_id, rig, scope, show, analysis, sections, fields, mapping


def editable_fields(rig: dict) -> list[str]:
    kinds = playback._rig_features(rig)[0]
    fields = [
        name for name in _FIELDS if playback._applicable(name, kinds)
        and (name != "trigger" or bool(kinds & {"par", "head"}))
    ]
    effects, attributes = _head_capabilities(rig)
    if not any(effect.startswith("gobo") for effect in effects):
        fields = [field for field in fields if field != "gobo_style"]
    if effects == {"open"}:
        fields = [field for field in fields if field != "beam_fx"]
    if not attributes & {"red", "green", "blue", "cyan", "magenta", "yellow", "color", "color_wheel"}:
        fields = [field for field in fields if field != "head_color"]
    if "zoom" not in attributes:
        fields = [field for field in fields if field != "zoom"]
    return [*fields, *(f"{role}{role_looks.SEP}{field}" for role, choices in role_looks.describe(rig).items()
                      for field in choices)]


def live_fields(rig: dict, plan: list[Decision]) -> list[dict]:
    """Describe choices once per hello, not on the frame loop."""
    groups = playback._rig_features(rig)[2]
    show = {"generated": [dataclasses.asdict(d) for d in plan], "edits": []}
    roles = role_looks.describe(rig)
    return [{"name": field, "choices": _choices(field, groups, show, rig, roles)}
            for field in editable_fields(rig)]


def live_value(rig: dict, plan: list[Decision], field: str, value: str):
    if field not in editable_fields(rig) or not isinstance(value, str):
        raise ValueError("This lighting control is not available on the selected rig.")
    groups = playback._rig_features(rig)[2]
    show = {"generated": [dataclasses.asdict(d) for d in plan], "edits": []}
    if value not in _choices(field, groups, show, rig):
        raise ValueError(f"Invalid lighting value: {field}.")
    _, name = role_looks.split(field)
    return int(value) if name == "intensity" else value == "true" if name == "enabled" else value


def apply_live(plan: list[Decision], operations: dict[int, dict]) -> list[Decision]:
    result = list(plan)
    for phrase, fields in operations.items():
        if not 0 <= phrase < len(result):
            raise ValueError("The song's phrases changed. Choose the lighting controls again.")
        decision = result[phrase]
        for field, value in fields.items():
            role, name = role_looks.split(field)
            if role == "shared":
                decision = dataclasses.replace(decision, **{name: value})
            else:
                overrides = copy.deepcopy(decision.role_looks)
                chosen = overrides.setdefault(role, {})
                if value == "inherit":
                    chosen.pop(name, None)
                else:
                    chosen[name] = value
                decision = dataclasses.replace(decision, role_looks=overrides)
        result[phrase] = decision
    return result


def recover_location(path: str | Path, snapshot: dict, location: str, revisions: dict, cache: Path = paths.CACHE):
    _, track, song_edits, _, _ = prepare_song._context(path, snapshot, cache)
    if not isinstance(revisions, dict) or not revisions or any(
        not isinstance(rig, str) or not isinstance(revision, str) or not revision for rig, revision in revisions.items()
    ):
        raise ValueError("Choose available lighting shows to recover.")
    with edits._guard(track, None):
        if edits._load(track, None) != song_edits:
            raise saved.ShowConflict("The song edits changed. Search for copy edits again.")
        expected = saved.location_shows(track, location)
        if {rig: show.revision for rig, show in expected.items()} != revisions:
            raise saved.ShowConflict("The original lighting shows changed. Search for copy edits again.")
        return saved.recover_location(track, location, expected)


def rig_copies(path: str | Path, snapshot: dict, selection: dict, cache: Path = paths.CACHE):
    original, track, song_edits, _, source = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    current = saved.rig_identifier(chosen)
    rig = load_rig(chosen)
    analysis, sections = playback._current_form(original, source, cache, song_edits)
    records = saved.for_song(track, prepare_song._scope(track, song_edits))
    def label(identifier):
        if not identifier.startswith("["):
            return f"Legacy rig: {identifier}"
        try:
            values = json.loads(identifier)
        except json.JSONDecodeError as exc:
            raise ValueError("A saved lighting show's rig identifier is damaged.") from exc
        if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
            raise ValueError("A saved lighting show's rig identifier is not supported.")
        if len(values) == 3 and values[0] == "set-rig":
            return saved.rig_label(values)
        if len(values) == 2 and values[0] == "file":
            return values[1]
        raise ValueError("A saved lighting show's rig identifier is not supported.")
    result = []
    for identifier, show in records.items():
        if identifier == current:
            continue
        try:
            data, review = _rig_copy(show.data, analysis, original, rig, sections)
            target = data["provenance"]["rig"]
            error = ""
        except ValueError as exc:
            review, error, target = [], str(exc), ""
        result.append({"rig": identifier, "label": label(identifier), "revision": show.revision,
                       "review": review, "error": error, "target": target})
    return result


def _rig_copy(record: dict, analysis, original: Path, rig: dict, sections: list[dict]) -> tuple[dict, list[str]]:
    application = version("amadeus-dmx")
    result = playback.adapt(record, analysis, original, rig, application, sections) or copy.deepcopy(record)
    review = {"form"} if result != record else set()
    provenance = playback.provenance(analysis, original, rig, application, result["settings"])
    if record["provenance"]["rig"] != provenance["rig"]:
        groups = playback._rig_features(rig)[2]
        names = {group[key] for group in groups for key in ("name", "cls")}
        effects, _ = _head_capabilities(rig)
        roles = role_looks.describe(rig)
        fields = set(editable_fields(rig))
        if result["settings"]["ambience"] == "on":
            fields = {field for field in fields if playback.ambient_field(*role_looks.split(field))}
        for layer in ("generated", "source_generated"):
            for decision in result.get(layer, []):
                if decision["featured"] and decision["featured"] not in names:
                    decision.update(grouping="unison", featured="", layer_split="none")
                    review.add("featured")
                if decision["beam_fx"] not in effects:
                    decision["beam_fx"] = "open"
                    review.add("beam_fx")
                for role, look in decision.get("role_looks", {}).items():
                    if role not in roles:
                        continue
                    for field in list(look):
                        if field not in roles[role] or field == "beam_fx" and look[field] not in roles[role][field]:
                            del look[field]
                            review.add(f"{role}{role_looks.SEP}{field}")
        for entry in result["edits"]:
            role, values = entry["role"], entry["values"]
            invalid_group = role == "shared" and values.get("featured") not in (None, "", *names)
            for name in list(values):
                field = name if role == "shared" else f"{role}{role_looks.SEP}{name}"
                value = values[name]
                if field not in fields or invalid_group and name in {"featured", "grouping", "layer_split"} \
                        or value is not None and role_looks.text(value) not in _choices(
                            field, groups, result, rig, roles
                        ):
                    del values[name]
                    review.add(field)
        result["edits"] = [entry for entry in result["edits"] if entry["values"]]
        for entry in result.get("feedback", []):
            for field, value in list(entry["values"].items()):
                if field not in fields or role_looks.text(value) not in _choices(field, groups, result, rig, roles):
                    del entry["values"][field]
                    review.add(field)
        if "feedback" in result:
            result["feedback"] = [entry for entry in result["feedback"] if entry["values"]]
        result["provenance"]["rig"] = provenance["rig"]
    playback.resolve(result, analysis, original, rig, application, current_sections=sections, strict=False)
    return result, sorted(review)


def copy_rig(path: str | Path, snapshot: dict, selection: dict, source_rig: str, revision: str,
             cache: Path = paths.CACHE, *, target: str | None = None):
    original, track, song_edits, _, source = prepare_song._context(path, snapshot, cache)
    chosen = prepare_song._selection(selection)
    target_rig = saved.rig_identifier(chosen)
    scope = prepare_song._scope(track, song_edits)
    show = saved.load(track, source_rig, scope)
    if show is None or show.revision != revision:
        raise saved.ShowConflict("The original lighting show changed. Open copying again.")
    rig = load_rig(chosen)
    analysis, sections = playback._current_form(original, source, cache, song_edits)
    data, review = _rig_copy(show.data, analysis, original, rig, sections)
    if review and target is None or target is not None and target != data["provenance"]["rig"]:
        raise saved.ShowConflict("The destination rig changed. Open copying and review the changes again.")
    with edits._guard(track, None):
        if edits._load(track, None) != song_edits or prepare_song._selection(selection) != chosen \
                or load_rig(chosen) != rig:
            raise saved.ShowConflict("The song, set or rig changed. Open copying again.")
        return saved.copy_for_rig(track, source_rig, target_rig, scope, show, data=data)


def open_editor(path: str | Path, snapshot: dict, selection: dict, cache: Path = paths.CACHE) -> dict:
    """Open a compatible saved show and describe supported controls and current choices."""
    review = []
    original, _, _, _, chosen, rig_id, rig, _, show, analysis, sections, fields, mapping = _load(
        path, snapshot, selection, cache, review=review
    )
    baseline = copy.deepcopy(show.data)
    baseline["edits"] = []
    generated = playback.resolve(baseline, analysis, original, rig, version("amadeus-dmx"), current_sections=sections,
                                 strict=False)
    manual: dict[int, dict] = {}
    for entry in show.data["edits"]:
        manual.setdefault(entry["section"], {}).update({
            name if entry["role"] == "shared" else f"{entry['role']}{role_looks.SEP}{name}": value
            for name, value in entry["values"].items()
        })
    groups = playback._rig_features(rig)[2]
    roles = role_looks.describe(rig)
    def control(field: str) -> dict:
        available = _choices(field, groups, show.data, rig, roles)
        role, name = role_looks.split(field)
        existing = [role_looks.text(role_looks.value(decision, role, name)) for decision in generated]
        existing += [role_looks.text(values[field]) for values in manual.values() if values.get(field) is not None]
        choices = list(dict.fromkeys([*available, *existing]))
        return {"name": field, "choices": choices,
                "unavailable": [value for value in choices if value not in available]}

    return {
        "rig": rig_id,
        "rig_label": chosen.label,
        "revision": show.revision,
        "settings": show.data["settings"],
        "review": list(dict.fromkeys([*review, *saved.outdated(show, playback.provenance(
            analysis, original, rig, version("amadeus-dmx"), show.data["settings"]
        ))])),
        "fields": [control(field) for field in fields],
        "sections": [{
            field: {
                "manual": field in manual.get(index, {}),
                "value": None if manual.get(index, {}).get(field) is None else role_looks.text(manual[index][field]),
                "generated": list(dict.fromkeys(
                    role_looks.text(role_looks.value(generated[phrase], *role_looks.split(field)))
                    for phrase in phrases)),
            } for field in fields
        } for index, phrases in enumerate(mapping)],
    }


def _apply(show: saved.SavedShow, operations: list, fields: list[str], groups: list[dict], rig: dict) -> dict:
    if not isinstance(operations, list):
        raise ValueError("Invalid lighting edits.")
    candidate = show.data
    roles = role_looks.describe(rig)
    for operation in operations:
        if not isinstance(operation, dict) or set(operation) != {"sections", "field", "inherit", "value"}:
            raise ValueError("Invalid lighting edit.")
        field, value, inherit = operation["field"], operation["value"], operation["inherit"]
        if not isinstance(field, str) or field not in fields or type(inherit) is not bool:
            raise ValueError("This lighting control is not available on the selected rig.")
        role, name = role_looks.split(field)
        if inherit:
            if value is not None:
                raise ValueError("An inherited lighting value cannot also be set.")
            candidate = saved.edit_values(candidate, operation["sections"], role, {}, inherit=[name])
        else:
            if value is not None and (
                not isinstance(value, str) or value not in _choices(field, groups, show.data, rig, roles)
            ):
                raise ValueError(f"Invalid lighting value: {field}.")
            converted = (int(value) if name == "intensity" else value == "true" if name == "enabled" else value) \
                if value is not None and value != "inherit" else value
            candidate = saved.edit_values(candidate, operation["sections"], role, {name: converted})
    return candidate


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
    candidate = _apply(show, operations, fields, groups, rig)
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


def fill_editor(path: str | Path, snapshot: dict, selection: dict, rig_id: str, revision: str,
                selected: list, requested_fields: list, operations: list, settings: dict, director: str,
                cache: Path = paths.CACHE) -> list[dict]:
    """Return selected draft changes, never save them. Failed or stale fills leave the draft untouched."""
    saved._validate_settings(settings)
    if settings["ambience"] != "off":
        raise ValueError("Section fills cannot use ambience, which replaces the whole show's lighting.")
    if director not in ("rules", "openai"):
        raise ValueError("Choose rules or the online OpenAI director for a section fill.")
    context = _load(path, snapshot, selection, cache)
    (original, track, song_edits, source, chosen, actual_rig, rig, scope, show,
     analysis, sections, fields, mapping) = context
    if actual_rig != rig_id or show.revision != revision:
        raise saved.ShowConflict("The set, rig or lighting show changed. Reopen the editor.")
    if (not isinstance(selected, list) or not selected
            or any(type(index) is not int or not 0 <= index < len(sections) for index in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Choose distinct existing lighting sections.")
    if (not isinstance(requested_fields, list) or not requested_fields
            or any(not isinstance(field, str) or field not in fields for field in requested_fields)
            or len(set(requested_fields)) != len(requested_fields)):
        raise ValueError("Choose distinct available lighting fields.")
    groups = playback._rig_features(rig)[2]
    candidate = _apply(show, operations, fields, groups, rig)
    current = playback.resolve(candidate, analysis, original, rig, version("amadeus-dmx"),
                               current_sections=sections, strict=False)
    representatives = {index: mapping[index][len(mapping[index]) // 2] for index in selected}
    if director == "rules":
        proposed = playback._rules_fallback(analysis, original, rig, settings)
    else:
        from amadeus.director import OpenAIDirector
        from amadeus.director.prompt import _choice
        from amadeus.director.style import style_for
        from amadeus.director.themes import theme_of
        from amadeus.rig.groups import director_groups, director_other_groups, has_smoke, laser_list
        from amadeus.show import room

        if aikey.missing():
            raise ValueError("Fill with director requires an OpenAI key in Settings and may incur API charges.")
        played_rig = room.without_room(rig)
        described = director_groups(played_rig)
        manual = {}
        for entry in candidate["edits"]:
            manual.setdefault(entry["section"], {}).update({
                name if entry["role"] == "shared" else f"{entry['role']}{role_looks.SEP}{name}": value
                for name, value in entry["values"].items()
            })
        guidance = {phrase: {
            "section": sections[index], "settings": settings,
            "fields": {field: None if field in manual.get(index, {}) and manual[index][field] is None
                       else list(dict.fromkeys(role_looks.value(current[p], *role_looks.split(field))
                                               for p in mapping[index]))
                       for field in requested_fields},
        } for index, phrase in representatives.items()}
        cache.mkdir(parents=True, exist_ok=True)
        model = OpenAIDirector(
            cache / "lighting-fill.decisions-cache.json", groups=described, lasers=laser_list(played_rig),
            screen=bool(rig.get("screen")), style=style_for(analysis.genre, getattr(analysis, "genre_facts", None)),
            theme=theme_of(original), fog=has_smoke(played_rig), outdoor=bool(rig.get("stage", {}).get("outdoor")),
            other_groups=director_other_groups(played_rig, described), guidance=guidance,
            role_fields=role_looks.describe(rig),
        )
        questions = {question["name"]: copy.deepcopy(question) for question in model.questions}
        model.questions = [
            questions.get(field) or _choice(field, [(value, f"Use {value or 'no featured group'}.")
                                                   for value in _choices(field, groups, show.data, rig)],
                                            f"Choose the {field.replace('_', ' ')} for the selected section.")
            for field in requested_fields
        ]
        for question in model.questions:
            if question["type"] == "choice":
                available = _choices(question["name"], groups, show.data, rig)
                question["choices"] = [choice for choice in question["choices"] if choice["value"] in available]
        proposed = copy.deepcopy(current)
        for phrase in sorted(representatives.values()):
            decision = model.decide(analysis, phrase, proposed[:phrase])
            if aikey.stood_in([decision], director) or any(
                field not in decision.confidence for field in requested_fields
            ):
                raise ValueError("The OpenAI director did not return all selected choices. Your lighting is unchanged.")
            proposed[phrase] = decision
        proposed = playback.arc.shape_plan(
            proposed, (2, 1, True, False, settings["intensity"], playback.prefs.key(settings))
        )
    result = []
    for index, phrase in representatives.items():
        for field in requested_fields:
            role, name = role_looks.split(field)
            value = "inherit" if role != "shared" and name not in proposed[phrase].role_looks.get(role, {}) else (
                role_looks.text(role_looks.value(proposed[phrase], role, name))
            )
            choices = _choices(field, groups, show.data, rig)
            if field == "beam_fx" and director == "rules":
                while value not in choices and value in playback.fixtures.FX_FALLBACK:
                    value = playback.fixtures.FX_FALLBACK[value]
                if value not in choices:
                    value = "open"
            if value not in choices:
                raise ValueError(f"The director returned an invalid {field}. Your lighting is unchanged.")
            result.append({"sections": [index], "field": field, "inherit": False, "value": value})
    filled = _apply(show, [*operations, *result], fields, groups, rig)
    latest, latest_sections = playback._current_form(original, source, cache, song_edits)
    playback.resolve(filled, latest, original, rig, version("amadeus-dmx"),
                     current_sections=latest_sections, strict=False)
    with edits._guard(track, None):
        edits._check(track)
        latest_show = saved.load(track, rig_id, scope)
        if (edits._load(track, None) != song_edits or prepare_song._selection(selection) != chosen
                or load_rig(chosen) != rig or latest_show is None or latest_show.revision != revision):
            raise saved.ShowConflict("The song, rig or lighting changed during the fill. Reopen the editor.")
    return result


def keep_settings(path: str | Path, snapshot: dict, selection: dict, rig_id: str, revision: str,
                  settings: dict, cache: Path = paths.CACHE) -> saved.SavedShow:
    """Save different show settings while preserving the currently generated lighting and manual choices."""
    saved._validate_settings(settings)
    original, track, song_edits, _, chosen, actual_rig, rig, scope, show, analysis, sections, _, _ = _load(
        path, snapshot, selection, cache
    )
    if actual_rig != rig_id or show.revision != revision:
        raise saved.ShowConflict("The set, rig or lighting show changed. Reopen the editor.")
    if settings["ambience"] != show.data["settings"]["ambience"]:
        raise ValueError("Changing ambience requires regenerating the show.")
    candidate = copy.deepcopy(show.data)
    candidate["settings"] = copy.deepcopy(settings)
    if "source_generated" in candidate:
        candidate["source_settings"] = copy.deepcopy(candidate.get("source_settings", show.data["settings"]))
        for key in ("generated", "source_generated"):
            for decision in candidate[key]:
                decision.setdefault("zoom", "auto")
                decision.setdefault("role_looks", {})
        candidate["version"] = saved.VERSION
    candidate["provenance"] = playback.provenance(analysis, original, rig, version("amadeus-dmx"), settings)
    playback.resolve(candidate, analysis, original, rig, version("amadeus-dmx"), current_sections=sections)
    with edits._guard(track, None):
        edits._check(track)
        if (edits._load(track, None) != song_edits or prepare_song._selection(selection) != chosen
                or load_rig(chosen) != rig):
            raise saved.ShowConflict("The song, set or rig changed while saving settings.")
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
    paths.load_dotenv()
    with contextlib.redirect_stdout(sys.stderr):
        if set(request) == {"action", "snapshot", "selection"} and request["action"] == "open":
            result = open_editor(sys.argv[1], request["snapshot"], request["selection"])
        elif set(request) == {"action", "snapshot", "selection", "rig", "revision", "operations"} \
                and request["action"] == "save":
            show = save_editor(sys.argv[1], request["snapshot"], request["selection"], request["rig"],
                               request["revision"], request["operations"])
            result = {"revision": show.revision}
        elif set(request) == {"action", "snapshot", "selection", "rig", "revision", "sections", "fields",
                              "operations", "settings", "director"} and request["action"] == "fill":
            result = {"operations": fill_editor(
                sys.argv[1], request["snapshot"], request["selection"], request["rig"], request["revision"],
                request["sections"], request["fields"], request["operations"], request["settings"], request["director"],
            )}
        elif set(request) == {"action", "snapshot", "selection", "rig", "revision", "settings"} \
                and request["action"] == "settings":
            show = keep_settings(sys.argv[1], request["snapshot"], request["selection"], request["rig"],
                                 request["revision"], request["settings"])
            result = {"revision": show.revision}
        elif set(request) == {"action", "snapshot", "selection"} and request["action"] == "history":
            result = history(sys.argv[1], request["snapshot"], request["selection"])
        elif set(request) == {"action", "snapshot", "location", "revisions"} \
                and request["action"] == "recover_location":
            recovered = recover_location(sys.argv[1], request["snapshot"], request["location"], request["revisions"])
            result = {"recovered": len(recovered)}
        elif set(request) == {"action", "snapshot", "selection"} and request["action"] == "rig_copies":
            result = {"copies": rig_copies(sys.argv[1], request["snapshot"], request["selection"])}
        elif set(request) in ({"action", "snapshot", "selection", "source_rig", "revision"},
                              {"action", "snapshot", "selection", "source_rig", "revision", "target"}) \
                and request["action"] == "copy_rig":
            copied = copy_rig(sys.argv[1], request["snapshot"], request["selection"],
                              request["source_rig"], request["revision"], target=request.get("target"))
            result = {"revision": copied.revision}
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
