import json
import sqlite3
from pathlib import Path

import pytest

from amadeus.audio import edits, special_moments
from amadeus.director import RuleDirector, direct
from amadeus.engine import Engine, motion
from amadeus.engine.state import State
from amadeus.rig.groups import head_groups, laser_list
from amadeus.rig.loader import load_rig
from tests.synthetic import synthetic_analysis
from tests.test_saved_show_live import live, settings_live  # noqa: F401
from tests.test_saved_show_playback import prepared  # noqa: F401


@pytest.fixture
def song(tmp_path, monkeypatch):
    monkeypatch.setattr(edits, "DIR", tmp_path / "song-edits")
    first = tmp_path / "song.wav"
    first.write_bytes(b"same song")
    return first, tmp_path / "moments.sqlite3"


def _sections():
    return [
        {"start": 0.0, "end": 10.0, "name": "intro"},
        {"start": 10.0, "end": 30.0, "name": "prechorus"},
        {"start": 30.0, "end": 80.0, "name": "chorus"},
        {"start": 80.0, "end": 100.0, "name": "outro"},
    ]


def _moment(kind, time, duration):
    return {"id": "39e46d1d-5c3f-4854-9b11-fb9019d512e0", "kind": kind, "time": time, "duration": duration}


def test_special_moments_are_durable_shared_and_independent_by_scope(song):
    path, database = song
    track = edits.identify(path)
    saved, revision = special_moments.save(track, "", [
        _moment("hit", 5.0, 0.2),
        {**_moment("prechorus_drop", 30.0, 2.0), "id": "7c1996e8-968c-4b6e-a113-c35188476cba"},
        {**_moment("hard_transition", 30.0, 0), "id": "64f83bfe-3677-47b2-bb14-97f1c4c17aa8"},
        {**_moment("final_hit_fade", 95.0, 5.0), "id": "673e90e3-6031-4e50-a689-d76c6c8e733e"},
    ], 100, _sections(), database=database)
    assert len(saved) == 4

    duplicate = path.with_name("duplicate.wav")
    duplicate.write_bytes(path.read_bytes())
    duplicate_track = edits.identify(duplicate)
    assert special_moments.load(duplicate_track, 100, _sections(), database=database) == (saved, revision)

    independent, independent_revision = special_moments.save(
        duplicate_track, "", [_moment("hit", 6.0, 0.2)], 100, _sections(), scope="copy", database=database,
    )
    assert independent_revision != revision
    assert special_moments.load(duplicate_track, 100, _sections(), scope="copy", database=database)[0] == independent
    assert special_moments.load(duplicate_track, 100, _sections(), database=database)[0] == saved

    moved = path.with_name("moved.wav")
    path.rename(moved)
    assert special_moments.load(edits.identify(moved), 100, _sections(), database=database)[0] == saved


@pytest.mark.parametrize(
    "moment, message",
    [
        ({**_moment("prechorus_drop", 80.0, 2.0), "release": 81.0}, "fade start"),
        (_moment("final_hit_fade", 94.0, 5.0), "end of the song"),
        (_moment("hard_transition", 31.0, 0), "section boundary"),
        (_moment("hit", 99.9, 0.2), "end of the song"),
    ],
)
def test_invalid_moment_times_and_durations_are_rejected(song, moment, message):
    path, database = song
    with pytest.raises(ValueError, match=message):
        special_moments.save(edits.identify(path), "", [moment], 100, _sections(), database=database)


def test_old_drop_migrates_without_changing_its_release_and_new_drop_is_not_section_bound(song):
    path, database = song
    track = edits.identify(path)
    legacy = _moment("prechorus_drop", 30.0, 2.0)
    moments, revision = special_moments.save(track, "", [legacy], 100, _sections(), database=database)
    assert (moments[0].time, moments[0].duration, moments[0].release) == (28, 2, 30)
    new = {**legacy, "time": 42.0, "duration": 3.0, "release": 49.0}
    moments, _ = special_moments.save(track, revision, [new], 100, _sections(), database=database)
    assert (moments[0].time, moments[0].duration, moments[0].release) == (42, 3, 49)


