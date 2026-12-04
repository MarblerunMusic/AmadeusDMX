#!/usr/bin/env python3
"""Windows tray interface for the OS2L splitter."""

import argparse
import asyncio
import ctypes
import json
import os
import queue
import threading
import tkinter as tk
from concurrent.futures import Future
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tkinter import messagebox, ttk

import pystray
from PIL import Image, ImageDraw
from pystray._util import win32

if __package__:
    from . import os2l_splitter as splitter
else:
    import os2l_splitter as splitter


@dataclass(frozen=True)
class Settings:
    auto: bool = True
    source: str = "127.0.0.1:50555"
    output1: str = "127.0.0.1:10001"
    output2: str = ""
    running: bool = False

    def endpoints(self) -> tuple[splitter.Endpoint, list[splitter.Endpoint]]:
        def parse(label: str, value: str) -> splitter.Endpoint:
            try:
                return splitter.endpoint(value.strip())
            except argparse.ArgumentTypeError as exc:
                raise ValueError(f"{label}: {exc}") from exc

        listen = splitter.Endpoint("0.0.0.0", 50555) if self.auto else parse("Source", self.source)
        outputs = [
            parse(f"Output {index}", value)
            for index, value in enumerate((self.output1, self.output2), 1)
            if value.strip()
        ]
        if not outputs:
            raise ValueError("Enter at least one output address.")
        splitter.validate_targets(listen, outputs)
        return listen, outputs


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return Settings()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Settings must be a JSON object.")
    defaults = Settings()
    values = {}
    for key, default in asdict(defaults).items():
        value = data.get(key, default)
        if type(value) is not type(default):
            raise ValueError(f"Invalid setting: {key}.")
        values[key] = value
    return Settings(**values)


def save_settings(path: Path, settings: Settings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


class Backend:
    """Serialize listener changes on a dedicated asyncio thread."""

    def __init__(self, events: queue.SimpleQueue[tuple[str, str]]) -> None:
        self.events = events
        self.loop = asyncio.new_event_loop()
        self.lock = asyncio.Lock()
        self.current: asyncio.Task[None] | None = None
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            self.loop.close()

    def _completed(self, task: asyncio.Task[None]) -> None:
        if self.current is task:
            self.current = None
        if not task.cancelled():
            error = task.exception()
            if error is not None:
                self.events.put(("error", f"Splitter stopped: {error}"))

    async def _change(self, settings: Settings | None) -> None:
        async with self.lock:
            if self.current is not None:
                task = self.current
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if settings is not None:
                listen, outputs = settings.endpoints()
                self.current = asyncio.create_task(
                    splitter.run(
                        listen, outputs, discovery=settings.auto,
                        emit=lambda text: self.events.put(("log", text)),
                    )
                )
                self.current.add_done_callback(self._completed)
            else:
                self.events.put(("log", "Splitter stopped."))

    def change(self, settings: Settings | None) -> Future[None]:
        future = asyncio.run_coroutine_threadsafe(self._change(settings), self.loop)

        def report_error(result: Future[None]) -> None:
            if not result.cancelled() and (error := result.exception()) is not None:
                self.events.put(("error", f"Could not change splitter settings: {error}"))

        future.add_done_callback(report_error)
        return future

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join()


class CheckedTrayIcon(pystray.Icon):
    """Check Windows tray registration, which pystray otherwise ignores."""

    def __init__(self, *args, events: queue.SimpleQueue[tuple[str, str]], **kwargs) -> None:
        self.events = events
        super().__init__(*args, **kwargs)

    def _show(self) -> None:
        self._assert_icon_handle()
        data = win32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW),
            hWnd=self._hwnd, uID=0,
            uFlags=win32.NIF_MESSAGE | win32.NIF_ICON | win32.NIF_TIP,
            uCallbackMessage=win32.WM_NOTIFY, hIcon=self._icon_handle, szTip=self.title,
        )
        if not win32.Shell_NotifyIcon(win32.NIM_ADD, data):
            raise OSError("Windows could not create the notification-area icon.")

    def _on_taskbarcreated(self, wparam: int, lparam: int) -> None:
        if self.visible:
            self._restore_tray()

    def _on_display_change(self, wparam: int, lparam: int) -> None:
        if self.visible:
            self._hide()
            self._restore_tray()

    def _restore_tray(self) -> None:
        try:
            self._show()
        except OSError as exc:
            self.events.put(("tray_error", str(exc)))
        else:
            self.events.put(("tray_ready", ""))


