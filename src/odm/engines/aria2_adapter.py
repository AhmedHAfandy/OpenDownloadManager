"""aria2 behind the DownloadEngine interface.

Security notes:
* RPC listens on 127.0.0.1 only, with a random per-session secret.
* The secret is passed through a private config file (never on the command line,
  which other local processes could read) and the file is deleted on stop.
* aria2 is told to exit if this process dies (stop-with-process).
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import socket
import subprocess
import sys
import time

from odm.engines.aria2_rpc import Aria2Rpc, RpcError
from odm.engines.base import DownloadEngine, EngineError, EngineItem, EngineSecurityError, EngineUnavailable

log = logging.getLogger("odm.aria2")

_KEYS = ["gid", "status", "totalLength", "completedLength", "downloadSpeed",
         "connections", "errorCode", "errorMessage", "files"]


def _is_windows() -> bool:
    return sys.platform == "win32"


SYSTEM_SID = "S-1-5-18"
_NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW


def _secure_error(reason: str) -> EngineSecurityError:
    """The engine is NOT started. The text never contains the secret (it is built from names and error kinds only)."""
    return EngineSecurityError(f"The download engine was not started: its secret file could not be created or "
                               f"secured ({reason}).")


def _system_directory() -> str | None:
    """Windows' System32 directory as reported by the OS (GetSystemDirectoryW), NOT from environment variables or PATH.
    None off Windows or if the call fails: callers then treat the tool as missing (fail-closed)."""
    if not _is_windows():
        return None
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
    except (AttributeError, OSError, ImportError):
        return None
    return buf.value if 0 < n < len(buf) else None


def _tool_path(*parts: str) -> str | None:
    """Absolute path of a tool inside System32, or None if it is not there. There is NO fallback to a bare name."""
    base = _system_directory()
    if not base:
        return None
    path = os.path.join(base, *parts)
    return path if os.path.isfile(path) else None


def _creation_flags() -> dict:
    return {"creationflags": _NO_WINDOW} if _is_windows() else {}


def _icacls_args(path: str, user: str, domain: str) -> list[str]:
    """icacls command that removes inherited permissions and grants only the current user and SYSTEM."""
    principal = f"{domain}\\{user}" if domain else user
    return ["icacls", path, "/inheritance:r", "/grant:r", f"{principal}:(F)", f"*{SYSTEM_SID}:(F)"]


def _run_icacls(args: list[str]) -> int:
    """Run icacls ONLY from its absolute System32 path. Missing tool or any failure: -1 (the engine then does not start).
    args[0] (the bare name 'icacls') is ignored on purpose."""
    exe = _tool_path("icacls.exe")
    if exe is None:
        return -1
    try:
        return subprocess.run([exe, *args[1:]], capture_output=True, timeout=30, **_creation_flags()).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


def _run_powershell(script: str) -> str | None:
    """Run a PowerShell script ONLY from System32\\WindowsPowerShell\\v1.0 by absolute path. None on ANY failure."""
    exe = _tool_path("WindowsPowerShell", "v1.0", "powershell.exe")
    if exe is None:
        return None
    try:
        res = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, timeout=60, **_creation_flags())
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout.decode("utf-8", "replace").strip()


_SID_RE = re.compile(r"^S-1-\d+(-\d+)+$")


def _parse_acl(info) -> dict | None:
    """Accept ONLY the exact structure we asked PowerShell for, with the exact types; anything else is None (an ACL that
    cannot be verified). Booleans must be real JSON booleans: the text "false" is not False."""
    if not isinstance(info, dict):
        return None
    me, protected, aces = info.get("me"), info.get("protected"), info.get("aces")
    if not (isinstance(me, str) and _SID_RE.match(me)):
        return None
    if not isinstance(protected, bool) or not isinstance(aces, list):
        return None
    clean = []
    for ace in aces:
        if not isinstance(ace, dict):
            return None
        sid, kind, rights, inherited = ace.get("sid"), ace.get("type"), ace.get("rights"), ace.get("inherited")
        if not (isinstance(sid, str) and sid) or kind not in ("Allow", "Deny"):
            return None
        if not (isinstance(rights, str) and rights.strip()) or not isinstance(inherited, bool):
            return None
        clean.append({"sid": sid, "type": kind, "rights": rights, "inherited": inherited})
    return {"me": me, "protected": protected, "aces": clean}


def _read_acl(path: str) -> dict | None:
    """The file's REAL access control list as seen by Windows (Get-Acl), with SIDs (locale independent).
    Returns {"me": SID, "protected": bool, "aces": [{"sid","type","rights","inherited"}]}, or None if the ACL cannot be
    read or the output is not exactly the expected structure."""
    quoted = path.replace("'", "''")
    script = ("$a = Get-Acl -LiteralPath '" + quoted + "'; "
              "$aces = @($a.Access | ForEach-Object { @{ sid = $(try { $_.IdentityReference.Translate("
              "[System.Security.Principal.SecurityIdentifier]).Value } catch { $_.IdentityReference.Value }); "
              "type = [string]$_.AccessControlType; rights = [string]$_.FileSystemRights; inherited = [bool]$_.IsInherited } }); "
              "ConvertTo-Json -Compress -Depth 5 -InputObject @{ me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
              "protected = [bool]$a.AreAccessRulesProtected; aces = $aces }")
    out = _run_powershell(script)
    if not out:
        return None
    try:
        return _parse_acl(json.loads(out))
    except ValueError:
        return None


def _full_control(rights) -> bool:
    return "FullControl" in {part.strip() for part in str(rights).split(",")}


def acl_violations(info: dict) -> list[str]:
    """Policy for the secret file. REQUIRED: inheritance disabled; the current user AND SYSTEM, each with an Allow entry
    that has FullControl. FORBIDDEN: any other SID (Users, Everyone, Authenticated Users, Administrators, other accounts,
    unresolved names), any Deny entry (even for the current user or SYSTEM), any inherited entry.
    Administrators are deliberately not granted: they can already take ownership of any file and nothing in ODM needs them
    here. SYSTEM is mandatory (antivirus/backup run as SYSTEM). Returns the violations; empty means acceptable."""
    problems = []
    me = info["me"]
    if info.get("protected") is not True:
        problems.append("inherited permissions are still active")
    for ace in info["aces"]:
        sid = ace["sid"]
        if ace.get("type") != "Allow":
            problems.append(f"{ace.get('type')} entry for {sid}")
        if sid not in (me, SYSTEM_SID):
            problems.append(f"entry for {sid} ({ace.get('type')})")
        if ace.get("inherited"):
            problems.append(f"inherited entry for {sid}")
    for sid, who in ((me, "the current user"), (SYSTEM_SID, "SYSTEM")):
        if not any(a["sid"] == sid and a.get("type") == "Allow" and _full_control(a.get("rights")) for a in info["aces"]):
            problems.append(f"{who} has no Allow/FullControl entry")
    return problems


def _secure_file_windows(path: str) -> None:
    """Restrict the (still EMPTY) file and verify the result. Raises EngineSecurityError unless the real ACL matches
    the policy. A zero exit code from icacls is NOT trusted; the ACL is read back and checked."""
    user = os.environ.get("USERNAME", "")
    if not user:
        raise _secure_error("the current Windows user could not be identified")
    rc = _run_icacls(_icacls_args(path, user, os.environ.get("USERDOMAIN", "")))
    if rc != 0:
        raise _secure_error(f"icacls could not restrict the file permissions, exit code {rc}")
    info = _read_acl(path)
    if info is None:
        raise _secure_error("the file permissions could not be read back for verification")
    problems = acl_violations(info)
    if problems:
        raise _secure_error("the file permissions are not private: " + "; ".join(problems))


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
        self._orphan: subprocess.Popen | None = None   # an engine process that could NOT be stopped: never forgotten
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
            except EngineSecurityError as exc:     # never retried: retrying cannot make the file safe
                self._kill()
                self._remove_conf()
                log.error("%s", exc)
                raise
            except EngineUnavailable as exc:
                last = exc
        self._kill()
        self._remove_conf()          # a failed start must not leave the secret on disk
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
        content = "\n".join(lines) + "\n"
        # FAIL-CLOSED: the secret goes only into a brand-new, empty file that is verified private BEFORE it is written.
        self._discard_conf()          # a leftover file may have loose permissions/ACL entries: never reuse it
        fd = None
        try:
            try:                      # O_EXCL: we must be the creator (also refuses to follow a planted link)
                fd = os.open(self._conf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except OSError as exc:
                raise _secure_error(f"the file cannot be created: {type(exc).__name__}") from exc
            if _is_windows():
                os.close(fd)          # secure the empty file, then reopen it for writing
                fd = None
                _secure_file_windows(self._conf)
                fd = os.open(self._conf, os.O_WRONLY | os.O_TRUNC)
            elif os.fstat(fd).st_mode & 0o077:
                raise _secure_error("the file would be accessible to other users")
            fh = os.fdopen(fd, "w", encoding="utf-8")
            fd = None                 # the file object owns the descriptor now
            with fh:
                fh.write(content)
        except BaseException as exc:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            self._remove_conf()       # never leave a file that may hold (part of) the secret
            if isinstance(exc, OSError) and not isinstance(exc, EngineUnavailable):
                raise _secure_error(f"the file cannot be written: {type(exc).__name__}") from exc
            raise

    def _discard_conf(self) -> None:
        """Remove a leftover secret file. If that is impossible the engine must not start."""
        try:
            os.remove(self._conf)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise _secure_error(f"the previous configuration file cannot be removed: {type(exc).__name__}") from exc

    def _spawn(self) -> None:
        self._reap_orphan()           # never start a second engine while an earlier one is still running
        self._secret = secrets.token_urlsafe(24)
        self._port = _free_port()
        spawned: subprocess.Popen | None = None
        try:
            self._write_conf()
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            out = open(os.path.join(self.data_dir, "aria2.stdout.log"), "ab")
            try:
                spawned = subprocess.Popen([self.binary, f"--conf-path={self._conf}"], stdin=subprocess.DEVNULL,
                                           stdout=out, stderr=out, **kwargs)
            except OSError as exc:
                raise EngineUnavailable(f"cannot execute {self.binary}: {exc}") from exc
            finally:
                out.close()
            self._proc = spawned
            self._rpc = Aria2Rpc(self._port, self._secret)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if spawned.poll() is not None:
                    raise EngineUnavailable(f"aria2 exited immediately with code {spawned.returncode}")
                try:
                    self._version = self._rpc.call("aria2.getVersion")["version"]
                    log.info("aria2 %s listening on 127.0.0.1:%s", self._version, self._port)
                    return
                except EngineUnavailable:
                    time.sleep(0.1)
            raise EngineUnavailable("aria2 did not become ready within 10 seconds")
        except BaseException:
            # WHATEVER failed after the process was started (EngineUnavailable, RpcError, RuntimeError, KeyError,
            # KeyboardInterrupt ...): first make sure the process is stopped, only then delete the secret file.
            if spawned is not None:
                self._terminate(spawned)
            self._proc = None
            self._rpc = None
            self._remove_conf()       # whatever went wrong, the secret must not stay on disk
            raise

    @staticmethod
    def _exited(proc) -> bool:
        try:
            return proc.poll() is not None
        except Exception:             # cannot tell: treat as still running (the safe assumption here)
            return False

    def _terminate(self, proc) -> bool:
        """Best effort, never raises (it runs inside error handlers): make sure `proc` is dead.
        True if it is. If it survives, the reference is KEPT in self._orphan so it is never lost and can be retried
        by stop() / the next start(). kill() is not called on a process that already exited."""
        if proc is None:
            return True
        if not self._exited(proc):
            try:
                proc.kill()
            except Exception:         # already gone, permission denied ...
                pass
            try:
                proc.wait(5)
            except Exception:         # timeout or any other problem
                pass
        if self._exited(proc):
            if self._orphan is proc:
                self._orphan = None
            return True
        self._orphan = proc
        log.error("an aria2 process (pid %s) could not be stopped", getattr(proc, "pid", "?"))   # never the secret
        return False

    def _reap_orphan(self) -> None:
        if self._orphan is not None and not self._terminate(self._orphan):
            raise EngineUnavailable("a previous aria2 process could not be stopped; not starting another one")

    def _kill(self) -> None:
        self._terminate(self._proc)

    def _remove_conf(self) -> None:
        try:
            os.remove(self._conf)  # contains the RPC secret
        except OSError:
            pass

    def stop(self) -> None:
        proc = self._proc
        try:
            if proc is not None and not self._exited(proc):
                try:
                    self._rpc.call("aria2.shutdown")  # graceful: flushes .aria2 control files
                    proc.wait(10)
                except Exception:
                    try:
                        proc.terminate()
                        proc.wait(5)
                    except Exception:
                        pass
                self._terminate(proc)         # forceful if still alive; keeps the reference if it cannot be stopped
            if self._orphan is not None:
                self._terminate(self._orphan)  # an earlier failed start may have left one behind
        finally:
            self._proc = None
            self._remove_conf()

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
