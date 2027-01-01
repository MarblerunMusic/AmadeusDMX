"""One physical sender in the setup service; live/play submit local, token-scoped frames."""

from __future__ import annotations

import atexit
import copy
import json
import logging
import os
import socket
import struct
import threading
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from amadeus.dmx import lamps, outputs
from amadeus.engine.state import State
from amadeus.library import fixtures as fxlib
from amadeus.show.room import RoomLights

log = logging.getLogger(__name__)
HEADER = struct.Struct("!4s16sQH")
MAX_UNIVERSES = 127
STALE_SECONDS = 1.0


def wiring(rig: dict) -> str:
    keys = ("id", "fixture", "mode", "universe", "address")
    return json.dumps(
        [outputs._specs(rig), rig.get("artnet"), [[f.get(k) for k in keys] for f in rig["fixtures"]]],
        sort_keys=True,
    )


def resolved(rig: dict) -> dict:
    result = copy.deepcopy(rig)
    result["output"] = copy.deepcopy(outputs._specs(rig))
    result.pop("dmx", None)
    return result


def packet(token: uuid.UUID, universes: dict, sequence: int = 0) -> bytes:
    if len(universes) > MAX_UNIVERSES:
        raise ValueError("Too many DMX universes for a local output frame")
    chunks = [HEADER.pack(b"ADMX", token.bytes, sequence, len(universes))]
    for universe, values in universes.items():
        if not 1 <= universe <= 65535 or len(values) != 512:
            raise ValueError("DMX frames require a valid universe and exactly 512 channels")
        chunks.extend((struct.pack("!H", universe), bytes(values)))
    return b"".join(chunks)


class TestLease:
    def __init__(self, owner: Controller, generation: int):
        self.owner, self.generation = owner, generation

    def send(self, universes):
        with self.owner.lock:
            if self.generation != self.owner.generation or not self.owner.testing:
                raise RuntimeError("Fixture testing was stopped by an output handover")
            self.owner._send(universes)

    def blackout(self, universes):
        with self.owner.lock:
            if self.generation == self.owner.generation and self.owner.testing and self.owner.out:
                self.owner.out.blackout(universes)

    def close(self):
        with self.owner.lock:
            if self.generation != self.owner.generation or not self.owner.testing:
                return
            self.owner.testing = False
            if self.owner.current_signature != self.owner.active_signature:
                self.owner._open(self.owner.rig, self.owner.active_output_rig)


