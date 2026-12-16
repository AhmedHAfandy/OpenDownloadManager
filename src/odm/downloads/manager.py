"""DownloadManager: the only place that combines the database and the engine.

The UI talks to this class; this class talks to a DownloadEngine. Everything is
guarded by one re-entrant lock so the UI thread and the poller thread can share it.
"""
from __future__ import annotations

import logging
import os
import threading

from odm.core.categories import categorize
from odm.core.errors import friendly_error
from odm.core.models import LIVE_STATES, Status, Task
from odm.database.db import Database, now_iso
from odm.engines.base import DownloadEngine, EngineError, EngineItem, EngineUnavailable
from odm.security.paths import (check_directory, ensure_within, fit_name, guess_filename, normalize_engine_path,
                                remove_with_retry, sanitize_filename)
from odm.security.urlcheck import redact_url, validate_url

log = logging.getLogger("odm.manager")


class InvalidUrlError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class FolderUnavailableError(OSError):
    pass


class DuplicateUrlError(Exception):
    def __init__(self, existing: Task):
        super().__init__("This link is already in the list.")
        self.existing = existing


class DownloadManager:
    def __init__(self, db: Database, engine: DownloadEngine, default_dir: str, require_existing_dirs: bool = False):
        # Portable mode sets require_existing_dirs: a restored download whose saved folder is missing or
        # unwritable (e.g. an external drive) fails with a clear message instead of the engine silently
        # re-creating that folder somewhere else. Installed mode keeps its previous behaviour.
        self.require_existing_dirs = require_existing_dirs
        self.db = db
        self.engine = engine
        self.default_dir = default_dir
        self.lock = threading.RLock()

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        with self.lock:
            self.engine.start()
            self.restore()

    def shutdown(self) -> None:
        with self.lock:
            try:
                self.sync()  # persist the last known progress
            except Exception:
                pass
            self.engine.stop()

    def restore(self) -> None:
        """Re-submit every unfinished download to the (new) engine process."""
        for task in self.db.list_tasks(LIVE_STATES):
            try:
                self._submit(task, paused=(task.status is Status.PAUSED), resuming=True)
            except Exception as exc:
                self._fail(task, 0, f"Could not restore the download: {exc}", "restore")

    # -- helpers ---------------------------------------------------------------
    def _log_error(self, operation: str, exc_or_text, code: int = 0) -> None:
        text = str(exc_or_text)
        self.db.log_error(operation, type(exc_or_text).__name__ if isinstance(exc_or_text, Exception) else "Error",
                          code, text)
        log.error("%s: %s", operation, text)

    def _fail(self, task: Task, code: int, message: str, operation: str) -> None:
        self.db.update_task(task.id, status=Status.FAILED, error_code=code, error_message=message,
                            speed=0, connections=0, gid=None)
        self._log_error(operation, f"{redact_url(task.url)}: {message}", code)

    def _submit(self, task: Task, *, paused: bool, resuming: bool) -> None:
        out = ""
        directory = task.directory
        if resuming and self.require_existing_dirs:
            target = os.path.dirname(task.file_path) if task.file_path else task.directory
            if not (os.path.isdir(target) and os.access(target, os.W_OK)):
                raise FolderUnavailableError(f"The saved folder is not accessible: {target}. If it is on another "
                                             "drive or computer, reconnect it, or cancel this download.")
        if resuming and task.file_path:
            # We KNOW this is our own partial file (bytes were written to it earlier).
            partial = task.file_path
            if os.path.exists(partial) and not os.path.exists(partial + ".aria2"):
                # Partial data without aria2's control file cannot be trusted (a multi-connection
                # download leaves holes). Start that file again instead of risking corruption.
                if not remove_with_retry(partial):
                    raise OSError("the old partial file is locked by another program")
                self.db.update_task(task.id, completed_bytes=0, file_path="")
                log.warning("partial file without control file discarded: %s", os.path.basename(partial))
            out = os.path.basename(partial)
            directory = os.path.dirname(partial)
        elif task.requested_name:
            out = task.requested_name
        gid = self.engine.add(task.url, directory, out=out, connections=task.max_connections,
                              speed_limit=task.speed_limit, paused=paused)
        self.db.update_task(task.id, gid=gid)

    # -- adding ----------------------------------------------------------------
    def add_url(self, url: str, directory: str | None = None, filename: str = "", *,
                connections: int = 8, speed_limit: int = 0, start_now: bool = True,
                duplicate: str = "error") -> Task:
        """duplicate: 'error' (raise DuplicateUrlError) | 'skip' (return existing) | 'redownload'."""
        url = url.strip()
        check = validate_url(url)
        if not check.ok:
            raise InvalidUrlError(check.code, check.message)
        with self.lock:
            existing = next((t for t in self.db.list_tasks() if t.url == url and t.status is not Status.CANCELED), None)
            if existing and duplicate == "error":
                raise DuplicateUrlError(existing)
            if existing and duplicate == "skip":
                return existing
            directory = os.path.abspath(directory or self.default_dir)
            check_directory(directory)
            requested = fit_name(directory, sanitize_filename(filename, directory=directory)) if filename.strip() else ""
            display = requested or guess_filename(url)
            task = self.db.insert_task(
                url=url, filename=display, requested_name=requested, directory=directory,
                status=Status.QUEUED if start_now else Status.PAUSED, category=categorize(display),
                max_connections=max(1, min(int(connections), 16)), speed_limit=max(0, int(speed_limit)))
            try:
                self._submit(task, paused=not start_now, resuming=False)
            except (EngineError, EngineUnavailable) as exc:
                self._fail(task, 0, f"The download engine rejected the link: {exc}", "add")
            return self.db.get_task(task.id)

    # -- user actions ------------------------------------------------------------
    def pause(self, task_id: int) -> None:
        with self.lock:
            task = self.db.get_task(task_id)
            if task and task.status in (Status.QUEUED, Status.DOWNLOADING) and task.gid:
                self.engine.pause(task.gid)
                self.db.update_task(task_id, status=Status.PAUSED, speed=0, connections=0)

    def resume(self, task_id: int) -> None:
        with self.lock:
            task = self.db.get_task(task_id)
            if task and task.status is Status.PAUSED:
                if task.gid:
                    self.engine.resume(task.gid)
                else:
                    self._submit(task, paused=False, resuming=True)
                self.db.update_task(task_id, status=Status.QUEUED)

    def pause_all(self) -> None:
        for t in self.db.list_tasks((Status.QUEUED, Status.DOWNLOADING)):
            self.pause(t.id)

    def resume_all(self) -> None:
        for t in self.db.list_tasks((Status.PAUSED,)):
            self.resume(t.id)

    def cancel(self, task_id: int, delete_partial: bool = True) -> None:
        with self.lock:
            task = self.db.get_task(task_id)
            if not task or task.status in (Status.COMPLETED, Status.CANCELED):
                return
            if task.gid:
                self.engine.remove(task.gid)
            if delete_partial and task.file_path:
                self._delete_partial(task)
            self.db.update_task(task_id, status=Status.CANCELED, gid=None, speed=0, connections=0)

    def _delete_partial(self, task: Task) -> None:
        try:
            base = ensure_within(task.directory, task.file_path) if task.directory else task.file_path
        except ValueError:
            return
        for p in (base, base + ".aria2"):
            if not remove_with_retry(p):
                self._log_error("cancel", f"could not delete partial file (locked): {os.path.basename(p)}")

    def retry(self, task_id: int) -> None:
        with self.lock:
            task = self.db.get_task(task_id)
            if task and task.status in (Status.FAILED, Status.CANCELED):
                self.db.update_task(task_id, status=Status.QUEUED, error_code=0, error_message="",
                                    completed_bytes=0 if task.status is Status.CANCELED else task.completed_bytes)
                self._submit(self.db.get_task(task_id), paused=False, resuming=True)

    def remove_record(self, task_id: int) -> None:
        """Delete the list entry only. Downloaded files are NEVER touched here."""
        with self.lock:
            task = self.db.get_task(task_id)
            if task is None:
                return
            if task.status in LIVE_STATES:
                raise ValueError("Cancel the download before removing it from the list.")
            self.db.delete_task(task_id)

    # -- queries -------------------------------------------------------------------
    def list_tasks(self) -> list[Task]:
        return self.db.list_tasks()

    def get(self, task_id: int) -> Task | None:
        return self.db.get_task(task_id)

    def stats(self) -> dict:
        tasks = self.db.list_tasks()
        count = lambda *s: sum(1 for t in tasks if t.status in s)
        return {
            "total": len(tasks),
            "downloading": count(Status.DOWNLOADING),
            "queued": count(Status.QUEUED),
            "completed": count(Status.COMPLETED),
            "paused": count(Status.PAUSED),
            "failed": count(Status.FAILED),
            "speed": sum(t.speed for t in tasks if t.status is Status.DOWNLOADING),
            "downloaded_bytes": sum(t.completed_bytes for t in tasks),
        }

    # -- synchronisation with the engine --------------------------------------------
    def sync(self) -> None:
        """Pull engine state into the database. Also repairs a crashed engine."""
        with self.lock:
            if not self.engine.is_alive():
                self._recover()
            try:
                items = {i.gid: i for i in self.engine.snapshot()}
            except EngineUnavailable:
                self._recover()
                items = {i.gid: i for i in self.engine.snapshot()}
            updates: list[tuple[int, dict]] = []
            finished: list[str] = []
            for task in self.db.list_tasks(LIVE_STATES):
                item = items.get(task.gid) if task.gid else None
                if item is None:
                    # never submitted, or the engine lost it: submit it again
                    try:
                        self._submit(task, paused=(task.status is Status.PAUSED), resuming=True)
                    except Exception as exc:
                        self._fail(task, 0, f"Could not (re)start the download: {exc}", "sync")
                    continue
                fields = self._apply(task, item)
                if fields:
                    updates.append((task.id, fields))
                if item.state in ("complete", "error", "removed"):
                    finished.append(item.gid)
            if updates:
                self.db.update_many(updates)
            for gid in finished:
                self.engine.forget(gid)

    def _apply(self, task: Task, item: EngineItem) -> dict:
        f: dict = {"total_bytes": item.total, "completed_bytes": item.completed,
                   "speed": item.speed, "connections": item.connections}
        if item.path and (item.completed > 0 or item.state == "complete"):
            # bytes exist on disk at this path, so it is safely "ours"
            path = normalize_engine_path(item.path)   # aria2 on Windows may report mixed '\\' and '/'
            f["file_path"] = path
            f["filename"] = os.path.basename(path)
            f["directory"] = os.path.dirname(path) or task.directory
            f["category"] = categorize(f["filename"])
        state = item.state
        if state != "active":
            # aria2 keeps reporting the last measured speed for paused/waiting items
            f["speed"], f["connections"] = 0, 0
        if state == "active":
            f["status"] = Status.DOWNLOADING
        elif state == "waiting":
            f["status"] = Status.QUEUED
        elif state == "paused":
            f["status"] = Status.PAUSED
        elif state == "complete":
            f.update(status=Status.COMPLETED, speed=0, connections=0, completed_at=now_iso(),
                     completed_bytes=item.total or item.completed, error_code=0, error_message="")
        elif state == "error":
            msg = friendly_error(item.error_code, item.error_message)
            f.update(status=Status.FAILED, speed=0, connections=0, error_code=item.error_code,
                     error_message=msg, gid=None)
            extra = ""
            if item.error_code in (15, 16, 17, 18):
                name = task.requested_name or task.filename
                extra = (f" (name: {len(name)} chars/{len(name.encode('utf-8'))} bytes, "
                         f"folder: {len(task.directory)} chars)")
            self._log_error("download", f"{redact_url(task.url)}: {msg} [{item.error_message[:120]}]{extra}",
                            item.error_code)
        elif state == "removed":
            f.update(status=Status.CANCELED, speed=0, connections=0, gid=None)
        return f

    def _recover(self) -> None:
        log.warning("download engine is not running; restarting it")
        self._log_error("engine", "engine process stopped unexpectedly; restarting")
        self.engine.stop()
        self.engine.start()
        # handles from the dead process are meaningless now
        for task in self.db.list_tasks(LIVE_STATES):
            self.db.update_task(task.id, gid=None, speed=0, connections=0)
