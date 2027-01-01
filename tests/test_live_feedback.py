import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from amadeus import aikey
from amadeus.audio import edits, special_moments
from amadeus.show import feedback, saved
from amadeus.show.sources.base import FEEDBACK_DUPLICATE, Deck, DeckLoads
from tests.test_saved_show_live import live, settings_live  # noqa: F401
from tests.test_saved_show_playback import prepared  # noqa: F401


@pytest.fixture
def ai_show(live, settings_live, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(special_moments, "DATABASE", tmp_path / "moments.sqlite3")
    state = settings_live
    show = state.shows.shows[state.file]
    state.shows._install(state.file, show[0], state.shows.directed[state.file], "openai")
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    state.shows.settings_token(state.file)
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    return state


def deck(number, file):
    return Deck(number, file, 1, 120, True, 120, 120, 1, 0)


def guard(state, number=1):
    current = state.loads.decks[number]
    return state.loads.guard(number, current.load_generation, current.file)


def test_feedback_status_does_not_stat_audio_files_on_every_lighting_frame(ai_show, monkeypatch):
    from amadeus.show.sources import base

    state = ai_show
    calls = []
    original = base._same_file
    monkeypatch.setattr(base, "_same_file", lambda a, b: calls.append((a, b)) or original(a, b))
    state.loads.publish({1: deck(1, state.file), 2: deck(2, "different.wav")})
    checked = len(calls)
    assert checked
    for _ in range(40):
        assert guard(state).reason() is None
        state.loads.publish({1: deck(1, state.file), 2: deck(2, "different.wav")})
    assert len(calls) == checked


def test_remote_decks_sharing_one_cached_file_cannot_receive_independent_feedback(ai_show):
    state = ai_show
    state.loads.publish({1: deck(1, state.file), 2: deck(2, state.file)},
                        observed={1: "remote-one.wav", 2: "remote-two.wav"})
    assert guard(state).reason() == FEEDBACK_DUPLICATE


def request(state, text, current=None):
    state.shows.change_feedback(state.file, text, state.shows.settings_token(state.file), current or guard(state))


@pytest.mark.parametrize("legacy_version", [None, 3, 4])
def test_feedback_can_be_saved_only_without_other_live_changes(
    live, settings_live, monkeypatch, legacy_version,  # noqa: F811
):
    state = settings_live
    track = edits.identify(live.song)
    if legacy_version is not None:
        original = saved.load(track, "rig", "shared")
        legacy = copy.deepcopy(original.data)
        legacy["version"] = legacy_version
        for key in ("generated", "source_generated"):
            for decision in legacy[key]:
                decision.pop("zoom")
                if legacy_version < 4:
                    decision.pop("role_looks")
        saved.save(track, "rig", "shared", legacy, original.revision)
        assert state.shows._saved(state.file)
    state.arc.enabled = False
    state.shows.set_shape(state.arc.plan_shape())
    state.settle()
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    token = state.shows.settings_token(state.file)
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    before = saved.load(track, "rig", "shared")
    current = state.shows.shows[state.file][1][0].palette
    palette = "neon" if current != "neon" else "cool"
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": palette}})
    request(state, "more colour")
    state.settle()
    assert not state.shows.feedback_can_save(state.file, True)
    assert state.shows.feedback_can_save(state.file, False)
    state.shows.live_controls[state.file] = {0: {"head_light": "off"}}
    assert not state.shows.feedback_can_save(state.file, False)
    state.shows.live_controls.pop(state.file)
    played = copy.deepcopy(state.shows.shows[state.file][1])
    state.shows.save_feedback(state.file, token, guard(state), state.arc)
    after = saved.load(track, "rig", "shared")
    assert after.revision != before.revision
    assert after.data["version"] == saved.VERSION
    assert not state.shows.feedback_controls.get(state.file)
    assert state.shows.bases[state.file].plan == played
    assert state.shows.shows[state.file][1] == played
    from amadeus.show import playback
    assert playback.load_live(live.song, object(), live.rig, "test-v2", live.cache).plan == played


def test_feedback_save_rejects_a_changed_saved_show(live, settings_live, monkeypatch):  # noqa: F811
    state = settings_live
    state.arc.enabled = False
    state.shows.set_shape(state.arc.plan_shape())
    state.settle()
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    token = state.shows.settings_token(state.file)
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "neon"}})
    request(state, "more colour")
    state.settle()
    track = edits.identify(live.song)
    before = saved.load(track, "rig", "shared")
    changed = saved.edit_values(before.data, [0], "shared", {"head_light": "off"})
    newer = saved.save(track, "rig", "shared", changed, before.revision)
    with pytest.raises(ValueError, match="saved lighting changed"):
        state.shows.save_feedback(state.file, token, guard(state), state.arc)
    assert saved.load(track, "rig", "shared") == newer


