"""From a track to a show: analysis, the director's plan (cached), and the instrument separation."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from amadeus import aikey, paths, system
from amadeus.audio.analysis import analyze, cache_paths, readable_audio
from amadeus.director import (
    MODEL,
    PROMPT_VERSION,
    OllamaDirector,
    OpenAIDirector,
    RuleDirector,
    direct,
    load_plan,
    save_plan,
)
from amadeus.director.astra import NAME as ASTRA
from amadeus.director.astra import PLAN_VERSION as ASTRA_VERSION
from amadeus.director.astra import AstraDirector, recut
from amadeus.director.cinematic import NAME as CINEMATIC
from amadeus.director.cinematic import CinematicDirector
from amadeus.director.lightshow import NAME as LIGHTSHOW
from amadeus.director.lightshow import LightshowDirector
from amadeus.director.style import style_for
from amadeus.director.themes import theme_of
from amadeus.director.timecode import NAME as TIMECODE
from amadeus.director.timecode import VERSION as TIMECODE_VERSION
from amadeus.director.timecode import TimecodeDirector
from amadeus.rig.groups import director_groups, director_other_groups, director_signature, has_smoke, laser_list

CACHE = paths.CACHE

# Ollama answers one request at a time: two tracks directed at once would each take twice as long. One track at a
# time, so the first one asked for (the one playing) is ready soonest.
LOCAL_MODEL = threading.Lock()


def pick_director(name: str, wav: Path | None = None, redo: bool = False, tempo: str | None = None) -> str:
    """The director to use: 'auto' is the Decisions API with a key, else the rules."""
    if name == "openai" and not os.environ.get("OPENAI_API_KEY"):
        if wav is not None and not redo and plan_path(wav, "openai", tempo).exists():
            return name  # an AI plan is already cached: no API calls needed
        raise SystemExit(
            "--director openai needs OPENAI_API_KEY: export it in this shell, or put "
            "OPENAI_API_KEY=sk-... in a .env file in the project folder"
        )
    if name == "auto":
        if os.environ.get("OPENAI_API_KEY"):
            return "openai"
        print(
            "OPENAI_API_KEY not set → using the rule-based director. "
            "Set the key (or pass --director openai) to let the Decisions API decide."
        )
        return "rules"
    return name


def normalize_director(director: str) -> str:
    """'ollama' is short for the default local decision model."""
    return "ollama:nimble" if director == "ollama" else director


def _file_tag(director: str) -> str:
    if director == TIMECODE:  # (its own version: a timecode plan names a song's parts since 2)
        return f"{TIMECODE}{TIMECODE_VERSION}"
    if director == ASTRA:
        return f"{ASTRA}{ASTRA_VERSION}"
    return director.replace(":", "-").replace("/", "-")


def plan_path(wav: Path, director: str, tempo: str | None = None, layout: str | None = None) -> Path:
    """Where a track's plan is cached. `layout`: the rig's group/laser/screen signature (None: a plain rig)."""
    director = normalize_director(director)
    base = cache_paths(readable_audio(wav, CACHE), CACHE, tempo)[0].name.removesuffix(".analysis.npz")
    suffix = f".{layout}" if layout else ""
    tail = f".{_file_tag(director)}.v{PROMPT_VERSION}{suffix}.plan.json"
    return system.fit(CACHE, base, tail, name_room=DECISIONS_ROOM, path_room=10)


DECISIONS_ROOM = 40  # (the model's decisions cache sits next to the plan with a longer tail)


def _sections_key(a) -> str:
    """The track's sections (they can change once its instruments are separated: vocal lead-ins), for the plan
    cache: a plan always fits the sections it was made for."""
    import hashlib

    if any(p.manual_section for p in a.phrases):
        from amadeus.audio.edits import plan_signature

        key = "u2" + plan_signature(a)
    else:
        starts = ",".join(f"{p.start:.2f}" for p in a.phrases)
        key = "p" + hashlib.sha1(starts.encode()).hexdigest()[:6]
    if any(p.manual_section in ("prechorus", "instrumental") or p.part in ("prechorus", "instrumental")
           for p in a.phrases):
        key += "-songparts1"
    if any(p.manual_section in ("instrumental", "instrumental2", "verse2", "middle")
           or p.part == "instrumental" for p in a.phrases):
        key += "-songparts2"
    if getattr(a, "genre_source", "") == "you":
        key += f"-g{a.genre}"
    if getattr(a, "lighting_grid_signature", ""):
        key += f"-b{a.lighting_grid_signature}"
    return key


def _uncut(analysis):
    """A copy with our own phrases (one cut by Astra for the show it plays has its blocks)."""
    a = copy.copy(analysis)
    if getattr(a, "own_phrases", None):
        a.phrases, a.own_phrases = a.own_phrases, None
    return a


def _parts(a, d, partly):
    """What Astra's director calls while its answer comes in: `partly` of `get_plan`."""

    def make(said, analysis=None):
        b = _uncut(a if analysis is None else analysis)
        b.style = a.style
        return b, direct(b, d.part(b, said), verbose=False)

    return lambda said, until: partly(until, lambda analysis=None: make(said, analysis))


