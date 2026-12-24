"""FAIL-CLOSED protection of the RPC secret file (aria2.conf).

Rule: the secret is written only into a brand-new, empty file whose permissions were applied AND verified. Any failure
raises EngineSecurityError (an EngineUnavailable), deletes the file and never starts aria2.

IMPORTANT - what these tests are: the Windows branch is SIMULATED here (fake icacls / fake ACL reader / forced
"is Windows" flag) so the logic, the ORDER of operations and every failure path can be checked on any OS. They are NOT
Windows results. The real thing (icacls and Get-Acl on a real file system) is exercised by
tests/integration/test_engine_security.py, which runs on every OS and therefore on the Windows runner."""
import logging
import os
import types

import pytest
from odm.engines import aria2_adapter as A
from odm.engines.base import EngineSecurityError, EngineUnavailable

ME, SYSTEM = "S-1-5-21-1-2-3-1001", "S-1-5-18"
SECRET = "S3CRET-VALUE-123"


def ace(sid, type_="Allow", inherited=False, rights="FullControl"):
    return {"sid": sid, "type": type_, "rights": rights, "inherited": inherited}


GOOD = {"me": ME, "protected": True, "aces": [ace(ME), ace(SYSTEM)]}


def adapter(tmp_path):
    e = A.Aria2Adapter("aria2c", str(tmp_path))
    e._secret, e._port = SECRET, 6800
    return e


class Sim:
    def __init__(self):
        self.icacls, self.acl, self.snapshots = [], [], []


def simulate_windows(monkeypatch, *, icacls_rc=0, acl=GOOD, user="Ali", domain="PC-1"):
    sim = Sim()
    monkeypatch.setattr(A, "_is_windows", lambda: True)

    def read(path):
        with open(path, "rb") as fh:
            return fh.read()

    def fake_icacls(args):
        sim.icacls.append(args)
        sim.snapshots.append(("icacls", read(args[1])))
        return icacls_rc

    def fake_read_acl(path):
        sim.acl.append(path)
        sim.snapshots.append(("acl", read(path)))
        return acl
    monkeypatch.setattr(A, "_run_icacls", fake_icacls)
    monkeypatch.setattr(A, "_read_acl", fake_read_acl)
    if user is None:
        monkeypatch.delenv("USERNAME", raising=False)
    else:
        monkeypatch.setenv("USERNAME", user)
    monkeypatch.setenv("USERDOMAIN", domain)
    return sim


def simulate_windows_real_acl_reader(monkeypatch, powershell_output, icacls_rc=0):
    """Windows branch where only the two OS tools are faked; the program's own _read_acl/_acl policy run for real."""
    monkeypatch.setattr(A, "_is_windows", lambda: True)
    monkeypatch.setattr(A, "_run_icacls", lambda args: icacls_rc)
    monkeypatch.setattr(A, "_run_powershell", lambda script: powershell_output)
    monkeypatch.setenv("USERNAME", "Ali")
    monkeypatch.setenv("USERDOMAIN", "PC-1")


def no_secret_anywhere(folder, *texts):
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            with open(p, "rb") as fh:
                assert SECRET.encode() not in fh.read(), f"secret found in {name}"
    for t in texts:
        assert SECRET not in t


# ------------------------------------------------------------------ the command
def test_icacls_arguments_keep_only_the_current_user_and_system():
    args = A._icacls_args("C:\\Data\\aria2.conf", "Ali", "PC-1")
    assert args[:4] == ["icacls", "C:\\Data\\aria2.conf", "/inheritance:r", "/grant:r"]     # inheritance removed
    assert args[4:] == ["PC-1\\Ali:(F)", "*S-1-5-18:(F)"]                                    # nobody else is granted
    assert A._icacls_args("p", "علي", "")[4] == "علي:(F)"


def fake_system_directory(tmp_path, monkeypatch, *, icacls=True, powershell=True):
    sys32 = tmp_path / "System32"
    (sys32 / "WindowsPowerShell" / "v1.0").mkdir(parents=True)
    if icacls:
        (sys32 / "icacls.exe").write_text("")
    if powershell:
        (sys32 / "WindowsPowerShell" / "v1.0" / "powershell.exe").write_text("")
    monkeypatch.setattr(A, "_is_windows", lambda: True)
    monkeypatch.setattr(A, "_system_directory", lambda: str(sys32))
    return sys32