def test_version_one_saved_drop_is_read_then_upgraded_on_save(song):
    path, database = song
    track = edits.identify(path)
    legacy = _moment("prechorus_drop", 30.0, 2.0)
    _, revision = special_moments.save(track, "", [legacy], 100, _sections(), database=database)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE moments SET data=?", (json.dumps([legacy]),))
        db.execute("PRAGMA user_version=1")
    moments, loaded_revision = special_moments.load(track, 100, _sections(), database=database)
    assert loaded_revision == revision and moments[0].time == 28 and moments[0].release == 30
    special_moments.save(track, revision, special_moments.as_data(moments), 100, _sections(), database=database)
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == special_moments.VERSION
    assert special_moments.load(track, 100, _sections(), database=database)[0] == moments


def test_version_two_hit_is_preserved_and_new_lead_up_round_trips(song):
    path, database = song
    track = edits.identify(path)
    old = _moment("hit", 5, 0.2)
    _, revision = special_moments.save(track, "", [old], 100, _sections(), database=database)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE moments SET data=?", (json.dumps([old]),))
        db.execute("PRAGMA user_version=2")
    loaded, _ = special_moments.load(track, 100, _sections(), database=database)
    assert loaded[0].lead_start is None and loaded[0].lead_level is None
    changed = {**old, "lead_start": 3.0, "lead_level": 0.4}
    saved, _ = special_moments.save(track, revision, [changed], 100, _sections(), database=database)
    assert special_moments.load(track, 100, _sections(), database=database)[0] == saved
    assert (saved[0].lead_start, saved[0].lead_level) == (3, 0.4)


def test_newer_database_is_rejected_without_overwriting_it(song):
    path, database = song
    track = edits.identify(path)
    _, revision = special_moments.save(track, "", [_moment("hit", 5, 0.2)], 100, _sections(), database=database)
    with sqlite3.connect(database) as db:
        original = db.execute("SELECT data FROM moments").fetchone()[0]
        db.execute(f"PRAGMA user_version={special_moments.VERSION + 1}")
    with pytest.raises(ValueError, match="Unsupported"):
        special_moments.save(track, revision, [], 100, _sections(), database=database)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT data FROM moments").fetchone()[0] == original
        assert db.execute("PRAGMA user_version").fetchone()[0] == special_moments.VERSION + 1


@pytest.mark.parametrize("changes", [
    {"lead_start": -1}, {"lead_start": 5.1}, {"lead_start": float("nan")},
    {"lead_level": -0.01}, {"lead_level": 1.01}, {"lead_level": True},
])
def test_invalid_hit_lead_up_is_rejected(changes):
    with pytest.raises(ValueError, match="lead-up"):
        special_moments.validate([{**_moment("hit", 5, 0.2), **changes}], 100, _sections())


def test_drop_fades_holds_dark_then_releases_and_seeks_deterministically(rendered_show):
    analysis, rig, plan, sections = rendered_show
    moment = {**_moment("prechorus_drop", 2.0, 2.0), "release": 6.0}
    engine = Engine(analysis, plan, rig, special_moments=[moment], special_moment_sections=sections)
    eid = next(iter(engine.wheels))
    def apply(t):
        states = {eid: State(dimmer=0.8, white=0.4, r=0.2, g=0.3, b=0.4)}
        engine._apply_special_moments(t, states)
        return states[eid]
    assert apply(2).dimmer == pytest.approx(0.8)
    assert apply(3).dimmer == pytest.approx(0.4)
    assert apply(4).dimmer == apply(5.9).dimmer == 0
    assert apply(6).dimmer == pytest.approx(0.8)
    assert apply(3).white == pytest.approx(0.2)


@pytest.mark.parametrize("kind", ["hit", "prechorus_drop", "final_hit_fade"])
def test_white_flash_lights_dark_compatible_fixtures_then_fades(rendered_show, kind):
    analysis, rig, plan, sections = rendered_show
    start = analysis.duration - 2 if kind == "final_hit_fade" else 5
    moment = _moment(kind, start, 2)
    if kind == "prechorus_drop":
        moment["release"] = start + 3
    engine = Engine(analysis, plan, rig, special_moments=[moment], special_moment_sections=sections)
    eid = next(iter(engine._moment_flash_ids_eligible))

    def apply(t):
        state = {eid: State(), "room-or-dj": State(dimmer=0.4, r=0.2)}
        engine._apply_special_moments(t, state)
        assert state["room-or-dj"] == State(dimmer=0.4, r=0.2)
        return state[eid]

    peak = apply(start)
    middle = apply(start + 1)
    assert peak.dimmer == pytest.approx(rig["safety"]["master"])
    assert (peak.r, peak.g, peak.b) == (1, 1, 1)
    assert middle.dimmer == pytest.approx(peak.dimmer / 2)
    assert apply(start + 2).dimmer == 0
    assert apply(start).dimmer == peak.dimmer
    if kind == "prechorus_drop":
        assert apply(start + 2.5).dimmer == 0


