"""Explicit offline preparation of a song's main lighting show."""

from __future__ import annotations

import contextlib
import json
import sys
from importlib.metadata import version
from pathlib import Path

from amadeus import aikey, paths
from amadeus.audio import edits, song_preview, song_section_edit
from amadeus.rig import store
from amadeus.rig.loader import load_rig
from amadeus.show import playback, saved


def _scope(track: edits.Track, song_edits: edits.LoadedEdits | None) -> str:
    return "copy" if track.parent or song_edits is not None and song_edits.scope == "copy" else "shared"


def _context(path: str | Path, snapshot: dict, cache: Path):
    original, track, song_edits, duration, source = song_section_edit._context(path, snapshot, cache)
    if edits.load(track) != song_edits:
        raise ValueError("Song sections changed since opening. Reopen the song and try again.")
    return original, track, song_edits, duration, source


def _selection(value: dict | None) -> store.Selection:
    if value is None:
        return store.current()
    if (
        not isinstance(value, dict) or set(value) != {"rig", "set"}
        or not isinstance(value["rig"], str) or not isinstance(value["set"], str)
        or not value["rig"] or not value["set"]
        or store.safe_name(value["rig"]) != value["rig"] or store.safe_name(value["set"]) != value["set"]
    ):
        raise ValueError("Choose a valid set and rig.")
    return store.current(value["rig"], value["set"])


def inspect(path: str | Path, snapshot: dict, cache: Path = paths.CACHE, *, selection: dict | None = None) -> dict:
    """Find the current song/rig show without creating or replacing it."""
    _, track, song_edits, _, _ = _context(path, snapshot, cache)
    chosen = _selection(selection)
    rig_id = saved.rig_identifier(chosen)
    scope = _scope(track, song_edits)
    current = saved.load(track, rig_id, scope)
    song, location, _ = saved._key(track, rig_id, scope)
    return {
        "rig": rig_id,
        "rig_label": chosen.label,
        "song_key": json.dumps([song, location], separators=(",", ":")),
        "revision": current.revision if current else None,
        "settings": current.data["settings"] if current else None,
    }


def _write_timecode(original: Path, chosen: store.Selection) -> str | None:
    """Write the song's timecode show beside its regular one; why it couldn't be, else None."""
    from amadeus.timecode import build

    try:
        build.run(original, chosen, quiet=True, by="amadeus")
    except (Exception, SystemExit) as e:  # noqa: BLE001 - the regular show is saved either way
        return str(e) or type(e).__name__
    return None


def follow(path: str | Path, snapshot: dict, cache: Path = paths.CACHE, *, selection: dict | None = None) -> dict:
    """After the song's sections were saved: move its regular show onto them and write its timecode show again."""
    from amadeus.timecode import songs

    original, track, song_edits, _, source = _context(path, snapshot, cache)
    chosen = _selection(selection)
    rig_id = saved.rig_identifier(chosen)
    scope = _scope(track, song_edits)
    rig = load_rig(chosen)
    result = {"show": False, "timecode": False, "timecode_error": None}
    show = saved.load(track, rig_id, scope)
    if show is not None:
        analysis, sections = playback._current_form(original, source, cache, song_edits)
        playback.refresh(track, rig_id, scope, show, analysis, original, rig, version("amadeus-dmx"), sections)
        result["show"] = True
    if songs.saved([str(original)], rig):
        result["timecode_error"] = _write_timecode(original, chosen)
        result["timecode"] = result["timecode_error"] is None
    return result


def _checked_form(original, source, cache, song_edits, duration, expected_rows):
    analysis = song_preview.prepared_form(source, original, cache, saved=song_edits, use_saved=True)
    if analysis is None or abs(analysis.duration - duration) > song_section_edit.BOUNDARY_TOLERANCE:
        raise ValueError("The song analysis is missing or changed. Prepare the song again.")
    if song_preview.section_rows(analysis, song_edits) != expected_rows:
        raise ValueError("The song form changed. Reopen the song and try again.")
    return analysis


def generate_versions(
    path: str | Path, snapshot: dict, expected_rows: list, settings: dict, rig_id: str, expected: str | None,
    cache: Path = paths.CACHE, *, selection: dict | None = None, director: str | None = None, blank: bool = False,
    regular: bool = True, timecode: bool = False,
) -> dict:
    """Prepare only the explicitly chosen versions; a timecode-only request never edits regular lighting."""
    if type(regular) is not bool or type(timecode) is not bool or not (regular or timecode):
        raise ValueError("Choose a regular show, a timecode show, or both.")
    saved._validate_settings(settings)
    if not isinstance(expected_rows, list) or type(blank) is not bool:
        raise ValueError("Invalid lighting preparation request.")
    if blank and not regular:
        raise ValueError("Blank lighting choices apply only to regular shows.")
    chosen = _selection(selection)
    result = {"revision": None, "regular": False, "timecode": False, "timecode_error": None}
    if regular:
        show = generate(path, snapshot, expected_rows, settings, rig_id, expected, cache,
                        selection=selection, director=director, blank=blank)
        result.update(revision=show.revision, regular=True)
    else:
        original, track, song_edits, duration, source = _context(path, snapshot, cache)
        if saved.rig_identifier(chosen) != rig_id:
            raise ValueError("The active set or rig changed. Reopen the generation dialog.")
        _checked_form(original, source, cache, song_edits, duration, expected_rows)
        edits._check(track)
    if timecode:
        result["timecode_error"] = (
            "The active set or rig changed before timecode generation. Reopen the generation dialog."
            if _selection(selection) != chosen else _write_timecode(Path(path), chosen)
        )
        result["timecode"] = result["timecode_error"] is None
        if not regular and result["timecode_error"] is not None:
            raise ValueError(f"Timecode show could not be written: {result['timecode_error']}")
    return result


