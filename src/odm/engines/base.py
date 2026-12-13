"""Engine-neutral interface. The UI and the manager only ever see this."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class EngineError(Exception):
    pass


class EngineUnavailable(EngineError):
    """The engine process is not running / not reachable."""


@dataclass
class EngineItem:
    gid: str
    state: str          # active | waiting | paused | complete | error | removed
    total: int = 0
    completed: int = 0
    speed: int = 0
    connections: int = 0
    error_code: int = 0
    error_message: str = ""
    path: str = ""


class DownloadEngine(ABC):
    @abstractmethod
    def start(self) -> None: ...
    @abstractmethod
    def stop(self) -> None: ...
    @abstractmethod
    def is_alive(self) -> bool: ...
    @abstractmethod
    def version(self) -> str: ...
    @abstractmethod
    def add(self, url: str, directory: str, out: str = "", connections: int = 8,
            speed_limit: int = 0, paused: bool = False) -> str: ...
    @abstractmethod
    def pause(self, gid: str) -> None: ...
    @abstractmethod
    def resume(self, gid: str) -> None: ...
    @abstractmethod
    def remove(self, gid: str) -> None: ...
    @abstractmethod
    def forget(self, gid: str) -> None: ...
    @abstractmethod
    def snapshot(self) -> list[EngineItem]: ...