def test_system_tools_are_run_by_absolute_path_not_through_PATH(tmp_path, monkeypatch):
    sys32 = fake_system_directory(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(A.subprocess, "run", lambda args, **kw: seen.append(args) or types.SimpleNamespace(returncode=0, stdout=b"{}"))
    assert A._run_icacls(["icacls", "x", "/inheritance:r"]) == 0
    A._run_powershell("1")
    assert seen[0][0] == str(sys32 / "icacls.exe") and seen[0][1:] == ["x", "/inheritance:r"]
    assert seen[1][0] == str(sys32 / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    assert os.path.isabs(seen[0][0]) and os.path.isabs(seen[1][0])


def test_the_system_directory_comes_from_the_OS_not_from_environment_variables(tmp_path, monkeypatch):
    evil = tmp_path / "evil"
    (evil / "System32").mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(evil))
    monkeypatch.setenv("windir", str(evil))
    monkeypatch.setattr(A, "_is_windows", lambda: False)                       # off Windows there is no system directory
    assert A._system_directory() is None
    assert A._tool_path("icacls.exe") is None


@pytest.mark.parametrize("missing", ["icacls", "powershell", "both"])
def test_missing_system_tools_mean_failure_and_never_a_PATH_search(tmp_path, monkeypatch, missing):
    fake_system_directory(tmp_path, monkeypatch, icacls=missing == "powershell", powershell=missing == "icacls")
    if missing == "both":
        fake_system_directory(tmp_path / "x", monkeypatch, icacls=False, powershell=False)
    bin_dir = tmp_path / "planted-bin"                                          # a hostile directory first on PATH
    bin_dir.mkdir()
    marker = tmp_path / "PLANTED-TOOL-WAS-RUN"
    if os.name == "posix":
        for tool in ("icacls", "icacls.exe", "powershell", "powershell.exe"):
            f = bin_dir / tool
            f.write_text(f"#!/bin/sh\necho x > {marker}\n")
            f.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    spawned = []
    real_run, real_popen = A.subprocess.run, A.subprocess.Popen
    monkeypatch.setattr(A.subprocess, "run", lambda args, **kw: spawned.append(("run", args)) or real_run(args, **kw))
    monkeypatch.setattr(A.subprocess, "Popen", lambda args, *a, **k: spawned.append(("popen", args)) or real_popen(args, *a, **k))
    if missing in ("icacls", "both"):
        assert A._run_icacls(["icacls", "x", "/inheritance:r"]) == -1
    if missing in ("powershell", "both"):
        assert A._run_powershell("1") is None
        assert A._read_acl("x") is None
    assert [a for _, a in spawned if str(a[0]).lower() in ("icacls", "icacls.exe", "powershell", "powershell.exe")] == [], \
        "a tool was launched by its bare name (PATH search)"
    assert not marker.exists(), "a planted executable from PATH was run"


def test_missing_icacls_blocks_the_secret_and_aria2(tmp_path, monkeypatch, caplog):
    fake_system_directory(tmp_path, monkeypatch, icacls=False)
    monkeypatch.setenv("USERNAME", "Ali")
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: pytest.fail("aria2 must NOT be started"))
    monkeypatch.setattr(A.subprocess, "run", lambda *a, **k: pytest.fail("no process may be spawned by name"))
    caplog.set_level(logging.DEBUG)
    data = tmp_path / "data"
    e = A.Aria2Adapter("aria2c", str(data))
    with pytest.raises(EngineSecurityError) as exc:
        e.start()
    assert not os.path.exists(e._conf) and not e.is_alive()
    no_secret_anywhere(data, str(exc.value), caplog.text, e._secret)


