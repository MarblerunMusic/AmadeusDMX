"""ENTTEC Open DMX USB streams and manual USB protocol selection."""

import builtins
import json
import sys
import threading
import time
import tomllib
import types
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from amadeus.dmx import devices, outputs


def test_windows_engine_install_includes_usb_dependencies():
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = [Requirement(item) for item in project["project"]["dependencies"]]
    windows = {r.name.lower() for r in dependencies if r.marker is None or r.marker.evaluate({"sys_platform": "win32"})}
    assert {"ftd2xx", "pyserial"} <= windows


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (ModuleNotFoundError("No module named 'ftd2xx'", name="ftd2xx"), "missing the ftd2xx Python package"),
        (OSError("DLL not found"), "could not load the FTDI D2XX driver/library"),
    ],
)
def test_missing_open_dmx_dependencies_report_the_cause(monkeypatch, failure, message):
    original_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "ftd2xx":
            raise failure
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", failing_import)
    with pytest.raises(SystemExit, match=message):
        outputs.EnttecOpenOutput()


class FakeSerial:
    opened: list = []

    def __init__(self, port, baud, **kw):
        self.port, self.baud, self.kw = port, baud, kw
        self.events: list = []
        FakeSerial.opened.append(self)

    def write(self, data):
        self.events.append(("data", bytes(data)))

    def close(self):
        self.events.append(("closed",))


class FakeFtdi:
    opened: list = []

    def __init__(self, identity):
        self.identity = identity
        self.events: list = []
        FakeFtdi.opened.append(self)

    def resetDevice(self):
        self.events.append(("reset",))

    def setBaudRate(self, baud):
        self.events.append(("baud", baud))

    def setDataCharacteristics(self, bits, stop, parity):
        self.events.append(("format", bits, stop, parity))

    def setFlowControl(self, flow):
        self.events.append(("flow", flow))

    def clrRts(self):
        self.events.append(("clr_rts",))

    def purge(self):
        self.events.append(("purge",))

    def setTimeouts(self, read, write):
        self.events.append(("timeouts", read, write))

    def getComPortNumber(self):
        return {b"SERIAL3": 3, b"SERIAL4": 4, b"SERIAL5": 5}.get(self.identity, -1)

    def setBreakOn(self):
        self.events.append(("break", True))

    def setBreakOff(self):
        self.events.append(("break", False))

    def write(self, data):
        self.events.append(("data", bytes(data)))
        return len(data)

    def close(self):
        self.events.append(("closed",))


@pytest.fixture
def fake_ftdi(monkeypatch):
    FakeFtdi.opened = []
    ftdi = types.SimpleNamespace(
        DeviceError=type("DeviceError", (Exception,), {}),
        open=lambda index: FakeFtdi(index),
        openEx=lambda serial: FakeFtdi(serial),
        listDevices=lambda: [b"SERIAL3", b"SERIAL4", b"SERIAL5"],
    )
    list_ports = types.ModuleType("serial.tools.list_ports")
    list_ports.comports = lambda: [
        types.SimpleNamespace(device=f"COM{i}", serial_number=f"SERIAL{i}") for i in (3, 4, 5)
    ]
    monkeypatch.setitem(sys.modules, "serial.tools", types.ModuleType("serial.tools"))
    monkeypatch.setitem(sys.modules, "serial.tools.list_ports", list_ports)
    monkeypatch.setitem(sys.modules, "ftd2xx", ftdi)
    return ftdi


@pytest.fixture
def fake_serial(monkeypatch, fake_ftdi, tmp_path):
    from amadeus.dmx import ownership

    monkeypatch.setattr(ownership, "LOCK_FILE", tmp_path / "owner.lock")
    FakeSerial.opened = []
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FakeSerial))
    return FakeSerial


@pytest.mark.parametrize("kind", ["pro", "open"])
def test_missing_pyserial_is_reported_for_usb_outputs(monkeypatch, fake_ftdi, kind):
    original_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "serial":
            raise ModuleNotFoundError("No module named 'serial'", name="serial")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", failing_import)
    with pytest.raises(SystemExit, match="missing the pyserial Python package"):
        if kind == "open":
            outputs.EnttecOpenOutput("COM3")
        else:
            outputs.EnttecProOutput("COM3")


def test_open_dmx_streams_break_then_frames(fake_serial):
    out = outputs.EnttecOpenOutput("COM3", universe=2, owner=True)
    try:
        s = FakeFtdi.opened[0]
        assert s.identity == b"SERIAL3"
        assert s.events[:7] == [
            ("reset",),
            ("baud", 250000),
            ("format", 8, 2, 0),
            ("flow", 0),
            ("clr_rts",),
            ("purge",),
            ("timeouts", 0, 200),
        ]
        out.send({2: bytes([255, 128]) + bytes(510), 1: bytes([7] * 512)})
        time.sleep(0.15)
        frames = [e[1] for e in s.events if e[0] == "data"]
        assert frames and len(frames[-1]) == 513
        assert frames[-1][:3] == bytes([0, 255, 128])  # start code 0, then the set's universe 2
        # every frame follows a break: on, off, data
        first = s.events.index(("data", frames[0]))
        assert s.events[first - 2 : first] == [("break", True), ("break", False)]
        out.blackout([2])
        assert [e[1] for e in s.events if e[0] == "data"][-1] == bytes(513)
    finally:
        out.close()
    assert s.events[-1] == ("closed",)
    assert not out._thread.is_alive()


