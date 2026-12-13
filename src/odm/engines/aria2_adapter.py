"""aria2 behind the DownloadEngine interface.

Security notes:
* RPC listens on 127.0.0.1 only, with a random per-session secret.
* The secret is passed through a private config file (never on the command line,
  which other local processes could read) and the file is deleted on stop.
* aria2 is told to exit if this process dies (stop-with-process).
"""
from __future__ import annotations

import logging
import os
import secrets
import socket
import subprocess
import sys
import time

from odm.engines.aria2_rpc import Aria2Rpc, RpcError
from odm.engines.base import DownloadEngine, EngineError, EngineItem, EngineUnavailable

log = logging.getLogger("odm.aria2")

_KEYS = ["gid", "status", "totalLength", "completedLength", "downloadSpeed",
         "connections", "errorCode", "errorMessage", "files"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Aria2Adapter(DownloadEngine):
    def __init__(self, binary: str, data_dir: str, *, max_concurrent: int = 3, connections: int = 8,
                 max_tries: int = 5, retry_wait: int = 3, max_file_not_found: int = 3,
                 timeout: int = 30, connect_timeout: int = 15):
        self.binary = binary
        self.data_dir = data_dir
        self.opts = dict(max_concurrent=max_concurrent, connections=connections, max_tries=max_tries,
                         retry_wait=retry_wait, max_file_not_found=max_file_not_found,
                         timeout=timeout, connect_timeout=connect_timeout)
        self._proc: subprocess.Popen | None = None
        self._rpc: Aria2Rpc | None = None
        self._port = 0
        self._secret = ""
        self._version = ""
        self._conf = os.path.join(data_dir, "aria2.conf")
        os.makedirs(data_dir, exist_ok=True)

    # -- lifecycle -----------------------------------------------------------
    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    @property
    def port(self) -> int:
        return self._port

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.is_alive():
            return
        last: Exception | None = None
        for _ in range(3):  # a free port can be taken between probing and binding
            try:
                self._spawn()
                return
            except EngineUnavailable as exc:
                last = exc
        raise EngineUnavailable(f"could not start aria2: {last}")

    def _write_conf(self) -> None:
        o = self.opts
        lines = [
            "enable-rpc=true", "rpc-listen-all=false", f"rpc-listen-port={self._port}",
            f"rpc-secret={self._secret}", "rpc-allow-origin-all=false", "rpc-max-request-size=4M",
            f"stop-with-process={os.getpid()}",
            # continue=false is deliberate: with it, aria2 treats ANY same-named file as a partial download
            # and appends to it / skips it. Resuming works through aria2's own .aria2 control file instead.
            "continue=false", "auto-file-renaming=true", "allow-overwrite=false",
            "file-allocation=none",
            "disk-cache=0",          # write-through: a crash cannot leave 'completed' pieces unflushed
            "auto-save-interval=10",  # control file (.aria2) refreshed often so crashes lose little
            f"max-concurrent-downloads={o['max_concurrent']}",
            f"split={min(o['connections'], 16)}", f"max-connection-per-server={min(o['connections'], 16)}",
            "min-split-size=1M", "check-certificate=true",
            f"max-tries={o['max_tries']}", f"retry-wait={o['retry_wait']}",
            f"max-file-not-found={o['max_file_not_found']}",
            f"timeout={o['timeout']}", f"connect-timeout={o['connect_timeout']}",
            "max-download-result=500", "summary-interval=0", "enable-color=false",
            f"log={os.path.join(self.data_dir, 'aria2.log')}", "log-level=warn",
            "console-log-level=error",
        ]
        fd = os.open(self._conf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def _spawn(self) -> None:
        self._secret = secrets.token_urlsafe(24)
        self._port = _free_port()
        self._write_conf()
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        out = open(os.path.join(self.data_dir, "aria2.stdout.log"), "ab")
        try:
            self._proc = subprocess.Popen([self.binary, f"--conf-path={self._conf}"], stdin=subprocess.DEVNULL,
                                          stdout=out, stderr=out, **kwargs)
        except OSError as exc:
            raise EngineUnavailable(f"cannot execute {self.binary}: {exc}") from exc
        finally:
            out.close()
        self._rpc = Aria2Rpc(self._port, self._secret)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise EngineUnavailable(f"aria2 exited immediately with code {self._proc.returncode}")
            try:
                self._version = self._rpc.call("aria2.getVersion")["version"]
                log.info("aria2 %s listening on 127.0.0.1:%s", self._version, self._port)
                return
            except EngineUnavailable:
                time.sleep(0.1)
        self._kill()
        raise EngineUnavailable("aria2 did not become ready within 10 seconds")

    def _kill(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            try:
                self._proc.wait(5)
            except subprocess.TimeoutExpired:
                pass

    def stop(self) -> None:
        if self._proc is None:
            return
        if self.is_alive():
            try:
                self._rpc.call("aria2.shutdown")  # graceful: flushes .aria2 control files
                self._proc.wait(10)
            except Exception:
                self._proc.terminate()
                try:
                    self._proc.wait(5)
                except subprocess.TimeoutExpired:
                    self._kill()
        self._proc = None
        try:
            os.remove(self._conf)  # contains the RPC secret
        except OSError:
            pass

    # -- operations ----------------------------------------------------------
    def _call(self, method: str, *params):
        if not self.is_alive() or self._rpc is None:
            raise EngineUnavailable("the download engine is not running")
        return self._rpc.call(method, *params)

    def version(self) -> str:
        return self._version

    def add(self, url, directory, out="", connections=8, speed_limit=0, paused=False) -> str:
        n = str(max(1, min(int(connections), 16)))
        options = {"dir": directory, "split": n, "max-connection-per-server": n,
                   "max-download-limit": str(int(speed_limit))}
        if out:
            options["out"] = out
        if paused:
            options["pause"] = "true"
        try:
            return self._call("aria2.addUri", [url], options)
        except RpcError as exc:
            raise EngineError(exc.message) from exc

    def pause(self, gid: str) -> None:
        self._call("aria2.forcePause", gid)

    def resume(self, gid: str) -> None:
        self._call("aria2.unpause", gid)

    def remove(self, gid: str) -> None:
        for method in ("aria2.forceRemove", "aria2.removeDownloadResult"):
            try:
                self._call(method, gid)
            except RpcError:
                pass  # already gone / not in that state

    def forget(self, gid: str) -> None:
        try:
            self._call("aria2.removeDownloadResult", gid)
        except RpcError:
            pass

    def snapshot(self) -> list[EngineItem]:
        if not self.is_alive() or self._rpc is None:
            raise EngineUnavailable("the download engine is not running")
        active, waiting, stopped = self._rpc.multicall([
            ("aria2.tellActive", [_KEYS]),
            ("aria2.tellWaiting", [0, 1000, _KEYS]),
            ("aria2.tellStopped", [0, 1000, _KEYS]),
        ])
        items = []
        for d in (*active, *waiting, *stopped):
            files = d.get("files") or [{}]
            items.append(EngineItem(
                gid=d["gid"], state=d["status"],
                total=int(d.get("totalLength", 0)), completed=int(d.get("completedLength", 0)),
                speed=int(d.get("downloadSpeed", 0)), connections=int(d.get("connections", 0)),
                error_code=int(d.get("errorCode", 0) or 0), error_message=d.get("errorMessage", ""),
                path=files[0].get("path", "")))
        return items
