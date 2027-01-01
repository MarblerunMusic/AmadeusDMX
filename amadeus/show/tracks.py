"""A light show per track: analysis and plan built in the background the first time a track appears."""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

from amadeus import aikey, paths
from amadeus.audio import beatgrid_source, edits, genre, vdj_grid
from amadeus.director.astra import NAME as ASTRA
from amadeus.director.cinematic import NAME as CINEMATIC
from amadeus.director.style import SetGenre
from amadeus.director.timecode import NAME as SHOW_PIECE
from amadeus.engine import Engine
from amadeus.engine.timing import TimingMixin
from amadeus.show import prefs
from amadeus.show import saved as saved_shows
from amadeus.show.jobs import PLAN, SHOW, STEMS, Jobs

MOVES = ("calm", "moderate", "as directed")
WRITING_S = 1.0  # a show takes longer than this to write: its deck and the log say so
AS_MADE = (2, 1, True, False, 2)  # a plan as its director made it (show/arc.py, plan_shape)
SLOW_S = 60.0  # a show still being written after this long: the log says what may help
PART_AHEAD_S = 45.0  # part of Astra's show plays when it says enough for this much of the song from here…
PART_ENDS_S = 25.0  # …and the next, longer part when less than this is left of it
RETRY_S = 30.0  # a track that couldn't be prepared is tried again this much later (not for every packet)
LOOK_S = 1.0  # how often a running show looks for newly saved sections, genres and shows
SAVED = "saved"  # plays the show prepared in the Songs tab (show/playback.py): no director


def _saved_stamp() -> tuple:
    """Changes whenever a section edit, genre choice, lighting show or the beatgrid setting is saved (cheap: no file
    is read)."""
    from amadeus.audio import special_moments

    files = (edits.DIR / "shared", edits.DIR / "copies", genre.OVERRIDES, paths.CONFIG / "beatgrid.json",
             saved_shows.DATABASE, special_moments.DATABASE)  # fmt: skip
    return tuple(p.stat().st_mtime_ns if p.exists() else None for p in files)


def _saved_choices(file: str) -> tuple | None:
    """The genre and sections saved for this song (None: they can't be read; preparing it reports why)."""
    try:
        saved = edits.load_file(file) if edits.DIR.exists() else None
        return genre.track_override(file), saved.edits.sections if saved else None
    except Exception:  # noqa: BLE001 - a bad record must never stop the show
        return None


def _grid_changed(file: str, a) -> bool:
    """Is the selected DJ beatgrid no longer the one its show was built with?"""
    grid = None
    if vdj_grid.lighting_enabled():
        grid = beatgrid_source.find(Path(file), a.duration).grid
    used = getattr(a, "lighting_grid_signature", "")
    return used != (vdj_grid.signature(*grid.times(a.duration)) if grid else "")


class GiveWay(Exception):
    """This track's separation stops for one that matters more now."""