@pytest.mark.parametrize("kind", ["enttec_pro", "enttec_open"])
def test_closing_a_usb_sender_releases_the_physical_output_lease(fake_serial, kind):
    rig = {"output": {"type": kind, "port": "COM3"}}
    out = outputs.open_output(rig, owner=True)
    try:
        with pytest.raises(RuntimeError, match="already owned"):
            outputs.open_output(rig, owner=True)
    finally:
        out.close()
    replacement = outputs.open_output(rig, owner=True)
    replacement.close()


def test_ftdi_break_mark_and_frame_timing(monkeypatch):
    clock = [0.0]
    events = []

    def sleep(seconds):
        clock[0] += seconds

    class Stop:
        def __init__(self):
            self.count = 0

        def is_set(self):
            return self.count >= 2

        def wait(self, seconds):
            sleep(seconds)
            self.count += 1
            return False

    device = types.SimpleNamespace(
        setBreakOn=lambda: events.append(("on", clock[0])),
        setBreakOff=lambda: events.append(("off", clock[0])),
        write=lambda frame: events.append(("write", clock[0])) or len(frame),
    )
    out = object.__new__(outputs.EnttecOpenOutput)
    out.device, out.port, out._stop = device, "test", Stop()
    out._frame, out._frame_version, out._sent_version = bytes(513), 0, -1
    out._sent = threading.Condition()
    monkeypatch.setattr(outputs, "time", types.SimpleNamespace(perf_counter=lambda: clock[0], sleep=sleep))
    out._run()
    assert [event for event, _ in events] == ["on", "off", "write", "on", "off", "write"]
    assert [t for _, t in events] == pytest.approx([0, 0.001, 0.0012, 0.04, 0.041, 0.0412])


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("enttec_pro", outputs.EnttecProOutput), ("enttec_open", outputs.EnttecOpenOutput)],
)
def test_selected_type_is_used_without_probing_port(monkeypatch, fake_serial, kind, expected):
    monkeypatch.setattr(outputs, "usb_ports", lambda: pytest.fail("explicit port must not be probed"))
    out = outputs.open_output({"output": {"type": kind, "port": "COM3"}}, owner=True)
    try:
        assert isinstance(out, expected)
    finally:
        out.close()


@pytest.mark.parametrize(
    ("kind", "pro", "expected"),
    [("enttec_pro", False, outputs.EnttecProOutput), ("enttec_open", True, outputs.EnttecOpenOutput)],
)
def test_auto_port_detection_does_not_change_selected_type(monkeypatch, fake_serial, kind, pro, expected):
    monkeypatch.setattr(outputs, "usb_ports", lambda: [{"port": "COM4", "vid": 0x0403, "pro": pro}])
    out = outputs.open_output({"output": {"type": kind, "port": "auto"}}, owner=True)
    try:
        assert isinstance(out, expected)
        if kind == "enttec_open":
            assert out.port == "auto" and FakeFtdi.opened[0].identity == 0
        else:
            assert out.port == "COM4"
    finally:
        out.close()


def test_device_protocol_and_type_skip_the_asking(monkeypatch, fake_serial):
    monkeypatch.setattr(outputs, "usb_ports", lambda: pytest.fail("asked the ports"))
    devs = [
        {"id": "usb", "name": "Open DMX", "type": "enttec_pro", "port": "COM3", "protocol": "open"},
        {"id": "usb2", "name": "Open DMX 2", "type": "enttec_open", "port": "COM5"},
    ]
    assert devices.validate(devs) == []
    rig = {"dmx": {"1": {"device": "usb"}, "2": {"device": "usb2"}}}
    assert devices.check_mapping(rig, devs) == []
    specs = devices.resolve(rig, devs)
    outs = [outputs.usb_output(s, owner=True) for s in specs]
    try:
        assert all(isinstance(o, outputs.EnttecOpenOutput) for o in outs)
        assert [o.universe for o in outs] == [1, 2]
        assert [o.device.identity for o in outs] == [b"SERIAL3", b"SERIAL5"]
    finally:
        for o in outs:
            o.close()