def test_white_flash_reaches_fixture_dmx_as_a_fading_white(rendered_show):
    from amadeus.library import fixtures

    analysis, rig, plan, sections = rendered_show
    engine = Engine(analysis, plan, rig, special_moments=[_moment("hit", 5, 2)], special_moment_sections=sections)
    fixture = next(f for f in rig["fixtures"] if f["id"] == "compar1")
    ids = [e["id"] for e in rig["elements"] if e["fixture"] == fixture["id"]]
    def output(time):
        states = {eid: State() for eid in ids}
        engine._apply_special_moments(time, states)
        buf = bytearray(512)
        fixtures.patch(buf, fixture, states, limit=1)
        return list(buf[fixture["address"] - 1:fixture["address"] + 11])
    peak, halfway, end = output(5), output(6), output(7)
    assert peak == [128] * 12
    assert halfway == [64] * 12
    assert end == [0] * 12


def test_hit_lead_up_scales_the_current_show_and_honours_switch(rendered_show):
    analysis, rig, plan, sections = rendered_show
    moment = {**_moment("hit", 5, 0.5), "lead_start": 3, "lead_level": 0.4}
    engine = Engine(analysis, plan, rig, special_moments=[moment], special_moment_sections=sections)
    eid = next(iter(engine.wheels))
    def apply(t):
        states = {eid: State(dimmer=0.8, white=0.4)}
        engine._apply_special_moments(t, states)
        return states[eid]
    assert apply(3).dimmer == pytest.approx(0.8)
    assert apply(4).dimmer == pytest.approx(0.8 * 0.7)
    assert apply(5).dimmer == pytest.approx(0.8 * 0.4)
    assert apply(5.5).dimmer == pytest.approx(0.8)
    engine.special_moments_enabled = False
    assert apply(4).dimmer == pytest.approx(0.8)


@pytest.mark.parametrize("safety", [{"strobe_free": True}, {"limit_flashes": True, "max_flash_hz": 4}])
def test_safety_modes_suppress_added_white_flashes(rendered_show, safety):
    analysis, rig, plan, sections = rendered_show
    rig["safety"].update(safety)
    engine = Engine(analysis, plan, rig, special_moments=[_moment("hit", 5, 0.2)], special_moment_sections=sections)
    eid = next(iter(engine._moment_flash_ids_eligible))
    states = {eid: State()}
    engine._apply_special_moments(5, states)
    assert states[eid].dimmer == 0


def test_white_flash_respects_group_and_spotlight_ceiling(rendered_show):
    analysis, rig, plan, sections = rendered_show
    engine = Engine(analysis, plan, rig, special_moments=[_moment("hit", 5, 0.2)], special_moment_sections=sections)
    eid = next(iter(engine._moment_flash_ids_eligible))
    name = engine.group_of[eid]
    engine.rig["groups"] = {name: {"max": 0.12}}
    engine.spotlights.looks[eid] = ("primary_spot", (1.0, 0.9, 0.8), 0.4)
    state = {eid: State()}
    engine._apply_special_moments(5, state)
    assert state[eid].dimmer == pytest.approx(0.12)
    engine.spotlights.limit(state, rig["safety"]["master"], preserve_color=engine._moment_flashed_ids)
    assert (state[eid].r, state[eid].g, state[eid].b) == (1, 1, 1)


def test_white_flash_does_not_relight_eye_band_or_strobing_fixture(rendered_show, monkeypatch):
    from amadeus.rig import geometry

    analysis, rig, plan, sections = rendered_show
    engine = Engine(analysis, plan, rig, special_moments=[_moment("hit", 5, 0.2)], special_moment_sections=sections)
    head = engine.heads[0]["id"]
    engine._moment_flash_ids_eligible.add(head)
    monkeypatch.setattr(geometry, "in_eye_band", lambda *args: True)
    assert engine._moment_flash_ids_eligible
    par = next(iter(engine._moment_flash_ids_eligible - {head}))
    states = {head: State(), par: State(strobe_hz=4)}
    engine._apply_special_moments(5, states)
    assert states[head].dimmer == states[par].dimmer == 0