def test_feedback_save_preserves_the_playing_phrase_after_show_shaping(live, settings_live, monkeypatch):  # noqa: F811
    state = settings_live
    track = edits.identify(live.song)
    original = saved.load(track, "rig", "shared")
    data = copy.deepcopy(original.data)
    data["settings"]["intensity"] = 5
    saved.save(track, "rig", "shared", data, original.revision)
    assert state.shows._saved(state.file)
    state.arc.enabled = False
    state.shows.set_shape(state.arc.plan_shape())
    state.settle()
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    token = state.shows.settings_token(state.file)
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"intensity": 0}})
    request(state, "make the first phrase quiet")
    state.settle()
    played = copy.deepcopy(state.shows.shows[state.file][1])
    assert played[0].intensity == 0
    state.shows.save_feedback(state.file, token, guard(state), state.arc)
    assert state.shows._saved(state.file)
    assert state.shows.shows[state.file][1] == played
    stored = saved.load(track, "rig", "shared")
    assert stored.data["feedback"] == [{"phrase": 0, "values": {"intensity": 0}}]
    changed = saved.edit_values(stored.data, [0], "shared", {"intensity": 3})
    assert not changed["feedback"]


@pytest.mark.parametrize("director", ["openai", "ollama:chosen-model"])
def test_prepared_ai_feedback_renders_without_overwriting_saved_or_manual_lighting(
    live, settings_live, monkeypatch, director,  # noqa: F811
):
    state = settings_live
    track = edits.identify(live.song)
    original = saved.load(track, "rig", "shared")
    manual = saved.edit_values(original.data, [0], "shared", {"par_base": "full"})
    saved.save(track, "rig", "shared", manual, original.revision)
    assert state.shows._saved(state.file)
    state.shows.director = director
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    state.shows.settings_token(state.file)
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    decision = state.shows.shows[state.file][1][0]
    state.shows.change_lighting(state.file, 0, decision.start, decision.end, "head_light", "off")
    state.settle()
    before = state.shows.shows[state.file]
    assert before[3] == "saved" and state.shows.feedback_supported(state.file)
    t = decision.start + 2
    dmx = before[2].dmx(before[2].render(t)[1])
    record = saved.load(track, "rig", "shared")
    palette = "neon" if before[1][0].palette != "neon" else "cool"
    def revise(rig, plan, selected, text):
        assert plan == before[1] and selected == director and text == "more colour"
        return {0: {"palette": palette, "par_base": "off", "head_light": "steady"}}
    monkeypatch.setattr(feedback, "revise", revise)
    request(state, "more colour")
    assert state.shows.shows[state.file] is before
    state.settle()
    revised = state.shows.shows[state.file]
    assert revised[1][0].par_base == "full" and revised[1][0].head_light == "off"
    assert revised[2].dmx(revised[2].render(t)[1]) != dmx
    assert saved.load(track, "rig", "shared") == record
    state.shows.restore_feedback(state.file, guard(state))
    state.settle()
    restored = state.shows.shows[state.file]
    assert restored[2].dmx(restored[2].render(t)[1]) == dmx
    assert restored[1][0].par_base == "full" and restored[1][0].head_light == "off"
    assert saved.load(track, "rig", "shared") == record


