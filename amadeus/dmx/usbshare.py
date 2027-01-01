"""A USB DMX interface belongs to one process at a time. The setup server (the apps' Set pages) keeps the saved
set's USB output open for as long as it runs, so Identify, the light test and the setup photo reuse it instead of
opening and closing the adapter each time. A show (`live`, `play`, …) runs in a process of its own: it claims the
interface by writing its pid into a file, the setup server lets go while that process lives, and takes the
interface back when the show is over."""

from __future__ import annotations

import atexit
import json
import os
import sys
import threading
import time

from amadeus import paths

CLAIM_FILE = paths.CACHE / "usb-claim"
USB_TYPES = ("enttec_pro", "enttec_open")
RETRY_S = 2.0  # how often a lost interface is tried again

_lock = threading.RLock()
_state: dict = {"key": None, "rig": None, "out": None, "error": "", "tried": 0.0, "watch": None}


def uses_usb(rig: dict) -> bool:
    from amadeus.dmx import outputs

    try:
        return any(s.get("type") in USB_TYPES for s in outputs._specs(rig))
    except Exception:  # noqa: BLE001 - a set without a usable output block
        return False


def _key(rig: dict | None) -> str | None:
    if not rig or not uses_usb(rig):
        return None
    from amadeus.dmx import outputs

    return json.dumps(outputs._specs(rig), sort_keys=True, default=str)


# ---------------------------------------------------------------- the show's side


def claim():
    """A show is about to open the interface: the setup server lets go of it (until this process ends)."""
    try:
        CLAIM_FILE.parent.mkdir(exist_ok=True)
        CLAIM_FILE.write_text(str(os.getpid()), encoding="utf-8")
        atexit.register(unclaim)
    except OSError:
        pass


def unclaim():
    try:
        if CLAIM_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            CLAIM_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def claimed_by_other() -> bool:
    try:
        pid = int(CLAIM_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return pid != os.getpid() and _alive(pid)


# ---------------------------------------------------------------- the setup server's side


class _Lease:
    """The kept output, as its users see it: close() lets go of nothing, sends from several threads don't mix."""

    def __init__(self, out, lock: threading.Lock):
        self._out, self._send_lock = out, lock

    def send(self, universes):
        with self._send_lock:
            self._out.send(universes)

    def blackout(self, universes):
        with self._send_lock:
            self._out.blackout(universes)

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._out, name)


_send_lock = threading.Lock()


def _universes(rig: dict | None) -> list[int]:
    return sorted({f.get("universe", 1) for f in (rig or {}).get("fixtures", [])}) or [1]


def _drop():
    out, rig = _state["out"], _state["rig"]
    _state["out"] = None
    if out is None:
        return
    try:
        out.blackout(_universes(rig))
    except Exception:  # noqa: BLE001
        pass
    try:
        out.close()
    except Exception:  # noqa: BLE001
        pass


def _ensure():
    """Open the kept output if it isn't open (and no show has the interface)."""
    if _state["out"] is not None or _state["key"] is None or claimed_by_other():
        return
    from amadeus.dmx import outputs

    _state["tried"] = time.monotonic()
    try:
        _state["out"] = outputs.open_output(_state["rig"], owner=True)
        _state["error"] = ""
    except (Exception, SystemExit) as e:  # noqa: BLE001 - not plugged in, busy: said when it is used, tried again
        _state["error"] = str(e) or type(e).__name__


def _watch():
    while True:
        time.sleep(0.3)
        with _lock:
            if _state["key"] is None:
                continue
            if claimed_by_other():
                _drop()  # a show has the interface
            elif _state["out"] is None and time.monotonic() - _state["tried"] >= RETRY_S:
                _ensure()


def keep(rig: dict | None):
    """The set's USB output stays open from now on (until the output changes, or this process ends); `None`, or
    a set without a USB output, closes it."""
    from amadeus.dmx.persistent import controller

    if controller.enabled:
        return  # Saving an edited venue must not change the application's output selection.
    with _lock:
        key = _key(rig)
        if key != _state["key"]:
            _drop()
        _state["key"], _state["rig"] = key, (rig if key else None)
        if key is None:
            return
        _ensure()
        if _state["watch"] is None:
            _state["watch"] = threading.Thread(target=_watch, name="usb-share", daemon=True)
            _state["watch"].start()
            atexit.register(close_all)


def lease(rig: dict):
    """The output for Identify, the light test and the setup photo: the kept one over USB (nothing is opened or
    closed per use), else a new one for the caller to close."""
    from amadeus.dmx import outputs
    from amadeus.dmx.persistent import controller

    if controller.enabled:
        return controller.test(rig)
    if not uses_usb(rig):
        return outputs.open_output(rig, owner=True)
    with _lock:
        keep(rig)
        if _state["out"] is None:
            busy = "a show has it" if claimed_by_other() else _state["error"] or "not found"
            raise RuntimeError(f"The USB DMX interface isn't available ({busy}).")
        return _Lease(_state["out"], _send_lock)


def close_all():
    with _lock:
        _drop()
        _state["key"], _state["rig"] = None, None