@pytest.mark.parametrize("kind", ["hit", "prechorus_drop", "final_hit_fade"])
def test_white_flash_reaches_rgb_mover_with_colour_wheel_metadata(rendered_show, kind):
    from amadeus.library import fixtures
    from amadeus.rig.loader import load_rig_dict

    analysis, rig, plan, sections = rendered_show
    rig["fixtures"][0].update(fixture="yiflamefly/19x20-moving-zoom-wash", mode="25ch")
    rig = load_rig_dict(rig)
    start = analysis.duration - 1 if kind == "final_hit_fade" else 5
    moment = _moment(kind, start, 1)
    if kind == "prechorus_drop":
        moment["release"] = start + 2
    engine = Engine(analysis, plan, rig, special_moments=[moment], special_moment_sections=sections)
    fixture = rig["fixtures"][0]
    ids = [e["id"] for e in rig["elements"] if e["fixture"] == fixture["id"]]
    assert set(ids) <= engine._moment_flash_ids_eligible
    assert set(ids) <= engine.mix_heads.keys() and not set(ids) & engine.wheel_heads.keys()
    states = {eid: State(r=0.1, g=0.2, b=0.3) for eid in ids}
    before = bytearray(512)
    fixtures.patch(before, fixture, states, limit=1)
    engine._apply_special_moments(start, states)
    assert all((s.r, s.g, s.b) == (1, 1, 1) and s.dimmer > 0 for s in states.values())
    buf = bytearray(512)
    fixtures.patch(buf, fixture, states, limit=1)
    assert all(buf[fixture["address"] - 1 + i] > 0 for i in (4, 5, 6, 8, 9, 10, 12, 13, 14))
    channels = fixtures.channels(fixtures.get(fixture["fixture"]), fixture["mode"])
    wheel = next(i for i, channel in enumerate(channels) if channel["attr"] == "color_wheel")
    assert before[fixture["address"] - 1 + wheel] == buf[fixture["address"] - 1 + wheel]


def test_overlapping_flashes_are_thinned_and_ordinary_flashes_keep_their_distance(rendered_show):
    analysis, rig, plan, sections = rendered_show
    first = _moment("hit", 5, 0.2)
    second = {**_moment("hit", 5.01, 0.2), "id": "7c1996e8-968c-4b6e-a113-c35188476cba"}
    engine = Engine(analysis, plan, rig, special_moments=[first, second], special_moment_sections=sections)
    engine._sync_moment_flashes()
    assert first["id"] in engine._moment_flash_ids and second["id"] not in engine._moment_flash_ids
    from amadeus.library import strobe
    gap = 1 / strobe.flash_hz(rig["safety"])
    assert all(abs(time - 5) >= gap - 1e-9 for time in engine.flash_t)
    engine.special_moments_enabled = False
    engine._sync_moment_flashes()
    assert (engine.flash_t == engine._base_flash_t).all()


def test_stale_moment_revision_cannot_overwrite_another_editor(song):
    path, database = song
    track = edits.identify(path)
    _, revision = special_moments.save(track, "", [_moment("hit", 5.0, 0.2)], 100, _sections(), database=database)
    with pytest.raises(ValueError, match="changed since opening"):
        special_moments.save(track, "", [], 100, _sections(), database=database)
    assert special_moments.load(track, 100, _sections(), database=database)[1] == revision


def test_independent_copy_starts_from_shared_moments_then_recovers_after_move(song):
    path, database = song
    shared_track = edits.identify(path)
    shared, _ = special_moments.save(
        shared_track, "", [_moment("hit", 5.0, 0.2)], 100, _sections(), database=database,
    )
    copy_path = path.with_name("copy.wav")
    copy_path.write_bytes(path.read_bytes())
    copy_track = edits.identify(copy_path)
    special_moments.copy_for_location(copy_track, database=database)
    copied, copy_revision = special_moments.load(
        copy_track, 100, _sections(), scope="copy", database=database,
    )
    assert copied == shared

    independent, _ = special_moments.save(
        copy_track, copy_revision, [_moment("hit", 8.0, 0.2)], 100, _sections(),
        scope="copy", database=database,
    )
    moved_path = copy_path.with_name("moved-copy.wav")
    copy_path.rename(moved_path)
    moved = edits.identify(moved_path)
    assert special_moments.load(moved, 100, _sections(), database=database)[0] == shared
    special_moments.recover_location(moved, str(copy_path), database=database)
    assert special_moments.load(moved, 100, _sections(), scope="copy", database=database)[0] == independent


