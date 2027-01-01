"""Prepare and resolve saved main shows without changing the saved draft."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import math
import os
from pathlib import Path

import numpy as np

from amadeus.audio import edits, special_moments
from amadeus.audio.model import Analysis
from amadeus.director.decision import Decision
from amadeus.director.rules import phrase_section
from amadeus.engine import Engine, djspot, sequence, uplights
from amadeus.library import fixtures
from amadeus.rig.groups import head_groups
from amadeus.rig.store import Selection
from amadeus.rig.uplights import is_uplight
from amadeus.show import arc, prefs, room, saved


class ShowNotPlayable(ValueError):
    """A saved show needs review or an engine feature before it can play."""


def ambient_field(role: str, field: str) -> bool:
    return field in {"palette", "head_light", "par_base", "fog"} if role == "shared" else field == "enabled"


@dataclasses.dataclass(frozen=True)
class PreparedPlayback:
    revision: str
    analysis: Analysis
    plan: list[Decision]
    engine: Engine


def _token(value: object) -> str:
    """Hash typed data, including complete arrays and non-finite float values."""
    digest = hashlib.sha256()

    def add(data: bytes) -> None:
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)

    def visit(item: object) -> None:
        if isinstance(item, np.ndarray):
            if item.dtype.hasobject or item.dtype.fields:
                raise ShowNotPlayable("Object and structured arrays cannot be fingerprinted.")
            add(b"array")
            add(item.dtype.str.encode())
            visit(item.shape)
            add(np.ascontiguousarray(item).tobytes())
        elif isinstance(item, np.generic):
            visit(item.item())
        elif dataclasses.is_dataclass(item) and not isinstance(item, type):
            add(b"dataclass")
            add(f"{type(item).__module__}.{type(item).__qualname__}".encode())
            visit({field.name: getattr(item, field.name) for field in dataclasses.fields(item)})
        elif item is None:
            add(b"none")
        elif isinstance(item, bool):
            add(b"true" if item else b"false")
        elif isinstance(item, int):
            add(b"int")
            add(str(item).encode())
        elif isinstance(item, float):
            add(b"float")
            add(item.hex().encode())
        elif isinstance(item, str):
            add(b"str")
            add(item.encode("utf-8"))
        elif isinstance(item, (list, tuple)):
            add(b"list" if isinstance(item, list) else b"tuple")
            add(str(len(item)).encode())
            for entry in item:
                visit(entry)
        elif isinstance(item, dict):
            if not all(isinstance(key, str) for key in item):
                raise ShowNotPlayable("Snapshot mappings must have string keys.")
            add(b"dict")
            add(str(len(item)).encode())
            for key in sorted(item):
                visit(key)
                visit(item[key])
        else:
            raise ShowNotPlayable(f"Cannot fingerprint {type(item).__name__} data.")

    visit(value)
    return digest.hexdigest()


def provenance(
    analysis: Analysis, audio_path: str | os.PathLike, rig: dict, application: str, settings: dict
) -> dict[str, str]:
    """Snapshot analysis, grid, rig and fixture definitions; paths are not song identity."""
    if not isinstance(application, str) or not application:
        raise ShowNotPlayable("An application version is required.")
    if not isinstance(rig, dict):
        raise ShowNotPlayable("A loaded rig is required.")
    definitions = {}
    for fixture in rig.get("fixtures", []):
        key = fixture.get("fixture")
        if not isinstance(key, str) or not key:
            raise ShowNotPlayable("Every fixture needs a fixture definition.")
        try:
            definition = fixtures.get(key)
        except (SystemExit, ValueError, KeyError) as exc:
            raise ShowNotPlayable(f"Fixture definition {key!r} is unavailable.") from exc
        definitions[key] = definition
        stand_in = fixture.get("plays_as")
        if stand_in and stand_in in fixtures.library():
            definitions[stand_in] = fixtures.get(stand_in)

    grid_fields = ("beat_times", "beats", "downbeats", "bpm", "bpm_segments", "lighting_grid_signature")
    analysis_fields = {
        key: value for key, value in vars(analysis).items()
        if key not in (*grid_fields, "path", "original_path")
    }
    grid = {key: getattr(analysis, key, None) for key in grid_fields}
    try:
        audio_content, _ = edits._identity(audio_path)
    except OSError as exc:
        raise ShowNotPlayable(f"The song audio could not be read: {exc}") from exc
    return {
        "analysis": _token({"analysis": analysis_fields, "audio": audio_content}),
        "beatgrid": _token(grid),
        "rig": _token({"rig": rig, "definitions": definitions}),
        "application": f"{application}:{_token(settings)}",
    }


def _audio_available(analysis: Analysis, audio_path: str | os.PathLike) -> None:
    path = Path(audio_path)
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ShowNotPlayable("The song audio is unavailable or unreadable.")
    selected = os.path.normcase(os.path.abspath(path))
    sources = (analysis.path, analysis.original_path)
    if not any(source and os.path.normcase(os.path.abspath(source)) == selected for source in sources):
        raise ShowNotPlayable("The loaded analysis does not belong to the selected audio file.")


def _rig_features(rig: dict) -> tuple[set[str], set[str], list[dict]]:
    stage = room.without_room(djspot.without(rig))
    kinds = {e.get("kind") for e in stage.get("elements", [])}
    if stage.get("screen"):
        kinds.add("screen")
    playable_ids = {e["fixture"] for e in stage.get("elements", [])}
    if any(f["id"] in playable_ids and is_uplight(stage, f) for f in stage.get("fixtures", [])):
        kinds.add("wall_uplight")
    present_roles = {
        f.get("lighting_role", "default") for f in stage.get("fixtures", [])
        if not f.get("_unplaced") and f["id"] in playable_ids
    }
    return kinds, present_roles, head_groups(stage)


def _applicable(field: str, kinds: set[str]) -> bool:
    head = {
        "head_light", "head_trigger", "movement", "movement2", "formation", "formation2", "aim",
        "head_color", "beam_fx", "gobo_style", "zoom", "move_clock", "grouping", "featured", "layer_split", "base_glow",
        "secondary_movement", "tertiary_movement",
    }
    if field in head:
        return "head" in kinds
    if field in {"par_base", "par_accent"}:
        return "par" in kinds
    if field in {"laser_look", "laser_move", "laser_color"}:
        return "laser" in kinds
    if field == "screen":
        return "screen" in kinds
    if field == "fog":
        return "smoke" in kinds
    if field == "wall_cells":
        return "wall_uplight" in kinds
    return bool(kinds & {"head", "par", "blinder", "strobe", "laser", "screen", "smoke"})


def _validate_decision(decision: Decision, index: int, phrase, groups: list[dict]) -> None:
    from amadeus.director import role_looks

    role_looks.validate(decision.role_looks)
    if type(decision.phrase) is not int or decision.phrase != index:
        raise ShowNotPlayable(f"Decision {index + 1} has the wrong phrase index.")
    if (
        not math.isfinite(decision.start)
        or not math.isfinite(decision.end)
        or decision.start != phrase.start
        or decision.end != phrase.end
    ):
        raise ShowNotPlayable(f"Decision {index + 1} does not align with the analysed phrase.")
    for field, choices in saved._CHOICES.items():
        value = getattr(decision, field)
        if not isinstance(value, str) or value not in choices:
            raise ShowNotPlayable(f"Decision {index + 1} has an unsupported {field}.")
    if type(decision.intensity) is not int or not 0 <= decision.intensity <= 3:
        raise ShowNotPlayable(f"Decision {index + 1} has an unsupported intensity.")
    if type(decision.brightness) is not int or not -1 <= decision.brightness <= 3:
        raise ShowNotPlayable(f"Decision {index + 1} has an unsupported brightness.")
    if isinstance(decision.pace, bool) or not isinstance(decision.pace, (int, float)):
        raise ShowNotPlayable(f"Decision {index + 1} has an invalid movement pace.")
    if not math.isfinite(decision.pace) or not 0 < decision.pace <= 2:
        raise ShowNotPlayable(f"Decision {index + 1} has an unsupported movement pace.")
    if type(decision.ambience) is not bool:
        raise ShowNotPlayable(f"Decision {index + 1} has an invalid ambience setting.")
    if not isinstance(decision.source, str) or not isinstance(decision.prompt, str):
        raise ShowNotPlayable(f"Decision {index + 1} has invalid source information.")
    if decision.source.startswith(("timecode", "lightshow")):
        raise ShowNotPlayable("Timecode and scripted shows cannot be saved as a main show.")
    if not isinstance(decision.confidence, dict) or not isinstance(decision.probabilities, dict):
        raise ShowNotPlayable(f"Decision {index + 1} has invalid confidence information.")
    if not isinstance(decision.featured, str) or len(decision.featured) > 200:
        raise ShowNotPlayable(f"Decision {index + 1} has an invalid featured group.")
    if not isinstance(decision.wall_cells, str) or decision.wall_cells not in {"auto", *uplights.PATTERNS}:
        raise ShowNotPlayable(f"Decision {index + 1} has an unsupported uplight pattern.")
    if not isinstance(decision.sequence, str) or (
        decision.sequence
        and (len(decision.sequence.split()) not in (3, 4) or sequence.parse(decision.sequence) is None)
    ):
        raise ShowNotPlayable(f"Decision {index + 1} has an unsupported sequence.")
    if isinstance(decision.drop_score, bool) or not isinstance(decision.drop_score, (int, float)):
        raise ShowNotPlayable(f"Decision {index + 1} has an invalid drop score.")
    if not math.isfinite(decision.drop_score) or not 0 <= decision.drop_score <= 1:
        raise ShowNotPlayable(f"Decision {index + 1} has an invalid drop score.")
    if (
        len(groups) > 1
        and (decision.grouping in {"solo", "split"} or decision.layer_split == "featured")
        and decision.featured not in {g[key] for g in groups for key in ("name", "cls")}
    ):
        raise ShowNotPlayable(f"Decision {index + 1} names a fixture group that is not in this rig.")


def _validate_timeline(
    analysis: Analysis, sections: list[dict], decisions: list[Decision], groups: list[dict]
) -> list[list[int]]:
    phrases = analysis.phrases
    if not phrases or not sections or len(phrases) != len(decisions):
        raise ShowNotPlayable("The saved show must have a decision for every analysed phrase.")
    if not math.isfinite(analysis.duration) or analysis.duration <= 0:
        raise ShowNotPlayable("The analysed song has an invalid duration.")
    last_end = phrases[0].start
    names = []
    previous = None
    for index, (phrase, decision) in enumerate(zip(phrases, decisions, strict=True)):
        if (
            not math.isfinite(phrase.start)
            or not math.isfinite(phrase.end)
            or phrase.start != last_end
            or phrase.end <= phrase.start
        ):
            raise ShowNotPlayable(f"Phrase {index + 1} does not align with the analysed timeline.")
        _validate_decision(decision, index, phrase, groups)
        last_end = phrase.end
        previous = phrase_section(analysis, index, previous)
        names.append(phrase.manual_section or phrase.part or previous)
    if phrases[0].start >= analysis.duration or last_end <= 0:
        raise ShowNotPlayable("The analysed phrases do not overlap the song.")
    if analysis.hits is not None and analysis.genre == "cinematic":
        raise ShowNotPlayable("Cinematic playback cannot yet reproduce a saved main show.")

    if (
        sections[0]["start"] not in (0, phrases[0].start)
        or sections[-1]["end"] not in (analysis.duration, phrases[-1].end)
    ):
        raise ShowNotPlayable("The saved sections do not cover the analysed timeline.")
    boundaries = [sections[0]["start"], *(phrase.start for phrase in phrases[1:]), sections[-1]["end"]]
    if any(left >= right for left, right in zip(boundaries, boundaries[1:])):
        raise ShowNotPlayable("The analysed phrases cannot be mapped to the visible song.")
    mapped = []
    phrase_index = 0
    for section in sections:
        if section["start"] != boundaries[phrase_index]:
            raise ShowNotPlayable("The saved sections do not align with the analysed phrases.")
        start = phrase_index
        while phrase_index < len(phrases) and boundaries[phrase_index + 1] <= section["end"]:
            phrase_index += 1
        if phrase_index == start or boundaries[phrase_index] != section["end"]:
            raise ShowNotPlayable("A saved section boundary splits an analysed phrase.")
        if any(name != section["name"] for name in names[start:phrase_index]):
            raise ShowNotPlayable("A saved section name no longer matches the analysed form.")
        mapped.append(list(range(start, phrase_index)))
    if phrase_index != len(phrases):
        raise ShowNotPlayable("The saved sections do not cover every analysed phrase.")
    return mapped


def prepare(
    analysis: Analysis,
    audio_path: str | os.PathLike,
    rig: dict,
    application: str,
    settings: dict,
    sections: list[dict],
    plan: list[Decision],
) -> dict:
    """Capture a live plan with Night settings and the current visible song-section snapshot."""
    _audio_available(analysis, audio_path)
    show_settings = copy.deepcopy(settings)
    snapshot = provenance(analysis, audio_path, rig, application, show_settings)
    payload = {
        "version": saved.VERSION,
        "kind": "preprogrammed",
        "duration": analysis.duration,
        "settings": show_settings,
        "sections": copy.deepcopy(sections),
        "generated": [dataclasses.asdict(d) for d in plan],
        "source_generated": [dataclasses.asdict(d) for d in plan],
        "source_settings": copy.deepcopy(show_settings),
        "edits": [],
        "provenance": snapshot,
    }
    saved._validate(payload)
    _, _, groups = _rig_features(rig)
    _validate_timeline(analysis, payload["sections"], plan, groups)
    shaped = arc.shape_plan(
        plan,
        (2, 1, True, False, show_settings["intensity"], prefs.key(show_settings)),
    )
    payload["generated"] = [dataclasses.asdict(d) for d in shaped]
    saved._validate(payload)
    _validate_timeline(analysis, payload["sections"], shaped, groups)
    return payload


def _rules_fallback(analysis: Analysis, audio_path: str | os.PathLike, rig: dict, settings: dict) -> list[Decision]:
    """Make an offline rules plan for explicitly blank shared fields, without saving it."""
    plan = _rules_plan(analysis, audio_path, rig)
    return arc.shape_plan(plan, (2, 1, True, False, settings["intensity"], prefs.key(settings)))


def _rules_plan(analysis: Analysis, audio_path: str | os.PathLike, rig: dict) -> list[Decision]:
    from amadeus.director import RuleDirector, direct
    from amadeus.director.style import style_for
    from amadeus.director.themes import theme_of
    from amadeus.rig.groups import director_groups, has_smoke, laser_list

    played_rig = room.without_room(rig)
    style = style_for(analysis.genre, getattr(analysis, "genre_facts", None))
    director = RuleDirector(
        director_groups(played_rig), laser_list(played_rig), bool(rig.get("screen")), style, theme_of(audio_path),
        has_smoke(played_rig), bool(rig.get("stage", {}).get("outdoor")),
    )
    from amadeus.director import role_looks

    director.role_fields = role_looks.describe(rig)
    return direct(analysis, director, verbose=False)


def resolve(
    record: dict,
    analysis: Analysis,
    audio_path: str | os.PathLike,
    rig: dict,
    application: str,
    *,
    current_sections: list[dict],
    settings: dict | None = None,
    strict: bool = True,
) -> list[Decision]:
    """Resolve a show against the current form, optionally deriving temporary settings without changing it.
    Not `strict`: a changed rig, app version or analysis doesn't matter, as long as the decisions still fit."""
    _audio_available(analysis, audio_path)
    try:
        saved._validate(record)
        show = copy.deepcopy(record)
    except (TypeError, ValueError) as exc:
        raise ShowNotPlayable(f"Saved show is invalid: {exc}") from exc
    if current_sections != show["sections"]:
        raise ShowNotPlayable("Saved show needs review: the visible song form changed.")
    if strict:
        expected = provenance(analysis, audio_path, rig, application, show["settings"])
        changed = [key for key, value in expected.items() if show["provenance"][key] != value]
        old_application, separator, _ = show["provenance"]["application"].rpartition(":")
        if "application" in changed and separator and old_application == application:
            changed[changed.index("application")] = "saved settings"
        if changed:
            raise ShowNotPlayable(f"Saved show needs review: {', '.join(changed)} changed.")
    if not show["generated"]:
        raise ShowNotPlayable("The saved show is an incomplete draft.")
    if show["duration"] != analysis.duration:
        raise ShowNotPlayable("The saved show duration does not match the analysed song.")
    kinds, present_roles, groups = _rig_features(rig)
    def read_decisions(items: list[dict]) -> list[Decision]:
        decisions = []
        for index, data in enumerate(items):
            if not saved.decision_fields_supported(set(data), show["version"]):
                raise ShowNotPlayable(f"Decision {index + 1} is incomplete or has unsupported fields.")
            try:
                decisions.append(Decision(**data))
            except TypeError as exc:
                raise ShowNotPlayable(f"Decision {index + 1} is invalid: {exc}") from exc
        _validate_timeline(analysis, show["sections"], decisions, groups)
        return decisions

    decisions = read_decisions(show["generated"])
    target = show["settings"] if settings is None else copy.deepcopy(settings)
    saved._validate_settings(target)
    if target["ambience"] == "on" and show["settings"]["ambience"] == "off" and show["edits"]:
        normal = resolve(show, analysis, audio_path, rig, application, current_sections=current_sections,
                         settings={**target, "ambience": "off"}, strict=strict)
        ambient = prefs.ambience(normal, "on")
        return [dataclasses.replace(after, head_light="off" if before.head_light == "off" else after.head_light,
                                    par_base="off" if before.par_base == "off" and before.par_accent == "none"
                                    else after.par_base)
                for before, after in zip(normal, ambient, strict=True)]
    if "source_generated" in show:
        source = read_decisions(show["source_generated"])
        original = show.get("source_settings", show["settings"])
        shaped = arc.shape_plan(source, (2, 1, True, False, original["intensity"], prefs.key(original)))
        if [dataclasses.asdict(d) for d in shaped] != [dataclasses.asdict(d) for d in decisions]:
            raise ShowNotPlayable("The generated lighting no longer matches its saved source decisions.")
        if target != show["settings"]:
            decisions = arc.shape_plan(source, (2, 1, True, False, target["intensity"], prefs.key(target)))
    elif target != show["settings"]:
        raise ShowNotPlayable("This older show needs regeneration before its settings can be changed temporarily.")
    section_phrases = _validate_timeline(analysis, show["sections"], decisions, groups)
    if any(d.ambience != (target["ambience"] == "on") for d in decisions):
        raise ShowNotPlayable("The saved ambience setting does not match its decisions.")
    fallback = None
    from amadeus.director import role_looks

    role_fields = role_looks.describe(rig)
    for edit in show["edits"]:
        index, role, values = edit["section"], edit["role"], edit["values"]
        if role != "shared":
            if role not in present_roles or role not in role_fields:
                continue
            if any(decisions[phrase].ambience for phrase in section_phrases[index]) \
                    and any(not ambient_field(role, field) for field in values):
                raise ShowNotPlayable("This control is managed by the Ambience program.")
            for field, value in values.items():
                if field not in role_fields[role]:
                    raise ShowNotPlayable(f"The {field} control is not available for {role} on this rig.")
                if value is None and fallback is None:
                    fallback = _rules_fallback(analysis, audio_path, rig, target)
                    _validate_timeline(analysis, show["sections"], fallback, groups)
            for phrase in section_phrases[index]:
                overrides = copy.deepcopy(decisions[phrase].role_looks)
                chosen = overrides.setdefault(role, {})
                for field, value in values.items():
                    if value == "inherit":
                        chosen.pop(field, None)
                    else:
                        chosen[field] = role_looks.value(fallback[phrase], role, field) if value is None else value
                decisions[phrase] = dataclasses.replace(decisions[phrase], role_looks=overrides)
            continue
        if any(decisions[phrase].ambience for phrase in section_phrases[index]) \
                and any(not ambient_field(role, field) for field in values):
            raise ShowNotPlayable("This control is managed by the Ambience program.")
        changes = {}
        for field, value in values.items():
            if not _applicable(field, kinds):
                continue
            if value is None:
                if fallback is None:
                    fallback = _rules_fallback(analysis, audio_path, rig, target)
                    _validate_timeline(analysis, show["sections"], fallback, groups)
                continue
            changes[field] = value
        for phrase in section_phrases[index]:
            filled = {
                field: getattr(fallback[phrase], field)
                for field, value in values.items()
                if value is None and _applicable(field, kinds)
            } if fallback is not None else {}
            decisions[phrase] = dataclasses.replace(decisions[phrase], **filled, **changes)
    if show.get("feedback") and target["ambience"] != "on":
        from amadeus.show import edit_song

        changes = {item["phrase"]: item["values"] for item in show["feedback"]}
        available = {field["name"]: set(field["choices"]) for field in edit_song.live_fields(rig, decisions)}
        for values in changes.values():
            for field, value in values.items():
                if role_looks.text(value) not in available.get(field, set()):
                    raise ShowNotPlayable(f"Saved feedback has an unsupported {field}.")
        decisions = edit_song.apply_live(decisions, changes)
    _validate_timeline(analysis, show["sections"], decisions, groups)
    return decisions