def test_saved_feedback_rejects_rules_and_a_superseded_director(live, settings_live, monkeypatch):  # noqa: F811
    state = settings_live
    state.shows.following_loads = True
    state.shows.loaded = {state.file}
    state.shows.settings_token(state.file)
    state.loads = DeckLoads()
    state.loads.publish({1: deck(1, state.file)})
    original = state.shows.shows[state.file]
    state.shows.director = "rules"
    assert not state.shows.feedback_supported(state.file)
    with pytest.raises(ValueError, match="AI-directed"):
        request(state, "change")
    state.shows.director = "openai"
    def revise(*args):
        state.shows.director = "ollama:other"
        return {0: {"palette": "neon"}}
    monkeypatch.setattr(feedback, "revise", revise)
    request(state, "change")
    state.settle()
    assert state.shows.shows[state.file] is original
    assert state.file not in state.shows.feedback_controls


def test_feedback_changes_rendered_output_temporarily_and_preserves_manual_choices(ai_show, live, monkeypatch):  # noqa: F811
    state = ai_show
    show = state.shows.shows[state.file]
    decision = show[1][0]
    state.shows.change_lighting(state.file, 0, decision.start, decision.end, "par_base", "full")
    state.settle()
    before = state.shows.shows[state.file]
    t = decision.start + 2
    dmx = before[2].dmx(before[2].render(t)[1])
    record = saved.load(edits.identify(live.song), "rig", "shared")
    palette = "neon" if before[1][0].palette != "neon" else "cool"
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": palette, "par_base": "off"}})
    request(state, "more light")
    assert state.shows.shows[state.file] is before
    state.settle()
    revised = state.shows.shows[state.file]
    assert revised[1][0].par_base == "full"
    assert revised[2].dmx(revised[2].render(t)[1]) != dmx
    assert saved.load(edits.identify(live.song), "rig", "shared") == record
    state.shows.restore_feedback(state.file, guard(state))
    state.settle()
    restored = state.shows.shows[state.file]
    assert restored[1][0].par_base == "full"
    assert restored[2].dmx(restored[2].render(t)[1]) == dmx
    assert saved.load(edits.identify(live.song), "rig", "shared") == record


def test_rapid_feedback_restore_and_stale_deck_are_rejected(ai_show, monkeypatch):
    state = ai_show
    calls = []
    monkeypatch.setattr(feedback, "revise",
                        lambda rig, plan, director, text: calls.append(text) or {0: {"palette": "cool"}})
    original = state.shows.shows[state.file]
    request(state, "first")
    request(state, "second")
    state.settle()
    assert calls == ["second"]
    assert state.shows.shows[state.file][1][0].palette == "cool"
    request(state, "third")
    state.shows.restore_feedback(state.file, guard(state))
    state.settle()
    assert calls == ["second"]
    assert state.shows.shows[state.file][1][0].palette == original[1][0].palette
    old_guard = guard(state)
    state.loads.publish({1: deck(1, "other.wav")})
    with pytest.raises(ValueError, match="changed"):
        request(state, "stale", current=old_guard)
    assert calls == ["second"] and not state.shows.feedback_pending


def test_feedback_unload_and_failure_leave_show_untouched(ai_show, monkeypatch):
    state = ai_show
    original = state.shows.shows[state.file]
    def fail(*args):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(feedback, "revise", fail)
    request(state, "change")
    state.settle()
    assert state.shows.shows[state.file] is original
    assert state.shows.settings_errors[state.file] == "model unavailable"
    request(state, "again")
    state.shows.apply_saved(set(), set())
    state.settle()
    assert state.shows.shows[state.file] is original
    assert state.file not in state.shows.feedback_pending