@pytest.fixture
def rendered_show(tmp_path, monkeypatch):
    analysis = synthetic_analysis()
    rig = load_rig(Path(__file__).parent / "sets" / "small.json")
    rig["safety"]["limit_flashes"] = False
    monkeypatch.setattr(motion, "TRAJ_CACHE", tmp_path / "trajectories")
    plan = direct(analysis, RuleDirector(head_groups(rig), laser_list(rig), bool(rig.get("screen"))), verbose=False)
    sections = [{"start": decision.start, "end": decision.end, "name": decision.section} for decision in plan]
    return analysis, rig, plan, sections


def test_rendered_hit_preserves_output_limits_and_does_not_rewrite_the_plan(rendered_show):
    analysis, rig, plan, sections = rendered_show
    moment = _moment("hit", 3.0, 0.8)
    before = Engine(analysis, plan, rig)
    after = Engine(analysis, plan, rig, special_moments=[moment])
    base = before.render(3.1)[1]
    hit = after.render(3.1)[1]
    assert any((base[key].r, base[key].g, base[key].b) != (hit[key].r, hit[key].g, hit[key].b)
               for key in base if base[key].dimmer > 0 and base[key].strobe_hz == 0)
    assert all(hit[key].dimmer <= rig["safety"]["master"] + 1e-6 for key in hit)
    assert after.plan == plan
    assert all(section["start"] == item.start and section["end"] == item.end
               for section, item in zip(sections, plan))


def test_performance_switch_applies_immediately_to_each_song_and_hard_transitions(rendered_show):
    from amadeus.show.live import _render_show

    analysis, rig, plan, sections = rendered_show
    hit = _moment("hit", 3.0, 0.8)
    hard = {**_moment("hard_transition", plan[1].start, 0),
            "id": "64f83bfe-3677-47b2-bb14-97f1c4c17aa8"}
    baseline = Engine(analysis, plan, rig)
    first = Engine(analysis, plan, rig, special_moments=[hit, hard], special_moment_sections=sections)
    second = Engine(analysis, plan, rig, special_moments=[hit, hard], special_moment_sections=sections)
    expected = baseline.render(3.1)[1]
    saved = first.special_moments
    for engine in (first, second):
        assert _render_show(engine, 3.1, False)[1] == expected
        assert not engine._hard_transition_at(plan[1].start)
        assert _render_show(engine, 3.1, True)[1] != expected
        assert engine._hard_transition_at(plan[1].start)
        assert _render_show(engine, 3.1, False)[1] == expected
        assert engine.special_moments == saved


@pytest.mark.parametrize("kind", ["prechorus_drop", "final_hit_fade"])
def test_performance_switch_bypasses_fades_without_deleting_them(rendered_show, kind):
    analysis, rig, plan, sections = rendered_show
    if kind == "prechorus_drop":
        moment = {**_moment(kind, 2.0, 1.0), "release": 4.0}
        at = 3.5
    else:
        moment = _moment(kind, analysis.duration - 1.0, 1.0)
        at = analysis.duration - 0.5
    engine = Engine(analysis, plan, rig, special_moments=[moment], special_moment_sections=sections)
    original = State(dimmer=0.8, white=0.4, r=0.2, g=0.3, b=0.4)
    eid = next(iter(engine.wheels))
    state = {eid: State(**vars(original))}
    engine.special_moments_enabled = False
    engine._apply_special_moments(at, state)
    assert state[eid] == original
    engine.special_moments_enabled = True
    engine._apply_special_moments(at, state)
    assert state[eid].dimmer < original.dimmer


