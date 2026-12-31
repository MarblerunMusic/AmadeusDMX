import copy
import functools
import json
import os
import subprocess
import sys
import threading
import time
import uuid

import pytest

from amadeus.dmx import outputs, persistent, usbshare
from amadeus.dmx.ownership import OutputLock
from amadeus.rig.loader import load_rig_dict
from tests.test_room_lights import rig_doc


class FakeOutput(outputs.Output):
    def __init__(self, rig):
        super().__init__(owner=True)
        self.rig = rig
        self.frames = []
        self.closed = False

    def send(self, universes):
        assert not self.closed
        self.frames.append({u: bytes(v) for u, v in universes.items()})

    def blackout(self, universes):
        self.send({u: bytes(512) for u in universes})

    def close(self):
        self.closed = True
        super().close()

    def describe(self):
        return "Fake DMX"


@pytest.fixture
def owner(monkeypatch):
    opened = []

    def factory(rig):
        out = FakeOutput(rig)
        opened.append(out)
        return out

    controller = persistent.Controller(factory)
    # The deterministic tests tick explicitly; no second refresh thread races their assertions.
    controller.thread = type("Thread", (), {"join": lambda _, timeout: None, "is_alive": lambda _: False})()
    controller.sock = type("Socket", (), {"getsockname": lambda _: ("127.0.0.1", 12345), "close": lambda _: None})()
    rig = load_rig_dict(rig_doc())
    controller.configure(True, rig, "app", os.getpid())
    monkeypatch.setattr(persistent, "controller", controller)
    yield controller, rig, opened
    controller.close()


def test_room_refreshes_without_performance_and_respects_master_and_group_caps(owner):
    controller, rig, opened = owner
    controller.tick(time.monotonic())
    frame = opened[0].frames[-1][1]
    assert any(frame[:3]) and any(frame[9:12])
    assert frame[19:22] == bytes(3)  # automatic show fixture remains dark
    states = {}
    controller.room.light(states, time.monotonic())
    assert states["room"].dimmer == pytest.approx(0.3)
    assert states["individual"].dimmer == pytest.approx(0.2)
    assert controller.status()["mode"] == "room"
    json.dumps(rig)  # the actual normalized rig can cross the control handshake


def test_live_handover_is_one_sender_and_room_look_survives(owner):
    controller, rig, opened = owner
    controller.control_room(controller.token, {"brightness": 0.6})
    before = controller.room.snapshot()
    lease = controller.acquire(controller.token, rig, os.getpid())
    assert controller.status()["mode"] == "live" and len(opened) == 1
    frame = {1: bytes([123]) * 512}
    now = time.monotonic()
    controller.receive(persistent.packet(uuid.UUID(lease["lease"]), frame), now)
    assert opened[0].frames[-1] == frame
    controller.tick(now + 0.5)
    assert opened[0].frames[-1] == frame  # no Room frames competing with performance
    controller.release(lease["lease"], before)
    controller.tick(now + 0.6)
    assert controller.room.snapshot() == before
    assert len(opened) == 1 and not opened[0].closed


def test_live_rejects_another_sender_tests_and_venue_rerouting(owner):
    controller, rig, opened = owner
    controller.acquire(controller.token, rig, os.getpid())
    other = copy.deepcopy(rig)
    other["artnet"]["ip"] = "2.0.0.50"
    for action in (
        lambda: controller.test(other),
        lambda: controller.acquire(controller.token, rig, os.getpid()),
        lambda: controller.configure(True, other, "app", os.getpid()),
        lambda: controller.configure(False, None, "app", os.getpid()),
        lambda: controller.configure(True, rig, "other-app", os.getpid()),
    ):
        with pytest.raises(RuntimeError):
            action()
    usbshare.keep(other)
    assert controller.rig == rig and len(opened) == 1