class TrackShows:
    """Analysis + plan + engine per track, built in the background the first time a track appears."""

    def __init__(
        self, rig: dict, director: str, cache: Path, real_output: bool = False, wall_only: bool = False, helpers=None,
        selection=None,
    ):
        """`helpers` (show/helper.py): processes for the heavy work, beside a running light loop; None: done here.
        `selection` (rig/store.py): the set and rig, whose prepared shows play as they were saved."""
        self.rig, self.director, self.cache = rig, director, cache
        self.selection = selection
        self.prepared: dict[str, tuple] = {}  # file → (revision, intensity) of the saved show it plays
        self.bases = {}  # file → the read-only saved show, before temporary preferences or the arc
        self.use_song_settings = True
        self.live_settings: dict[str, dict] = {}  # overrides for this load only, never written to a show
        self.settings_errors: dict[str, str] = {}
        self.requested_shapes: dict[str, tuple] = {}
        self.moment_choices: dict[str, tuple] = {}
        self.settings_tokens: dict[str, str] = {}
        self.live_controls: dict[str, dict[int, dict]] = {}
        self.feedback_controls: dict[str, dict[int, dict]] = {}
        self.feedback_versions: dict[str, str] = {}
        self.feedback_pending: dict[str, str] = {}
        self.live_genres: dict[str, str] = {}
        self.genre_versions: dict[str, int] = {}
        self.real_output = real_output
        self.wall_only = wall_only
        self.helpers = helpers
        self.shows: dict[str, tuple] = {}  # file → (analysis, plan, engine, director used)
        self.pending: set[str] = set()
        self.scoring: dict[str, bool] = {}  # tracks GPT-6.3 Astra was asked to score (once each): still listening?
        self.scored: dict[str, str] = {}  # …as what: a groove or calm music (reading.kind_of)
        self.asked: dict[tuple, bool] = {}  # (track, named show) GPT-6.3 Astra was asked to direct: still listening?
        self.early: set[str] = set()  # …asked while the track's instruments were still being separated
        self.making: set[str] = set()  # a show of part of its answer is being made for these
        self.heard: set[str] = set()  # tracks with its plan
        self.at: dict[str, float] = {}  # file → where it plays, in seconds (the live loop says so)
        self.parts: dict[str, float] = {}  # file → until where the show made of part of Astra's answer goes
        self.reshaping: set[str] = set()  # tracks being planned again for a new shape (the night card says so)
        self.failed: dict[str, float] = {}  # file → when preparing it last failed
        self.stood_in: dict[str, float] = {}  # file → when the rules last stood in for the model (asked again later)
        self.status: dict[str, dict] = {}  # file → progress per step, for the visualiser
        self.pool = Jobs()  # (the playing track first)
        self.lock = threading.Lock()
        self.remembering = threading.Lock()
        self.set_genre = SetGenre()  # the set's genre: tracks of a genre share a house style
        self.shape = (2, 1, True, False, 2)  # the show arc's shape for the plans (show/arc.py, plan_shape)
        self.night_settings = {"intensity": 2, **prefs.DEFAULT}
        self.directed: dict[str, list] = {}  # file → the director's plan, before calming
        self.timecoded: dict[str, bool] = {}  # file → its song plays as a timecode show (timecode/songs.py)
        self.lightshow = False
        self.songs: list[dict] = []  # those songs, for the apps' list: a new list when one changed or was written
        self.named = ""  # the DJ's named show (director/style.py, NAMED): every track lit in it
        self.choices: dict[str, tuple | None] = {}  # file → the saved genre and sections its show was built with
        self.loaded: set[str] = set()  # the files on the decks at the last look
        self.following_loads = False
        self.unchecked: set[str] = set()  # loaded files whose saved choices may have changed
        self.stamp, self.looked = _saved_stamp(), time.monotonic()
        from amadeus.show import looklog
        from amadeus.show.repertoire import Repertoire

        self.repertoire = Repertoire(lambda since: looklog.read(since=since))  # tonight's head movements

    def _style_genre(self, file: str, director: str = ""):
        if self.named:
            return self.named
        if file in self.live_genres:
            return self.live_genres[file]
        if director == ASTRA:  # (the track's own: another set around it is no reason to pay for it again)
            return None
        return lambda a: self.set_genre.genre_for(file, a.genre, a.genre_source)

    def wanted(self, file: str = "") -> str:
        """The director the tracks are planned by: the decision model. For `file`: the timecode show's when that song
        is switched on, Astra once it has heard that track, when it may direct (`_let_astra_direct`)."""
        if self._timecode(file):
            return SHOW_PIECE
        return ASTRA if file in self.heard and astra_directs() else self.director

    def set_director(self, director: str):
        """Switch decision model: every known track gets a plan from the new one (cached plans are instant)."""
        if director == self.director:
            return
        print(f"  ⇄ decision model: {self.director} → {director}")
        self.director = director
        if director != "openai":
            aikey.not_needed()
        self._replan()

    def _timecode(self, file: str) -> bool:
        return self.lightshow or bool(self.timecoded.get(file))

    def set_lightshow(self, on: bool):
        if on == self.lightshow:
            return
        self.lightshow = on
        self._replan()

    def set_timecode(self, file: str, on: bool):
        """This song as a timecode show or not, from now on: it alone is planned and written again (the show it has
        keeps playing until the new one is ready). On again after it failed: once more."""
        again = on and self.status.get(file, {}).get("timecode") == "failed"
        if self.timecoded.get(file, False) == on and not again:
            return
        print(f"  ⇄ {Path(file).name}: timecode show {'on' if on else 'off'}", flush=True)
        self.timecoded[file] = on
        self._step(file, timecode="waiting" if on else None)
        if not on:
            self.stood_in.pop(file, None)
        threading.Thread(target=self._remember, args=(file,), daemon=True, name="timecode-song").start()
        with self.lock:  # (a track being prepared notices by itself)
            if file not in self.shows or file in self.pending:
                return
            self.pending.add(file)
        self.pool.submit(self._build, file, False)

    def _remember(self, file: str):
        from amadeus.timecode import songs

        with self.remembering:  # (one at a time, each as the song is switched by then)
            try:
                songs.put(file, self.timecoded.get(file, False))
            except (OSError, ValueError, SystemExit) as e:
                print(f"  ⚠ {Path(file).name}: its timecode setting could not be saved: {e}", flush=True)
        self.list_songs()

    def list_songs(self):
        """Look up which songs play as a timecode show, and which are written for this set on this rig."""
        from amadeus.timecode import songs

        self.songs = songs.listed(self.rig)

    def drop_song(self, song: str):
        """A song switched off from the list, on a deck or not."""
        from amadeus.timecode import songs

        for file in songs.drop(song):
            if self.timecoded.get(file):
                self.set_timecode(file, False)
        self.list_songs()

    def set_named(self, key: str):
        """The DJ's named show (a key of style.NAMED, "": none): every known track is planned again in it (the
        old show keeps playing until the new one is ready)."""
        if key == self.named:
            return
        print(f"  ⇄ named show: {key or 'off'}", flush=True)
        self.named = key
        self._replan()

    def _in_style(self, a, file: str = "") -> bool:
        """Is this analysis' plan lit in the named show as it is now (or in no named show, when none is on)?"""
        from amadeus.director.style import NAMED

        if getattr(a, "_live_genre_choice", None) != self.live_genres.get(file):
            return False
        if self._timecode(file) or _programmed(a):  # a program of its own: no style at all
            return True
        style = getattr(a, "style", "")
        return style == self.named if self.named else style not in NAMED

    def _replan(self):
        with self.lock:  # busy tracks pick up the change themselves (their job notices and restarts)
            files = [f for f in self.shows if f not in self.pending]
            for f in files:
                self.pending.add(f)
        for f in files:
            self.pool.submit(self._build, f, False)

    def set_shape(self, shape: tuple, settings: dict | None = None):
        """The show arc's shape changed (head movement, look changes): loaded tracks are built again from
        its reshaped plan, in the background (the old one keeps playing until the new one is ready)."""
        target = dict(settings) if settings is not None else {
            "intensity": shape[4] if len(shape) > 4 else 2,
            **prefs.clean(dict(shape[5]) if len(shape) > 5 else {}),
        }
        if shape == self.shape and target == self.night_settings:
            return
        self.night_settings = target
        ambient = ", warm-up ambience" if len(shape) > 3 and shape[3] else ""
        level = f", intensity level {shape[4]}" if len(shape) > 4 else ""
        level += "".join(f", {k} {v}" for k, v in (shape[5] if len(shape) > 5 else ()) if v != "auto")
        print(f"  ⇄ plans: heads {MOVES[shape[0]]}, a look held {shape[1]} phrase(s){ambient}{level}", flush=True)
        self.shape = shape
        with self.lock:
            files = [f for f in self.shows if f in self.directed and self.shows[f][3] != SHOW_PIECE
                     and (not self.following_loads or f in self.loaded)]  # (as made)
        for f in files:
            self._reshape(f)

    def settings(self, file: str) -> dict:
        """The song's temporary target, or the last-used Night settings when no saved settings apply."""
        base = self.bases.get(file)
        if self.use_song_settings:
            if file in self.live_settings:
                return dict(self.live_settings[file])
            if base is not None:
                return dict(base.record["settings"])
        return dict(self.night_settings)

    def _start_settings(self, file: str, director: str):
        if self.following_loads and file not in self.loaded:
            return
        if self.use_song_settings and director not in (SAVED, SHOW_PIECE):
            self.live_settings.setdefault(file, dict(self.night_settings))

    def settings_token(self, file: str) -> str:
        """A new load has a new token, even when another copy has the same displayed title."""
        if file not in self.settings_tokens:
            self.settings_tokens[file] = uuid.uuid4().hex
        return self.settings_tokens[file]

    def set_song_settings(self, on: bool):
        if self.use_song_settings == on:
            return
        self.use_song_settings = on
        self.live_settings.clear()
        for file, show in list(self.shows.items()):
            if self.following_loads and file not in self.loaded:
                continue
            self._start_settings(file, show[3])
            self._reshape(file)

    def change_settings(self, file: str, settings: dict):
        """A song's own live changes, independent of the other deck."""
        if self.following_loads and file not in self.loaded:
            print(f"  ⚠ ignored settings for unloaded song {Path(file).name}", flush=True)
            return
        if self.use_song_settings and not self._timecode(file):
            self.live_settings[file] = dict(settings)
            self._reshape(file, retry=True)

    def change_lighting(self, file: str, phrase: int, start: float, end: float, field: str, value: str | None):
        from amadeus.show import edit_song

        show = self.shows.get(file)
        if show is None or self._timecode(file) or _programmed(show[0]) or any(d.ambience for d in show[1]):
            raise ValueError("Live lighting controls require a regular show.")
        if type(phrase) is not int or not 0 <= phrase < len(show[1]):
            raise ValueError("Choose a phrase in the current song.")
        decision = show[1][phrase]
        if type(start) not in (int, float) or type(end) not in (int, float) \
                or decision.start != start or decision.end != end:
            raise ValueError("The song's phrases changed. Choose the lighting controls again.")
        available = edit_song.editable_fields(self.rig)
        if field not in available:
            raise ValueError("This lighting control is not available on the selected rig.")
        chosen = edit_song.live_value(self.rig, show[1], field, value) if value is not None else None
        with self.lock:
            controls = self.live_controls.setdefault(file, {})
            fields = controls.setdefault(phrase, {})
            if value is None:
                fields.pop(field, None)
            else:
                fields[field] = chosen
        self._reshape(file, retry=True)

    def restore_lighting(self, file: str):
        show = self.shows.get(file)
        if show is None or self._timecode(file) or _programmed(show[0]):
            raise ValueError("Live lighting controls require a regular show.")
        self.live_controls[file] = {}
        self._reshape(file, retry=True)

    def _feedback_director(self, file: str) -> str | None:
        show = self.shows.get(file)
        if (show is None or file not in self.directed or self._timecode(file) or _programmed(show[0])
                or any(d.ambience for d in show[1])):
            return None
        director = self.director if show[3] == SAVED else show[3]
        if not (director == "openai" or director.startswith("ollama")):
            return None
        if show[3] != SAVED and director != self.wanted(file):
            return None
        return director

    def feedback_supported(self, file: str) -> bool:
        return self._feedback_director(file) is not None

    def feedback_can_save(self, file: str, arc_enabled: bool) -> bool:
        show, base = self.shows.get(file), self.bases.get(file)
        return bool(
            not arc_enabled and show and show[3] == SAVED and base and base.record and base.sections
            and "source_generated" in base.record and self.feedback_controls.get(file)
            and not self.feedback_pending.get(file) and not self.live_controls.get(file)
            and not self.live_genres.get(file) and not self.named and self.use_song_settings
            and self.settings(file) == base.record["settings"] and file not in self.reshaping
        )

    def save_feedback(self, file: str, token: str, current, arc):
        """Save only a verified reproduction of the current feedback-adjusted saved show."""
        import copy
        import dataclasses
        from importlib.metadata import version

        from amadeus.director.decision import Decision
        from amadeus.show import playback
        from amadeus.show.arc import shape_plan
        from amadeus.show.edit_song import apply_live
        from amadeus.show.sources.base import DeckLoadGuard

        if not isinstance(current, DeckLoadGuard) or current.file != file:
            raise ValueError("Select the current deck before saving feedback.")
        with current, self.lock:
            current.require()
            if self.settings_tokens.get(file) != token or not self.feedback_can_save(file, arc.enabled):
                raise ValueError("Feedback can only be saved to an unchanged show with the show arc off.")
            show, base = self.shows[file], self.bases[file]
            record = copy.deepcopy(base.record)
            for key in ("generated", "source_generated"):
                record[key] = [dataclasses.asdict(Decision(**d)) for d in record[key]]
            record["version"] = saved_shows.VERSION
            record["source_settings"] = copy.deepcopy(record.get("source_settings", record["settings"]))
            changes = {item["phrase"]: item["values"] for item in record.get("feedback", [])}
            for phrase, values in self.feedback_controls[file].items():
                changes.setdefault(phrase, {}).update(values)
            record["feedback"] = [{"phrase": phrase, "values": values} for phrase, values in sorted(changes.items())]
            resolved = playback.resolve(record, show[0], file, self.rig, version("amadeus-dmx"),
                                        current_sections=base.sections, strict=False)
            played = shape_plan(self._tonight(file, show[0], resolved, SAVED), self._shape(SAVED, file))
            if apply_live(played, changes) != show[1]:
                raise ValueError("The revised lighting cannot be saved without changing the current show.")
            track, rig_id, scope, song_edits, existing = playback._record(file, self.selection)
            if existing is None or existing.revision != base.revision:
                raise ValueError("The saved lighting changed. Reload the song before saving feedback.")
            with edits._guard(track, None):
                edits._check(track)
                if edits._load(track, None) != song_edits:
                    raise ValueError("The song changed. Reload it before saving feedback.")
                written = saved_shows.save(track, rig_id, scope, record, base.revision)
            self.bases[file] = dataclasses.replace(base, revision=written.revision, record=record, plan=resolved)
            self.prepared[file] = (written.revision, base.intensity)
            self.directed[file] = resolved
            self.feedback_controls.pop(file, None)
            self.feedback_versions.pop(file, None)
            show[2].live_lighting_key = self._lighting_key(file)
            self.requested_shapes[file] = self._shape_token(file, show[3])
            self.settings_errors.pop(file, None)

    def _feedback_choices(self, file: str, plan: list, changes: dict[int, dict]) -> dict[int, dict]:
        """Saved section edits and live controls remain the operator's choices."""
        show = self.shows.get(file)
        if show is None or show[3] != SAVED:
            return changes
        base = self.bases[file]
        protected: dict[int, set[str]] = {}
        for edit in base.record["edits"]:
            section = base.sections[edit["section"]]
            fields = {field if edit["role"] == "shared" else f'{edit["role"]}__{field}'
                      for field in edit["values"]}
            for index, decision in enumerate(plan):
                if section["start"] <= decision.start < section["end"]:
                    protected.setdefault(index, set()).update(fields)
        return {index: kept for index, fields in changes.items()
                if (kept := {name: value for name, value in fields.items()
                             if name not in protected.get(index, set())})}

    def change_feedback(self, file: str, text: str, token: str, current):
        """Ask about the displayed load, using a listener's atomic deck-load guard."""
        from amadeus.show.sources.base import DeckLoadGuard

        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("Enter feedback of at most 4000 characters.")
        if not isinstance(current, DeckLoadGuard) or current.file != file:
            raise ValueError("Select the current deck before sending feedback.")
        with current, self.lock:
            current.require()
            if self.settings_tokens.get(file) != token:
                raise ValueError("This song load has changed. Select it again before sending feedback.")
            director = self._feedback_director(file)
            if director is None:
                raise ValueError("Feedback requires an AI-directed regular show.")
            version = uuid.uuid4().hex
            self.feedback_versions[file] = version
            self.feedback_pending[file] = version
            self.settings_errors.pop(file, None)
            show = self.shows[file]
            plan = self.directed[file]
        self.pool.submit(self._feedback, file, text.strip(), token, version, current, show, plan, director)

    def restore_feedback(self, file: str, current):
        from amadeus.show.sources.base import DeckLoadGuard

        if not isinstance(current, DeckLoadGuard) or current.file != file:
            raise ValueError("Select the current deck before restoring feedback.")
        with current, self.lock:
            current.require()
            if not self.feedback_supported(file):
                raise ValueError("Feedback requires an AI-directed regular show.")
            self.feedback_versions[file] = uuid.uuid4().hex
            self.feedback_pending.pop(file, None)
            self.feedback_controls.pop(file, None)
            self.settings_errors.pop(file, None)
        self._reshape(file, retry=True)

    def _feedback(self, file, text, load_token, version, current, original, base, director):
        import copy

        from amadeus.show import feedback

        def valid():
            return (self.feedback_versions.get(file) == version
                    and self.settings_tokens.get(file) == load_token and current()
                    and (not self.following_loads or file in self.loaded)
                    and self._feedback_director(file) == director and self.directed.get(file) is base)

        try:
            with current:
                if not valid():
                    return
            changes = feedback.revise(self.rig, original[1], director, text)
            with current, self.lock:
                if not valid():
                    return
                candidate = copy.deepcopy(self.feedback_controls.get(file, {}))
                for phrase, fields in changes.items():
                    candidate.setdefault(phrase, {}).update(fields)
                candidate = self._feedback_choices(file, original[1], candidate)
            while True:
                with current, self.lock:
                    if not valid():
                        return
                    show = self.shows[file]
                    shape = self._shape_token(file, show[3])
                played = self._played(file, show[0], base, show[3], candidate)
                engine = self._engine(file, show[0], played, show[3])
                with current, self.lock:
                    if not valid():
                        return
                    if self.shows.get(file) is not show or self._shape_token(file, show[3]) != shape:
                        continue
                    self.feedback_controls[file] = candidate
                    engine.live_lighting_key = self._lighting_key(file)
                    self.shows[file] = (show[0], played, engine, show[3])
                    self.requested_shapes[file] = self._shape_token(file, show[3])
                    self.feedback_pending.pop(file, None)
                    self.settings_errors.pop(file, None)
                    return
        except Exception as exc:  # noqa: BLE001 - a failed request never interrupts the playing show
            with current, self.lock:
                if valid():
                    self.feedback_pending.pop(file, None)
                    self.settings_errors[file] = str(exc) or type(exc).__name__
        finally:
            with self.lock:
                if self.feedback_pending.get(file) == version:
                    self.feedback_pending.pop(file, None)

    def change_genre(self, file: str, choice: str | None, remember: bool, token: str):
        show = self.shows.get(file)
        if choice is not None and (not isinstance(choice, str) or choice not in genre.GENRES):
            raise ValueError("Choose a supported song genre.")
        if type(remember) is not bool:
            raise ValueError("Choose whether to remember the genre.")
        if show is None or show[3] in (SAVED, SHOW_PIECE, ASTRA) or self._timecode(file):
            raise ValueError("Correct the genre in Songs when this song has a prepared or special show.")
        with self.lock:
            previous = self.genre_versions.get(file, 0)
            revision = self.genre_versions[file] = previous + 1
            if choice is None:
                self.live_genres.pop(file, None)
            else:
                self.live_genres[file] = choice
        self.set_genre.forget(file)
        self.pool.submit(self._correct_genre, file, choice, remember, token, revision)

    def _correct_genre(self, file: str, choice: str | None, remember: bool, token: str, revision: int):
        def current():
            return (self.settings_tokens.get(file) == token and self.genre_versions.get(file) == revision
                    and (not self.following_loads or file in self.loaded))
        try:
            if not current():
                return
            if remember:
                from amadeus.audio import song_genre

                track = edits.identify(file)
                legacy = song_genre._legacy_key(track.path)
                saved_choice, source = genre.track_override_for(track, legacy)
                if not current():
                    return
                genre.set_track_override(track.path, choice,
                                         expected={"content": track.content, "choice": saved_choice, "source": source},
                                         legacy_key=legacy)
            with self.lock:
                if not current() or file in self.pending:
                    return
                self.pending.add(file)
            self._build(file, False)
        except (OSError, ValueError, RuntimeError, SystemExit) as exc:
            if current():
                self.settings_errors[file] = str(exc) or type(exc).__name__
            print(f"  ⚠ could not correct {Path(file).name}'s genre: {exc}", flush=True)

    def _shape_token(self, file: str, director: str) -> tuple:
        if director == SHOW_PIECE:
            return AS_MADE, self._timecode(file)
        target = self.settings(file)
        controls = self._lighting_key(file)
        return (self._shape(director, file), target["intensity"], prefs.key(target), self._timecode(file),
                controls, getattr(self, "moment_choices", {}).get(file, ()))

    def _lighting_key(self, file: str) -> tuple:
        def key(controls):
            return tuple((index, tuple(sorted(fields.items()))) for index, fields in sorted(controls.items()) if fields)
        return key(self.live_controls.get(file, {})), key(self.feedback_controls.get(file, {}))

    def _reshape(self, file: str, retry: bool = False):
        """At most one queued/running preference job per song; it picks up the latest target."""
        with self.lock:
            show = self.shows.get(file)
            if show is None or file not in self.directed or show[3] == SHOW_PIECE or self._timecode(file):
                return
            if self.following_loads and file not in self.loaded:
                return
            token = self._shape_token(file, show[3])
            if self.requested_shapes.get(file) == token and not (retry and file in self.settings_errors):
                return
            self.requested_shapes[file] = token
            if file in self.reshaping:
                return
            self.reshaping.add(file)
        self.pool.submit(self._recalm, file)

    def replanning(self) -> bool:
        """Is a track being planned again for the arc's new shape (a level, a knob, a preference)?"""
        with self.lock:
            return bool(self.reshaping)

    def _recalm(self, file: str):
        while True:
            with self.lock:
                show, plan = self.shows.get(file), self.directed.get(file)
                if (show is None or plan is None or show[3] == SHOW_PIECE or self._timecode(file)
                        or self.following_loads and file not in self.loaded):
                    self.reshaping.discard(file)
                    return
                token = self._shape_token(file, show[3])
            try:
                played = self._played(file, show[0], plan, show[3])
                engine = self._engine(file, show[0], played, show[3])
            except BaseException as e:  # noqa: BLE001 - keep the current show and expose the failed change
                with self.lock:
                    if self.shows.get(file) is not show:
                        continue
                    if token != self._shape_token(file, show[3]):
                        continue
                    self.settings_errors[file] = str(e)
                    self.reshaping.discard(file)
                print(f"  ⚠ could not change {Path(file).name}'s settings: {e} "
                      "(its current show keeps playing)", flush=True)
                return
            with self.lock:
                if self.shows.get(file) is not show:
                    continue  # a newer director plan arrived while this engine was built
                if token != self._shape_token(file, show[3]):
                    continue
                self.shows[file] = (show[0], played, engine, show[3])
                self.requested_shapes[file] = token
                self.settings_errors.pop(file, None)
                self.reshaping.discard(file)
                print(f"  ✓ {Path(file).name}: temporary settings ready", flush=True)
                return

    def get(self, file: str):
        with self.lock:
            show = self.shows.get(file)
            failed_recently = time.monotonic() - self.failed.get(file, -RETRY_S) < RETRY_S
            if show is None and file not in self.pending and not failed_recently:
                self.pending.add(file)
                self.pool.add(SHOW, self._build, file)
            elif show is not None and file not in self.pending and self._ask_again(file):
                self.pending.add(file)  # the model didn't answer for this track: once more (credit added, say)
                self.pool.submit(self._build, file, False)
        return show

    def apply_saved(self, loaded: set[str], audible: set[str]):
        """Use newly saved sections, genres and beatgrids without restarting: a song is checked when it is loaded
        onto a deck, and, when something is saved, once it isn't heard. Changed shows are built in the background."""
        with self.lock:
            new, gone = loaded - self.loaded, self.loaded - loaded
            self.following_loads = True
            self.loaded = set(loaded)
            for file in gone | new:
                corrected_genre = file in self.live_genres or file in self.genre_versions
                self.live_settings.pop(file, None)
                self.settings_errors.pop(file, None)
                self.settings_tokens.pop(file, None)
                self.requested_shapes.pop(file, None)
                self.moment_choices.pop(file, None)
                self.live_controls.pop(file, None)
                self.feedback_controls.pop(file, None)
                self.feedback_versions.pop(file, None)
                self.feedback_pending.pop(file, None)
                self.live_genres.pop(file, None)
                self.genre_versions.pop(file, None)
                if corrected_genre:
                    self.set_genre.forget(file)
        for file in new:
            if show := self.shows.get(file):
                self._start_settings(file, show[3])
            self._reshape(file)
        now = time.monotonic()
        if now - self.looked >= LOOK_S:
            self.looked = now
            stamp = _saved_stamp()
            if stamp != self.stamp:
                self.stamp = stamp
                self.unchecked |= loaded
        self.unchecked &= loaded
        for file in new | (self.unchecked - audible):
            with self.lock:
                if file in self.pending:  # (looked at again when its build is done)
                    self.unchecked.add(file)
                    continue
                self.unchecked.discard(file)
                if file not in self.shows:  # (built from what is saved now)
                    continue
                self.pending.add(file)
            self.pool.submit(self._recheck, file)

    def _recheck(self, file: str):
        self._step_of(file, self._refresh)

    def _refresh(self, file: str) -> None:
        with self.lock:
            show = self.shows.get(file)
        if show is None:
            return
        changed = self.choices.get(file) != _saved_choices(file) or _grid_changed(file, show[0])
        changed = changed or getattr(show[0], "_live_genre_choice", None) != self.live_genres.get(file)
        moments_changed = False
        if not changed and not self.wall_only and not self._timecode(file) and not _programmed(show[0]):
            moments, _ = self._moments(file, show[0], saved=False)
            moments_changed = moments != getattr(show[2], "special_moments", ())
        lighting_changed = self._saved_changed(file)
        if not changed and not moments_changed and not lighting_changed:
            return
        if moments_changed and not changed and not lighting_changed:
            from dataclasses import replace

            with self.lock:
                if self.shows.get(file) is not show:
                    self.unchecked.add(file)
                    return
                self.moment_choices[file] = moments
                if file in self.bases:
                    self.bases[file] = replace(self.bases[file], special_moments=moments)
            self._reshape(file)
            return
        print(f"  ⇄ {Path(file).name}: its saved sections, genre, beatgrid or lighting changed", flush=True)
        self._again(file, changed or moments_changed)

    def _saved_changed(self, file: str) -> bool:
        if self.selection is None or self.wall_only:
            return False
        from amadeus.show import playback

        try:
            revision = playback.saved_revision(file, self.selection)
        except Exception:  # noqa: BLE001 - a bad record must never stop the show
            return False
        return revision != self.prepared.get(file, (None,))[0]

    def _saved(self, file: str, meanwhile: bool = False) -> bool:
        """The song's prepared show, installed as it was saved: nothing is analysed, separated or directed. False:
        there is none to play. `meanwhile`: it plays while the song's timecode show is written."""
        if self.wall_only or self.selection is None or (self._timecode(file) and not meanwhile):
            return False
        from importlib.metadata import version

        from amadeus.audio import stems as stemlib
        from amadeus.audio.analysis import readable_audio
        from amadeus.show import playback

        try:
            show = playback.load_live(Path(file), self.selection, self.rig, version("amadeus-dmx"), self.cache)
            if show is None:
                self.prepared.pop(file, None)
                self.bases.pop(file, None)
                return False
            if show.record is None or show.sections is None:
                raise playback.ShowNotPlayable("The saved show has no performance source metadata.")
            with self.lock:
                current = self.shows.get(file)
            unchanged = (current is not None and current[3] == SAVED
                         and self.prepared.get(file, ("",))[0] == show.revision)
            if unchanged:
                return True
            previous = self.bases.get(file)
            self.bases[file] = show
            try:
                self._install(file, show.analysis, show.plan, SAVED)
            except BaseException:
                if previous is None:
                    self.bases.pop(file, None)
                else:
                    self.bases[file] = previous
                raise
            self.prepared[file] = (show.revision, show.intensity)
            split = stemlib.load_notes(readable_audio(Path(file), self.cache)) is not None
        except Exception as e:  # noqa: BLE001 - keep the current show; never replace a damaged saved show
            self.settings_errors[file] = str(e)
            print(f"  ⚠ {Path(file).name}: its saved show can't be played: {e}", flush=True)
            raise
        self.stood_in.pop(file, None)
        self._step(file, analysis="done", stems="done" if split else "n/a", ai="n/a")
        return True

    def _note_choices(self, file: str):
        choices = _saved_choices(file)
        if file in self.choices and self.choices[file] != choices:
            self.set_genre.forget(file)
        self.choices[file] = choices

    def _again(self, file: str, force: bool = False) -> None:
        self._note_choices(file)
        if force:  # (the saved show is loaded again, though its revision is the same)
            self.prepared.pop(file, None)
        self._direct(file, None)

    def follow(self, playing, on_deck):
        """The tracks heard now, loudest first, and all on a deck (every frame): they are prepared first, and a
        playing one without a show gets the helpers at the show's own priority."""
        self.pool.prefer(playing, on_deck)
        if self.helpers is not None:
            self.helpers.hurry(self.pool.first_show_waits())

    def retrain(self, file: str) -> bool:
        """The song was trained on the pads or its feel dialled: its show is written again from the same plan, in
        the background (the old one keeps playing until the new one is ready, then fades over)."""
        with self.lock:
            show = self.shows.get(file)
            if show is None or file in self.pending:  # (a build on its way reads the training itself)
                return False
            self.pending.add(file)
        self.pool.submit(self._retrain, file)
        return True

    def _retrain(self, file: str):
        try:
            with self.lock:
                show = self.shows.get(file)
            if show is None:
                return
            engine = self._engine(file, show[0], show[1], show[3])
            with self.lock:
                if self.shows.get(file) is show:
                    self.shows[file] = (show[0], show[1], engine, show[3])
            print(f"  ✓ {Path(file).name}: written again", flush=True)
        except BaseException as e:  # noqa: BLE001 - a bad track must never stop the show
            print(f"  ⚠ could not write {Path(file).name} again: {e}")
        finally:
            with self.lock:
                self.pending.discard(file)

    def _ask_again(self, file: str) -> bool:
        since = self.stood_in.get(file)
        return since is not None and time.monotonic() - since >= aikey.RETRY_S and aikey.may_ask()

    def progress(self, file: str) -> dict:
        """What is ready for a track: analysis, instruments, AI plan, and which plan the lights use."""
        st = dict(self.status.get(file, {}))
        show = self.shows.get(file)
        st["lights"] = show[3] if show else None
        if not st.get("writing"):  # (said only while its show is being written)
            st.pop("writing", None)
        since = st.pop("since", None)
        if since is not None and "running" in (st.get("stems"), st.get("ai")):  # (no clock once done)
            st["elapsed"] = round(time.monotonic() - since)
        return st

    def _step(self, file: str, **kw):
        st = self.status.setdefault(file, {})
        if kw.get("stems") == "running" or kw.get("ai") == "running":
            st["since"] = time.monotonic()
        st.update(kw)

    def _build(self, file: str, first: bool = True):
        """A track's show, in steps, so that a playing track's come before another's (jobs.py): the rules' show (at
        once), the separated instruments, the chosen director's plan. Not `first`: planned again, the last step only."""
        if first:
            self._step_of(file, self._first_show)
        else:
            self._step_of(file, self._again)

    def _step_of(self, file: str, fn, *args):
        """One step of preparing a track; it returns the next: (which, function, its arguments), or None when done."""
        then = None
        try:
            if not Path(file).exists():
                print(f"  ⚠ {file} not found on disk")
                return
            then = fn(file, *args)
            if then is not None:
                step, fn, *args = then
                self.pool.add(step, self._step_of, file, fn, *args)
        except BaseException as e:  # noqa: BLE001 - a bad track must never stop the show
            self.failed[file] = time.monotonic()  # not again for every packet: in RETRY_S, if it's still on a deck
            self.settings_errors[file] = str(e) or type(e).__name__
            for step, state in list(self.status.get(file, {}).items()):
                if state == "running" or (step, state) == ("timecode", "waiting"):  # (not at work for ever)
                    self._step(file, **{step: "failed"})
            again = "the show it has plays on" if file in self.shows else f"trying again in {RETRY_S:.0f} s"
            print(f"  ⚠ could not prepare {Path(file).name}: {e} ({again})")
        finally:
            if then is None:  # (else still being prepared: the next step waits its turn)
                with self.lock:
                    self.pending.discard(file)
                    show = self.shows.get(file)
                    # its timecode show switched on or off just as this ended: once more (not after a failure)
                    late = show is not None and (show[3] == SHOW_PIECE) != self._timecode(file)
                    late = late and self.status.get(file, {}).get("timecode") != "failed"
                    if late:
                        self.pending.add(file)
                if late:
                    self.pool.submit(self._build, file, False)

    def _quick(self, file: str) -> str:
        """The show that needs no model, installed; gives the director that planned it."""
        from amadeus.pipeline import get_plan

        piece = self._timecode(file) and self._written(file)  # (else the rules' plays while it is written)
        quick = SHOW_PIECE if piece else "rules"  # (the timecode show needs no model either)
        heard = self.helpers.listen(file, piece) if self.helpers is not None else None
        a, plan = get_plan(Path(file), quick, False, rig=self.rig, style_genre=self._style_genre(file), analysis=heard,
                           genre_override=self.live_genres.get(file))
        self._step(file, analysis="done")
        self._install(file, a, plan, _label(a, quick))
        return quick

    def _first_show(self, file: str) -> tuple | None:
        self._note_choices(file)
        self._look_up(file)
        if self._saved(file):
            return None
        self._step(file, analysis="done" if _analysed(file) else "running")
        waits = self._timecode(file) and not self._written(file)
        done = SAVED if waits and self._saved(file, meanwhile=True) else self._quick(file)
        if done == "rules" and self.wanted(file) == "openai" and aikey.missing():
            self._step(file, ai="n/a")
        if self.wall_only:
            self._step(file, stems="n/a")
            return PLAN, self._direct, done
        return STEMS, self._instruments, done

    def _written(self, file: str) -> bool:
        from amadeus.timecode import songs

        return self.status.get(file, {}).get("timecode") != "failed" and songs.saved([file], self.rig)

    def _look_up(self, file: str):
        """Is this song remembered as a timecode show? (Switched at the deck meanwhile: that counts.)"""
        from amadeus.timecode import songs

        try:
            if file not in self.timecoded:
                self.timecoded[file] = songs.known(file)
            if self.timecoded[file]:
                self._step(file, timecode="waiting")
        except (OSError, ValueError, SystemExit) as e:  # (its analysis will say what is wrong with the file)
            print(f"  ⚠ {Path(file).name}: {e}", flush=True)

    def _instruments(self, file: str, done: str) -> tuple:
        try:
            if self._separate(file) and done != SAVED:  # the lights ran meanwhile; now the show gets the synth notes
                done = self._quick(file)
        except GiveWay:
            print(f"  ⧗ {Path(file).name}: separating it waits, a track on a deck goes first", flush=True)
            self._step(file, stems=None)
            return STEMS, self._instruments, done
        return PLAN, self._direct, done

    def _direct(self, file: str, done: str | None) -> None:
        """The chosen director's plan, when `done` (the plan installed last; None: planned again) isn't it already.
        A show saved for the song wins over every director."""
        from amadeus.director import Cancelled
        from amadeus.pipeline import get_plan

        if self._saved(file):
            return
        with self.lock:
            showing = self.shows.get(file)
        a = showing[0] if showing is not None else None
        restyled = a is not None and not self._in_style(a, file)
        other = showing is not None and (showing[3] in (SHOW_PIECE, SAVED) or restyled)
        if done is None and other and not self._timecode(file):
            # the timecode show switched off, or a named show on or off: the rules' show at once (a model's plan can
            # take minutes, or fail), then on to the model's
            a, plan = get_plan(Path(file), "rules", False, rig=self.rig, style_genre=self._style_genre(file),
                               genre_override=self.live_genres.get(file))
            if not self._timecode(file):
                self._install(file, a, plan, _label(a, "rules"))
                done = "rules"
        self._let_astra_direct(file, a)
        # (re)build until the plan of the CURRENT model, in the current named show, is installed
        while self.wanted(file) != done or (a is not None and not self._in_style(a, file)):
            director = self.wanted(file)
            # no key: the rules would stand in for the model, and their show is installed already
            no_key = director == "openai" and done == "rules" and aikey.missing()
            if director not in ("rules", SHOW_PIECE) and not _programmed(a) and not no_key:
                self._step(file, ai="running", ai_done=0, ai_total=0, ai_model=director)
            genre_choice = self.live_genres.get(file)
            try:
                a, plan = get_plan(
                    Path(file),
                    director,
                    False,
                    cancel=lambda d=director, n=self.named, g=genre_choice:
                        self.wanted(file) != d or self.named != n or self.live_genres.get(file) != g,
                    rig=self.rig,
                    style_genre=self._style_genre(file, director),
                    progress=lambda k, n, f=file: self.status[f].update(ai_done=k, ai_total=n),
                    saved_only=no_key,
                    analysis=a if done not in (None, SAVED) else None,  # (just made: the step before this one)
                    genre_override=self.live_genres.get(file),
                )
            except Cancelled:
                print(f"  ✗ {Path(file).name}: stopped {director} (decision model or named show switched)")
                continue
            if plan is None:  # nothing of the model's saved either: the rules' show is the show
                aikey.note_missing()
                self.stood_in.pop(file, None)
                self._step(file, ai="n/a")
            elif director == self.wanted(file) and _programmed(a) and director not in (SHOW_PIECE, ASTRA):
                # a cinematic track is lit by its own program, whichever model is chosen: the model is never
                # asked, so it didn't fail either (and its show is installed already, unless it is planned again)
                if done != "rules":
                    self._install(file, a, plan, _label(a, director))
                self.stood_in.pop(file, None)
                if director != "rules":
                    self._step(file, ai="n/a")
            elif director == self.wanted(file):
                model = director in ("openai", ASTRA) or director.startswith("ollama")
                refused = model and aikey.stood_in(plan, director)
                self._install(file, a, plan, "rules" if refused else director)
                if refused and director == "openai" and aikey.missing():
                    self.stood_in.pop(file, None)  # no key: nothing to ask again, the rules' show is the show
                    self._step(file, ai="n/a")
                elif refused:
                    self.stood_in[file] = time.monotonic()
                    self._step(file, ai="failed")
                else:
                    self.stood_in.pop(file, None)
                    if director not in ("rules", SHOW_PIECE):
                        self._step(file, ai="done", ai_done=len(plan), ai_total=len(plan))
            done = director
        if self.asked.get((file, self.named)) and not self._timecode(file):  # (Astra still listens)
            self._step(file, ai="running", ai_done=0, ai_total=0, ai_model=ASTRA)

    def _part_plays(self, file: str, until: float) -> bool:
        """Astra's answer comes in, enough for the song up to `until`: make the show of that much now? Only for a
        song that plays (for one that waits on its deck the whole show comes soon enough), and not for every bit
        more: making a show and taking over is work, and each time the heads travel."""
        at, had = self.at.get(file), self.parts.get(file)
        if at is None or until < at + PART_AHEAD_S:
            return False
        return had is None or had < at + PART_ENDS_S

    def _install_part(self, file: str, make, until: float, named: str) -> None:
        try:
            if self._timecode(file) or self.named != named or not self.asked.get((file, named)):
                return  # (something else is wanted by now, or the whole answer is there)
            a, plan = make(self.shows[file][0])  # (its instruments may have come in since it was asked)
            self._install(file, a, plan, ASTRA)
            self.parts[file] = until
        finally:
            self.making.discard(file)

    def _let_astra_direct(self, file: str, a, early: bool = False) -> None:
        """An experiment (Settings › Director): GPT-6.3 Astra directs the track, by its own phrases. It listens for
        half a minute or more, on a thread of its own (no other track waits for it); meanwhile the chosen director's
        show plays, then Astra's is faded in: for a song that plays, the part there is first (`_part_plays`). Asked
        once a track; its plan is kept. `early`: beside the separation of the instruments, which its request doesn't
        depend on; its plan is made when both are there."""
        from amadeus.pipeline import get_plan

        if self._timecode(file) or not astra_directs():
            return
        named, name = self.named, Path(file).name

        def partly(until: float, make):
            if not self._part_plays(file, until):
                return
            with self.lock:
                if file in self.pending or file not in self.shows:  # (a build on its way: at the next bit)
                    return
                self.pending.add(file)
            self.making.add(file)
            self.pool.submit(self._step_of, file, self._install_part, make, until, named)

        def plan(saved_only: bool):
            return get_plan(Path(file), ASTRA, False, rig=self.rig, style_genre=self._style_genre(file, ASTRA),
                            saved_only=saved_only, analysis=a, partly=None if saved_only else partly,
                            listen=early)[1]  # fmt: skip

        if plan(saved_only=True) is not None:
            if early:
                return  # (its instruments first: the plan is made of all there is)
            self.heard.add(file)
            return
        self.heard.discard(file)
        if self.asked.get((file, named)) is False and file in self.early:
            del self.asked[file, named]  # (it answered for another genre than the instruments made of it: once more)
        if (file, named) in self.asked or not aikey.may_ask():
            return
        self.asked[file, named] = True
        self.early.discard(file)
        if early:
            self.early.add(file)
            self._step(file, ai="running", ai_done=0, ai_total=0, ai_model=ASTRA)

        def ask():
            print(f"  ⧗ {name}: GPT-6.3 Astra listens to it, to direct it …", flush=True)
            try:
                got = plan(saved_only=False)
                refused = not (got or {}).get("blocks") if early else aikey.stood_in(got, ASTRA)
            except Exception as e:  # noqa: BLE001 - the show that plays stays
                print(f"  ⚠ {name}: {e}")
                refused = True
            self.asked[file, named] = False
            if refused:
                self.early.discard(file)
                print(f"  ⚠ {name}: GPT-6.3 Astra didn't direct it: the {self.director} show stays", flush=True)
                show = self.shows.get(file)
                self._step(file, ai="done" if show and show[3] == "openai" else "failed" if aikey.problem() else "n/a")
                if aikey.problem():  # (the key: once more when it may work again)
                    del self.asked[file, named]
                    self.stood_in[file] = time.monotonic()
                if file not in self.parts and file not in self.making:
                    return  # (else: from the part of its show that plays, back to the director's)
            for _ in range(60):  # (a build of this track on its way ends first)
                if self._timecode(file) or self.named != named:
                    return
                with self.lock:
                    free = file not in self.pending
                    if free and early and file in self.heard and file not in self.parts:
                        return  # (it answered before the instruments were there: that build made its show)
                    if free:
                        self.pending.add(file)
                if free:
                    self.pool.submit(self._build, file, False)
                    return
                time.sleep(1.0)

        threading.Thread(target=ask, daemon=True, name="astra-direct").start()

    def _separate(self, file: str) -> bool:
        """Separate the instruments in a background process (own memory, the light loop isn't disturbed)
        before the AI plans the track. True if new notes became available."""
        from amadeus.audio import stems as stemlib
        from amadeus.audio.analysis import readable_audio

        if not stemlib.available():
            self._step(file, stems="n/a")
            return False
        src = readable_audio(Path(file), self.cache)
        if stemlib.load_notes(src) is not None:
            self._step(file, stems="done")
            return False
        show = self.shows.get(file)
        if show is not None and self._timecode(file):
            self._let_astra_write(file, show[0])  # (a groove or not, all it is asked by: 113 of 113 stayed the same)
        elif show is not None and _sure(show[0]):
            self._let_astra_direct(file, show[0], early=True)
        self._step(file, stems="running")
        name = Path(file).name
        t0 = time.monotonic()
        other = stemlib.running(src)
        if other:
            print(f"  ⧗ {name}: instruments are already being separated (pid {other}), waiting …", flush=True)
        else:
            print(f"  ⧗ {name}: separating instruments in the background (the show already runs) …", flush=True)
        proc = stemlib.start_background(src, beside_show=True)
        while proc.poll() is None:
            time.sleep(1.0)
            if proc.poll() is None and self.pool.gives_way(STEMS, file):
                stemlib.stop(proc, src)
                raise GiveWay
        if stemlib.load_notes(src) is None:
            err = (
                (proc.stderr.read() or b"").decode(errors="replace").strip().splitlines()[-1:]
                if proc is not None and proc.stderr
                else []
            )
            print(f"  ⚠ {name}: separation failed ({err[0] if err else 'no output'}); continuing without it")
            self._step(file, stems="failed")
            return False
        print(f"  ✓ {name}: instruments separated in {time.monotonic() - t0:.0f} s")
        self._step(file, stems="done", stems_s=round(time.monotonic() - t0))
        return True

    def _shape(self, director: str, file: str = "") -> tuple:
        """The arc's shaping, separate from a saved song's intensity and preferences."""
        if director == SHOW_PIECE:
            return AS_MADE
        if director == SAVED:
            # Preferences and intensity come from the retained source, not an already-shaped saved plan.
            return (*self.shape[:4], 2)
        target = self.settings(file)
        return (*self.shape[:4], target["intensity"], prefs.key(target))

    def _level(self, director: str, file: str) -> int | None:
        if director == SAVED:
            return self.settings(file)["intensity"]
        shape = self._shape(director, file)
        return shape[4] if len(shape) > 4 else None

    def _engine(self, file: str, a, played, director: str):
        """The track's engine. A timecode show is written then (or loaded, when one written for this is saved):
        the deck's status says which step it is at, and whether it was written now or played from the store."""
        if self.wall_only:
            return WallEngine(a, played)
        options = {"real_output": self.real_output, "fog_carry": True, "level": self._level(director, file)}
        if director != SHOW_PIECE and not self._timecode(file) and not _programmed(a):
            moments, sections = self._moments(file, a)
            if moments:
                options.update(special_moments=moments, special_moment_sections=sections)
        name, t0 = Path(file).name, time.monotonic()

        def writing():
            self._step(file, writing=True)
            print(f"  ⧗ {name}: writing its show for this rig …", flush=True)

        def slow():
            print(
                f"  ⚠ {name}: still writing its show after {SLOW_S:.0f} s, the computer is busy (Perform Only, "
                "without the 3D stage, leaves it more room)",
                flush=True,
            )

        timers = [threading.Timer(WRITING_S, writing), threading.Timer(SLOW_S, slow)]
        for t in timers:
            t.daemon = True
            t.start()
        try:
            engine = self._engine_of(file, a, played, director, options)
            engine.live_lighting_key = self._lighting_key(file), tuple(getattr(engine, "special_moments", ()))
            return engine
        finally:
            for t in timers:
                t.cancel()
                t.join()  # (one just going off says so before the show is ready, not after)
            took = time.monotonic() - t0
            if took >= WRITING_S:
                print(f"  ⧗ {name}: written in {took:.1f} s", flush=True)
            self._step(file, writing=False)

    def _made(self, a, played, options: dict, step=None):
        """The engine, by a helper process when there is one."""
        engine = self.helpers.write(a, played, self.rig, options, step) if self.helpers is not None else None
        return Engine(a, played, self.rig, **options) if engine is None else engine

    def _moments(self, file: str, analysis, *, saved: bool = True):
        from amadeus.audio import song_preview, special_moments

        if saved and file in self.bases:
            base = self.bases[file]
            return base.special_moments, base.sections
        if not special_moments.DATABASE.is_file():
            return (), None
        track = edits.identify(Path(file))
        sections = song_preview.section_rows(analysis, edits.load(track))
        return special_moments.for_engine(track, analysis.duration, sections), sections

    def _engine_of(self, file: str, a, played, director: str, options: dict):
        if director != SHOW_PIECE:
            return self._made(a, played, options)
        from amadeus.engine import timecode as tc

        self._step(file, timecode="running", timecode_step=0, timecode_steps=tc.STEPS, timecode_text="")
        step = tc.progress.report = lambda k, text: self._step(file, timecode_step=k, timecode_text=text)
        try:
            engine = self._made(a, played, options, step)
        except BaseException:
            self._step(file, timecode="failed")
            raise
        finally:
            tc.progress.report = None
        self._step(file, timecode="done", timecode_from=getattr(engine, "tc_from", ""))
        self.list_songs()
        self._let_astra_write(file, a)
        self._step(file, timecode_by=self._written_by(file, engine))
        return engine

    def _written_by(self, file: str, engine) -> str:
        """Whose timecode show plays, for the deck's card: "astra", "amadeus", or "listening" (Amadeus' own plays while
        Astra listens). "": the experiment is off, there is nothing to tell apart."""
        from amadeus.timecode import reading

        if getattr(engine, "tc_reading", None):
            return "astra"
        if not reading.chosen():
            return ""
        return "listening" if self.scoring.get(file) else "amadeus"

    def _let_astra_write(self, file: str, a) -> None:
        """An experiment (Settings › Director): GPT-6.3 Astra scores the track in the background, meanwhile Amadeus'
        own timecode show plays; then its show is written and faded in, for a song that plays the part there is first.
        Asked once a track, while its instruments are still being separated: they don't change what is asked."""
        from amadeus.timecode import reading

        kind = reading.kind_of(a)
        if self.scoring.get(file) or (file in self.scoring and self.scored.get(file, kind) == kind):
            return
        if not reading.missing(a):
            return
        self.scoring[file], self.scored[file] = True, kind

        def partly(until: float):
            if self.wanted(file) == SHOW_PIECE and self._part_plays(file, until) and self.retrain(file):
                self.parts[file] = until

        def ask():
            name = Path(file).name
            print(f"  ⧗ {name}: GPT-6.3 Astra listens to it for its timecode show …", flush=True)
            failed = False
            try:
                reading.get(a, partly)
            except Exception as e:  # noqa: BLE001 - the show that plays stays
                failed = True
                self._step(file, timecode_by="amadeus")
                print(f"  ⚠ {name}: GPT-6.3 Astra wrote no show ({e}): Amadeus' own stays", flush=True)
            self.parts.pop(file, None)
            self.scoring[file] = False
            for _ in range(60):  # (a build of this track on its way ends first)
                with self.lock:
                    show, free = self.shows.get(file), file not in self.pending
                plays = getattr(show[2], "tc_reading", None) if show else None
                if free and (not plays if failed else plays and "until" not in plays):
                    return  # (our own plays; or it answered before the instruments were there, and that build wrote it)
                if self.wanted(file) != SHOW_PIECE or self.retrain(file):
                    return
                time.sleep(1.0)

        threading.Thread(target=ask, daemon=True, name="astra-score").start()

    def _tonight(self, file: str, a, plan: list, director: str) -> list:
        """The plan with tonight's head movements (show/repertoire.py); a named show and the programs keep theirs."""
        if director == SHOW_PIECE and self.named:  # the timecode show writes its own cues, in the named show's colours
            import dataclasses

            from amadeus.director.style import named_palette

            return [dataclasses.replace(d, palette=named_palette(self.named, d.section, d.phrase) or d.palette)
                    for d in plan]  # fmt: skip
        if self.named or director in (SHOW_PIECE, SAVED) or _programmed(a):
            return plan
        return self.repertoire.apply(file, getattr(a, "style", "") or getattr(a, "genre", ""), plan, director)

    def _install(self, file, a, plan, director):
        self._start_settings(file, director)
        while True:
            token = self._shape_token(file, director)
            played = self._played(file, a, plan, director, {})
            engine = self._engine(file, a, played, director)
            with self.lock:
                if token != self._shape_token(file, director):
                    continue
                self.directed[file] = plan
                self.feedback_controls.pop(file, None)
                self.feedback_versions.pop(file, None)
                self.feedback_pending.pop(file, None)
                self.shows[file] = (a, played, engine, director)
                if hasattr(engine, "live_lighting_key"):
                    engine.live_lighting_key = self._lighting_key(file)
                self.requested_shapes[file] = self._shape_token(file, director)
                self.settings_errors.pop(file, None)
                self.parts.pop(file, None)  # (a whole show, or `_install_part` says how far it goes)
                if until := (getattr(engine, "tc_reading", None) or {}).get("until"):
                    self.parts[file] = until  # (a timecode show of the part of Astra's score there was)
                break
        level = self._shape(director, file)
        how = "" if level[:2] == (2, 1) else f", heads {MOVES[level[0]]}, looks held {level[1]}"
        how += f", intensity level {level[4]}" if len(level) > 4 and level[4] != 2 else ""
        print(f"  ✓ {Path(file).name}: {len(plan)} phrases, {a.bpm:.1f} BPM ({director}{how})")

    def _played(self, file: str, a, plan: list, director: str, feedback_controls=None) -> list:
        from amadeus.show import playback
        from amadeus.show.arc import shape_plan

        if director == SAVED:
            base = self.bases[file]
            target = self.settings(file)
            plan = base.plan if target == base.record["settings"] else playback.resolve(
                base.record, a, file, self.rig, "", current_sections=base.sections, settings=target, strict=False,
            )
        from amadeus.show.edit_song import apply_live

        shaped = shape_plan(self._tonight(file, a, plan, director), self._shape(director, file))
        if director == SAVED and not any(d.ambience for d in shaped) \
                and (saved_feedback := self.bases[file].record.get("feedback")):
            shaped = apply_live(shaped, {item["phrase"]: item["values"] for item in saved_feedback})
        shaped = apply_live(shaped, self.feedback_controls.get(file, {}) if feedback_controls is None
                            else feedback_controls)
        return apply_live(shaped, self.live_controls.get(file, {}))


