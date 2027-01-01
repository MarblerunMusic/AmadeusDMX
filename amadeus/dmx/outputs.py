"""DMX outputs: where the engine's universes go.

    Art-Net      network nodes (Showtec NET-2/3 and NET-2/5 Pocket, most nodes)          UDP 6454
    sACN         E1.31 / streaming ACN: network nodes and Ethernet fixtures              UDP 5568, multicast
    ENTTEC Pro   USB widgets speaking the DMX USB Pro protocol (ENTTEC Pro / Pro Mk2,
                 DMXking ultraDMX, Eurolite USB-DMX512-PRO, …)                           serial over USB
    Open DMX     ENTTEC Open DMX USB and its FTDI clones (no processor of their own:
                 the engine makes the DMX signal itself)                                 FTDI D2XX

Select "enttec_pro" or "enttec_open" for the interface's protocol. Legacy explicit "protocol" settings
("pro" or "open") are still honoured. Automatic port discovery does not choose the protocol.

A set chooses its output with an optional "output" block (without one it uses its "artnet" settings, as
before):

    "output": {"type": "artnet"}                                          the "artnet" block's node
    "output": {"type": "artnet", "ip": "2.0.0.10", "universe_offset": -1} universe 1 → Art-Net universe 0
    "output": {"type": "sacn"}                                            multicast, universe = rig universe
    "output": {"type": "sacn", "ip": "2.0.0.10", "priority": 100}         unicast to one node
    "output": {"type": "enttec_pro", "port": "auto", "universe": 1}       first USB widget found
    "output": {"type": "enttec_open", "port": "auto", "universe": 1}      Open DMX USB
    "output": [{"type": "sacn", "universes": [1, 2]},                     several outputs, each with
               {"type": "enttec_pro", "universes": [3]}]                  its own universes

Every output shares the Art-Net sender's manners: it pauses while the setup page holds the lights
(Identify, setup photo), and `blackout` sends zeros.
"""

from __future__ import annotations

import logging
import os
import socket
import struct
import sys
import threading
import time
import uuid
from contextlib import ExitStack

from amadeus.dmx import lamps, trace
from amadeus.dmx.artnet import ArtNetSender, Reachability, held
from amadeus.dmx.ownership import OutputLock

TYPES = ("artnet", "sacn", "enttec_pro", "enttec_open")
log = logging.getLogger(__name__)


class Output:
    """One DMX output. `send({universe: 512 bytes})` every frame; `blackout(universes)`; `close()`."""

    def __init__(self, owner: bool = False, universes: list[int] | None = None):
        self.owner = owner  # True: the setup page itself (ignores the hold)
        self.universes = set(universes) if universes else None  # None: every universe
        self._held, self._checked = False, 0.0
        self._output_lock: OutputLock | None = None
        self._claimed = False

    def _paused(self) -> bool:
        if self.owner:
            return False
        now = time.monotonic()
        if now - self._checked > 0.2:
            self._held, self._checked = held(), now
        return self._held

    def _mine(self, universes: dict[int, bytes]) -> dict[int, bytes]:
        return universes if self.universes is None else {u: d for u, d in universes.items() if u in self.universes}

    strike: lamps.Strike | None = None  # discharge lamps struck as the output starts (dmx/lamps.py)

    def send(self, universes: dict[int, bytes]):
        if self.strike is not None and not self.strike.done:
            universes = self.strike.apply(universes)
        if not self._paused():
            mine = self._mine(universes)
            trace.frame(mine)  # the DMX trace (dmx/trace.py): what really goes out, when it is switched on
            self._send(mine)

    def blackout(self, universes):
        mine = self._mine({u: bytes(512) for u in universes})
        trace.frame(mine)
        self._send(mine)
        trace.flush()  # the last word of a show: written before the engine is gone

    def close(self):
        if self._output_lock is not None:
            self._output_lock.close()
            self._output_lock = None
        if self._claimed:
            from amadeus.dmx import usbshare

            usbshare.unclaim()
            self._claimed = False

    @property
    def unreachable(self) -> bool:
        return getattr(self, "_unreachable", None) is not None

    def _send(self, universes: dict[int, bytes]):
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


