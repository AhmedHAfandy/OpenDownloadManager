"""The text formats the Windows/Linux inspection helpers parse. SIMULATIONS with sample text: they prove the parsers
handle those formats, NOT how a real Windows behaves (that is proven by running the integration tests on Windows)."""
import pytest
from support import procnet

NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1032
  TCP    0.0.0.0:445            0.0.0.0:0              LISTENING       4
  TCP    127.0.0.1:50123        0.0.0.0:0              LISTENING       4120
  TCP    127.0.0.1:50123        127.0.0.1:50999        ESTABLISHED     4120
  TCP    [::1]:50124            [::]:0                 LISTENING       4120
  TCP    [::]:445               [::]:0                 LISTENING       4
  TCP    192.168.1.5:50200      93.184.216.34:443      ESTABLISHED     4120
  UDP    0.0.0.0:5353           *:*                                    4120
  UDP    [::]:3702              *:*                                    9999
  UDP    127.0.0.1:1900         *:*                                    4120
"""


def test_netstat_listing_is_filtered_by_pid_and_keeps_only_listeners():
    got = procnet.parse_netstat(NETSTAT, 4120)
    assert got == [("TCP", "127.0.0.1", 50123), ("TCP", "::1", 50124), ("UDP", "0.0.0.0", 5353), ("UDP", "127.0.0.1", 1900)]
    assert procnet.parse_netstat(NETSTAT, 4) == [("TCP", "0.0.0.0", 445), ("TCP", "::", 445)]
    assert procnet.parse_netstat(NETSTAT, 777) == []


def test_netstat_wildcards_are_detected_as_non_loopback():
    bad = [s for s in procnet.parse_netstat(NETSTAT, 4120) if not procnet.is_loopback(s[1])]
    assert bad == [("UDP", "0.0.0.0", 5353)]


@pytest.mark.parametrize("addr,expected", [("127.0.0.1", True), ("::1", True), ("[::1]", True), ("::ffff:127.0.0.1", True),
                                           ("0.0.0.0", False), ("::", False), ("192.168.1.5", False), ("192.0.2.2", False),
                                           ("fe80::1%12", False)])
def test_is_loopback(addr, expected):
    assert procnet.is_loopback(addr) is expected


PROC_TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 0100007F:C34F 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 111 1 ffff 100 0 0 10 0
   1: 00000000:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 222 1 ffff 100 0 0 10 0
   2: 0100007F:C350 0100007F:1F90 01 00000000:00000000 00:00000000 00000000     0        0 111 1 ffff 100 0 0 10 0
   3: 0100007F:0050 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 333 1 ffff 100 0 0 10 0
"""
PROC_TCP6 = """  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 00000000000000000000000001000000:C351 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 111 1 ffff 100 0 0 10 0
   1: 00000000000000000000000000000000:01BD 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 111 1 ffff 100 0 0 10 0
   2: 0000000000000000FFFF00000100007F:C352 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 111 1 ffff 100 0 0 10 0
"""


def test_proc_net_parsing_filters_by_inode_and_listen_state():
    assert procnet.parse_proc_net(PROC_TCP, v6=False, tcp=True, inodes={"111"}) == [("TCP", "127.0.0.1", 0xC34F)]
    assert procnet.parse_proc_net(PROC_TCP, v6=False, tcp=True, inodes={"222"}) == [("TCP", "0.0.0.0", 8080)]
    got = procnet.parse_proc_net(PROC_TCP6, v6=True, tcp=True, inodes={"111"})
    assert got == [("TCP", "::1", 0xC351), ("TCP", "::", 445), ("TCP", "::ffff:127.0.0.1", 0xC352)]
    assert [procnet.is_loopback(a) for _, a, _ in got] == [True, False, True]


ME = "S-1-5-21-1-2-3-1001"
SYS = "S-1-5-18"


def ace(sid, type_="Allow", inherited=False, rights="FullControl"):
    return {"sid": sid, "type": type_, "rights": rights, "inherited": inherited}


GOOD = {"me": ME, "protected": True, "aces": [ace(ME), ace(SYS)]}


def test_independent_acl_policy_accepts_the_complete_policy_only():
    assert procnet.evaluate_acl(GOOD)[0]
    assert procnet.evaluate_acl({**GOOD, "aces": [ace(SYS), ace(ME)]})[0]
    assert procnet.evaluate_acl({"me": SYS, "protected": True, "aces": [ace(SYS)]})[0]        # running as SYSTEM
    ok, why = procnet.evaluate_acl(GOOD)
    assert ok and "exactly" in why


@pytest.mark.parametrize("label,info", [
    ("inheritance not disabled", {**GOOD, "protected": False}),
    ("inheritance flag missing/None", {**GOOD, "protected": None}),
    ("inherited entry for the user", {**GOOD, "aces": [ace(ME, inherited=True), ace(SYS)]}),
    ("inherited entry for SYSTEM", {**GOOD, "aces": [ace(ME), ace(SYS, inherited=True)]}),
    ("user has no FullControl", {**GOOD, "aces": [ace(ME, rights="Read, Synchronize"), ace(SYS)]}),
    ("SYSTEM has no FullControl", {**GOOD, "aces": [ace(ME), ace(SYS, rights="Read, Synchronize")]}),
    ("SYSTEM missing", {**GOOD, "aces": [ace(ME)]}),
    ("current user missing", {**GOOD, "aces": [ace(SYS)]}),
    ("Deny entry for the current user", {**GOOD, "aces": GOOD["aces"] + [ace(ME, "Deny")]}),
    ("Deny entry for SYSTEM", {**GOOD, "aces": GOOD["aces"] + [ace(SYS, "Deny")]}),
    ("Deny entry for another account", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-21-9-9-9-1002", "Deny")]}),
    ("Users group", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-32-545")]}),
    ("Everyone", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-1-0")]}),
    ("Authenticated Users", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-11")]}),
    ("Administrators", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-32-544")]}),
    ("another user", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-21-9-9-9-1002")]}),
    ("unresolved name instead of a SID", {**GOOD, "aces": GOOD["aces"] + [ace("PC\\someone")]}),
    ("a malformed SID", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-")]}),
    ("no entries at all", {**GOOD, "aces": []}),
])
def test_independent_acl_policy_rejects(label, info):
    ok, why = procnet.evaluate_acl(info)
    assert not ok, f"independent policy accepted: {label}"
    assert why and why != "exactly the current user and SYSTEM, Allow FullControl, inheritance disabled"


def test_the_independent_policy_does_not_use_the_programs_own_check():
    """Structural check (not a text search, so comments may mention the name): the helper module imports nothing from
    the program (`odm`) and never references the program's acl_violations / adapter."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(procnet))
    imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + \
               [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in imported if m.split(".")[0] == "odm"], imported
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "acl_violations" not in used and "aria2_adapter" not in used
