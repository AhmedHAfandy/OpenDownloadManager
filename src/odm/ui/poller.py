"""Background thread that syncs the manager with the engine, so the UI never blocks on it."""
from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

log = logging.getLogger("odm.poller")


class Poller(QThread):
    synced = Signal()
    failed = Signal(str)

    def __init__(self, manager, interval_ms: int = 1000):
        super().__init__()
        self.manager = manager
        self.interval_ms = interval_ms

    def run(self) -> None:
        while not self.isInterruptionRequested():
            try:
                self.manager.sync()
                self.synced.emit()
            except Exception as exc:  # keep polling; report to the UI
                log.exception("sync failed")
                self.failed.emit(str(exc))
            waited = 0
            while waited < self.interval_ms and not self.isInterruptionRequested():
                self.msleep(50)
                waited += 50

    def stop(self) -> None:
        self.requestInterruption()
        self.wait(5000)