class ArtNetOutput(Output):
    """`universe_offset`: the set's universe 1 goes out as Art-Net universe 1 + offset (-1: as universe 0, the
    first output of most nodes)."""

    def __init__(self, ip: str, port: int = 6454, universe_offset: int = 0, universe_map: dict | None = None, **kw):
        super().__init__(**kw)
        self.sender = ArtNetSender(ip, port, owner=True)  # the hold is checked here, in Output
        self.ip, self.port, self.offset = ip, port, universe_offset
        self.map = {int(k): int(v) for k, v in (universe_map or {}).items()}  # set universe → Art-Net universe

    def _send(self, universes):
        out = {self.map.get(u, u + self.offset): d for u, d in universes.items()}
        out = {u: d for u, d in out.items() if u >= 0}
        if out:
            self.sender.send(out)

    def describe(self):
        return f"Art-Net → {self.ip}:{self.port}"

    @property
    def unreachable(self):
        return self.sender.unreachable

    def close(self):
        try:
            self.sender.sock.close()
        finally:
            super().close()


class SacnOutput(Output, Reachability):
    """E1.31 (ANSI E1.31-2018) data packets: multicast to 239.255.<hi>.<lo> per universe, or unicast."""

    PORT = 5568

    def __init__(
        self,
        ip: str | None = None,
        priority: int = 100,
        name: str = "Amadeus DMX",
        universe_offset: int = 0,
        universe_map: dict | None = None,
        **kw,
    ):
        super().__init__(**kw)
        self.ip, self.priority, self.offset = ip, max(0, min(200, priority)), universe_offset
        self.map = {int(k): int(v) for k, v in (universe_map or {}).items()}  # set universe → sACN universe
        self.cid = uuid.uuid5(uuid.NAMESPACE_DNS, f"amadeus-dmx.{socket.gethostname()}").bytes
        self.name = name.encode()[:63].ljust(64, b"\x00")
        self.seq: dict[int, int] = {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 8)
        self.sent: set[int] = set()

    def packet(self, universe: int, data: bytes, terminated: bool = False) -> bytes:
        data = bytes(data[:512]).ljust(512, b"\x00")
        seq = self.seq.get(universe, 0)
        self.seq[universe] = (seq + 1) % 256
        dmp = struct.pack(">HBBHHH", 0x7000 | (10 + 513), 0x02, 0xA1, 0, 1, 513) + b"\x00" + data
        framing = (
            struct.pack(">HI", 0x7000 | (77 + len(dmp)), 0x00000002)
            + self.name
            + struct.pack(">BHBBH", self.priority, 0, seq, 0x40 if terminated else 0, universe)
        )
        root = (
            struct.pack(">HH", 0x0010, 0)
            + b"ASC-E1.17\x00\x00\x00"
            + struct.pack(">HI", 0x7000 | (22 + len(framing) + len(dmp)), 0x00000004)
            + self.cid
        )
        return root + framing + dmp

    def _addr(self, universe: int):
        if self.ip:
            return (self.ip, self.PORT)
        return (f"239.255.{(universe >> 8) & 0xFF}.{universe & 0xFF}", self.PORT)

    def _send(self, universes, terminated=False):
        for uni, data in universes.items():
            u = self.map.get(uni, uni + self.offset)
            if 1 <= u <= 63999 and self._sendto(self.sock, self.packet(u, data, terminated), self._addr(u)):
                self.sent.add(uni)

    def close(self):
        # tell receivers the stream ends (they release the universe at once instead of after 2.5 s)
        try:
            self._send({u: bytes(512) for u in self.sent}, terminated=True)
        finally:
            try:
                self.sock.close()
            finally:
                super().close()

    def describe(self):
        return f"sACN → {self.ip or 'multicast'} (priority {self.priority})"


def _require_pyserial():
    try:
        import serial
    except ModuleNotFoundError as exc:
        if exc.name != "serial":
            raise
        raise SystemExit(
            "USB DMX is missing the pyserial Python package. For a development checkout, install the USB "
            "dependencies in its Python environment; for an installed app, update or reinstall Amadeus DMX."
        ) from exc
    return serial