def test_missing_powershell_blocks_the_secret_and_aria2(tmp_path, monkeypatch, caplog):
    fake_system_directory(tmp_path, monkeypatch, powershell=False)
    monkeypatch.setenv("USERNAME", "Ali")
    ran = []
    monkeypatch.setattr(A, "_run_icacls", lambda args: ran.append(args) or 0)          # icacls itself "works"
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: pytest.fail("aria2 must NOT be started"))
    caplog.set_level(logging.DEBUG)
    data = tmp_path / "data"
    e = A.Aria2Adapter("aria2c", str(data))
    with pytest.raises(EngineSecurityError, match="could not be read"):
        e.start()
    assert len(ran) == 1 and not os.path.exists(e._conf)                                # not retried
    no_secret_anywhere(data, caplog.text, e._secret)


# ------------------------------------------------------------------ the policy applied to a REAL ACL reading
@pytest.mark.parametrize("label,info", [
    ("Users", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-32-545")]}),
    ("Everyone", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-1-0")]}),
    ("Authenticated Users", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-11")]}),
    ("Administrators", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-32-544")]}),
    ("another user", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-21-9-9-9-1002")]}),
    ("a DENY entry for someone else", {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-21-9-9-9-1002", "Deny")]}),
    ("inheritance still enabled", {**GOOD, "protected": False}),
    ("an inherited entry", {**GOOD, "aces": [ace(ME, inherited=True), ace(SYSTEM)]}),
    ("no entry for the current user", {**GOOD, "aces": [ace(SYSTEM)]}),
    ("current user without full control", {**GOOD, "aces": [ace(ME, rights="ReadAndExecute, Synchronize"), ace(SYSTEM)]}),
    ("an unresolved name instead of a SID", {**GOOD, "aces": GOOD["aces"] + [ace("DOMAIN\\someone")]}),
])
def test_acl_policy_rejects(label, info):
    assert A.acl_violations(info), f"policy accepted an ACL with: {label}"


def test_acl_policy_accepts_only_the_complete_policy():
    """REPLACES test_acl_policy_accepts_exactly_the_intended_acl, which accepted the current user alone."""
    assert A.acl_violations(GOOD) == []                                         # user + SYSTEM, both Allow FullControl
    assert A.acl_violations({**GOOD, "aces": [ace(ME)]}) != []                 # SYSTEM is MANDATORY now
    assert A.acl_violations({**GOOD, "aces": [ace(SYSTEM)]}) != []             # and so is the current user
    assert A.acl_violations({**GOOD, "aces": [ace(SYSTEM), ace(ME)]}) == []    # entry order does not matter


@pytest.mark.parametrize("label,aces", [
    ("SYSTEM missing", [ace(ME)]),
    ("SYSTEM with Read only", [ace(ME), ace(SYSTEM, rights="Read, Synchronize")]),
    ("SYSTEM entry is a Deny", [ace(ME), ace(SYSTEM, "Deny")]),
    ("SYSTEM Deny and no Allow", [ace(ME), ace(SYSTEM, "Deny", rights="FullControl")]),
    ("a Deny entry for the current user", [ace(ME), ace(SYSTEM), ace(ME, "Deny")]),
    ("current user only has a Deny entry", [ace(ME, "Deny"), ace(SYSTEM)]),
    ("a Deny entry for another account", [ace(ME), ace(SYSTEM), ace("S-1-5-21-9-9-9-1002", "Deny")]),
    ("inherited SYSTEM entry", [ace(ME), ace(SYSTEM, inherited=True)]),
])
def test_acl_policy_rejects_missing_weak_or_deny_entries(label, aces):
    assert A.acl_violations({**GOOD, "aces": aces}), f"policy accepted: {label}"


def test_acl_policy_when_the_current_user_is_SYSTEM_one_full_control_entry_is_enough():
    assert A.acl_violations({"me": SYSTEM, "protected": True, "aces": [ace(SYSTEM)]}) == []


# ------------------------------------------------------------------ reading the ACL (PowerShell) fails closed
import json


def acl_json(**overrides):
    base = {"me": ME, "protected": True, "aces": [ace(ME), ace(SYSTEM)]}
    base.update(overrides)
    return json.dumps(base)


@pytest.mark.parametrize("output", [
    None, "", "not json at all", "{", '{"me": "' + ME, "[]", "[1, 2]", '"text"', "null", "{}",       # not an object / truncated
])
def test_unreadable_or_truncated_acl_output_is_none(monkeypatch, output):
    monkeypatch.setattr(A, "_run_powershell", lambda script: output)
    assert A._read_acl("C:\\x") is None


@pytest.mark.parametrize("label,output", [
    ("me missing", json.dumps({"protected": True, "aces": []})),
    ("protected missing", json.dumps({"me": ME, "aces": []})),
    ("aces missing", json.dumps({"me": ME, "protected": True})),
    ("me is not a SID", acl_json(me="Ali")),
    ("me is empty", acl_json(me="")),
    ("me is a number", acl_json(me=123)),
    ("me is null", acl_json(me=None)),
    ("protected is the STRING false", acl_json(protected="false")),
    ("protected is the STRING true", acl_json(protected="true")),
    ("protected is a number", acl_json(protected=1)),
    ("protected is null", acl_json(protected=None)),
    ("aces is an object instead of a list", acl_json(aces=ace(ME))),
    ("aces is a string", acl_json(aces="none")),
    ("aces is null", acl_json(aces=None)),
    ("an ace is not an object", acl_json(aces=["S-1-5-18"])),
    ("an ace has no sid", acl_json(aces=[{k: v for k, v in ace(ME).items() if k != "sid"}])),
    ("an ace has no type", acl_json(aces=[{k: v for k, v in ace(ME).items() if k != "type"}])),
    ("an ace has no rights", acl_json(aces=[{k: v for k, v in ace(ME).items() if k != "rights"}])),
    ("an ace has no inherited flag", acl_json(aces=[{k: v for k, v in ace(ME).items() if k != "inherited"}])),
    ("an ace sid is empty", acl_json(aces=[ace("")])),
    ("an ace sid is a number", acl_json(aces=[{**ace(ME), "sid": 5}])),
    ("an ace type is unknown", acl_json(aces=[ace(ME, "Maybe")])),
    ("an ace type is lower case", acl_json(aces=[ace(ME, "allow")])),
    ("an ace rights is a number", acl_json(aces=[{**ace(ME), "rights": 2032127}])),
    ("an ace rights is empty", acl_json(aces=[{**ace(ME), "rights": " "}])),
    ("an ace inherited is the STRING False", acl_json(aces=[{**ace(ME), "inherited": "False"}])),
    ("an ace inherited is a number", acl_json(aces=[{**ace(ME), "inherited": 0}])),
    ("one good ace and one bad ace", acl_json(aces=[ace(ME), {"sid": SYSTEM}])),
])
def test_wrongly_typed_or_incomplete_acl_output_is_unverifiable(monkeypatch, label, output):
    """Anything that is not exactly the expected structure is an ACL that cannot be verified: None, never a guess."""
    monkeypatch.setattr(A, "_run_powershell", lambda script: output)
    assert A._read_acl("C:\\x") is None, label


def test_wellformed_acl_output_is_parsed(monkeypatch):
    monkeypatch.setattr(A, "_run_powershell", lambda script: acl_json())
    assert A._read_acl("C:\\x") == GOOD
    monkeypatch.setattr(A, "_run_powershell", lambda script: acl_json(aces=[]))
    assert A._read_acl("C:\\x") == {**GOOD, "aces": []}                          # structurally fine; the POLICY rejects it


def test_malformed_acl_output_never_reaches_the_secret_write(tmp_path, monkeypatch):
    simulate_windows_real_acl_reader(monkeypatch, acl_json(protected="false"))     # a string where a boolean is required
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError, match="could not be read"):
        e._write_conf()
    assert not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path)


# ------------------------------------------------------------------ simulated Windows: the normal path
def test_simulated_windows_normal_path_secures_and_verifies_BEFORE_the_secret_is_written(tmp_path, monkeypatch):
    sim = simulate_windows(monkeypatch)
    e = adapter(tmp_path)
    e._write_conf()
    assert sim.snapshots == [("icacls", b""), ("acl", b"")]                  # both ran while the file was still EMPTY
    assert sim.icacls[0][1] == e._conf and sim.acl == [e._conf]
    with open(e._conf, encoding="utf-8") as fh:
        assert f"rpc-secret={SECRET}" in fh.read()


# ------------------------------------------------------------------ simulated Windows: fail-closed
def test_a_failing_icacls_blocks_the_secret_and_the_engine_start(tmp_path, monkeypatch, caplog):
    """REPLACES test_a_failing_icacls_never_stops_the_engine_and_never_logs_the_secret, which asserted the unsafe
    behaviour (warn and carry on). A failing icacls must now stop everything."""
    sim = simulate_windows(monkeypatch, icacls_rc=5)                         # "access denied"
    caplog.set_level(logging.DEBUG)
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError) as exc:
        e._write_conf()
    assert isinstance(exc.value, EngineUnavailable)
    assert not os.path.exists(e._conf)                                        # the file is deleted
    no_secret_anywhere(tmp_path, str(exc.value), caplog.text)
    assert sim.acl == [], "nothing may continue after icacls failed"


def test_a_failing_icacls_prevents_aria2_from_starting_and_is_not_retried(tmp_path, monkeypatch, caplog):
    sim = simulate_windows(monkeypatch, icacls_rc=5)
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: pytest.fail("aria2 must NOT be started"))
    caplog.set_level(logging.DEBUG)
    e = A.Aria2Adapter("aria2c", str(tmp_path))
    with pytest.raises(EngineUnavailable) as exc:
        e.start()
    assert isinstance(exc.value, EngineSecurityError)
    assert len(sim.icacls) == 1, "a security failure must not be retried"
    assert not e.is_alive() and not os.path.exists(e._conf) and e._secret
    no_secret_anywhere(tmp_path, str(exc.value), caplog.text, e._secret)
    e.stop()                                                                   # harmless after a failed start


def test_icacls_success_is_not_trusted_the_real_acl_is_checked(tmp_path, monkeypatch):
    loose = {**GOOD, "aces": GOOD["aces"] + [ace("S-1-5-32-545", rights="ReadAndExecute")]}
    simulate_windows(monkeypatch, icacls_rc=0, acl=loose)                      # icacls said OK, the ACL says otherwise
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError, match="not private"):
        e._write_conf()
    assert not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path)


def test_an_unreadable_acl_fails_closed(tmp_path, monkeypatch):
    simulate_windows(monkeypatch, icacls_rc=0, acl=None)                      # PowerShell failed / ACL unreadable
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError, match="could not be read"):
        e._write_conf()
    assert not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path)