def _configure_analysis(wav: Path, director: str, a, style_genre=None):
    """Apply the lighting grid and style without reading or generating a plan."""
    from amadeus.audio import beatgrid_source, vdj_grid

    a = vdj_grid.detected(a)
    if vdj_grid.lighting_enabled():
        imported = beatgrid_source.find(Path(wav), a.duration)
        if imported.grid is not None:
            try:
                a = vdj_grid.for_lighting(a, imported.grid)
                print(f"  Lighting beatgrid: {'Mixxx' if imported.status == 'mixxx' else 'VirtualDJ'}", flush=True)
            except ValueError as exc:
                print(f"  DJ beatgrid unavailable: {exc}; using Amadeus analysis", flush=True)
        elif imported.status not in ("missing", "mixxx_missing", "djay"):
            print(f"  DJ beatgrid unavailable ({imported.status}); using Amadeus analysis", flush=True)
    if director in (LIGHTSHOW, TIMECODE):
        if a.hits is None:
            from amadeus.audio import hits

            a.hits = hits.aligned(hits.load_or_detect(a.path), a.onsets)
    elif a.genre == CINEMATIC and director != ASTRA:
        director = CINEMATIC
    film = director == ASTRA and a.genre == CINEMATIC
    programmed = film or director in (CINEMATIC, LIGHTSHOW, TIMECODE)
    genre = style_genre(a) if callable(style_genre) else (style_genre or a.genre)
    style = style_for(genre, getattr(a, "genre_facts", None)) if not programmed else None
    a.style = style.genre if style else ""
    return a, director, film, programmed, style


