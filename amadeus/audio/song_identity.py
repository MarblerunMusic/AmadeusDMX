"""Song IDs recorded in the local catalogue and embedded in supported audio files."""

from __future__ import annotations

import ctypes
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from amadeus import paths
from amadeus.audio import edits

VERSION = 1
CATALOG = paths.CONFIG / "song-identities.sqlite3"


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
            try:
                parsed = uuid.UUID(existing)
            except ValueError as error:
                raise ValueError("Invalid Amadeus song ID in the audio file.") from error
            if parsed.version != 4 or parsed.hex != existing:
                raise ValueError("Invalid Amadeus song ID in the audio file.")
            return existing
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