def _current_form(
    original: Path, source: Path, cache_dir: Path, song_edits: edits.LoadedEdits | None
) -> tuple[Analysis, list[dict]]:
    from amadeus.audio import song_preview
    from amadeus.pipeline import _configure_analysis

    current = song_preview.prepared_form(source, original, cache_dir, saved=song_edits, use_saved=True)
    if current is None:
        raise ShowNotPlayable("The prepared song analysis is missing.")
    current, _, _, _, _ = _configure_analysis(original, "rules", current)
    rows = song_preview.section_rows(current, song_edits)
    return current, [{key: row[key] for key in ("start", "end", "name")} for row in rows]


def _covering(items: list, time: float) -> int:
    """The index of the section or decision that holds `time` (else the nearest one)."""
    start = lambda item: item["start"] if isinstance(item, dict) else item.start  # noqa: E731
    end = lambda item: item["end"] if isinstance(item, dict) else item.end  # noqa: E731
    return min(range(len(items)), key=lambda i: max(start(items[i]) - time, time - end(items[i]), 0.0))


def adapt(
    show: dict, analysis: Analysis, audio_path: str | os.PathLike, rig: dict, application: str,
    sections: list[dict],
) -> dict | None:
    """The show moved onto a changed song form (None: it fits already). A part of the song keeps its lighting and
    manual edits; a part whose section was renamed is planned again by the rules."""
    saved._validate(show)
    timing = [(p.start, p.end) for p in analysis.phrases]
    if show["sections"] == sections and [(d["start"], d["end"]) for d in show["generated"]] == timing:
        return None
    if not show["generated"] or not sections:
        raise ShowNotPlayable("The saved show has no lighting to move to the new sections.")
    old_source = [Decision(**d) for d in show.get("source_generated", show["generated"])]
    old_sections = show["sections"]
    fallback = None
    source = []
    for index, phrase in enumerate(analysis.phrases):
        middle = (phrase.start + phrase.end) / 2
        decision = old_source[_covering(old_source, middle)]
        before = old_sections[_covering(old_sections, (decision.start + decision.end) / 2)]["name"]
        if sections[_covering(sections, middle)]["name"] != before:
            if fallback is None:
                fallback = _rules_plan(analysis, audio_path, rig)
            decision = fallback[index]
        source.append(dataclasses.replace(decision, phrase=index, start=phrase.start, end=phrase.end))
    manual = []
    for index, section in enumerate(sections):
        overlapping = [
            old for old, previous in enumerate(old_sections)
            if previous["start"] < section["end"] and section["start"] < previous["end"]
        ]
        # Retained edges identify moves and splits; a merged interval keeps the section at its original start.
        old = max(overlapping, key=lambda old: (
            old_sections[old]["start"] == section["start"], old_sections[old]["end"] == section["end"],
            min(old_sections[old]["end"], section["end"]) - max(old_sections[old]["start"], section["start"]),
        )) if overlapping else _covering(old_sections, (section["start"] + section["end"]) / 2)
        manual += [{**copy.deepcopy(e), "section": index} for e in show["edits"] if e["section"] == old]
    settings = show["settings"]
    source_settings = show.get("source_settings", settings)
    shaped = arc.shape_plan(source, (2, 1, True, False, source_settings["intensity"], prefs.key(source_settings)))
    result = {
        "version": saved.VERSION,
        "kind": "preprogrammed",
        "duration": analysis.duration,
        "settings": copy.deepcopy(settings),
        "sections": copy.deepcopy(sections),
        "generated": [dataclasses.asdict(d) for d in shaped],
        "source_generated": [dataclasses.asdict(d) for d in source],
        "source_settings": copy.deepcopy(source_settings),
        "edits": manual,
        "provenance": provenance(analysis, audio_path, rig, application, settings),
    }
    if show.get("feedback"):
        old_feedback = {item["phrase"]: item["values"] for item in show["feedback"]}
        carried = []
        for index, phrase in enumerate(analysis.phrases):
            middle = (phrase.start + phrase.end) / 2
            old_index = _covering(old_source, middle)
            before = old_sections[_covering(old_sections, middle)]["name"]
            if old_index in old_feedback and sections[_covering(sections, middle)]["name"] == before:
                carried.append({"phrase": index, "values": copy.deepcopy(old_feedback[old_index])})
        if carried:
            result["feedback"] = carried
    saved._validate(result)
    return result