def test_missing_user_name_fails_closed(tmp_path, monkeypatch):
    sim = simulate_windows(monkeypatch, user=None)
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError, match="user"):
        e._write_conf()
    assert sim.icacls == [] and not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path)


def test_a_leftover_file_is_deleted_and_never_reused_simulated_windows(tmp_path, monkeypatch):
    sim = simulate_windows(monkeypatch)
    e = adapter(tmp_path)
    with open(e._conf, "w") as fh:
        fh.write("# old run, explicit ACEs for other groups may exist\nrpc-secret=OLD-SECRET\n")
    e._write_conf()
    assert sim.snapshots[0] == ("icacls", b""), "the old file (and its old ACL) must be gone before the new one is secured"
    with open(e._conf, encoding="utf-8") as fh:
        text = fh.read()
    assert "OLD-SECRET" not in text and SECRET in text


# ------------------------------------------------------------------ every failure step leaves nothing behind (any OS)
STEPS = ["create", "icacls", "acl", "reopen", "write"]


@pytest.mark.parametrize("step", STEPS)
def test_failure_at_every_step_leaves_no_secret_file_and_no_open_handle(tmp_path, monkeypatch, step):
    simulate_windows(monkeypatch,
                     icacls_rc=5 if step == "icacls" else 0,
                     acl=None if step == "acl" else GOOD)
    e = adapter(tmp_path)
    opened, closed = [], []
    real_open, real_close, real_fdopen = os.open, os.close, os.fdopen
    calls = {"open": 0}

    def fake_open(path, flags, *a, **k):
        calls["open"] += 1
        if (step == "create" and calls["open"] == 1) or (step == "reopen" and calls["open"] == 2):
            raise OSError(28, "No space left on device")
        fd = real_open(path, flags, *a, **k)
        opened.append(fd)
        return fd

    def fake_fdopen(fd, *a, **k):
        if step == "write":
            raise OSError(28, "No space left on device")
        return real_fdopen(fd, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "open", fake_open)
        m.setattr(os, "close", lambda fd: (closed.append(fd), real_close(fd))[1])
        m.setattr(os, "fdopen", fake_fdopen)
        with pytest.raises(EngineSecurityError) as exc:
            e._write_conf()
    for fd in set(opened) - set(closed):                                       # a handle left open would be a leak
        try:
            real_close(fd)
        finally:
            pytest.fail(f"file descriptor {fd} was left open after a failure at step {step!r}")
    assert not os.path.exists(e._conf), f"a file was left behind after a failure at step {step!r}"
    assert isinstance(exc.value, EngineUnavailable)
    no_secret_anywhere(tmp_path, str(exc.value))


