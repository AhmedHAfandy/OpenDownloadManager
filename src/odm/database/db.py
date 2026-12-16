"""SQLite persistence. One corrupted row must never take the whole list down."""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timezone

from odm.core.models import Status, Task

log = logging.getLogger("odm.db")

MIGRATIONS = [
    # version 1
    """
    CREATE TABLE downloads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT NOT NULL,
        filename TEXT NOT NULL DEFAULT '',
        requested_name TEXT NOT NULL DEFAULT '',
        directory TEXT NOT NULL DEFAULT '',
        file_path TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        total_bytes INTEGER NOT NULL DEFAULT 0,
        completed_bytes INTEGER NOT NULL DEFAULT 0,
        speed INTEGER NOT NULL DEFAULT 0,
        connections INTEGER NOT NULL DEFAULT 0,
        max_connections INTEGER NOT NULL DEFAULT 8,
        speed_limit INTEGER NOT NULL DEFAULT 0,
        gid TEXT,
        category TEXT NOT NULL DEFAULT 'other',
        error_code INTEGER NOT NULL DEFAULT 0,
        error_message TEXT NOT NULL DEFAULT '',
        added_at TEXT NOT NULL,
        completed_at TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX idx_downloads_status ON downloads(status);
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE error_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        operation TEXT NOT NULL,
        error_type TEXT NOT NULL,
        code INTEGER NOT NULL DEFAULT 0,
        message TEXT NOT NULL
    );
    """,
]
SCHEMA_VERSION = len(MIGRATIONS)

COLUMNS = (
    "url filename requested_name directory file_path status total_bytes completed_bytes speed "
    "connections max_connections speed_limit gid category error_code error_message added_at completed_at"
).split()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self._migrate()

    # -- schema -------------------------------------------------------------
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        current = self.schema_version()
        if current > SCHEMA_VERSION:
            raise RuntimeError(f"Database schema {current} is newer than this program supports ({SCHEMA_VERSION}).")
        for version in range(current, SCHEMA_VERSION):
            with self.conn:  # one transaction per migration
                self.conn.executescript("BEGIN;" + MIGRATIONS[version] + f"PRAGMA user_version={version + 1};COMMIT;")

    def integrity_check(self) -> bool:
        with self._lock:
            return self.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # -- rows <-> Task --------------------------------------------------------
    @staticmethod
    def _to_task(row: sqlite3.Row) -> Task:
        data = {k: row[k] for k in row.keys()}
        data["status"] = Status(data["status"])  # ValueError on a corrupt row
        return Task(**data)

    @staticmethod
    def _clean(fields: dict) -> dict:
        out = {}
        for k, v in fields.items():
            if k not in COLUMNS:
                raise KeyError(f"unknown column {k!r}")
            out[k] = v.value if isinstance(v, Status) else v
        return out

    # -- downloads ------------------------------------------------------------
    def insert_task(self, **fields) -> Task:
        fields.setdefault("status", Status.QUEUED)
        fields.setdefault("added_at", now_iso())
        fields = self._clean(fields)
        cols = ",".join(fields)
        marks = ",".join("?" * len(fields))
        with self._lock, self.conn:
            cur = self.conn.execute(f"INSERT INTO downloads ({cols}) VALUES ({marks})", list(fields.values()))
            task_id = cur.lastrowid
        return self.get_task(task_id)

    def get_task(self, task_id: int) -> Task | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM downloads WHERE id=?", (task_id,)).fetchone()
        return self._to_task(row) if row else None

    def list_tasks(self, statuses=None) -> list[Task]:
        sql, args = "SELECT * FROM downloads", []
        if statuses:
            sql += " WHERE status IN (%s)" % ",".join("?" * len(statuses))
            args = [s.value if isinstance(s, Status) else s for s in statuses]
        sql += " ORDER BY id"
        with self._lock:
            rows = self.conn.execute(sql, args).fetchall()
        tasks = []
        for row in rows:
            try:
                tasks.append(self._to_task(row))
            except Exception as exc:  # corrupt single row: skip it, keep the rest
                log.error("skipping unreadable download row id=%s: %s", row["id"], exc)
        return tasks

    def update_task(self, task_id: int, **fields) -> None:
        self.update_many([(task_id, fields)])

    def update_many(self, updates: list[tuple[int, dict]]) -> None:
        with self._lock, self.conn:
            for task_id, fields in updates:
                fields = self._clean(fields)
                if not fields:
                    continue
                sets = ",".join(f"{k}=?" for k in fields)
                self.conn.execute(f"UPDATE downloads SET {sets} WHERE id=?", [*fields.values(), task_id])

    def delete_task(self, task_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM downloads WHERE id=?", (task_id,))

    def rewrite_paths(self, fn, setting: tuple[str, str] | None = None) -> int:
        """Apply fn(path)->new_path|None to directory and file_path of every row, plus an optional setting,
        in ONE transaction: an exception anywhere rolls everything back. Returns the number of rows changed."""
        changed = 0
        with self._lock, self.conn:
            for row in self.conn.execute("SELECT id, directory, file_path FROM downloads").fetchall():
                new_dir, new_file = fn(row["directory"]), fn(row["file_path"])
                if new_dir is None and new_file is None:
                    continue
                self.conn.execute("UPDATE downloads SET directory=?, file_path=? WHERE id=?",
                                  (row["directory"] if new_dir is None else new_dir,
                                   row["file_path"] if new_file is None else new_file, row["id"]))
                changed += 1
            if setting:
                self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", setting)
        return changed

    # -- settings -------------------------------------------------------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self.conn:
            self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # -- error log ------------------------------------------------------------
    def log_error(self, operation: str, error_type: str, code: int, message: str) -> None:
        with self._lock, self.conn:
            self.conn.execute("INSERT INTO error_log(ts,operation,error_type,code,message) VALUES(?,?,?,?,?)",
                              (now_iso(), operation, error_type, code, message[:500]))
            # keep the log bounded
            self.conn.execute("DELETE FROM error_log WHERE id <= (SELECT MAX(id) FROM error_log) - 1000")

    def recent_errors(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM error_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
