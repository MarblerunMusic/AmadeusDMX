"""Song IDs recorded in the local catalogue and embedded in supported audio files."""

from __future__ import annotations

import atexit
import ctypes
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits

VERSION = 1
CATALOG = paths.CONFIG / "song-identities.sqlite3"
log = logging.getLogger(__name__)
_reader: subprocess.Popen[str] | None = None
_reader_lock = threading.Lock()


def _tagger() -> Path:
    given = os.environ.get("AMADEUS_TAGGER")
    exe = (Path(given) if given else
           paths.ROOT / "windows" / "AmadeusTags" / "bin" / "Debug" / "net10.0" / "AmadeusTags.exe")
    if not exe.is_file():
        raise FileNotFoundError("Song tagging is unavailable: the Amadeus tag helper is missing.")
    return exe


def _run_tagger(*args: str) -> str:
    result = subprocess.run(
        [str(_tagger()), *args], capture_output=True, text=True, encoding="utf-8",
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    if result.returncode:
        raise ValueError(f"Could not tag song: {result.stderr.strip() or 'tag helper failed'}")
    return result.stdout.strip()


def _validate_id(value: str) -> str:
    try:
        parsed = uuid.UUID(value)
    except ValueError as error:
        raise ValueError("Invalid Amadeus song ID in the audio file.") from error
    if parsed.version != 4 or parsed.hex != value:
        raise ValueError("Invalid Amadeus song ID in the audio file.")
    return value


@lru_cache(maxsize=1024)
def _read_embedded(path: Path, content: str) -> str | None:
    result = _probe(path)
    if result["status"] == "unsupported":
        log.warning("Cannot read song tags for %s: %s", path, result["error"])
        identity = None
    elif result["status"] == "error":
        raise ValueError(f"Could not read song ID: {result['error']}")
    else:
        value = result["id"]
        identity = _validate_id(value) if value is not None else None
    if edits._identity(path)[0] != content:
        raise ValueError(f"Song changed while reading its ID: {path}")
    return identity


def _close_reader() -> None:
    global _reader
    with _reader_lock:
        if _reader is None:
            return
        reader, _reader = _reader, None
        assert reader.stdin is not None and reader.stdout is not None
        reader.stdin.close()
        try:
            reader.wait(timeout=3)
        except subprocess.TimeoutExpired:
            reader.kill()
            reader.wait()
        reader.stdout.close()


atexit.register(_close_reader)


def _probe(path: Path) -> dict:
    global _reader
    with _reader_lock:
        if _reader is not None and _reader.poll() is not None:
            log.warning("The song tag reader stopped unexpectedly; starting it again.")
            assert _reader.stdin is not None and _reader.stdout is not None
            _reader.stdin.close()
            _reader.stdout.close()
            _reader = None
        if _reader is None:
            _reader = subprocess.Popen(
                [str(_tagger()), "probe-stream"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=0x08000000,
            )
        assert _reader.stdin is not None and _reader.stdout is not None
        _reader.stdin.write(json.dumps(str(path), ensure_ascii=True) + "\n")
        _reader.stdin.flush()
        line = _reader.stdout.readline()
        if not line:
            raise OSError("The song tag reader stopped unexpectedly.")
        try:
            result = json.loads(line)
        except json.JSONDecodeError as error:
            raise OSError("The song tag reader returned an invalid response.") from error
        if (
            not isinstance(result, dict)
            or result.get("status") not in ("ok", "unsupported", "error")
            or result["status"] == "ok"
            and (set(result) != {"status", "id"} or result["id"] is not None and not isinstance(result["id"], str))
            or result["status"] != "ok"
            and (set(result) != {"status", "error"} or not isinstance(result["error"], str))
        ):
            raise OSError("The song tag reader returned an invalid response.")
        return result


def embedded_id(path: Path, content: str) -> str | None:
    """Read the embedded ID on Windows, keeping file bytes as the revision token."""
    if sys.platform != "win32":
        return None
    return _read_embedded(path, content)


def tag_for_preparation(path: str | Path) -> str | None:
    """Embed a song ID before creating caches. The original is replaced only after staging succeeds."""
    if sys.platform != "win32":  # Windows is the first supported app
        return register(path)
    source = Path(path).absolute()
    if source.is_symlink() or source.stat().st_nlink != 1:
        raise ValueError("Song tagging cannot safely modify a linked file.")
    location = edits._location(source.resolve(strict=True))
    with paths_guard(location), _protect_source(source):
        if source.is_symlink() or source.stat().st_nlink != 1:
            raise ValueError("Song tagging cannot safely modify a linked file.")
        track = edits.identify(source)
        existing = _run_tagger("read", str(source))
        if existing:
            return _validate_id(existing)
        song_id = register(source)
        handle, temporary = tempfile.mkstemp(prefix=".amadeus-", suffix=source.suffix, dir=source.parent)
        os.close(handle)
        staged = Path(temporary)
        backup = source.with_name(f".amadeus-{uuid.uuid4().hex}.backup")
        try:
            shutil.copy2(source, staged)
            _run_tagger("write", str(staged), song_id)
            if _run_tagger("read", str(staged)) != song_id:
                raise ValueError("The song ID could not be verified.")
            if edits.identify(source) != track:
                raise ValueError("Song changed while the ID was being added.")
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
            replace.restype = ctypes.c_int
            if not replace(str(source), str(staged), str(backup), 0, None, None):
                raise ctypes.WinError(ctypes.get_last_error())
            if edits.identify(backup).content != track.content:
                raise ValueError(f"Song changed during tagging; the previous file is preserved at {backup}")
            backup.unlink()
        finally:
            staged.unlink(missing_ok=True)
        return song_id


def paths_guard(location: str):
    from amadeus import system

    return system.file_guard(paths.CONFIG / "song-identity-locks" / f"{location}.guard")


@contextmanager
def _protect_source(source: Path):
    """Block in-place writes while allowing an atomic replacement."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                          ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    open_file.restype = ctypes.c_void_p
    handle = open_file(str(source), 0x80000000, 0x1 | 0x4, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)


def register(path: str | Path, *, catalog: Path | None = None) -> str:
    """Remember this file's current bytes and location, returning its persistent ID."""
    track = edits.identify(path)
    target = CATALOG if catalog is None else Path(catalog)
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(target, timeout=30)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone():
                raise ValueError(f"Unrecognized song identity catalogue: {target}")
            db.execute("CREATE TABLE songs (id TEXT PRIMARY KEY, content TEXT NOT NULL UNIQUE)")
            db.execute(
                "CREATE TABLE locations (location TEXT PRIMARY KEY, path TEXT NOT NULL, "
                "song_id TEXT NOT NULL REFERENCES songs(id))"
            )
            db.execute(f"PRAGMA user_version = {VERSION}")
        elif version != VERSION:
            raise ValueError(f"Unsupported song identity catalogue version {version}: {target}")

        row = db.execute("SELECT id FROM songs WHERE content = ?", (track.content,)).fetchone()
        if row is None:
            song_id = uuid.uuid4().hex
            db.execute("INSERT INTO songs (id, content) VALUES (?, ?)", (song_id, track.content))
        else:
            song_id = row[0]
            try:
                valid_id = uuid.UUID(song_id)
            except (TypeError, ValueError, AttributeError) as error:
                raise ValueError(f"Invalid song ID in catalogue: {target}") from error
            if valid_id.version != 4 or valid_id.hex != song_id:
                raise ValueError(f"Invalid song ID in catalogue: {target}")
        db.execute(
            "INSERT INTO locations (location, path, song_id) VALUES (?, ?, ?) "
            "ON CONFLICT(location) DO UPDATE SET path = excluded.path, song_id = excluded.song_id",
            (track.location, str(track.path), song_id),
        )
        if edits.identify(track.path) != track:
            raise ValueError(f"Song changed since it was opened: {track.path}")
    return song_id