def make_icon() -> Image.Image:
    image = Image.new("RGBA", (64, 64), "#241b41")
    draw = ImageDraw.Draw(image)
    draw.line([(16, 32), (32, 32), (48, 16)], fill="#bba1ff", width=5)
    draw.line([(32, 32), (48, 48)], fill="#bba1ff", width=5)
    for x, y in ((16, 32), (48, 16), (48, 48)):
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill="#ffffff")
    return image


class App:
    def __init__(self, root: tk.Tk, settings_path: Path) -> None:
        self.root = root
        self.settings_path = settings_path
        self.events: queue.SimpleQueue[tuple[str, str]] = queue.SimpleQueue()
        self.tray_ready = False
        self.exiting = False
        self.sender_connected = False
        try:
            self.settings = load_settings(settings_path)
            if self.settings.running:
                self.settings.endpoints()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.settings = Settings()
            messagebox.showerror("OS2L Splitter settings", f"Could not load settings: {exc}", parent=root)

        self.auto = tk.BooleanVar(value=self.settings.auto)
        self.source = tk.StringVar(value=self.settings.source)
        self.output1 = tk.StringVar(value=self.settings.output1)
        self.output2 = tk.StringVar(value=self.settings.output2)
        self.status = tk.StringVar(value="Stopped")
        self.backend = Backend(self.events)
        self._build_window()
        self.tray = CheckedTrayIcon(
            "OS2L Splitter", make_icon(), "OS2L Splitter",
            menu=pystray.Menu(
                pystray.MenuItem("Open", lambda _icon, _item: self.events.put(("open", "")), default=True),
                pystray.MenuItem("Exit", lambda _icon, _item: self.events.put(("exit", ""))),
            ),
            events=self.events,
        )
        self.tray.run_detached(setup=self._setup_tray)
        self.root.after(100, self._process_events)
        self.root.after(5000, self._check_tray)
        if self.settings.running:
            self._start(self.settings)

    def _build_window(self) -> None:
        self.root.title("OS2L Splitter")
        self.root.geometry("620x520")
        self.root.minsize(500, 440)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        frame = ttk.Frame(self.root, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(8, weight=1)

        ttk.Label(frame, text="OS2L Splitter", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )
        ttk.Checkbutton(frame, text="Automatic source detection", variable=self.auto,
                        command=self._toggle_auto).grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, text="Source listen address").grid(row=2, column=0, sticky="w", pady=5)
        self.source_entry = ttk.Entry(frame, textvariable=self.source)
        self.source_entry.grid(row=2, column=1, sticky="ew", padx=(12, 0), pady=5)
        ttk.Label(frame, text="VirtualDJ connects to this address in manual mode (host:port).",
                  wraplength=560).grid(row=3, column=0, columnspan=2, sticky="w")
        for row, label, variable in ((4, "Output 1", self.output1), (5, "Output 2", self.output2)):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5)
        ttk.Label(frame, text="Outputs are receiver addresses (host:port); leave one blank if unused.",
                  wraplength=560).grid(row=6, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, text="Automatic mode listens on the local network without authentication. "
                  "Use a trusted network.", wraplength=560).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(10, 5)
        )
        self.log = tk.Text(frame, height=8, wrap="word", state="disabled", font=("Consolas", 9))
        self.log.grid(row=8, column=0, columnspan=2, sticky="nsew", pady=5)
        ttk.Label(frame, textvariable=self.status).grid(row=9, column=0, columnspan=2, sticky="w", pady=4)
        buttons = ttk.Frame(frame)
        buttons.grid(row=10, column=0, columnspan=2, sticky="e")
        self.apply_button = ttk.Button(buttons, text="Start / Apply", command=self.apply)
        self.apply_button.pack(side="left", padx=4)
        self.stop_button = ttk.Button(buttons, text="Stop", command=self.stop)
        self.stop_button.pack(side="left", padx=4)
        self.exit_button = ttk.Button(buttons, text="Exit", command=self.exit)
        self.exit_button.pack(side="left", padx=4)
        self._toggle_auto()

    def _toggle_auto(self) -> None:
        self.source_entry.configure(state="disabled" if self.auto.get() else "normal")

    def _setup_tray(self, icon) -> None:
        try:
            icon.visible = True
        except OSError as exc:
            self.events.put(("tray_error", str(exc)))
        else:
            self.events.put(("tray_ready", ""))

    def _check_tray(self) -> None:
        if not self.tray_ready and not self.exiting:
            self._append_log("Tray icon is not available yet. The window will remain open.")

    def _append_log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 200:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _process_events(self) -> None:
        while not self.events.empty():
            kind, text = self.events.get_nowait()
            if kind == "tray_ready":
                self.tray_ready = True
            elif kind == "tray_error":
                self.tray_ready = False
                self.show()
                self._append_log(f"Tray error: {text}")
                messagebox.showerror("OS2L Splitter tray", text, parent=self.root)
            elif kind == "open":
                self.show()
            elif kind == "exit":
                self.exit()
            elif kind == "error":
                self.status.set("Error - see activity")
                self._append_log(text)
            elif kind == "log":
                self._append_log(text)
                if text.startswith("Listening for VirtualDJ"):
                    self.status.set("Sender connected" if self.sender_connected else "Running - waiting for VirtualDJ")
                elif text.startswith("Sender connected:"):
                    self.sender_connected = True
                    self.status.set("Sender connected")
                elif text == "Sender disconnected.":
                    self.sender_connected = False
                    self.status.set("Running - waiting for VirtualDJ")
                elif text == "Splitter stopped.":
                    self.status.set("Stopped")
        if not self.exiting:
            self.root.after(100, self._process_events)

    def _start(self, settings: Settings) -> None:
        self.status.set("Starting...")
        self.backend.change(settings)

    def apply(self) -> None:
        settings = Settings(
            auto=self.auto.get(), source=self.source.get().strip(),
            output1=self.output1.get().strip(), output2=self.output2.get().strip(), running=True,
        )
        try:
            settings.endpoints()
            save_settings(self.settings_path, settings)
        except (ValueError, OSError) as exc:
            messagebox.showerror("OS2L Splitter", str(exc), parent=self.root)
            return
        self.settings = settings
        self._start(settings)

    def stop(self) -> None:
        self.backend.change(None)
        self.settings = replace(self.settings, running=False)
        try:
            save_settings(self.settings_path, self.settings)
        except OSError as exc:
            messagebox.showerror(
                "OS2L Splitter settings", f"Stopped, but could not save settings: {exc}", parent=self.root
            )

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()

    def hide(self) -> None:
        if self.tray_ready:
            self.root.withdraw()
        else:
            messagebox.showwarning(
                "OS2L Splitter tray", "The tray icon is not available; the window will remain open.",
                parent=self.root,
            )

    def exit(self) -> None:
        if self.exiting:
            return
        self.exiting = True
        self.status.set("Stopping...")
        self.apply_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self.exit_button.configure(state="disabled")
        future = self.backend.change(None)
        self._finish_exit(future)

    def _finish_exit(self, future: Future[None]) -> None:
        if not future.done():
            self.root.after(100, self._finish_exit, future)
            return
        error = future.exception()
        if error is not None:
            messagebox.showerror("OS2L Splitter", f"Shutdown error: {error}", parent=self.root)
        self.backend.close()
        self.tray.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    settings_path = Path(os.environ["LOCALAPPDATA"]) / "OS2L Splitter" / "settings.json"
    App(root, settings_path)
    root.mainloop()


if __name__ == "__main__":
    main()
