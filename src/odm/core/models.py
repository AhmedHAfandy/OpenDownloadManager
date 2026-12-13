"""Core data model shared by every layer (no Qt, no aria2 specifics here)."""
from __future__ import annotations

import enum
from dataclasses import dataclass


class Status(str, enum.Enum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"  # shown as "Trash" in the UI; the record is kept


# States in which the engine is expected to hold the download.
LIVE_STATES = (Status.QUEUED, Status.DOWNLOADING, Status.PAUSED)


@dataclass
class Task:
    id: int
    url: str
    filename: str = ""          # display name (guessed first, confirmed from the engine later)
    requested_name: str = ""    # name chosen by the user, "" = let the server decide
    directory: str = ""
    file_path: str = ""         # ONLY set once the engine has really written bytes to it
    status: Status = Status.QUEUED
    total_bytes: int = 0
    completed_bytes: int = 0
    speed: int = 0
    connections: int = 0
    max_connections: int = 8
    speed_limit: int = 0        # bytes/s, 0 = unlimited
    gid: str | None = None      # engine handle; changes after an engine restart
    category: str = "other"
    error_code: int = 0
    error_message: str = ""
    added_at: str = ""
    completed_at: str = ""

    @property
    def progress(self) -> float:
        if self.total_bytes <= 0:
            return 100.0 if self.status is Status.COMPLETED else 0.0
        return min(100.0, self.completed_bytes * 100.0 / self.total_bytes)

    @property
    def eta_seconds(self) -> int | None:
        if self.status is not Status.DOWNLOADING or self.speed <= 0 or self.total_bytes <= 0:
            return None
        return max(0, (self.total_bytes - self.completed_bytes) // self.speed)