def test_legacy_device_protocol_loads_as_selected_type(monkeypatch, tmp_path, fake_serial):
    path = tmp_path / "devices.json"
    path.write_text(
        json.dumps(
            {
                "devices": [
                    {"id": "usb", "name": "Open", "type": "enttec_pro", "port": "COM3", "protocol": "open"},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(devices, "path", lambda: path)
    loaded = devices.load()
    assert loaded[0]["type"] == "enttec_open"
    assert "protocol" not in loaded[0]
    assert devices.resolve({"dmx": {"1": {"device": "usb"}}}, loaded)[0]["type"] == "enttec_open"
    out = outputs.open_output({"dmx": {"1": {"device": "usb"}}}, owner=True)
    try:
        assert isinstance(out, outputs.EnttecOpenOutput)
    finally:
        out.close()


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("enttec_pro", outputs.EnttecProOutput),
        ("enttec_open", outputs.EnttecOpenOutput),
    ],
)
def test_legacy_auto_protocol_uses_selected_type(fake_serial, kind, expected):
    out = outputs.usb_output({"type": kind, "port": "COM3", "protocol": "auto"}, owner=True)
    try:
        assert isinstance(out, expected)
    finally:
        out.close()


def test_unknown_usb_protocol_fails_explicitly():
    with pytest.raises(SystemExit, match="Unknown USB protocol"):
        outputs.usb_output({"type": "enttec_pro", "protocol": "invalid"})


def test_explicit_port_must_match_one_ftdi_device(fake_serial, fake_ftdi):
    fake_ftdi.listDevices = lambda: [b"SERIAL3", b"SERIAL3"]
    with pytest.raises(SystemExit, match="Cannot uniquely match port COM3"):
        outputs.EnttecOpenOutput("COM3")
    assert not FakeFtdi.opened


@pytest.mark.parametrize("suffix", ["A", "B"])
def test_windows_com_port_channel_suffix_is_confirmed(fake_serial, fake_ftdi, monkeypatch, suffix):
    monkeypatch.setattr(outputs, "sys", types.SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(
        sys.modules["serial.tools.list_ports"],
        "comports",
        lambda: [types.SimpleNamespace(device="COM3", serial_number="SERIAL3" + suffix)],
    )
    out = outputs.EnttecOpenOutput("COM3")
    try:
        assert out.device.identity == b"SERIAL3"
        assert out.device.getComPortNumber() == 3
    finally:
        out.close()


def test_windows_suffix_does_not_open_an_unconfirmed_port(fake_serial, fake_ftdi, monkeypatch):
    monkeypatch.setattr(outputs, "sys", types.SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(
        sys.modules["serial.tools.list_ports"],
        "comports",
        lambda: [types.SimpleNamespace(device="COM3", serial_number="SERIAL4A")],
    )
    with pytest.raises(SystemExit, match="did not confirm the selected port COM3"):
        outputs.EnttecOpenOutput("COM3")
    assert FakeFtdi.opened[0].events == [("closed",)]


def test_windows_suffix_closes_device_if_port_query_fails(fake_serial, fake_ftdi, monkeypatch):
    monkeypatch.setattr(outputs, "sys", types.SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(
        sys.modules["serial.tools.list_ports"],
        "comports",
        lambda: [types.SimpleNamespace(device="COM3", serial_number="SERIAL3A")],
    )

    def fail(_self):
        raise fake_ftdi.DeviceError("port query failed")

    monkeypatch.setattr(FakeFtdi, "getComPortNumber", fail)
    with pytest.raises(SystemExit, match="port query failed"):
        outputs.EnttecOpenOutput("COM3")
    assert FakeFtdi.opened[0].events == [("closed",)]


def test_windows_ambiguous_suffix_is_not_guessed(fake_serial, fake_ftdi, monkeypatch):
    monkeypatch.setattr(outputs, "sys", types.SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(
        sys.modules["serial.tools.list_ports"],
        "comports",
        lambda: [types.SimpleNamespace(device="COM3", serial_number="SERIAL3A")],
    )
    fake_ftdi.listDevices = lambda: [b"SERIAL3", b"SERIAL3A"]
    with pytest.raises(SystemExit, match="Cannot uniquely match port COM3"):
        outputs.EnttecOpenOutput("COM3")
    assert not FakeFtdi.opened


def test_suffix_is_not_stripped_on_other_platforms(fake_serial, fake_ftdi, monkeypatch):
    monkeypatch.setattr(outputs, "sys", types.SimpleNamespace(platform="darwin", stderr=sys.stderr))
    monkeypatch.setattr(
        sys.modules["serial.tools.list_ports"],
        "comports",
        lambda: [types.SimpleNamespace(device="/dev/cu.usbserial", serial_number="SERIAL3A")],
    )
    with pytest.raises(SystemExit, match="Cannot uniquely match"):
        outputs.EnttecOpenOutput("/dev/cu.usbserial")
    assert not FakeFtdi.opened


def test_ftdi_setup_failure_closes_device(fake_serial, monkeypatch):
    def fail(_self, _baud):
        raise OSError("setup failed")

    monkeypatch.setattr(FakeFtdi, "setBaudRate", fail)
    with pytest.raises(OSError, match="setup failed"):
        outputs.EnttecOpenOutput("COM3")
    assert FakeFtdi.opened[0].events[-1] == ("closed",)


def test_ftdi_write_failures_are_reported(fake_serial, monkeypatch, capsys):
    monkeypatch.setattr(FakeFtdi, "write", lambda _self, _data: 12)
    out = outputs.EnttecOpenOutput("COM3")
    try:
        time.sleep(0.05)
        assert "wrote 12 of 513 bytes" in capsys.readouterr().err
    finally:
        out.close()
