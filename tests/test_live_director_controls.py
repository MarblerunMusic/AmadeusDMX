import copy
import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from amadeus import pipeline
from amadeus.audio import edits, genre
from amadeus.show import playback, saved, tracks
from amadeus.show.live import director_control, next_phrase, plan_change_at
from tests.test_live_feedback import ai_show, deck  # noqa: F401
from tests.test_saved_show_live import live, settings_live  # noqa: F401
from tests.test_saved_show_playback import prepared  # noqa: F401


def _control(state, **command):
    return director_control({
        "type": "director", "deck": 1, "track": Path(state.deck.file).stem,
        "token": state.shows.settings_token(state.file), **command,
    }, state.shows, {1: state.deck})


class FeedbackListener:
    def __init__(self, loads):
        self.loads = loads

    @property
    def decks(self):
        return self.loads.decks

    def feedback_guard(self, number, generation, file):
        return self.loads.guard(number, generation, file)


def test_feedback_controls_publish_status_apply_immediately_and_restore(ai_show, monkeypatch):  # noqa: F811
    from amadeus.show import feedback
    from amadeus.show.live import follow_settings

    state = ai_show
    listener = FeedbackListener(state.loads)
    current = listener.decks[1]
    before = state.shows.shows[state.file]
    message = {"type": "director", "deck": 1, "track": Path(state.file).stem,
               "token": state.shows.settings_token(state.file), "load_generation": current.load_generation}
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "neon", "par_base": "full"}})
    assert director_control({**message, "feedback": "more colorful"}, state.shows, {}, listener)
    status = follow_settings(state.arc, state.shows, current, listener)
    assert status["feedback_supported"] and status["feedback_pending"]
    assert status["feedback_generation"] == current.load_generation
    state.settle()
    revised = state.shows.shows[state.file]
    at = before[1][0].start + 2
    assert plan_change_at(state.shows, state.file, before, revised, at) == at
    assert revised[2].dmx(revised[2].render(at)[1]) != before[2].dmx(before[2].render(at)[1])
    assert follow_settings(state.arc, state.shows, current, listener)["feedback_temporary"]
    assert director_control({**message, "restore_feedback": True}, state.shows, {}, listener)
    state.settle()
    assert not follow_settings(state.arc, state.shows, current, listener)["feedback_temporary"]


def test_feedback_controls_reject_reloads_and_explain_same_file_on_two_decks(ai_show):  # noqa: F811
    from amadeus.show.live import follow_settings

    state = ai_show
    listener = FeedbackListener(state.loads)
    old_generation = listener.decks[1].load_generation
    state.loads.publish({1: deck(1, state.file)}, reset=True)
    message = {"type": "director", "deck": 1, "track": Path(state.file).stem,
               "token": state.shows.settings_token(state.file), "load_generation": old_generation, "feedback": "more"}
    assert not director_control(message, state.shows, {}, listener)
    state.loads.publish({1: deck(1, state.file), 2: deck(2, state.file)})
    current = listener.decks[1]
    status = follow_settings(state.arc, state.shows, current, listener)
    assert status["feedback_blocked"] and not status["feedback_supported"]
    message["load_generation"] = current.load_generation
    assert not director_control(message, state.shows, {}, listener)
    assert not state.queued and not state.shows.feedback_pending


def test_feedback_save_is_offered_and_accepted_only_for_unchanged_saved_shows(
    live, settings_live, monkeypatch,  # noqa: F811
):
    from amadeus.show import feedback
    from amadeus.show.live import follow_settings
    from amadeus.show.sources.base import DeckLoads

    state = settings_live
    state.arc.enabled = False
    state.shows.set_shape(state.arc.plan_shape())
    state.settle()
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    listener = FeedbackListener(state.loads)
    current = listener.decks[1]
    message = {"type": "director", "deck": 1, "track": Path(state.file).stem,
               "token": state.shows.settings_token(state.file), "load_generation": current.load_generation}
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "neon"}})
    assert director_control({**message, "feedback": "more colour"}, state.shows, {}, listener, state.arc)
    state.settle()
    assert follow_settings(state.arc, state.shows, current, listener)["feedback_can_save"]
    state.arc.enabled = True
    assert not follow_settings(state.arc, state.shows, current, listener)["feedback_can_save"]
    assert not director_control({**message, "save_feedback": True}, state.shows, {}, listener, state.arc)
    state.arc.enabled = False
    assert director_control({**message, "save_feedback": True}, state.shows, {}, listener, state.arc)
    assert not follow_settings(state.arc, state.shows, current, listener)["feedback_can_save"]