def test_stale_incomplete_and_out_of_order_frames_never_change_output(owner):
    controller, rig, opened = owner
    lease = controller.acquire(controller.token, rig, os.getpid())
    token = uuid.UUID(lease["lease"])
    frame = {1: bytes([50]) * 512}
    now = time.monotonic()
    controller.receive(persistent.packet(token, frame, 3), now)
    expected = list(opened[0].frames)
    for data in (persistent.packet(uuid.uuid4(), frame), persistent.packet(token, frame, 2),
                 persistent.packet(token, {}, 4), persistent.packet(token, frame, 4)[:-1]):
        with pytest.raises(ValueError):
            controller.receive(data, now)
    assert opened[0].frames == expected
    controller.tick(now + 2)
    assert opened[0].frames[-1] == {1: bytes(512)}
    assert controller.status()["problem"]
    controller.receive(persistent.packet(token, frame, 4), now + 3)
    assert not controller.status()["problem"] and opened[0].frames[-1] == frame
    controller.release(lease["lease"])
    with pytest.raises(ValueError):
        controller.receive(persistent.packet(token, frame, 5), now + 4)


def test_testing_another_rig_is_temporary_and_live_retires_its_lease(owner):
    controller, rig, opened = owner
    other = copy.deepcopy(rig)
    other["artnet"]["ip"] = "2.0.0.51"
    test = usbshare.lease(other)
    assert controller.status()["mode"] == "testing" and opened[0].closed
    test.send({1: bytes([12]) * 512})
    controller.acquire(controller.token, rig, os.getpid())
    assert controller.current == rig and len(opened) == 3
    expected = list(opened[-1].frames)
    with pytest.raises(RuntimeError, match="handover"):
        test.send({1: bytes([255]) * 512})
    test.blackout([1])
    test.close()
    assert opened[-1].frames == expected and controller.live


def test_failed_test_restores_active_output_instead_of_retrying_another_venue(owner):
    controller, rig, opened = owner
    other = copy.deepcopy(rig)
    other["artnet"]["ip"] = "2.0.0.52"
    original = controller.factory

    def fail(r):
        if r["artnet"]["ip"] == "2.0.0.52":
            raise OSError("adapter disconnected")
        return original(r)

    controller.factory = fail
    with pytest.raises(RuntimeError, match="adapter disconnected"):
        controller.test(other)
    assert not controller.testing and controller.current == rig
    controller.tick(time.monotonic())
    assert not opened[-1].closed and len(opened) == 2


def test_owner_death_blacks_out_and_releases_output(owner, monkeypatch):
    controller, _, opened = owner
    monkeypatch.setattr(usbshare, "_alive", lambda pid: False)
    controller.tick(time.monotonic())
    assert not controller.enabled and opened[0].closed
    assert opened[0].frames[-1] == {1: bytes(512)}


def test_application_exit_cannot_be_reenabled_by_a_delayed_request(owner):
    controller, rig, opened = owner
    controller.close()
    with pytest.raises(RuntimeError, match="shutting down"):
        controller.configure(True, rig, "app", os.getpid())
    assert not controller.enabled and opened[0].closed


def test_changed_rig_rejects_delayed_room_commands_and_reenable_uses_configured_look(owner):
    controller, rig, _ = owner
    token = controller.token
    controller.control_room(token, {"brightness": 0.1})
    other = copy.deepcopy(rig)
    other["artnet"]["ip"] = "2.0.0.60"
    controller.configure(True, other, "app", os.getpid())
    with pytest.raises(RuntimeError, match="does not own"):
        controller.control_room(token, {"brightness": 0.9})
    controller.control_room(controller.token, {"brightness": 0.2})
    controller.configure(False, None, "app", os.getpid())
    controller.configure(True, rig, "app", os.getpid())
    assert controller.room.snapshot()["shared"]["brightness"] == rig["room_lighting"]["brightness"]


def test_room_restore_is_atomic_and_rejects_unknown_or_unsafe_values(owner):
    controller, _, _ = owner
    original = controller.room.snapshot()
    invalid = copy.deepcopy(original)
    invalid["shared"]["brightness"] = 0.1
    invalid["fixtures"][0]["color"] = [float("nan"), 0, 0]
    with pytest.raises(ValueError):
        controller.room.restore(invalid)
    assert controller.room.snapshot() == original


def test_physical_lock_rejects_duplicates_and_releases_on_close(monkeypatch, tmp_path):
    monkeypatch.setattr(outputs, "_one", lambda *args: FakeOutput(args[1]))
    from amadeus.dmx import ownership

    monkeypatch.setattr(ownership, "LOCK_FILE", tmp_path / "owner.lock")
    first = outputs.open_output(load_rig_dict(rig_doc()), owner=True)
    try:
        with pytest.raises(RuntimeError, match="already owned"):
            outputs.open_output(load_rig_dict(rig_doc()), owner=True)
    finally:
        first.close()
    lock = OutputLock()
    lock.close()