@pytest.mark.parametrize("event", ["deck", "restore", "newer", "unload"])
def test_obsolete_reply_is_discarded_after_model_returns(ai_show, monkeypatch, event):
    state = ai_show
    before = state.shows.shows[state.file]
    old_guard = guard(state)
    def revise(*args):
        if event == "deck":
            state.loads.publish({1: deck(1, "other.wav")})
        elif event == "restore":
            state.shows.restore_feedback(state.file, guard(state))
        elif event == "newer":
            request(state, "newer")
        else:
            state.shows.apply_saved(set(), set())
        return {0: {"palette": "cool"}}
    monkeypatch.setattr(feedback, "revise", revise)
    request(state, "older", old_guard)
    fn, args = state.queued.pop(0)
    fn(*args)
    assert state.shows.shows[state.file] is before
    if event == "newer":
        monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "neon"}})
    state.settle()
    if event == "newer":
        assert state.shows.shows[state.file][1][0].palette == "neon"
    else:
        assert state.shows.shows[state.file] is before


def test_feedback_does_not_change_other_track(ai_show, monkeypatch):
    state = ai_show
    other = str(Path(state.file).with_name("other.wav"))
    state.shows.loaded.add(other)
    state.loads.publish({1: deck(1, state.file), 2: deck(2, other)})
    state.shows.shows[other] = state.shows.shows[state.file]
    state.shows.directed[other] = state.shows.directed[state.file]
    before = state.shows.shows[other]
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "neon"}})
    request(state, "change")
    state.settle()
    assert state.shows.shows[other] is before
    assert other not in state.shows.feedback_controls
    first = state.shows.shows[state.file]
    monkeypatch.setattr(feedback, "revise", lambda *args: {0: {"palette": "warm"}})
    state.shows.change_feedback(other, "change deck two", state.shows.settings_token(other), guard(state, 2))
    state.settle()
    assert state.shows.shows[state.file] is first
    assert state.shows.shows[other][1][0].palette == "warm"


def test_duplicate_decks_reject_submission_and_restore_with_a_reason(ai_show):
    state = ai_show
    state.loads.publish({1: deck(1, state.file), 2: deck(2, state.file)})
    assert guard(state).reason() == FEEDBACK_DUPLICATE
    with pytest.raises(ValueError, match="more than one deck"):
        request(state, "change")
    with pytest.raises(ValueError, match="more than one deck"):
        state.shows.restore_feedback(state.file, guard(state))
    assert not state.queued


@pytest.mark.parametrize("when", ["model", "engine"])
def test_duplicate_appearing_during_preparation_cannot_apply(ai_show, monkeypatch, when):
    state = ai_show
    before = state.shows.shows[state.file]
    def add_duplicate():
        state.loads.publish({1: deck(1, state.file), 2: deck(2, state.file)})
    def revise(*args):
        if when == "model":
            add_duplicate()
        return {0: {"palette": "neon"}}
    build = state.shows._engine
    def engine(*args):
        result = build(*args)
        if when == "engine":
            add_duplicate()
        return result
    monkeypatch.setattr(feedback, "revise", revise)
    monkeypatch.setattr(state.shows, "_engine", engine)
    request(state, "change")
    state.settle()
    assert state.shows.shows[state.file] is before
    assert state.file not in state.shows.feedback_controls


def test_same_file_reloaded_on_original_deck_cannot_accept_old_reply(ai_show, monkeypatch):
    state = ai_show
    other = str(Path(state.file).with_name("other.wav"))
    state.loads.publish({1: deck(1, state.file), 2: deck(2, other)})
    before = state.shows.shows[state.file]
    old_guard = guard(state)
    def revise(*args):
        state.loads.publish({1: deck(1, ""), 2: deck(2, state.file)})
        state.loads.publish({1: deck(1, state.file), 2: deck(2, other)})
        return {0: {"palette": "neon"}}
    monkeypatch.setattr(feedback, "revise", revise)
    request(state, "change", old_guard)
    state.settle()
    assert state.shows.shows[state.file] is before
    assert not old_guard() and guard(state)()
    with pytest.raises(ValueError, match="changed"):
        request(state, "late message", old_guard)


