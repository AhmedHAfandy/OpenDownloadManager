"""Portable mode: keep the stored paths valid when the folder is moved or copied elsewhere.

The database stores absolute paths. On start, if the portable root differs from the one recorded last time:
  1. a verified backup of the database is made,
  2. every path INSIDE the old root is rewritten to the new root, in ONE transaction (all or nothing),
  3. paths OUTSIDE the old root are never touched, and no file is ever moved or deleted.
"""
from __future__ import annotations

import ntpath
import os
import posixpath
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from odm.database.db import Database

SETTING = "portable_root"


class PortableMoveError(Exception):
    """The move could not be handled safely; nothing was modified."""


@dataclass
class PrepareResult:
    first_run: bool = False
    moved: bool = False
    rewritten: int = 0
    backup: str = ""
    external_dirs: list[str] = field(default_factory=list)


def _flavour(path: str):
    """Paths recorded on Windows look like C:\\x or contain backslashes; others are POSIX."""
    return ntpath if ("\\" in path or re.match(r"^[A-Za-z]:", path)) else posixpath


def same_root(a: str, b: str) -> bool:
    fa, fb = _flavour(a), _flavour(b)
    return fa is fb and fa.normcase(fa.normpath(a)) == fb.normcase(fb.normpath(b))


def map_path(path: str, old_root: str, new_root: str) -> str | None:
    """New location of `path` if it is inside `old_root`; None if it is outside (left unchanged)."""
    if not path:
        return None
    mod = _flavour(old_root)
    p, o = mod.normpath(path), mod.normpath(old_root)
    pn, on = mod.normcase(p), mod.normcase(o)
    if pn == on:
        return new_root
    prefix = on if on.endswith(mod.sep) else on + mod.sep
    if not pn.startswith(prefix):
        return None
    rest = p[len(prefix):]          # same length as in the normalised form; keeps the original letter case
    parts = [x for x in re.split(r"[\\/]+", rest) if x]
    return os.path.join(new_root, *parts)


def backup_database(db: Database, dest_dir: str) -> str:
    """Consistent copy (SQLite backup API, safe with WAL), verified before it is trusted."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest, n = os.path.join(dest_dir, f"odm-before-move-{stamp}.db"), 0
    try:
        os.makedirs(dest_dir, exist_ok=True)
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(dest_dir, f"odm-before-move-{stamp}-{n}.db")
        with db._lock:
            target = sqlite3.connect(dest)
            try:
                db.conn.backup(target)
            finally:
                target.close()
            expected = db.conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
        check = sqlite3.connect(Path(dest).as_uri() + "?mode=ro", uri=True)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            rows = check.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
        finally:
            check.close()
    except (sqlite3.Error, OSError) as exc:
        raise PortableMoveError(f"Could not create a safe backup of the database ({exc}). "
                                "The saved paths were NOT changed.") from exc
    if not ok or rows != expected:
        raise PortableMoveError("The database backup failed verification. The saved paths were NOT changed.")
    return dest


def prepare(db: Database, layout) -> PrepareResult:
    current = layout.root
    previous = db.get_setting(SETTING)
    if previous is None:
        db.set_setting(SETTING, current)
        return PrepareResult(first_run=True)
    if same_root(previous, current):
        return PrepareResult()
    backup = backup_database(db, os.path.join(layout.data_dir, "backups"))
    try:
        rewritten = db.rewrite_paths(lambda p: map_path(p, previous, current), setting=(SETTING, current))
    except Exception as exc:     # the transaction was rolled back by the database layer
        raise PortableMoveError(f"Updating the saved paths failed and was rolled back ({exc}). "
                                f"Your backup is at: {backup}") from exc
    external = sorted({t.directory for t in db.list_tasks()
                       if t.directory and map_path(t.directory, current, current) is None})
    return PrepareResult(moved=True, rewritten=rewritten, backup=backup, external_dirs=external)