def _analysed(file: str) -> bool:
    """Was the song analysed before (in the Songs tab, say)?"""
    from amadeus.audio import preparation_status

    try:
        return preparation_status.status(file)["analysis"] == "cached"
    except Exception:  # noqa: BLE001 - only what the deck's card says
        return False


def astra_directs() -> bool:
    """Is GPT-6.3 Astra switched on for the shows (the same switch as for the timecode shows)?"""
    from amadeus.timecode import reading

    return reading.chosen()


def _sure(a) -> bool:
    """Does its genre stay what it is once the instruments are separated? Then so does what Astra is asked. Known by
    name, or a club track by its sound: 50 of 50 did. A song's (pop, rock, latin) or an unknown one: 14 of 45 didn't."""
    from amadeus.audio.form import CLUB_GENRES

    source = getattr(a, "genre_source", "")
    return source in ("you", "ai", "tag") or (source == "sound" and a.genre in CLUB_GENRES)


def _programmed(a) -> bool:
    """A cinematic track: planned by its own program (pipeline.get_plan), never by the rules or a model."""
    return getattr(a, "genre", "") == CINEMATIC


def wall_rig(rig: dict) -> dict:
    """Keep the wall and its geometry, without preparing or rendering any lighting fixtures."""
    return {**rig, "screen": rig.get("screen") or True, "fixtures": [], "elements": []}


class WallEngine(TimingMixin):
    """Only the timing needed by the wall; lighting looks and timecode cues are never built."""

    def __init__(self, analysis, plan):
        self.a, self.plan, self.beats = analysis, plan, analysis.beats
        self.starts = [d.start for d in plan]
        self.lasers = []
        self.surprise = None
        self.tc_read = None

    def render(self, t: float):
        return self.decision_at(t)[0], {}


def _label(a, director: str) -> str:
    """Which plan the lights use, as the apps name it: a cinematic track's is its program's, not the rules'."""
    return CINEMATIC if _programmed(a) and director != SHOW_PIECE else director