class Controller:
    def __init__(self, factory=None):
        self.factory = factory or (lambda rig: outputs.open_output(rig, owner=True))
        self.lock = threading.RLock()
        self.enabled = False
        self.closed = False
        self.client, self.pid = "", 0
        self.selection = None
        self.token = uuid.uuid4().hex
        self.rig = self.current = None
        self.active_output_rig = self.current_output_rig = None
        self.active_signature = self.current_signature = ""
        self.room = self.out = None
        self.live = None
        self.testing = False
        self.generation = 0
        self.error = ""
        self.last_frame = 0.0
        self.stale = False
        self.sequence = -1
        self.room_sequence = -1
        self.retry = 0.0
        self.stop = threading.Event()
        self.sock = self.thread = None

    def _close_output(self):
        if self.out is not None:
            out, self.out = self.out, None
            try:
                out.blackout(sorted({f["universe"] for f in self.current["fixtures"]}))
            finally:
                out.close()

    def _open(self, rig, output_rig=None):
        self._close_output()
        self.current = rig
        self.current_output_rig = resolved(rig) if output_rig is None else output_rig
        self.current_signature = wiring(self.current_output_rig)
        self.retry = time.monotonic()
        try:
            self.out = self.factory(self.current_output_rig)
            self.error = ""
        except (OSError, RuntimeError, ValueError, SystemExit) as error:
            self.error = str(error)
            log.error("Persistent DMX output unavailable: %s", error)

    def configure(self, enabled: bool, rig: dict | None, client: str, pid: int, selection=None):
        from amadeus.dmx.usbshare import _alive

        if not isinstance(enabled, bool) or not isinstance(client, str) or not client or len(client) > 128:
            raise ValueError("Invalid output owner")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 or not _alive(pid):
            raise ValueError("The output owner's application is not running")
        with self.lock:
            if self.closed:
                raise RuntimeError("Persistent DMX service is shutting down")
            if self.enabled and self.client != client and _alive(self.pid):
                raise RuntimeError("Another application owns the persistent DMX output")
            if self.live and self.client != client:
                raise RuntimeError("Another performance already owns DMX output")
            if self.live and (not enabled or wiring(rig) != self.active_signature):
                raise RuntimeError("Stop performance before changing its output")
            if not enabled:
                self._close_output()
                self.enabled, self.live, self.testing, self.stale = False, None, False, False
                self.generation += 1
                self.error = ""
                return self.status()
            if rig is None:
                raise ValueError("Select a Set and Rig before enabling DMX")
            changed = (self.rig != rig or not self.enabled or self.client != client
                       or wiring(rig) != self.active_signature)
            retain_room = (self.enabled and self.client == client
                           and selection is not None and selection == self.selection)
            self.client, self.pid, self.enabled = client, pid, True
            if changed:
                if self.live:
                    raise RuntimeError("Stop performance before changing its rig")
                previous = self.room.snapshot() if self.room and retain_room else None
                self.rig = copy.deepcopy(rig)
                self.active_output_rig = resolved(self.rig)
                self.active_signature = wiring(self.active_output_rig)
                self.token = uuid.uuid4().hex
                self.room = RoomLights(self.rig)
                self.room.start(fade_on_music=False)
                if previous is not None:
                    try:
                        self.room.restore(previous)
                    except ValueError as error:
                        log.warning("Room fixture configuration changed; using its configured look: %s", error)
                self.selection = selection
                self.testing = False
                self.generation += 1
                self._open(self.rig, self.active_output_rig)
            elif self.out is None:
                self._open(self.rig, self.active_output_rig)
            if self.thread is None:
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.sock.bind(("127.0.0.1", 0))
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
                self.sock.settimeout(0.025)
                self.thread = threading.Thread(target=self._loop, name="persistent-dmx", daemon=True)
                self.thread.start()
            return self.status()

    def status(self):
        with self.lock:
            problem = self.error or ("Performance frames stopped; output is blacked out" if self.stale else "")
            if not problem and self.out and self.out.unreachable:
                problem = f"{self.out.describe()} cannot be reached; output will retry automatically"
            return {
                "enabled": self.enabled,
                "mode": "live" if self.live else "testing" if self.testing else "room" if self.enabled else "off",
                "problem": problem,
                "output": self.out.describe() if self.out else "",
                "room": self.room.snapshot() if self.enabled and self.room else None,
                "token": self.token if self.enabled else "",
            }

    def authorize(self, token):
        if not self.enabled or token != self.token:
            raise RuntimeError("This application does not own the enabled DMX output")

    def acquire(self, token, rig: dict, pid: int, ip=None):
        from amadeus.dmx.usbshare import _alive

        with self.lock:
            self.authorize(token)
            if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 or not _alive(pid):
                raise ValueError("The performance process is not running")
            if self.live:
                raise RuntimeError("Another performance already owns DMX output")
            if ip is not None or wiring(rig) != self.active_signature:
                raise ValueError("Performance output does not match the active Set and Rig")
            self.generation += 1
            self.testing = False
            if self.current_signature != self.active_signature:
                self._open(self.rig, self.active_output_rig)
            if self.out is None:
                raise RuntimeError(self.error or "DMX output is unavailable")
            self.out.blackout(sorted({f["universe"] for f in self.rig["fixtures"]}))
            self.live = (uuid.uuid4(), pid)
            self.last_frame, self.stale = time.monotonic(), False
            self.sequence = -1
            self.room_sequence = -1
            return {
                "lease": self.live[0].hex, "port": self.sock.getsockname()[1],
                "real": outputs.drives_real_lights(self.out, self.rig),
                "room": self.room.snapshot(),
            }

    def release(self, token, room=None):
        with self.lock:
            if not self.live or token != self.live[0].hex:
                raise RuntimeError("That performance no longer owns DMX output")
            if room is not None:
                self.room.restore(room)
            if self.out:
                self.out.blackout(sorted({f["universe"] for f in self.rig["fixtures"]}))
            self.live, self.stale = None, False

    def require_testing(self):
        with self.lock:
            if self.enabled and self.live:
                raise RuntimeError("Stop performance before testing fixtures; live output stays authoritative")

    def test(self, rig):
        with self.lock:
            self.require_testing()
            if self.testing:
                raise RuntimeError("Another fixture test already owns the output")
            self.testing = True
            self.generation += 1
            if wiring(rig) != self.current_signature:
                self._open(copy.deepcopy(rig))
            if self.out is None:
                self.testing = False
                error = self.error or "DMX output is unavailable"
                self._open(self.rig, self.active_output_rig)
                raise RuntimeError(error)
            return TestLease(self, self.generation)

    def control_room(self, token, change):
        with self.lock:
            self.authorize(token)
            if self.live:
                raise RuntimeError("Use the live Room controls during performance")
            self.room.control(change, time.monotonic())
            return self.status()

    def _send(self, universes):
        if self.out is None:
            raise RuntimeError(self.error or "DMX output is unavailable")
        try:
            self.out.send(universes)
            outs = self.out.outputs if isinstance(self.out, outputs.MultiOutput) else [self.out]
            if any(isinstance(out, (outputs.EnttecProOutput, outputs.EnttecOpenOutput)) and out.unreachable
                   for out in outs):
                self.error = "DMX USB interface disconnected; output will retry automatically"
                self._close_output()
        except OSError as error:
            self.error = str(error)
            log.error("Persistent DMX frame failed: %s", error)
            self._close_output()

    def receive(self, data: bytes, now: float):
        with self.lock:
            if data.startswith(b"ROOM"):
                if len(data) < 28 or not self.live or data[4:20] != self.live[0].bytes:
                    raise ValueError("Rejected a stale or unauthorized Room update")
                sequence = struct.unpack_from("!Q", data, 20)[0]
                if sequence <= self.room_sequence:
                    raise ValueError("Rejected an older Room update")
                self.room.restore(json.loads(data[28:]))
                self.room_sequence = sequence
                return
            if len(data) < HEADER.size:
                raise ValueError("Incomplete local DMX frame")
            magic, token, sequence, count = HEADER.unpack_from(data)
            if magic != b"ADMX" or not self.live or token != self.live[0].bytes:
                raise ValueError("Rejected a stale or unauthorized local DMX frame")
            if sequence <= self.sequence:
                raise ValueError("Rejected an older local DMX frame")
            if count > MAX_UNIVERSES or len(data) != HEADER.size + count * 514:
                raise ValueError("Invalid local DMX frame length")
            allowed = {f["universe"] for f in self.rig["fixtures"]}
            universes = {}
            for offset in range(HEADER.size, len(data), 514):
                universe = struct.unpack_from("!H", data, offset)[0]
                if universe not in allowed or universe in universes:
                    raise ValueError("Unexpected or duplicate DMX universe")
                universes[universe] = data[offset + 2:offset + 514]
            if set(universes) != allowed:
                raise ValueError("A local DMX frame must contain every patched universe")
            self._send(universes)
            self.last_frame, self.stale = now, False
            self.sequence = sequence

    def tick(self, now: float):
        from amadeus.dmx.usbshare import _alive

        with self.lock:
            if not self.enabled:
                return
            if not _alive(self.pid):
                self._close_output()
                self.enabled, self.live, self.testing, self.stale = False, None, False, False
                self.generation += 1
                return
            if self.out is None and now - self.retry >= 3:
                self._open(self.current, self.current_output_rig)
            if self.out is None:
                return
            if self.live:
                if not _alive(self.live[1]):
                    self.release(self.live[0].hex)
                elif now - self.last_frame > STALE_SECONDS and not self.stale:
                    self.out.blackout(sorted({f["universe"] for f in self.rig["fixtures"]}))
                    self.stale = True
                return
            if self.testing:
                return
            states = {e["id"]: State(pan=0.0, tilt=0.0) for e in self.rig["elements"]}
            self.room.light(states, now)
            universes = {}
            for fixture in self.rig["fixtures"]:
                fxlib.patch(universes.setdefault(fixture["universe"], bytearray(512)), fixture, states)
            self._send(universes)

    def _loop(self):
        last_warning = 0.0
        while not self.stop.is_set():
            try:
                data, _ = self.sock.recvfrom(65535)
                self.receive(data, time.monotonic())
            except TimeoutError:
                pass
            except ValueError as error:
                if time.monotonic() - last_warning > 1:
                    log.warning("%s", error)
                    last_warning = time.monotonic()
            except OSError as error:
                if self.stop.is_set():
                    break
                log.error("Local DMX receiver failed: %s", error)
                self.error = str(error)
            try:
                self.tick(time.monotonic())
            except (OSError, RuntimeError, ValueError) as error:
                log.error("Persistent DMX output failed: %s", error)
                with self.lock:
                    self.error = str(error)
                    self._close_output()

    def close(self):
        self.closed = True
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise RuntimeError("Persistent DMX sender did not stop")
        if self.sock:
            self.sock.close()
        with self.lock:
            self._close_output()
            self.enabled, self.live, self.testing, self.stale = False, None, False, False
            self.generation += 1