def test_final_fade_stays_within_master_and_reaches_black(rendered_show):
    analysis, rig, plan, _ = rendered_show
    start = analysis.duration - 1.0
    faded = Engine(analysis, plan, rig, special_moments=[
        _moment("final_hit_fade", start, 1.0),
    ])
    for time in (start, start + 0.5, analysis.duration - 0.01):
        after = faded.render(time)[1]
        assert all(state.dimmer <= rig["safety"]["master"] + 1e-6 for state in after.values())
    assert all(state.dimmer < 1e-5 and state.white < 1e-5
               for state in faded.render(analysis.duration - 1e-6)[1].values())


def test_final_fade_returns_to_each_fixtures_show_colour_in_dmx(rendered_show):
    from amadeus.library import fixtures

    analysis, rig, plan, sections = rendered_show
    start = analysis.duration - 2
    engine = Engine(analysis, plan, rig, special_moments=[_moment("final_hit_fade", start, 2)],
                    special_moment_sections=sections)
    fixture = next(f for f in rig["fixtures"] if f["id"] == "compar1")
    ids = [e["id"] for e in rig["elements"] if e["fixture"] == fixture["id"]]
    assert set(ids) <= engine._moment_flash_ids_eligible
    colours = [(1.0, 1.0, 0.0), (0.5, 0.0, 1.0)]

    def output(time):
        states = {eid: State(dimmer=0.3, r=colours[i % 2][0], g=colours[i % 2][1], b=colours[i % 2][2])
                  for i, eid in enumerate(ids)}
        engine._apply_special_moments(time, states)
        buf = bytearray(512)
        fixtures.patch(buf, fixture, states, limit=1)
        return states, list(buf[fixture["address"] - 1:fixture["address"] + 11])

    peak, peak_dmx = output(start)
    early, _ = output(start + 0.2)
    coloured, _ = output(start + 0.4)
    middle, middle_dmx = output(start + 1)
    end, end_dmx = output(analysis.duration)
    assert all((state.r, state.g, state.b) == (1, 1, 1) for state in peak.values())
    assert peak_dmx == [128] * 12
    assert (early[ids[0]].r, early[ids[0]].g, early[ids[0]].b) == pytest.approx((1, 1, 0.5))
    assert (early[ids[1]].r, early[ids[1]].g, early[ids[1]].b) == pytest.approx((0.75, 0.5, 1))
    for i, eid in enumerate(ids):
        assert (coloured[eid].r, coloured[eid].g, coloured[eid].b) == pytest.approx(colours[i % 2])
    assert [(middle[eid].r, middle[eid].g, middle[eid].b) for eid in ids] == [colours[i % 2] for i in range(len(ids))]
    assert middle_dmx == [64, 64, 0, 32, 0, 64] * 2
    assert [(end[eid].r, end[eid].g, end[eid].b) for eid in ids] == [colours[i % 2] for i in range(len(ids))]
    assert end_dmx == [0] * 12


@pytest.mark.parametrize("safety", [{"strobe_free": True}, {"limit_flashes": True, "max_flash_hz": 4}])
def test_final_fade_does_not_change_colour_when_flashes_are_suppressed(rendered_show, safety):
    analysis, rig, plan, sections = rendered_show
    rig["safety"].update(safety)
    start = analysis.duration - 2
    engine = Engine(analysis, plan, rig, special_moments=[_moment("final_hit_fade", start, 2)],
                    special_moment_sections=sections)
    eid = next(iter(engine._moment_flash_ids_eligible))
    states = {eid: State(dimmer=0.4, r=0.8, g=0.2, b=0.6)}
    engine._apply_special_moments(start + 1, states)
    assert (states[eid].r, states[eid].g, states[eid].b) == (0.8, 0.2, 0.6)
    assert states[eid].dimmer == pytest.approx(0.2)


def test_overlapping_hit_stays_white_until_its_flash_ends(rendered_show):
    analysis, rig, plan, sections = rendered_show
    start = analysis.duration - 2
    final = _moment("final_hit_fade", start, 2)
    hit = {**_moment("hit", start, 1), "id": "7c1996e8-968c-4b6e-a113-c35188476cba"}
    engine = Engine(analysis, plan, rig, special_moments=[final, hit], special_moment_sections=sections)
    eid = next(iter(engine._moment_flash_ids_eligible))
    states = {eid: State(dimmer=0.4, r=1, g=0, b=0)}
    engine._apply_special_moments(start + 0.5, states)
    assert (states[eid].r, states[eid].g, states[eid].b) == (1, 1, 1)
    states = {eid: State(dimmer=0.4, r=1, g=0, b=0)}
    engine._apply_special_moments(start + 1.5, states)
    assert (states[eid].r, states[eid].g, states[eid].b) == (1, 0, 0)