class EnttecProOutput(Output):
    """DMX USB Pro protocol: 0x7E, label 6 (Output Only Send DMX), length, start code + 512 slots, 0xE7.
    One universe per widget (`universe`, default 1)."""

    def __init__(self, port: str = "auto", universe: int = 1, **kw):
        kw.setdefault("universes", [universe])
        super().__init__(**kw)
        serial = _require_pyserial()

        self.universe = universe
        self.port = find_enttec() if port in (None, "", "auto") else port
        if not self.port:
            raise SystemExit(
                "No ENTTEC DMX USB Pro-compatible interface found. Plug it in, or give its port "
                + ("(COM3, …: Device Manager → Ports)." if sys.platform == "win32" else "(ls /dev/cu.usbserial-*).")
            )
        self.serial = serial.Serial(self.port, 57600, timeout=0, write_timeout=0.05)
        self._last = 0.0

    @staticmethod
    def message(label: int, payload: bytes) -> bytes:
        return bytes([0x7E, label]) + struct.pack("<H", len(payload)) + payload + b"\xe7"

    def _send(self, universes):
        data = universes.get(self.universe)
        if data is None:
            return
        # the widget outputs ~40 frames/s at full 512 slots; more only fills its buffer
        now = time.monotonic()
        if now - self._last < 0.022:
            return
        self._last = now
        try:
            self.serial.write(self.message(6, b"\x00" + bytes(data[:512]).ljust(512, b"\x00")))
        except OSError as error:
            if not self.unreachable:
                log.error("DMX USB interface %s failed: %s", self.port, error)
            self._unreachable = error
        else:
            if self.unreachable:
                log.info("DMX USB interface %s is available again", self.port)
            self._unreachable = None

    def blackout(self, universes):
        self._last = 0.0
        super().blackout(universes)

    def close(self):
        try:
            self.serial.close()
        finally:
            super().close()

    def describe(self):
        return f"ENTTEC Pro → {self.port} (universe {self.universe})"


def _open_ftdi_port(port: str, ftd2xx):
    _require_pyserial()
    from serial.tools import list_ports

    port_key = port.casefold() if sys.platform == "win32" else port
    ports = [
        p for p in list_ports.comports() if (p.device.casefold() if sys.platform == "win32" else p.device) == port_key
    ]
    if len(ports) != 1 or not ports[0].serial_number:
        raise SystemExit(
            f"Cannot identify FTDI device for port {port}: its USB serial number is unavailable. "
            "Check the port and driver, or use 'auto' if only one FTDI device is connected."
        )
    try:
        serial_number = ports[0].serial_number.encode("ascii")
    except UnicodeEncodeError as exc:
        raise SystemExit(f"Invalid FTDI serial number for port {port}: {exc}") from exc
    candidates = {serial_number}
    # Windows can append an FTDI channel letter to the VCP serial number.
    if sys.platform == "win32" and serial_number[-1:] in (b"A", b"B"):
        candidates.add(serial_number[:-1])
    matches = [serial for serial in ftd2xx.listDevices() or [] if serial in candidates]
    if len(matches) != 1:
        raise SystemExit(
            f"Cannot uniquely match port {port} to an FTDI D2XX device. Check its driver and USB serial number."
        )
    device = ftd2xx.openEx(matches[0])
    if matches[0] != serial_number:
        confirmed = False
        try:
            confirmed = (
                port_key.startswith("com") and port_key[3:].isdigit() and device.getComPortNumber() == int(port_key[3:])
            )
            if not confirmed:
                raise SystemExit(f"FTDI device did not confirm the selected port {port}.")
        finally:
            if not confirmed:
                device.close()
    return device