controller = Controller()
atexit.register(controller.close)


class BrokerClient(outputs.Output):
    def __init__(self, rig, endpoint, token, ip=None):
        super().__init__(owner=True)
        url = urlsplit(endpoint)
        if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1") or url.path not in ("", "/"):
            raise ValueError("Persistent DMX frames must use a local output service")
        self.endpoint = endpoint
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.closed = False
        self.sequence = 0
        self.room_sequence = 0
        self.last_room = None
        try:
            result = self._post("live", {"token": token, "rig": rig, "pid": os.getpid(), "ip": ip})
            self.lease = uuid.UUID(result["lease"])
            self.address = ("127.0.0.1", result["port"])
            self.real_output = result["real"]
            self.room_state = result["room"]
            self.strike = lamps.Strike(rig)
        except (OSError, RuntimeError, ValueError, KeyError):
            self.sock.close()
            raise

    def _post(self, action, body):
        req = Request(self.endpoint + "/api/output/" + action, json.dumps(body).encode(),
                      {"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(req, timeout=4) as response:
                return json.load(response)
        except HTTPError as error:
            message = json.load(error).get("error", str(error))
            raise RuntimeError(message) from error
        except URLError as error:
            raise RuntimeError(f"Persistent DMX service is unavailable: {error.reason}") from error

    def _send(self, universes):
        if self.closed:
            raise RuntimeError("The performance DMX lease is closed")
        self.sequence += 1
        self.sock.sendto(packet(self.lease, universes, self.sequence), self.address)

    def describe(self):
        return "Persistent DMX output (local performance lease)"

    def remember_room(self, snapshot):
        self.room_state = snapshot
        if snapshot != self.last_room:
            self.room_sequence += 1
            self.sock.sendto(struct.pack("!4s16sQ", b"ROOM", self.lease.bytes, self.room_sequence)
                             + json.dumps(snapshot).encode(), self.address)
            self.last_room = copy.deepcopy(snapshot)

    def close(self):
        if self.closed:
            return
        try:
            self._post("release", {"lease": self.lease.hex, "room": self.room_state})
        finally:
            self.closed = True
            self.sock.close()