def test_a_leftover_file_that_cannot_be_deleted_fails_closed_and_is_not_written_to(tmp_path, monkeypatch):
    simulate_windows(monkeypatch)
    e = adapter(tmp_path)
    with open(e._conf, "w") as fh:
        fh.write("OLD-CONTENT")
    real_remove = os.remove

    def locked(path, *a, **k):
        if path == e._conf:
            raise PermissionError(13, "file is in use")
        return real_remove(path, *a, **k)
    monkeypatch.setattr(os, "remove", locked)
    with pytest.raises(EngineSecurityError, match="previous"):
        e._write_conf()
    with open(e._conf) as fh:
        assert fh.read() == "OLD-CONTENT"                                      # untouched: the secret was NOT written into it


# ------------------------------------------------------------------ POSIX branch (runs for real on Linux, forced on Windows)
def test_posix_file_that_is_not_private_is_refused_and_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_is_windows", lambda: False)
    real_fstat = os.fstat
    e = adapter(tmp_path)
    with monkeypatch.context() as m:        # the fake fstat must only be active during the call itself
        m.setattr(os, "fstat", lambda fd: types.SimpleNamespace(st_mode=0o100644, st_uid=real_fstat(fd).st_uid))
        with pytest.raises(EngineSecurityError, match="other users"):
            e._write_conf()
    assert not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path)