def test_live_metadata_identifies_the_plan_load_as_well_as_the_displayed_title(prepared):  # noqa: F811
    from amadeus.show import feed

    _, analysis, rig, record = prepared
    plan = [playback.Decision(**d) for d in record["generated"]]
    current = json.loads(feed.hello(analysis, plan, rig, None, title="Deck 1: song.wav",
                                   director="rules", live_token="first-load"))
    replaced = json.loads(feed.hello(analysis, plan, rig, None, title="Deck 1: song.wav",
                                    director="rules", live_token="another-load"))
    assert current["track"] == replaced["track"]
    assert current["live_token"] != replaced["live_token"]
    assert any(field["name"] == "palette" for field in current["lighting_fields"])


def test_live_lighting_is_scoped_coalesced_and_never_changes_saved_shows(live, settings_live):  # noqa: F811
    state = settings_live
    before = saved.load(edits.identify(live.song), "rig", "shared")
    decision = state.shows.shows[state.file][1][0]
    for palette in ("warm", "cool", "neon"):
        assert _control(state, phrase=0, start=decision.start, end=decision.end, field="palette", value=palette)
    assert len(state.queued) == 1
    state.settle()
    assert state.shows.shows[state.file][1][0].palette == "neon"
    assert state.shows.shows[state.file][1][1].palette == live.record["generated"][1]["palette"]
    assert saved.load(edits.identify(live.song), "rig", "shared") == before
    assert _control(state, restore=True)
    state.settle()
    assert state.shows.shows[state.file][1][0].palette == live.record["generated"][0]["palette"]
    assert saved.load(edits.identify(live.song), "rig", "shared") == before


def test_current_phrase_edit_and_restore_reach_rendered_dmx_before_the_next_phrase(live, settings_live):  # noqa: F811
    state = settings_live
    original = state.shows.shows[state.file]
    decision = original[1][0]
    t = decision.start + 2
    before = original[2].dmx(original[2].render(t)[1])
    for field, value in (("palette", "neon"), ("par_base", "full")):
        assert _control(state, phrase=0, start=decision.start, end=decision.end, field=field, value=value)
    state.settle()
    corrected = state.shows.shows[state.file]
    at = plan_change_at(state.shows, state.file, original, corrected, t)
    playing = corrected if t >= at else original
    assert at == t
    assert playing[2].dmx(playing[2].render(t)[1]) != before
    assert _control(state, restore=True)
    state.settle()
    restored = state.shows.shows[state.file]
    assert plan_change_at(state.shows, state.file, corrected, restored, t) == t
    assert restored[2].dmx(restored[2].render(t)[1]) == before
    assert saved.load(edits.identify(live.song), "rig", "shared").data == live.record


def test_preferences_keep_phrase_handover_after_an_earlier_live_lighting_edit(settings_live):  # noqa: F811
    state = settings_live
    decision = state.shows.shows[state.file][1][0]
    assert _control(state, phrase=0, start=decision.start, end=decision.end, field="palette", value="neon")
    state.settle()
    old = state.shows.shows[state.file]
    state.shows.change_settings(state.file, {**state.shows.settings(state.file), "movement": "flowing"})
    state.settle()
    t = decision.start + 2
    assert plan_change_at(state.shows, state.file, old, state.shows.shows[state.file], t) == next_phrase(old[1], t)

@pytest.mark.parametrize("change", [
    {"token": "older-load"}, {"track": "another-song"}, {"deck": True},
    {"start": False}, {"field": "safety"}, {"value": "invalid"}, {"remember": True},
])
def test_invalid_or_stale_live_controls_preserve_the_current_show(settings_live, change):  # noqa: F811
    state = settings_live
    decision = state.shows.shows[state.file][1][0]
    current = state.shows.shows[state.file]
    request = dict(phrase=0, start=decision.start, end=decision.end, field="palette", value="warm")
    assert not _control(state, **{**request, **change})
    assert not state.queued
    assert state.shows.shows[state.file] is current


def test_live_corrections_are_removed_on_unload_and_stale_jobs_cannot_restore_them(settings_live):  # noqa: F811
    state = settings_live
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    decision = state.shows.shows[state.file][1][0]
    assert _control(state, phrase=0, start=decision.start, end=decision.end, field="palette", value="warm")
    state.shows.apply_saved(set(), set())
    state.settle()
    assert state.file not in state.shows.live_controls
    assert state.file not in state.shows.settings_tokens