class EnttecOpenOutput(Output):
    """ENTTEC Open DMX USB and its clones: an FTDI chip without a processor, so the computer makes the DMX signal:
    a break, then the start code and 512 slots at 250 kbaud (8N2), over and over, from a thread of its own (the
    fixtures expect a steady stream, not a frame now and then). One universe per interface."""

    FRAME_S = 513 * 11 / 250000
    PERIOD_S = 0.04

    def __init__(self, port: str = "auto", universe: int = 1, **kw):
        kw.setdefault("universes", [universe])
        super().__init__(**kw)
        try:
            import ftd2xx
        except ModuleNotFoundError as exc:
            if exc.name != "ftd2xx":
                raise SystemExit(f"Open DMX could not load its Python dependencies: {exc}") from exc
            raise SystemExit(
                "Open DMX is missing the ftd2xx Python package. For a development checkout, install the USB "
                "dependencies in its Python environment; for an installed app, update or reinstall Amadeus DMX."
            ) from exc
        except (ImportError, OSError) as exc:
            raise SystemExit(
                f"Open DMX could not load the FTDI D2XX driver/library: {exc}"
            ) from exc

        self.universe = universe
        self.port = port if port not in (None, "", "auto") else "auto"
        try:
            if self.port == "auto":
                self.device = ftd2xx.open(0)
            else:
                self.device = _open_ftdi_port(self.port, ftd2xx)
        except ftd2xx.DeviceError as exc:
            raise SystemExit(f"Could not open Open DMX interface {self.port}: {exc}") from exc

        try:
            self.device.resetDevice()
            self.device.setBaudRate(250000)
            self.device.setDataCharacteristics(8, 2, 0)
            self.device.setFlowControl(0)
            self.device.clrRts()
            self.device.purge()
            self.device.setTimeouts(0, 200)
        except Exception:
            try:
                self.device.close()
            finally:
                super().close()
            raise
        self._frame = bytes(513)
        self._frame_version = 0
        self._sent_version = -1
        self._sent = threading.Condition()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="open-dmx", daemon=True)
        self._thread.start()

    def _run(self):
        failed = False
        while not self._stop.is_set():
            with self._sent:
                frame, version = self._frame, self._frame_version
            start = time.perf_counter()
            try:
                self.device.setBreakOn()
                time.sleep(0.001)
                self.device.setBreakOff()
                time.sleep(0.0002)
                written = self.device.write(frame)
                if written != len(frame):
                    raise OSError(f"wrote {written} of {len(frame)} bytes")
                failed = False
                self._unreachable = None
            except Exception as exc:  # noqa: BLE001 - report driver errors and keep the show running
                self._unreachable = exc
                if not failed:
                    print(f"Open DMX {self.port}: {exc}", file=sys.stderr)
                    failed = True
                self._stop.wait(0.5)
                continue
            end = time.perf_counter()
            if self._stop.wait(max(start + self.PERIOD_S, end + self.FRAME_S) - end):
                break
            with self._sent:
                self._sent_version = max(self._sent_version, version)
                self._sent.notify_all()

    def _send(self, universes):
        data = universes.get(self.universe)
        if data is not None:
            with self._sent:
                self._frame = b"\x00" + bytes(data[:512]).ljust(512, b"\x00")
                self._frame_version += 1

    def blackout(self, universes):
        universes = list(universes)
        super().blackout(universes)
        if self.universe in universes and (self.universes is None or self.universe in self.universes):
            with self._sent:
                version = self._frame_version
                if not self._sent.wait_for(lambda: self._sent_version >= version, timeout=1):
                    print(f"Open DMX {self.port}: blackout frame was not sent", file=sys.stderr)

    def close(self):
        self._stop.set()
        self._thread.join(timeout=1)
        if self._thread.is_alive():
            raise RuntimeError(f"Open DMX {self.port}: sender did not stop; device left open")
        try:
            self.device.close()
        finally:
            super().close()

    def describe(self):
        return f"Open DMX USB → {self.port} (universe {self.universe})"


def usb_output(s: dict, **common) -> Output:
    """Open the selected USB protocol (also honour explicit legacy protocol settings)."""
    port, universe = s.get("port", "auto"), int(s.get("universe", 1))
    protocol = s.get("protocol")
    if protocol not in (None, "", "auto", "pro", "open"):
        raise SystemExit(f"Unknown USB protocol '{protocol}' (use pro or open)")
    if protocol in (None, "", "auto"):
        protocol = "open" if s.get("type") == "enttec_open" else "pro"
    if protocol == "open":
        return EnttecOpenOutput(port, universe, **common)
    return EnttecProOutput(port, universe, **common)


class MultiOutput(Output):
    def __init__(self, outputs: list[Output]):
        super().__init__(owner=True)
        self.outputs = outputs

    def send(self, universes):
        if self.strike is not None and not self.strike.done:
            universes = self.strike.apply(universes)
        for o in self.outputs:
            o.send(universes)

    def blackout(self, universes):
        for o in self.outputs:
            o.blackout(universes)

    def close(self):
        try:
            with ExitStack() as closing:
                for o in self.outputs:
                    closing.callback(o.close)
        finally:
            super().close()

    @property
    def unreachable(self):
        return any(o.unreachable for o in self.outputs)

    def describe(self):
        return " + ".join(o.describe() for o in self.outputs)


def drives_real_lights(sender: Output | None, rig: dict) -> bool:
    """Does this output reach real fixtures? Art-Net to this computer only feeds the visualiser (a set can
    insist with `safety.laser_zones_required`). With real lights the laser guard requires laser zones."""
    if sender is None:
        return False
    from amadeus.dmx.persistent import BrokerClient

    if isinstance(sender, BrokerClient):
        return sender.real_output
    local = isinstance(sender, ArtNetOutput) and sender.ip.startswith("127.")
    return not local or bool(rig.get("safety", {}).get("laser_zones_required"))