def get_plan(
    wav: Path,
    director: str,
    redo: bool,
    tempo: str | None = None,
    cancel=None,
    rig: dict | None = None,
    progress=None,
    style_genre=None,
    saved_only: bool = False,
    analysis=None,
    partly=None,
    listen: bool = False,
    genre_override: str | None = None,
):
    """Analysis + plan for a track. With a rig of several head groups, the director also decides how the
    groups work together (and the plan is cached per group layout).

    The plan follows the house style of the track's genre, or of `style_genre`: a genre, or a function of the
    analysis giving one (a live set's genre, amadeus/director/style.py). The plan is cached per style.

    `saved_only`: OpenAI is chosen and there is no key: its plan only when an earlier answer of its is saved, else
    None (the rules would stand in for every phrase, and their plan is there already). Astra: a saved plan, or one
    made from its saved answer.
    `analysis`: the track's, just made (its helper process, show/helper.py).
    `partly(until, make)`: called while Astra's answer comes in, each time there is more of it: enough up to `until`
    seconds into the song. `make(analysis)` gives the analysis and the plan of that much (the analysis as it is by
    then, when there is a newer one).
    `listen`: only ask Astra, and give its answer (None: none) in place of a plan: what is measured of the track isn't
    all there yet, the plan is made from the saved answer when it is."""
    director = normalize_director(director)
    a = _uncut(analysis) if analysis is not None else analyze(wav, CACHE, tempo=tempo)
    if hasattr(a, "_live_genre_base"):
        a = copy.copy(a)
        a.genre, a.genre_source, a.genre_facts = a._live_genre_base
        del a._live_genre_base
        del a._live_genre_choice
    if genre_override is not None:
        from amadeus.audio import genre

        if genre_override not in genre.GENRES:
            raise ValueError("Choose a supported song genre.")
        a = copy.copy(a)
        a._live_genre_base = (a.genre, a.genre_source, getattr(a, "genre_facts", {}))
        a._live_genre_choice = genre_override
        a.genre, a.genre_source, a.genre_facts = genre_override, "you", {}
    a, director, film, programmed, style = _configure_analysis(wav, director, a, style_genre)
    theme = theme_of(wav) if not programmed else None
    from amadeus.show.room import without_room

    played_rig = without_room(rig) if rig else None
    groups = director_groups(played_rig) if played_rig else []
    other_groups = director_other_groups(played_rig, groups) if played_rig else []
    from amadeus.director import role_looks

    role_fields = role_looks.describe(played_rig) if played_rig else {}
    lasers = laser_list(played_rig) if played_rig else []
    screen = bool(rig and rig.get("screen"))
    fog = has_smoke(played_rig) if played_rig else False
    outdoor = bool(rig and rig.get("stage", {}).get("outdoor"))
    layout = "-".join(
        x
        for x in (
            director_signature(groups, other_groups),
            "roles" + hashlib.sha1(json.dumps(role_fields, sort_keys=True).encode()).hexdigest()[:12]
            if role_fields else None,
            f"l{len(lasers)}" if lasers else None,
            "scr" if screen else None,
            "fog" if fog else None,
            "out" if outdoor else None,
            "-".join(x for x in (f"s{style.genre}", style.flavour, style.beat) if x)
            if style
            else None,  # (new beat: replan)
            f"t{theme}" if theme else None,
            _sections_key(a),
        )
        if x
    )
    path = plan_path(wav, director, tempo, layout or None)
    model_plan = director in ("openai", ASTRA) or director.startswith("ollama")
    if path.exists() and not redo and not listen:
        plan = load_plan(path)
        if not (model_plan and aikey.stood_in(plan, director)):  # (one saved by an older version, rules inside)
            if director == ASTRA:  # (its own blocks)
                recut(a, [d.start for d in plan])
            return a, plan
    if director == ASTRA:  # (an experiment: one answer for the whole song, by ear)
        d = AstraDirector(groups, lasers, screen, style, theme, fog, outdoor, film, other_groups)
        if saved_only and not d.cache_file(Path(a.path)).exists():
            return a, None
        if listen:
            d.partly = _parts(a, d, partly) if partly is not None else None
            return a, d.ask(a)
    base = plan_path(wav, director, tempo).name.split(f".{_file_tag(director)}.")[0]
    if saved_only and director == "openai" and not (CACHE / f"{base}.decisions-cache.json").exists():
        return a, None
    model = f" ({MODEL})" if director == "openai" else ""
    print(f"Directing {len(a.phrases)} phrases with the {director} director{model} …")
    if director == CINEMATIC:
        d = CinematicDirector()
    elif director == LIGHTSHOW:
        d = LightshowDirector()
    elif director == TIMECODE:
        d = TimecodeDirector()
    elif director == "openai":
        d = OpenAIDirector(
            CACHE / f"{base}.decisions-cache.json",
            groups=groups,
            lasers=lasers,
            screen=screen,
            style=style,
            theme=theme,
            fog=fog,
            outdoor=outdoor,
            other_groups=other_groups,
            role_fields=role_fields,
        )
    elif director == ASTRA:
        d.partly = _parts(a, d, partly) if partly is not None else None
        d.prepare(a)
    elif director.startswith("ollama"):
        model = director.split(":", 1)[1] if ":" in director else "nimble"
        cache = CACHE / f"{base}.{_file_tag(director)}.decisions-cache.json"
        d = OllamaDirector(
            cache,
            model,
            groups=groups,
            lasers=lasers,
            screen=screen,
            style=style,
            theme=theme,
            fog=fog,
            outdoor=outdoor,
            other_groups=other_groups,
            role_fields=role_fields,
        )
    else:
        d = RuleDirector(groups, lasers, screen, style, theme, fog, outdoor)
        d.role_fields = role_fields
    if isinstance(d, OllamaDirector):
        with LOCAL_MODEL:
            plan = direct(a, d, cancel=cancel, progress=progress)
    else:
        plan = direct(a, d, cancel=cancel, progress=progress)
    if model_plan and aikey.stood_in(plan, director):
        return a, plan  # not kept: once the model answers again (credit added, a new key) it plans this track
    save_plan(plan, path)
    print(f"Plan saved to {path}")
    return a, plan


def separate_now(wav: Path):
    """Offline (play/direct): separate the instruments first, in its own process; nothing is playing yet."""
    from amadeus.audio import stems as stemlib

    if not stemlib.available():
        return
    src = readable_audio(wav, CACHE)
    if stemlib.load_notes(src) is not None:
        return
    print(f"Separating instruments of {wav.name} (once) …", flush=True)
    t0 = time.monotonic()
    stemlib.start_background(src).wait()
    print(f"  {'done' if stemlib.load_notes(src) is not None else 'not available'} in {time.monotonic() - t0:.0f} s")