def refresh(
    track: edits.Track, rig_id: str, scope: str, show: saved.SavedShow, analysis: Analysis,
    audio_path: str | os.PathLike, rig: dict, application: str, sections: list[dict],
) -> saved.SavedShow:
    """Keep the saved show in step with the song's sections, as a new revision when they changed."""
    moved = adapt(show.data, analysis, audio_path, rig, application, sections)
    if moved is None:
        return show
    resolve(moved, analysis, audio_path, rig, application, current_sections=sections, strict=False)
    return saved.save(track, rig_id, scope, moved, show.revision)


@dataclasses.dataclass(frozen=True)
class LiveShow:
    revision: str
    analysis: Analysis
    plan: list[Decision]
    intensity: int
    record: dict | None = None
    sections: list[dict] | None = None
    special_moments: tuple[special_moments.SpecialMoment, ...] = ()


def _record(audio_path: str | os.PathLike, selection: Selection):
    """The song's saved show for this set and rig, with what it is filed under."""
    track = edits.identify(Path(audio_path))
    rig_id = saved.rig_identifier(selection)
    with edits._guard(track, None):
        edits._check(track)
        song_edits = edits._load(track, None)
        scope = "copy" if track.parent or song_edits is not None and song_edits.scope == "copy" else "shared"
        return track, rig_id, scope, song_edits, saved.load(track, rig_id, scope)