def open_output(rig: dict, ip: str | None = None, owner: bool = False) -> Output:
    """The output a set asks for. `ip`: a node address given on the command line (`--artnet IP`), which
    replaces the network output's address."""
    if not owner and os.environ.get("AMADEUS_OUTPUT_BROKER"):
        from amadeus.dmx.persistent import BrokerClient

        return BrokerClient(rig, os.environ["AMADEUS_OUTPUT_BROKER"],
                            os.environ.get("AMADEUS_OUTPUT_TOKEN", ""), ip)
    if not owner:
        from amadeus.dmx.persistent import controller

        if controller.enabled:
            if ip is not None:
                raise ValueError("Fixture tests use the selected rig's configured DMX output")
            return controller.test(rig)
    specs = _specs(rig)
    usb = not owner and any(s.get("type") in ("enttec_pro", "enttec_open") for s in specs)
    if usb:
        from amadeus.dmx import usbshare

        usbshare.claim()  # the setup server lets go of the interface for as long as this show runs
    deadline = time.monotonic() + 4.0
    while True:
        outs: list[Output] = []
        lock = None
        try:
            lock = OutputLock()
            for s in specs:
                outs.append(_one(s, rig, ip, owner))
            break
        except (Exception, SystemExit):
            for o in outs:
                o.close()
            if lock:
                lock.close()
            if not usb or time.monotonic() > deadline:  # (the interface may take a moment to be let go of)
                if usb:
                    usbshare.unclaim()
                raise
            time.sleep(0.3)
    out = outs[0] if len(outs) == 1 else MultiOutput(outs)
    out._output_lock, out._claimed = lock, usb
    try:
        if not owner:  # the show's output (not the setup page's): it strikes the lamps as it starts
            out.strike = lamps.Strike(rig)
        trace.describe(rig, out.describe())
    except (Exception, SystemExit):
        out.close()
        raise
    return out


def _one(s: dict, rig: dict, ip: str | None, owner: bool) -> Output:
    kind = s.get("type", "artnet")
    common = {"owner": owner, "universes": s.get("universes")}
    if kind == "artnet":
        art = rig.get("artnet", {})
        return ArtNetOutput(
            ip or s.get("ip") or art.get("ip", "127.0.0.1"),
            int(s.get("port") or art.get("port", 6454)),
            universe_offset=int(s.get("universe_offset", 0)),
            universe_map=s.get("universe_map"),
            **common,
        )
    if kind == "sacn":
        return SacnOutput(
            ip or s.get("ip"),
            int(s.get("priority", 100)),
            universe_offset=int(s.get("universe_offset", 0)),
            universe_map=s.get("universe_map"),
            **common,
        )
    if kind in ("enttec_pro", "enttec_open"):
        return usb_output(s, **common)
    raise SystemExit(f"Unknown output type '{kind}' (use one of: {', '.join(TYPES)})")


def _specs(rig: dict) -> list[dict]:
    """The outputs a set uses: from its universes mapped onto your DMX devices (amadeus/dmx/devices.py), else
    its own "output" / "artnet" blocks (as sets always did)."""
    if "dmx" in rig:
        from amadeus.dmx import devices

        return devices.resolve(rig) or [{"type": "artnet", "ip": "127.0.0.1"}]  # nothing mapped: the visualiser
    spec = rig.get("output") or {"type": "artnet"}
    return spec if isinstance(spec, list) else [spec]


def wire_universe(rig: dict, universe: int) -> int | None:
    """The Art-Net or sACN universe a set's universe goes out as (after its offset or map); None over USB or
    when no output carries it."""
    for s in _specs(rig):
        if s.get("universes") and universe not in s["universes"]:
            continue
        if s.get("type", "artnet") not in ("artnet", "sacn"):
            return None
        mapped = {int(k): int(v) for k, v in (s.get("universe_map") or {}).items()}
        return mapped.get(universe, universe + int(s.get("universe_offset", 0)))
    return None


