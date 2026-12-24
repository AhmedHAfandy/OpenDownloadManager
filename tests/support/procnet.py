"""Test helpers that inspect what a REAL process has: its listening sockets, its command line and the permissions
of a file. Linux uses /proc; Windows uses `netstat -ano` and PowerShell (Windows PowerShell 5.1 ships with every
Windows). Pure parsing functions are separate so they can be unit-tested with sample text on any OS (those unit tests
are format simulations, NOT proof of Windows behaviour; the real proof is running the integration tests on Windows)."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import struct
import subprocess
import sys

WIN = sys.platform == "win32"
WILDCARD = {"0.0.0.0", "::", ""}
# SIDs that mean "everybody"/"all local users": a secret file must never grant them anything.
BROAD_SIDS = {"S-1-1-0": "Everyone", "S-1-5-32-545": "BUILTIN\\Users", "S-1-5-11": "Authenticated Users",
              "S-1-5-32-546": "BUILTIN\\Guests", "S-1-5-7": "Anonymous", "S-1-5-32-544": "BUILTIN\\Administrators"}
# Policy for the RPC secret file: ONLY the current user and SYSTEM, no inherited entries.
ALLOWED_SIDS = {"S-1-5-18"}


# ------------------------------------------------------------------ addresses
def is_loopback(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.strip("[]").split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def non_loopback_ipv4() -> str | None:
    """An address of THIS machine on a real network interface (UDP connect sends no packet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))          # TEST-NET-1: never routed, only used to pick the outgoing interface
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


# ------------------------------------------------------------------ listening sockets
def _split_endpoint(text: str) -> tuple[str, int]:
    addr, port = text.rsplit(":", 1)
    return addr.strip("[]"), int(port)


def parse_netstat(text: str, pid: int) -> list[tuple[str, str, int]]:
    """Listening TCP sockets and bound UDP sockets of `pid` from `netstat -ano` output.
    A listening TCP socket is recognised by its all-zero foreign address (locale independent, unlike the
    word LISTENING)."""
    out = []
    for line in text.splitlines():
        t = line.split()
        if len(t) < 4 or t[0].upper() not in ("TCP", "UDP") or not t[-1].isdigit() or int(t[-1]) != pid:
            continue
        proto = t[0].upper()
        if proto == "TCP":
            if len(t) < 5 or t[2] not in ("0.0.0.0:0", "[::]:0"):
                continue
        addr, port = _split_endpoint(t[1])
        out.append((proto, addr, port))
    return sorted(out)


def _proc_addr(hexaddr: str, v6: bool) -> tuple[str, int]:
    a, p = hexaddr.split(":")
    if not v6:
        return socket.inet_ntop(socket.AF_INET, struct.pack("<I", int(a, 16))), int(p, 16)
    raw = bytes.fromhex(a)
    return socket.inet_ntop(socket.AF_INET6, b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4))), int(p, 16)


def parse_proc_net(text: str, *, v6: bool, tcp: bool, inodes: set[str]) -> list[tuple[str, str, int]]:
    out = []
    for line in text.splitlines()[1:]:
        c = line.split()
        if len(c) < 10 or c[9] not in inodes or (tcp and c[3] != "0A"):   # 0A = TCP_LISTEN
            continue
        addr, port = _proc_addr(c[1], v6)
        out.append(("TCP" if tcp else "UDP", addr, port))
    return out


def _linux_sockets(pid: int) -> list[tuple[str, str, int]]:
    inodes = set()
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            link = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        if link.startswith("socket:["):
            inodes.add(link[8:-1])
    out = []
    for name, v6, tcp in (("tcp", False, True), ("tcp6", True, True), ("udp", False, False), ("udp6", True, False)):
        try:                                  # tcp6/udp6 are absent on kernels without IPv6
            with open(f"/proc/net/{name}") as fh:
                out += parse_proc_net(fh.read(), v6=v6, tcp=tcp, inodes=inodes)
        except FileNotFoundError:
            continue
    return sorted(out)