def test_feed_announces_playing_moments_even_when_their_switch_is_off(rendered_show):
    from amadeus.show import feed

    analysis, rig, plan, sections = rendered_show
    hit = _moment("hit", 5, 0.2)
    final = {**_moment("final_hit_fade", analysis.duration - 2, 2),
             "id": "7c1996e8-968c-4b6e-a113-c35188476cba"}
    engine = Engine(analysis, plan, rig, special_moments=[hit, final], special_moment_sections=sections)
    engine.special_moments_enabled = False
    message = json.loads(feed.hello(analysis, plan, rig, None, title="song", director="rules",
                                    special_moments=engine.special_moments))
    assert message["special_moments"] == [{"kind": "hit", "time": 5},
                                           {"kind": "final_hit_fade", "time": analysis.duration - 2}]
    assert json.loads(feed.hello(analysis, plan, rig, None, title="song", director="rules"))["special_moments"] == []


def test_final_fade_uses_song_sections_not_the_last_director_phrase(rendered_show):
    analysis, rig, plan, _ = rendered_show
    length = min(20, analysis.duration)
    sections = [{"start": 0, "end": analysis.duration, "name": "outro"}]
    engine = Engine(analysis, plan, rig, special_moments=[
        _moment("final_hit_fade", analysis.duration - length, length),
    ], special_moment_sections=sections)
    assert len(engine.special_moments) == 1
    assert all(state.dimmer < 1e-5 for state in engine.render(analysis.duration - 1e-6)[1].values())


def test_prepared_live_engine_refreshes_moments_without_changing_saved_or_live_lighting(
    tmp_path, monkeypatch, live, settings_live,  # noqa: F811
):
    from amadeus.show import saved, tracks

    state = settings_live
    monkeypatch.setattr(special_moments, "DATABASE", tmp_path / "moments.sqlite3")
    original = state.shows.shows[state.file]
    decision = original[1][0]
    state.shows.change_lighting(state.file, 0, decision.start, decision.end, "palette", "neon")
    state.settle()
    before = saved.load(edits.identify(live.song), "rig", "shared")
    base = state.shows.bases[state.file]
    special_moments.save(edits.identify(live.song), "", [_moment("hit", 3.0, 0.8)],
                         base.analysis.duration, base.sections)
    state.shows.choices[state.file] = tracks._saved_choices(state.file)
    state.shows._refresh(state.file)
    state.settle()
    current = state.shows.shows[state.file]
    assert len(current[2].special_moments) == 1
    assert current[1][0].palette == "neon"
    assert current[2].render(3.1)[1] != original[2].render(3.1)[1]
    assert saved.load(edits.identify(live.song), "rig", "shared") == before


def test_hard_transition_is_seek_deterministic_and_disables_only_its_crossfade(rendered_show):
    analysis, rig, plan, sections = rendered_show
    boundary = plan[1].start
    moment = _moment("hard_transition", boundary, 0)
    regular = Engine(analysis, plan, rig)
    hard = Engine(analysis, plan, rig, special_moments=[moment])
    before = regular.render(boundary + 0.1)[1]
    after = hard.render(boundary + 0.1)[1]
    assert before != after
    assert hard.render(boundary + 0.1)[1] == after
    hard.special_moments_enabled = False
    assert hard.render(boundary + 0.1)[1] == before
    assert hard.plan == plan
    assert sections[1]["start"] == boundary


def test_timecode_programs_ignore_regular_special_moments(rendered_show):
    analysis, rig, plan, _ = rendered_show
    ignored = Engine(analysis, plan, rig, special_moments=[_moment("hit", 3.0, 0.8)])
    baseline = {"fixture": State(dimmer=0.5, r=0.2, g=0.4, b=0.8)}
    ignored.program = "timecode"
    ignored._look = lambda _: (0, {"fixture": State(dimmer=0.5, r=0.2, g=0.4, b=0.8)})
    ignored._wheels_play = lambda _time, _states: None
    assert ignored.render(3.1)[1] == baseline