def saved_revision(audio_path: str | os.PathLike, selection: Selection) -> str | None:
    show = _record(audio_path, selection)[4]
    return None if show is None else show.revision


def load_live(
    audio_path: str | os.PathLike, selection: Selection, rig: dict, application: str, cache_dir: Path,
) -> LiveShow | None:
    """Read the performance's saved show without writing it; adapt changed sections in memory only."""
    from amadeus.audio import analysis as audio_analysis

    original = Path(audio_path)
    track, rig_id, scope, song_edits, show = _record(original, selection)
    if show is None:
        return None
    source = audio_analysis.readable_audio(original, cache_dir)
    current, sections = _current_form(original, source, cache_dir, song_edits)
    record = adapt(show.data, current, original, rig, application, sections) or show.data
    plan = resolve(record, current, original, rig, application, current_sections=sections, strict=False)
    moments, revision = special_moments.load(track, current.duration, sections, scope=scope)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits or saved.load(track, rig_id, scope) != show:
            raise ShowNotPlayable("The saved song or lighting show changed while it was loading.")
        if special_moments.load(track, current.duration, sections, scope=scope) != (moments, revision):
            raise ShowNotPlayable("Special moments changed while the show was loading.")
    return LiveShow(show.revision, current, plan, show.data["settings"]["intensity"], record, sections, moments)