@pytest.mark.parametrize("named_show", [False, True])
def test_live_genre_is_temporary_unless_remembering_is_explicit(
    live, settings_live, monkeypatch, named_show,  # noqa: F811
):
    state = settings_live
    state.shows.selection = None
    state.shows.bases.clear()
    state.shows.shows[state.file] = (*state.shows.shows[state.file][:3], "rules")
    state.shows.director = "rules"
    if named_show:
        from amadeus.director.style import NAMED

        state.shows.named = next(iter(NAMED))
    calls = []
    persisted = []

    def plan(*args, **kwargs):
        choice = kwargs.get("genre_override")
        calls.append(choice)
        analysis = copy.copy(live.analysis)
        analysis.genre, analysis.genre_source = choice or live.analysis.genre, "you" if choice else "audio"
        style = kwargs["style_genre"]
        analysis.style = style if isinstance(style, str) else ""
        if named_show:
            assert analysis.style == state.shows.named
        if choice:
            analysis._live_genre_choice = choice
        return analysis, [replace(playback.Decision(**d)) for d in live.record["generated"]]

    monkeypatch.setattr(pipeline, "get_plan", plan)
    monkeypatch.setattr(tracks, "astra_directs", lambda: False)
    monkeypatch.setattr(genre, "set_track_override", lambda *args, **kwargs: persisted.append((args, kwargs)))
    monkeypatch.setattr(state.shows, "_engine", lambda *args: object())
    assert _control(state, genre="hiphop", remember=False)
    state.settle()
    assert calls == ["hiphop"]
    assert not persisted
    assert state.shows.shows[state.file][0].genre == "hiphop"
    assert _control(state, genre="rock", remember=True)
    state.settle()
    assert persisted[0][0][1] == "rock"
    assert calls[-1] == "rock"
    assert state.file not in state.shows.settings_errors


@pytest.mark.parametrize("imported_grid", [False, True])
def test_pipeline_genre_correction_restores_cached_analysis_without_leaking_to_the_next_load(
    prepared, monkeypatch, imported_grid,  # noqa: F811
):
    song, analysis, rig, _ = prepared
    from amadeus.audio import vdj_grid
    monkeypatch.setattr(pipeline, "CACHE", song.parent / "plans")
    pipeline.CACHE.mkdir()
    monkeypatch.setattr(pipeline, "theme_of", lambda _: None)
    monkeypatch.setattr(pipeline, "readable_audio", lambda path, *args: path)
    monkeypatch.setattr(vdj_grid, "lighting_enabled", lambda: imported_grid)
    monkeypatch.setattr(vdj_grid, "find", lambda *args: SimpleNamespace(grid=vdj_grid.Grid(1, 0.5)))
    original = analysis.genre
    corrected, _ = pipeline.get_plan(song, "rules", False, rig=rig, analysis=analysis, genre_override="hiphop")
    assert corrected.genre == "hiphop" and corrected.genre_source == "you"
    assert analysis.genre == original and not hasattr(analysis, "_live_genre_choice")
    restored, _ = pipeline.get_plan(song, "rules", False, rig=rig, analysis=corrected)
    assert restored.genre == original and not hasattr(restored, "_live_genre_choice")
    assert corrected.genre == "hiphop"


def test_live_director_changes_cannot_target_the_other_deck_with_the_displayed_token(settings_live):  # noqa: F811
    state = settings_live
    other = str(Path(state.file).with_name("other.wav"))
    second = SimpleNamespace(deck=2, file=other, stream=None, artist="", title="")
    unchanged = state.shows.shows[other] = state.shows.shows[state.file]
    state.shows.settings_tokens[other] = "other-load"
    decision = unchanged[1][0]
    request = dict(type="director", deck=2, track="other", token=state.shows.settings_token(state.file),
                   phrase=0, start=decision.start, end=decision.end, field="palette", value="warm")
    assert not director_control(request, state.shows, {1: state.deck, 2: second})
    assert _control(state, phrase=0, start=decision.start, end=decision.end, field="palette", value="warm")
    state.settle()
    assert state.shows.shows[other] is unchanged
    assert other not in state.shows.live_controls


def test_a_queued_remembered_genre_cannot_write_after_unload_and_reload(settings_live, monkeypatch):  # noqa: F811
    state = settings_live
    state.shows.bases.clear()
    state.shows.shows[state.file] = (*state.shows.shows[state.file][:3], "rules")
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    monkeypatch.setattr(genre, "set_track_override", lambda *args, **kwargs: pytest.fail("stale genre was written"))
    assert _control(state, genre="rock", remember=True)
    state.shows.apply_saved(set(), set())
    state.shows.loaded = {state.file}
    state.shows.settings_tokens[state.file] = "next-load"
    state.settle()
    assert not state.shows.live_genres and not state.shows.genre_versions


def test_prepared_and_timecoded_shows_reject_live_genre_changes(settings_live):  # noqa: F811
    state = settings_live
    assert not _control(state, genre="rock", remember=False)
    assert not state.shows.live_genres
    assert not state.queued


def test_live_change_can_take_over_in_the_last_phrase_without_changing_old_handover_behavior(prepared):  # noqa: F811
    plan = [playback.Decision(**d) for d in prepared[3]["generated"]]
    assert math.isinf(next_phrase(plan, plan[-1].start + 1))
    assert next_phrase(plan, plan[-1].start + 1, allow_last=True) < plan[-1].end
