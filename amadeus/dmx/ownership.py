"""A process-wide physical output lease, also enforced between processes."""

from __future__ import annotations

import os
from pathlib import Path

LOCK_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "Amadeus DMX" / "dmx-owner.lock"


class OutputLock:
    def __init__(self):
        path = LOCK_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                if path.stat().st_size == 0:
                    self.file.write(b"\0")
                    self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.file.close()
            raise RuntimeError("DMX output is already owned by another sender. Stop that output first.") from error

    def close(self):
        if self.file.closed:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_UN)
        finally:
            self.file.close()