def test_feedback_rejects_unsupported_and_invalid_requests(ai_show):
    state = ai_show
    with pytest.raises(ValueError):
        request(state, " ")
    with pytest.raises(ValueError):
        request(state, "x" * 4001)
    show = state.shows.shows[state.file]
    state.shows.shows[state.file] = (*show[:3], "rules")
    with pytest.raises(ValueError):
        request(state, "change")
    assert not state.queued


def test_model_receives_entire_song_and_invalid_output_is_rejected(ai_show, monkeypatch):
    plan = ai_show.shows.shows[ai_show.file][1]
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(answers=[SimpleNamespace(name=q["name"], model_dump=lambda: {
            "type": "choice", "choice": "__keep__"}) for q in kwargs["questions"]])
    monkeypatch.setattr(aikey, "missing", lambda: False)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda: SimpleNamespace(
        decisions=SimpleNamespace(create=create))))
    assert feedback.revise(ai_show.shows.rig, plan, "openai", "make it warmer") == {}
    assert "make it warmer" in calls[0]["input"]
    assert all(f'"phrase": {d.phrase}' in calls[0]["input"] for d in plan)
    assert all(not Path(name).exists() for name in ("decisions-cache.json",))
    def incomplete(**kwargs):
        response = create(**kwargs)
        response.answers.pop()
        return response
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda: SimpleNamespace(
        decisions=SimpleNamespace(create=incomplete))))
    with pytest.raises(ValueError, match="incomplete"):
        feedback.revise(ai_show.shows.rig, copy.deepcopy(plan), "openai", "change")


def test_large_feedback_is_split_at_provider_limit_and_rejects_later_batch_failure(ai_show, monkeypatch):
    plan = ai_show.shows.shows[ai_show.file][1] * 100
    batches = []

    def create(**kwargs):
        batches.append(kwargs)
        assert 0 < len(kwargs["questions"]) <= 400
        return SimpleNamespace(answers=[SimpleNamespace(name=q["name"], model_dump=lambda: {
            "type": "choice", "choice": "__keep__"}) for q in kwargs["questions"]])

    monkeypatch.setattr(aikey, "missing", lambda: False)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda: SimpleNamespace(
        decisions=SimpleNamespace(create=create))))
    assert feedback.revise(ai_show.shows.rig, plan, "openai", "change") == {}
    assert len(batches) > 1 and sum(len(batch["questions"]) for batch in batches) > 400
    assert all(batch["input"] == batches[0]["input"] for batch in batches)
    calls = len(batches)

    def fail_later(**kwargs):
        response = create(**kwargs)
        if len(batches) > calls + 1:
            response.answers.pop()
        return response

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda: SimpleNamespace(
        decisions=SimpleNamespace(create=fail_later))))
    with pytest.raises(ValueError, match="incomplete"):
        feedback.revise(ai_show.shows.rig, plan, "openai", "change")


def test_ollama_uses_selected_model_and_does_not_cache(ai_show, monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self):
            return json.dumps({"answers": {name: {"type": "choice", "choice": "__keep__"}
                                            for name in body["questions"]}}).encode()
    body = {}
    def open_url(request, timeout):
        body.update(json.loads(request.data))
        assert timeout == 300
        return Response()
    monkeypatch.setattr(feedback.urllib.request, "urlopen", open_url)
    assert feedback.revise(ai_show.shows.rig, ai_show.shows.shows[ai_show.file][1],
                           "ollama:chosen-model", "make it warmer") == {}
    assert body["model"] == "chosen-model"
    assert "make it warmer" in body["state"]["music"]