def load_engine(
    audio_path: str | os.PathLike, selection: Selection, rig: dict, application: str, cache_dir: Path,
    *, real_output: bool = False, settings: dict | None = None,
) -> PreparedPlayback | None:
    """Load a compatible saved show with optional temporary settings, without changing its record."""
    from amadeus.audio import analysis as audio_analysis

    original = Path(audio_path)
    track, rig_id, scope, song_edits, show = _record(original, selection)
    if show is None:
        return None
    source = audio_analysis.readable_audio(original, cache_dir)
    current, sections = _current_form(original, source, cache_dir, song_edits)
    moments, moment_revision = special_moments.load(track, current.duration, sections, scope=scope)
    target = copy.deepcopy(show.data["settings"] if settings is None else settings)
    plan = resolve(show.data, current, original, rig, application, current_sections=sections, settings=target)
    engine = Engine(
        current, plan, rig, real_output=real_output, fog_carry=True, level=target["intensity"],
        special_moments=moments, special_moment_sections=sections,
    )
    latest, latest_sections = _current_form(original, source, cache_dir, song_edits)
    resolve(show.data, latest, original, rig, application, current_sections=latest_sections, settings=target)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits or saved.load(track, rig_id, scope) != show:
            raise ShowNotPlayable("The saved song or lighting show changed while it was loading.")
        if special_moments.load(track, latest.duration, latest_sections, scope=scope) != (moments, moment_revision):
            raise ShowNotPlayable("Special moments changed while the show was loading.")
    return PreparedPlayback(show.revision, current, plan, engine)