def generate(
    path: str | Path, snapshot: dict, expected_rows: list, settings: dict, rig_id: str, expected: str | None,
    cache: Path = paths.CACHE, *, selection: dict | None = None, director: str | None = None, blank: bool = False,
) -> saved.SavedShow:
    """Generate the show with the set's director, replacing only the revision explicitly confirmed by the caller."""
    from amadeus.pipeline import get_plan, normalize_director

    if expected is not None and (not isinstance(expected, str) or not expected):
        raise ValueError("Invalid lighting show revision.")
    if not isinstance(expected_rows, list):
        raise ValueError("Invalid song form snapshot.")
    saved._validate_settings(settings)
    if type(blank) is not bool:
        raise ValueError("Invalid lighting draft option.")
    if blank and settings["ambience"] != "off":
        raise ValueError("Blank lighting drafts cannot use ambience.")
    original, track, song_edits, duration, source = _context(path, snapshot, cache)
    chosen = _selection(selection)
    if saved.rig_identifier(chosen) != rig_id:
        raise ValueError("The active set or rig changed. Reopen the generation dialog.")
    scope = _scope(track, song_edits)
    current = saved.load(track, rig_id, scope)
    if (current.revision if current else None) != expected:
        raise saved.ShowConflict("Lighting show changed since the generation dialog opened.")
    rig = load_rig(chosen)
    analysis = _checked_form(original, source, cache, song_edits, duration, expected_rows)
    if analysis.genre == "cinematic":
        raise ValueError("Pre-programmed cinematic shows are not supported yet.")
    selected_director = "rules" if blank else rig.get("director", "rules") if director is None else director
    if not isinstance(selected_director, str):
        raise ValueError("Choose a valid lighting director.")
    director = normalize_director(selected_director)
    if director not in ("rules", "openai") and not director.startswith("ollama:"):
        raise ValueError("Choose rules, OpenAI or an Ollama model to generate lighting.")
    if director.startswith("ollama:") and not director.removeprefix("ollama:").strip():
        raise ValueError("Choose an Ollama model to generate lighting.")
    # (a model's saved answer for this form is reused: asking again costs money and gives another show)
    analysis, plan = get_plan(original, director, director == "rules", rig=rig, analysis=analysis)
    if director != "rules" and aikey.stood_in(plan, director):
        raise ValueError(f"The {director} director didn't answer. Try again, or choose rules in the generation dialog.")
    rows = song_preview.section_rows(analysis, song_edits)
    if rows != expected_rows:
        raise ValueError("The song form changed during generation.")
    sections = [{key: row[key] for key in ("start", "end", "name")} for row in rows]
    record = playback.prepare(analysis, original, rig, version("amadeus-dmx"), settings, sections, plan)
    if blank:
        from amadeus.show.edit_song import editable_fields

        fields = editable_fields(rig)
        if not fields:
            raise ValueError("This rig has no supported show fixtures to edit.")
        record = saved.edit_values(record, list(range(len(sections))), "shared", dict.fromkeys(fields))
    playback.resolve(record, analysis, original, rig, version("amadeus-dmx"), current_sections=sections)
    latest, latest_sections = playback._current_form(original, source, cache, song_edits)
    playback.resolve(record, latest, original, rig, version("amadeus-dmx"), current_sections=latest_sections)
    with edits._guard(track, None):
        edits._check(track)
        if edits._load(track, None) != song_edits:
            raise ValueError("Song sections changed during generation.")
        if _selection(selection) != chosen or load_rig(chosen) != rig:
            raise ValueError("The active set or rig changed during generation.")
        return saved.save(track, rig_id, scope, record, expected)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file.")
    request = json.load(sys.stdin)
    paths.load_dotenv()  # (a key kept in .env, as the live show reads it)
    with contextlib.redirect_stdout(sys.stderr):
        if set(request) in ({"action", "snapshot"}, {"action", "snapshot", "selection"}) and (
            request["action"] == "inspect"
        ):
            result = inspect(sys.argv[1], request["snapshot"], selection=request.get("selection"))
        elif set(request) - {"regular"} in (
            {"action", "snapshot", "expected_rows", "settings", "rig", "revision", "timecode"},
            {"action", "snapshot", "expected_rows", "settings", "rig", "revision", "timecode", "selection"},
            {"action", "snapshot", "expected_rows", "settings", "rig", "revision", "timecode", "selection", "director"},
            {"action", "snapshot", "expected_rows", "settings", "rig", "revision", "timecode", "selection", "director",
             "blank"},
        ) and (
            request["action"] == "generate" and type(request["timecode"]) is bool
        ):
            result = generate_versions(sys.argv[1], request["snapshot"], request["expected_rows"], request["settings"],
                                       request["rig"], request["revision"], selection=request.get("selection"),
                                       director=request.get("director"), blank=request.get("blank", False),
                                       regular=request.get("regular", True), timecode=request["timecode"])
        elif set(request) == {"action", "snapshot", "selection"} and request["action"] == "follow":
            result = follow(sys.argv[1], request["snapshot"], selection=request["selection"])
        else:
            raise ValueError("Invalid lighting show preparation request.")
    json.dump({"ok": True, **result}, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