def test_physical_lock_is_shared_between_processes(monkeypatch, tmp_path):
    from amadeus.dmx import ownership

    path = tmp_path / "owner.lock"
    monkeypatch.setattr(ownership, "LOCK_FILE", path)
    lock = OutputLock()
    try:
        result = subprocess.run([sys.executable, "-c",
            "import sys; from pathlib import Path; from amadeus.dmx import ownership; "
            "ownership.LOCK_FILE = Path(sys.argv[1]); ownership.OutputLock()", str(path)],
            capture_output=True, text=True, timeout=10, check=False)
        assert result.returncode != 0 and "already owned" in result.stderr
    finally:
        lock.close()


def test_device_mapping_is_frozen_during_live_retries_then_changes_when_stopped(owner, monkeypatch):
    controller, rig, opened = owner
    original = outputs._specs
    node = {"ip": "2.0.0.70"}

    def specs(value):
        return [{"type": "artnet", "ip": node["ip"]}] if "dmx" in value else original(value)

    monkeypatch.setattr(outputs, "_specs", specs)
    mapped = copy.deepcopy(rig)
    mapped["dmx"] = {"1": {"device": "node"}}
    controller.configure(True, mapped, "app", os.getpid())
    lease = controller.acquire(controller.token, mapped, os.getpid())
    node["ip"] = "2.0.0.71"
    controller._close_output()
    controller.tick(time.monotonic() + 4)
    assert opened[-1].rig["output"][0]["ip"] == "2.0.0.70"
    with pytest.raises(RuntimeError, match="Stop performance"):
        controller.configure(True, mapped, "app", os.getpid())
    controller.release(lease["lease"])
    controller.configure(True, mapped, "app", os.getpid())
    assert opened[-1].rig["output"][0]["ip"] == "2.0.0.71"


def test_adapter_failure_is_reported_and_room_resumes_after_retry(owner):
    controller, rig, opened = owner
    original = controller.factory
    controller.factory = lambda value: (_ for _ in ()).throw(OSError("adapter unavailable"))
    controller._open(rig)
    assert controller.out is None and "adapter unavailable" in controller.status()["problem"]
    controller.factory = original
    controller.tick(time.monotonic() + 4)
    assert not controller.status()["problem"] and opened[-1].frames


def test_control_endpoints_refuse_remote_clients(owner):
    from amadeus.web import output

    request = type("Request", (), {"client": "192.168.1.50"})()
    with pytest.raises(ValueError, match="only on this computer"):
        output.status(request)


def test_real_local_handshake_udp_frames_release_and_port_conflicts(owner, monkeypatch, tmp_path):
    from amadeus.web import output, server

    controller, rig, opened = owner
    controller.thread = controller.sock = None
    controller.configure(True, rig, "app", os.getpid())
    monkeypatch.setattr(output, "controller", controller)
    httpd = server.Server(("127.0.0.1", 0), functools.partial(server.Handler, directory=str(tmp_path)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    endpoint = f"http://127.0.0.1:{httpd.server_port}"
    client = None
    try:
        with pytest.raises(OSError):
            server.Server(("127.0.0.1", httpd.server_port), server.Handler)
        client = persistent.BrokerClient(rig, endpoint, controller.token)
        assert thread.is_alive() and controller.thread.is_alive()
        frame = {1: bytes([70]) * 512}
        client.send(frame)
        until = time.monotonic() + 2
        while opened[0].frames[-1] != frame and time.monotonic() < until:
            time.sleep(0.01)
        assert opened[0].frames[-1] == frame
        started = time.monotonic()
        for index in range(1, 41):
            client.send({1: bytes([index]) * 512})
            time.sleep(max(0, started + index / 40 - time.monotonic()))
        assert time.monotonic() - started < 1.4
        assert controller.sequence >= 38  # the local owner keeps up with a 40 FPS producer
        assert len(opened[0].frames) >= 38
        client.close()
        client = None
        assert controller.live is None and len(opened) == 1 and not opened[0].closed
    finally:
        if client:
            client.close()
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
    assert not thread.is_alive()
