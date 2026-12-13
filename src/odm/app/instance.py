"""Single-instance guard. Two ODM processes would each start aria2 and re-submit the same
downloads to the same files, so the second one must refuse to run."""
from __future__ import annotations

import os

from PySide6.QtCore import QLockFile


def acquire(data_dir: str) -> QLockFile | None:
    """Return a held lock, or None if another instance is running. Keep the object alive."""
    lock = QLockFile(os.path.join(data_dir, "odm.lock"))
    lock.setStaleLockTime(0)  # a lock left by a crashed process (dead PID) is reclaimed immediately
    return lock if lock.tryLock(200) else None
