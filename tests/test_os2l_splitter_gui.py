import queue
import socket
import sys
import time
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("The tray application is Windows-only", allow_module_level=True)

pytest.importorskip("pystray")
pytest.importorskip("PIL")

from tools import os2l_splitter_gui as gui
from tools.os2l_splitter import Endpoint


def test_settings_validation_and_persistence(tmp_path):
    settings = gui.Settings(auto=False, source="127.0.0.1:50555", output1="localhost:10001", output2="")
    assert settings.endpoints() == (Endpoint("127.0.0.1", 50555), [Endpoint("localhost", 10001)])
    path = tmp_path / "settings.json"
    assert gui.load_settings(path).auto is True
    gui.save_settings(path, settings)
    assert gui.load_settings(path) == settings
    path.write_text('{"auto": "yes"}', encoding="utf-8")
    with pytest.raises(ValueError, match="auto"):
        gui.load_settings(path)
    with pytest.raises(ValueError, match="at least one"):
        gui.Settings(output1="", output2="").endpoints()
    with pytest.raises(ValueError, match="point back"):
        gui.Settings(output1="127.0.0.1:50555").endpoints()
    with pytest.raises(ValueError, match="different"):
        gui.Settings(output1="127.0.0.1:10001", output2="127.0.0.1:10001").endpoints()
    with pytest.raises(ValueError, match="Source"):
        gui.Settings(auto=False, source="bad").endpoints()


def wait_for_event(events, kind, text):
    deadline = time.monotonic() + 8
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pytest.fail(f"Timed out waiting for {kind}: {text}")
        try:
            actual_kind, actual_text = events.get(timeout=remaining)
        except queue.Empty:
            pytest.fail(f"Timed out waiting for {kind}: {text}")
        if actual_kind == kind and text in actual_text:
            return actual_text


def test_backend_restarts_and_closes_active_sender():
    events = queue.SimpleQueue()
    backend = gui.Backend(events)
    with socket.socket() as receiver, socket.socket() as reservation:
        receiver.bind(("127.0.0.1", 0))
        receiver.listen()
        receiver.settimeout(8)
        reservation.bind(("127.0.0.1", 0))
        source_port = reservation.getsockname()[1]
        reservation.close()
        settings = gui.Settings(
            auto=False, source=f"127.0.0.1:{source_port}",
            output1=f"127.0.0.1:{receiver.getsockname()[1]}", running=True,
        )
        source = target = None
        try:
            backend.change(settings).result(timeout=8)
            wait_for_event(events, "log", "Listening for VirtualDJ")
            target, _ = receiver.accept()
            target.settimeout(8)
            source = socket.create_connection(("127.0.0.1", source_port), timeout=8)
            message = b'{"evt":"beat","pos":1}'
            source.sendall(message)
            assert target.recv(len(message)) == message
            backend.change(settings).result(timeout=8)
            assert source.recv(1) == b""
            source.close()
            target.close()
            wait_for_event(events, "log", "Listening for VirtualDJ")
            target, _ = receiver.accept()
            target.settimeout(8)
            source = socket.create_connection(("127.0.0.1", source_port), timeout=8)
            source.sendall(message)
            assert target.recv(len(message)) == message
            backend.change(None).result(timeout=8)
            assert source.recv(1) == b""
        finally:
            if source:
                source.close()
            if target:
                target.close()
            backend.change(None).result(timeout=8)
            backend.close()


def test_backend_reports_bind_errors():
    events = queue.SimpleQueue()
    backend = gui.Backend(events)
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        settings = gui.Settings(
            auto=False, source=f"127.0.0.1:{occupied.getsockname()[1]}", output1="127.0.0.1:10001",
        )
        try:
            backend.change(settings).result(timeout=8)
            wait_for_event(events, "error", "Splitter stopped:")
        finally:
            backend.change(None).result(timeout=8)
            backend.close()


def test_close_to_tray_requires_registered_icon(monkeypatch):
    calls = []
    monkeypatch.setattr(gui.messagebox, "showwarning", lambda *args, **kwargs: calls.append("warning"))
    app = SimpleNamespace(tray_ready=False, root=SimpleNamespace(withdraw=lambda: calls.append("hide")))
    gui.App.hide(app)
    assert calls == ["warning"]
    app.tray_ready = True
    gui.App.hide(app)
    assert calls == ["warning", "hide"]


def test_tray_registration_failure_is_reported(monkeypatch):
    monkeypatch.setattr(gui.win32, "Shell_NotifyIcon", lambda *_args: False)
    fake = SimpleNamespace(
        _assert_icon_handle=lambda: None, _hwnd=0, _icon_handle=0, title="OS2L Splitter",
    )
    with pytest.raises(OSError, match="notification-area icon"):
        gui.CheckedTrayIcon._show(fake)


def test_tray_restore_failure_notifies_ui():
    events = queue.SimpleQueue()

    def fail():
        raise OSError("Explorer unavailable")

    fake = SimpleNamespace(_show=fail, events=events)
    gui.CheckedTrayIcon._restore_tray(fake)
    assert events.get_nowait() == ("tray_error", "Explorer unavailable")