def test_other_platforms_never_call_icacls(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_is_windows", lambda: False)
    monkeypatch.setattr(A, "_run_icacls", lambda args: pytest.fail("icacls must not run"))
    monkeypatch.setattr(A, "_read_acl", lambda path: pytest.fail("the ACL reader must not run"))
    adapter(tmp_path)._write_conf()


# ------------------------------------------------------------------ engine life cycle: every failure path cleans up
class FakeClock:
    """Replaces the adapter's `time` module only, so a 10-second readiness timeout takes no real time."""
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class AliveButMuteProcess:
    """A process that stays alive but never answers RPC (a hung engine)."""
    pid, returncode = 4242, None

    def __init__(self):
        self.killed = False

    def poll(self):
        return None if not self.killed else -9

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return -9


def test_rpc_readiness_failure_kills_the_engine_and_removes_the_secret_file(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    proc = AliveButMuteProcess()
    monkeypatch.setattr(A, "time", FakeClock())
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(A.Aria2Rpc, "call", lambda self, *a, **k: (_ for _ in ()).throw(EngineUnavailable("no answer")))
    e = A.Aria2Adapter("aria2c", str(tmp_path))
    with pytest.raises(EngineUnavailable, match="not become ready|could not start"):
        e.start()
    assert proc.killed, "a hung engine must be killed"
    assert not os.path.exists(e._conf)
    no_secret_anywhere(tmp_path, caplog.text)
    e.stop()                                                      # harmless afterwards


def test_each_failed_attempt_removes_the_secret_file_before_the_next_attempt(tmp_path, monkeypatch):
    seen = []
    real_write = A.Aria2Adapter._write_conf

    def spy(self):
        seen.append(os.path.exists(self._conf))                 # must be False: the previous attempt cleaned up
        return real_write(self)
    monkeypatch.setattr(A.Aria2Adapter, "_write_conf", spy)
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(OSError("cannot execute")))
    e = A.Aria2Adapter("aria2c", str(tmp_path))
    with pytest.raises(EngineUnavailable):
        e.start()
    assert seen == [False, False, False]                          # three attempts, a clean slate each time
    assert not os.path.exists(e._conf)
    e.stop()