def describe(rig: dict) -> str:
    """How a set's DMX goes out, in words (without opening anything)."""
    if "dmx" in rig:
        from amadeus.dmx import devices

        return devices.describe(rig)
    spec = rig.get("output") or {"type": "artnet"}
    parts = []
    for s in spec if isinstance(spec, list) else [spec]:
        kind = s.get("type", "artnet")
        if kind == "artnet":
            parts.append(f"Art-Net → {s.get('ip') or rig.get('artnet', {}).get('ip', '127.0.0.1')}")
        elif kind == "sacn":
            parts.append(f"sACN → {s.get('ip') or 'multicast'}")
        elif kind == "enttec_open":
            parts.append(f"Open DMX USB → {s.get('port', 'auto')}")
        else:
            parts.append(f"ENTTEC Pro → {s.get('port', 'auto')}")
    return " + ".join(parts)


# ---------------------------------------------------------------- USB interfaces


def usb_ports() -> list[dict]:
    """Serial ports that look like DMX interfaces, each probed for the DMX USB Pro protocol."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        if not candidate(p.device, p.description or "", p.vid):
            continue
        info = {
            "port": p.device,
            "description": p.description or "",
            "manufacturer": p.manufacturer or "",
            "serial": p.serial_number or "",
            "vid": p.vid,
            "pid": p.pid,
            "pro": False,
        }
        usb = p.vid is not None and sys.platform == "win32"  # every USB COM port (macOS: usbserial / usbmodem)
        if p.vid == 0x0403 or "usbserial" in p.device or "usbmodem" in p.device or usb:
            info.update(probe(p.device))
        out.append(info)
    return out


def candidate(device: str, description: str, vid: int | None, windows: bool = sys.platform == "win32") -> bool:
    """A serial port that may be a DMX interface: on macOS its call-out device (/dev/cu.*, not Bluetooth or the
    debug console); on Windows a USB COM port (a motherboard's COM1 or a Bluetooth link isn't one); elsewhere
    (Linux) a USB serial device."""
    if windows:
        return device.upper().startswith("COM") and vid is not None and "bluetooth" not in description.lower()
    if device.startswith("/dev/cu."):
        return "Bluetooth" not in device and "debug-console" not in device
    return device.startswith(("/dev/ttyUSB", "/dev/ttyACM"))


def probe(port: str, timeout: float = 0.4) -> dict:
    """Ask a widget for its parameters (label 3) and serial number (label 10): answers = DMX USB Pro protocol."""
    try:
        import serial

        with serial.Serial(port, 57600, timeout=timeout) as s:
            s.reset_input_buffer()
            s.write(EnttecProOutput.message(3, b"\x00\x00") + EnttecProOutput.message(10, b""))
            deadline, buf = time.monotonic() + timeout, b""
            while time.monotonic() < deadline and buf.count(b"\xe7") < 2:
                buf += s.read(64)
        found: dict = {}
        i = 0
        while (i := buf.find(b"\x7e", i)) >= 0 and i + 4 <= len(buf):
            label, n = buf[i + 1], struct.unpack("<H", buf[i + 2 : i + 4])[0]
            body = buf[i + 4 : i + 4 + n]
            if label == 3 and len(body) >= 2:
                found["pro"], found["firmware"] = True, f"{body[1]}.{body[0]}"
            elif label == 10 and len(body) == 4:
                found["pro"], found["widget_serial"] = True, "".join(f"{b:02X}" for b in reversed(body))
            i += 4 + n + 1
        return found
    except Exception:  # noqa: BLE001 - busy, not a widget, no permission
        return {}


def find_enttec() -> str | None:
    ports = usb_ports()
    pro = [p for p in ports if p.get("pro")]
    if pro:
        return pro[0]["port"]
    ftdi = [p for p in ports if p.get("vid") == 0x0403]  # unprobed FTDI: most likely the widget
    return ftdi[0]["port"] if ftdi else None


def validate(rig: dict) -> list[str]:
    """Problems with a set's "output" block, or its "dmx" mapping onto your devices (empty: fine)."""
    if "dmx" in rig:
        from amadeus.dmx import devices

        return devices.check_mapping(rig)
    spec = rig.get("output")
    if spec is None:
        return []
    problems = []
    for s in spec if isinstance(spec, list) else [spec]:
        if not isinstance(s, dict) or s.get("type") not in TYPES:
            problems.append(f"output: type must be one of {', '.join(TYPES)}")
        elif s["type"] == "sacn" and not 0 <= int(s.get("priority", 100)) <= 200:
            problems.append("output: sACN priority must be 0–200")
        elif s["type"] in ("enttec_pro", "enttec_open") and not 1 <= int(s.get("universe", 1)) <= 32767:
            problems.append("output: the USB interface's universe must be 1 or more")
    return problems
