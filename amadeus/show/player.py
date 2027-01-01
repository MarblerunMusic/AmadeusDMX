"""Play one track: audio out, DMX out, and the visualiser feed. Clocked by the audio that is audible."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from amadeus import aikey
from amadeus.audio import astra
from amadeus.audio.model import Analysis
from amadeus.director import Decision
from amadeus.dmx.outputs import drives_real_lights, open_output
from amadeus.dmx.persistent import BrokerClient
from amadeus.engine import Engine
from amadeus.engine.realism import Realism
from amadeus.show import feed as feedlib
from amadeus.show.arc import countdown_drop
from amadeus.show.clock import AudioClock, WallClock, light_lead
from amadeus.show.room import RoomLights
from amadeus.web.server import serve as serve_http


async def play(
    a: Analysis,
    plan: list[Decision],
    rig: dict,
    *,
    director: str,
    audio: bool = True,
    artnet_ip: str | None = None,
    start: float = 0.0,
    http_port: int = 8080,
    ws_port: int = 8765,
    wall_only: bool = False,
    level: int | None = None,
    special_moments=None,
    moment_sections=None,
):
    """`artnet_ip`: None = visualiser only, "rig" = the set's output, an IP = that network node."""
    from websockets.asyncio.server import serve

    if wall_only and artnet_ip:
        raise ValueError("LED wall mode cannot be combined with DMX output")
    if wall_only:
        from amadeus.show.tracks import WallEngine, wall_rig

        rig = wall_rig(rig)
    sender = open_output(rig, None if artnet_ip == "rig" else artnet_ip) if artnet_ip else None
    if special_moments is None:
        from amadeus.audio import edits, song_preview
        from amadeus.audio import special_moments as moments

        special_moments = ()
        if not wall_only and director not in ("timecode", "lightshow") and moments.DATABASE.is_file():
            track = edits.identify(Path(a.original_path or a.path))
            moment_sections = song_preview.section_rows(a, edits.load(track))
            special_moments = moments.for_engine(track, a.duration, moment_sections)
    engine = WallEngine(a, plan) if wall_only else Engine(
        a, plan, rig, real_output=drives_real_lights(sender, rig),
        special_moments=special_moments, special_moment_sections=moment_sections,
        **({"level": level} if level is not None else {})
    )
    universes = sorted({f["universe"] for f in rig["fixtures"]})
    period = 1.0 / rig["artnet"]["fps"]
    lead = light_lead(rig)
    real = Realism(rig)
    feed = feedlib.Feed(rig, real, period)
    room = RoomLights(rig)
    if not wall_only:
        room.start(fade_on_music=False)
        if isinstance(sender, BrokerClient):
            room.restore(sender.room_state)

    def on_message(message):
        if not wall_only and message.get("type") == "arc" and "room" in message:
            room.control(message["room"], time.monotonic())
            if isinstance(sender, BrokerClient):
                sender.remember_room(room.snapshot())

    feed.on_message = on_message
    title = feedlib.track_title(a.path)  # one track on its own: its main drop is the moment (no night to save it for)
    if engine.program == "timecode":
        title = "[T-CODE] " + title
    engine.surprise = countdown_drop(a, plan)  # the wall uplighters lean in where the wall counts (engine/uplights.py)
    feed.set_hello(
        feedlib.hello(
            a, plan, rig, real, title=title, director=director, countdown=engine.surprise, read=engine.tc_read,
            special_moments=getattr(engine, "special_moments", ()),
        )
    )
    listening = astra.Listener()  # GPT-6.3 Astra beside our analysis, when switched on: only shown
    listening.playing(a, plan)
    bands = [a.band_norm(k) for k in a.bands_db]

    httpd = serve_http(http_port)
    print(f"Visualiser: http://localhost:{http_port}   (Ctrl+C to stop)")
    if sender:
        print(f"{sender.describe()}, universes {universes}")

    clock = AudioClock(a.path, start) if audio else WallClock(start)
    async with serve(feed.handler, "127.0.0.1", ws_port):
        clock.begin()
        if not wall_only:
            room.music(time.monotonic(), force=True)
        last_phrase = -1
        next_tick = time.monotonic()
        try:
            while not clock.finished.is_set():
                next_tick += period  # absolute schedule: sleep jitter doesn't accumulate
                if time.monotonic() - next_tick > period:  # fell behind: skip the missed frames, no burst
                    next_tick = time.monotonic()
                t = clock.now() + lead  # the lights a little ahead, so they show on the beat
                if t >= a.duration:
                    break
                i, states = engine.render(t)
                if not wall_only:
                    room.light(states, time.monotonic())
                    if isinstance(sender, BrokerClient):
                        sender.remember_room(room.snapshot())
                if i != last_phrase:
                    d = plan[i]
                    print(
                        f"  {int(t // 60)}:{int(t % 60):02d}  {d.section:<9} {d.summary()} "
                        f"int={d.intensity} [{d.source}]"
                    )
                    last_phrase = i
                if sender:
                    sender.send(engine.dmx(states))
                feed.set_compared(listening.take())
                if feed.watched:
                    beat, phase, _ = engine.beat_info(t)
                    guard = feedlib.guard_notes(engine)
                    status = {
                        "t": round(t, 3),
                        "phrase": i,
                        "beat": beat,
                        "bp": round(beat + phase, 3),
                        **({"guard": guard} if guard else {}),
                        **({"ai_key": aikey.problem()} if aikey.problem() else {}),
                    }

                    def fixtures(t=t, states=states):
                        f = min(int(t * a.fps), len(bands[0]) - 1)
                        lasers = engine.laser_beams(states, t) if engine.lasers else None
                        return {"bands": [round(float(b[f]), 3) for b in bands], **feed.fixture_fields(states, lasers)}

                    feed.send(status, fixtures, states)
                await asyncio.sleep(max(0.0, next_tick - time.monotonic()))
        finally:
            clock.stop()
            if sender:
                if isinstance(sender, BrokerClient):
                    sender.remember_room(room.snapshot())
                sender.blackout(universes)
                sender.close()
            httpd.shutdown()
            print("Stopped" + (" (DMX blacked out)" if sender else ""))