def listening_sockets(pid: int) -> list[tuple[str, str, int]]:
    """Every listening TCP socket and every bound UDP socket owned by process `pid`: (proto, address, port)."""
    if sys.platform.startswith("linux"):
        return _linux_sockets(pid)
    if WIN:
        res = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=90)
        if res.returncode != 0:
            raise RuntimeError(f"netstat failed: {res.stderr[:200]}")
        return parse_netstat(res.stdout, pid)
    raise RuntimeError(f"socket inspection is not implemented for {sys.platform}")


# ------------------------------------------------------------------ command line
def _powershell(script: str) -> str:
    script = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + script
    res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, timeout=120)
    if res.returncode != 0:
        raise RuntimeError(f"PowerShell failed: {res.stderr.decode('utf-8', 'replace')[:300]}")
    return res.stdout.decode("utf-8", "replace").strip()


def command_line(pid: int) -> str:
    """The full command line of a running process, read from the OS (not from our own variables)."""
    if sys.platform.startswith("linux"):
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    if WIN:
        return _powershell(f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine")
    raise RuntimeError(f"command-line inspection is not implemented for {sys.platform}")


# ------------------------------------------------------------------ file permissions
_SID_PATTERN = __import__("re").compile(r"^S-1-\d+(-\d+)+$")


def _full_control(rights: str) -> bool:
    return "FullControl" in {part.strip() for part in str(rights).split(",")}


def evaluate_acl(info: dict) -> tuple[bool, str]:
    """INDEPENDENT policy check (it deliberately does not call the program's own acl_violations).
    info = {"me": SID of the current user, "protected": bool, "aces": [{"sid","type","rights","inherited"}]}.
    Required: inheritance disabled; no inherited entry; no Deny entry; only SIDs (no unresolved names); only the
    current user and SYSTEM; BOTH of them present with Allow + FullControl."""
    problems = []
    me, aces = info["me"], info.get("aces", [])
    if info.get("protected") is not True:
        problems.append("inheritance is not disabled")
    for ace in aces:
        sid = ace["sid"]
        if not _SID_PATTERN.match(sid):
            problems.append(f"unresolved name instead of a SID: {sid}")
        elif sid not in (me, "S-1-5-18"):
            problems.append(f"entry for {BROAD_SIDS.get(sid, sid)}")
        if ace.get("type") != "Allow":
            problems.append(f"{ace.get('type')} entry for {sid}")
        if ace.get("inherited"):
            problems.append(f"inherited entry for {sid}")
    for sid, who in ((me, "the current user"), ("S-1-5-18", "SYSTEM")):
        if not any(a["sid"] == sid and a.get("type") == "Allow" and _full_control(a.get("rights", "")) for a in aces):
            problems.append(f"{who} lacks an Allow/FullControl entry")
    return (not problems), ("; ".join(problems) or "exactly the current user and SYSTEM, Allow FullControl, inheritance disabled")


def file_acl_info(path: str) -> dict:
    """Windows: the file's real ACL as read by PowerShell Get-Acl (SIDs, locale independent)."""
    quoted = path.replace("'", "''")
    script = ("$a = Get-Acl -LiteralPath '" + quoted + "'; "
              "$aces = @($a.Access | ForEach-Object { @{ sid = $(try { $_.IdentityReference.Translate("
              "[System.Security.Principal.SecurityIdentifier]).Value } catch { $_.IdentityReference.Value }); "
              "type = [string]$_.AccessControlType; rights = [string]$_.FileSystemRights; inherited = [bool]$_.IsInherited } }); "
              "ConvertTo-Json -Compress -Depth 5 -InputObject @{ me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
              "protected = [bool]$a.AreAccessRulesProtected; aces = $aces }")
    info = json.loads(_powershell(script))
    if isinstance(info["aces"], dict):          # PowerShell may collapse a one-element array
        info["aces"] = [info["aces"]]
    return info


def private_to_current_user(path: str) -> tuple[bool, str]:
    """POSIX: owned by the current user, no permission bits for group/others. Windows: the real ACL, see evaluate_acl."""
    if not WIN:
        st = os.stat(path)
        mode = st.st_mode & 0o777
        return ((mode & 0o077) == 0 and st.st_uid == os.getuid()), f"mode {oct(mode)} owner uid {st.st_uid}"
    return evaluate_acl(file_acl_info(path))
