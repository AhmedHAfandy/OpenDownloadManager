"""Process life cycle of the aria2 adapter: after Popen has started a process, EVERY way a start can fail must stop that
process first and only then delete the secret file; a process that cannot be stopped must never be forgotten.

Most tests use FAKE process objects (so a failing kill() can be simulated) and a fake clock. test_a_real_child_process_*
uses a REAL operating-system process and runs on every OS. The real-aria2 version is in
tests/integration/test_engine_security.py."""
import itertools
import logging
import os
import subprocess
import sys

import pytest
from odm.engines import aria2_adapter as A
from odm.engines.aria2_rpc import RpcError
from odm.engines.base import EngineSecurityError, EngineUnavailable

_pids = itertools.count(5000)


class FakeProc:
    """Minimal subprocess.Popen look-alike."""

    def __init__(self, *, exited=None, kill_error=None, survives_kill=False, events=None):
        self.pid = next(_pids)
        self.returncode = exited
        self.kill_error, self.survives_kill, self.events = kill_error, survives_kill, events
        self.kills = self.terminates = 0

    def _note(self, what):
        if self.events is not None:
            self.events.append((what, self.pid))

    def poll(self):
        return self.returncode

    def kill(self):
        self.kills += 1
        self._note("kill")
        if self.kill_error:
            raise self.kill_error
        if not self.survives_kill:
            self.returncode = -9

    def terminate(self):
        self.terminates += 1
        if not self.survives_kill and not self.kill_error:
            self.returncode = -15

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("fake-aria2", timeout)
        return self.returncode


class FakeClock:
    """Replaces the adapter's `time` module only, so the 10-second readiness timeout takes no real time."""
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def install(monkeypatch, procs, rpc):
    """Popen returns the given processes one after the other; Aria2Rpc.call is replaced by `rpc`."""
    popen_calls = []
    queue = list(procs)

    def fake_popen(args, *a, **k):
        popen_calls.append(args)
        return queue.pop(0)
    monkeypatch.setattr(A.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(A.Aria2Rpc, "call", rpc)
    monkeypatch.setattr(A, "time", FakeClock())
    return popen_calls


def raiser(exc):
    def call(self, *a, **k):
        raise exc
    return call


def adapter(tmp_path):
    return A.Aria2Adapter("aria2c", str(tmp_path / "data"))


def conf_exists(e):
    return os.path.exists(e._conf)


def assert_no_secret(folder, secret, *texts):
    for root, _dirs, files in os.walk(folder):
        for f in files:
            with open(os.path.join(root, f), "rb") as fh:
                assert secret.encode() not in fh.read(), f"secret found in {f}"
    for t in texts:
        assert secret not in t


# ------------------------------------------------------------------ unexpected errors AFTER Popen succeeded
UNEXPECTED = [
    pytest.param(RpcError(32, "boom"), id="RpcError"),
    pytest.param(RuntimeError("unexpected failure while talking to the engine"), id="RuntimeError"),
    pytest.param(ValueError("bad response"), id="ValueError"),
    pytest.param(TypeError("wrong type"), id="TypeError"),
    pytest.param(KeyboardInterrupt(), id="KeyboardInterrupt"),
]


@pytest.mark.parametrize("error", UNEXPECTED)
def test_unexpected_error_after_popen_stops_the_process_and_removes_the_secret_file(tmp_path, monkeypatch, caplog, error):
    caplog.set_level(logging.DEBUG)
    proc = FakeProc()
    calls = install(monkeypatch, [proc], raiser(error))
    e = adapter(tmp_path)
    with pytest.raises(type(error)):                       # the exception itself still propagates, unchanged
        e.start()
    assert len(calls) == 1, "an unexpected error is not retried (behaviour unchanged)"
    assert proc.kills == 1 and proc.poll() is not None, "the started aria2 process must be stopped"
    assert not conf_exists(e)
    assert not e.is_alive() and e.pid is None and e._orphan is None
    assert_no_secret(tmp_path, e._secret, caplog.text, str(error))
    e.stop()
    e.stop()                                               # stop() after a failed start is safe, also repeated


def test_a_bad_rpc_response_after_popen_stops_the_process(tmp_path, monkeypatch):
    proc = FakeProc()
    install(monkeypatch, [proc], lambda self, *a, **k: {})            # no "version" key: KeyError while processing
    e = adapter(tmp_path)
    with pytest.raises(KeyError):
        e.start()
    assert proc.kills == 1 and not conf_exists(e) and not e.is_alive()


def test_an_error_creating_the_rpc_client_after_popen_stops_the_process(tmp_path, monkeypatch):
    proc = FakeProc()
    install(monkeypatch, [proc], lambda self, *a, **k: {"version": "1.37.0"})

    def broken_init(self, *a, **k):
        raise RuntimeError("cannot create the RPC client")
    monkeypatch.setattr(A.Aria2Rpc, "__init__", broken_init)
    e = adapter(tmp_path)
    with pytest.raises(RuntimeError):
        e.start()
    assert proc.kills == 1 and not conf_exists(e) and not e.is_alive() and e._rpc is None


def test_the_process_is_stopped_BEFORE_the_secret_file_is_deleted(tmp_path, monkeypatch):
    events = []
    proc = FakeProc(events=events)
    install(monkeypatch, [proc], raiser(RuntimeError("x")))
    real_remove = A.Aria2Adapter._remove_conf

    def spy(self):
        events.append(("remove_conf", proc.returncode))               # returncode set => the process was already stopped
        return real_remove(self)
    monkeypatch.setattr(A.Aria2Adapter, "_remove_conf", spy)
    e = adapter(tmp_path)
    with pytest.raises(RuntimeError):
        e.start()
    kinds = [k for k, _ in events]
    assert kinds.index("kill") < kinds.index("remove_conf")
    assert ("remove_conf", -9) in events, "the secret file was removed while the process was still running"


def test_kill_is_not_called_on_a_process_that_already_exited(tmp_path, monkeypatch):
    proc = FakeProc(exited=2)                                          # aria2 died by itself right after start
    calls = install(monkeypatch, [proc, FakeProc(exited=2), FakeProc(exited=2)], raiser(RuntimeError("never reached")))
    e = adapter(tmp_path)
    with pytest.raises(EngineUnavailable, match="exited immediately"):
        e.start()
    assert len(calls) == 3 and proc.kills == 0
    assert e._terminate(FakeProc(exited=0)) is True                    # direct check of the helper too


# ------------------------------------------------------------------ retries: unchanged behaviour
def test_engine_unavailable_is_still_retried_three_times_and_every_process_is_stopped(tmp_path, monkeypatch):
    procs = [FakeProc() for _ in range(3)]                             # alive but mute: readiness times out each time
    calls = install(monkeypatch, procs, raiser(EngineUnavailable("no answer")))
    e = adapter(tmp_path)
    with pytest.raises(EngineUnavailable, match="could not start aria2"):
        e.start()
    assert len(calls) == 3
    assert [p.kills for p in procs] == [1, 1, 1] and all(p.poll() is not None for p in procs)
    assert not conf_exists(e) and e._orphan is None


def test_security_failures_are_still_not_retried_and_never_reach_popen(tmp_path, monkeypatch):
    calls = install(monkeypatch, [FakeProc()], lambda self, *a, **k: pytest.fail("RPC must not be used"))
    monkeypatch.setattr(A, "_is_windows", lambda: True)
    monkeypatch.setattr(A, "_run_icacls", lambda args: 5)
    monkeypatch.setenv("USERNAME", "Ali")
    e = adapter(tmp_path)
    with pytest.raises(EngineSecurityError):
        e.start()
    assert calls == []                                                 # no process was ever started


def test_the_stdout_log_handle_is_closed_after_a_failed_start(tmp_path, monkeypatch):
    install(monkeypatch, [FakeProc()], raiser(RuntimeError("x")))
    e = adapter(tmp_path)
    with pytest.raises(RuntimeError):
        e.start()
    os.remove(os.path.join(e.data_dir, "aria2.stdout.log"))            # impossible on Windows while a handle is still open


# ------------------------------------------------------------------ a process that cannot be stopped is never forgotten
def test_a_process_that_cannot_be_killed_keeps_its_reference_and_blocks_a_second_engine(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    stubborn = FakeProc(kill_error=PermissionError(5, "access denied"))
    second = FakeProc()
    calls = install(monkeypatch, [stubborn, second], raiser(RuntimeError("boom")))
    e = adapter(tmp_path)
    with pytest.raises(RuntimeError):
        e.start()
    assert e._orphan is stubborn, "the reference to the surviving process was lost"
    assert not e.is_alive() and e.pid is None and not conf_exists(e)    # not usable, secret gone
    assert "could not be stopped" in caplog.text
    assert_no_secret(tmp_path, e._secret, caplog.text)
    with pytest.raises(EngineUnavailable, match="could not be stopped"):
        e.start()                                                       # must NOT start a second engine on top of it
    assert len(calls) == 1 and second.kills == 0
    assert e._orphan is stubborn
    stubborn.kill_error = None                                          # the OS now lets us kill it
    e.stop()                                                            # stop() retries the orphan
    assert stubborn.poll() is not None and e._orphan is None
    install_ok = lambda self, *a, **k: {"version": "1.37.0"}
    monkeypatch.setattr(A.Aria2Rpc, "call", install_ok)
    e.start()                                                           # and a fresh start is possible again
    assert len(calls) == 2 and e.is_alive()
    e.stop()


def test_stop_does_not_forget_a_process_that_survives(tmp_path, monkeypatch):
    stubborn = FakeProc(survives_kill=True)
    install(monkeypatch, [stubborn], lambda self, method, *a, **k: {"version": "1.37.0"} if method == "aria2.getVersion"
            else (_ for _ in ()).throw(RuntimeError("shutdown refused")))
    e = adapter(tmp_path)
    e.start()
    assert e.is_alive() and conf_exists(e)
    e.stop()
    assert e._orphan is stubborn and e._proc is None and not conf_exists(e)    # secret removed, process remembered
    stubborn.survives_kill = False
    e.stop()                                                                   # second stop() finishes the job
    assert stubborn.poll() is not None and e._orphan is None


# ------------------------------------------------------------------ a REAL operating-system process (every OS)
def test_a_real_child_process_is_terminated_after_an_unexpected_error(tmp_path, monkeypatch):
    spawned = []
    real_popen = subprocess.Popen

    def popen(args, *a, **k):
        p = real_popen([sys.executable, "-c", "import time; time.sleep(120)"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        spawned.append(p)
        return p
    monkeypatch.setattr(A.subprocess, "Popen", popen)
    monkeypatch.setattr(A.Aria2Rpc, "call", raiser(RuntimeError("unexpected failure")))
    e = adapter(tmp_path)
    try:
        with pytest.raises(RuntimeError):
            e.start()
        assert len(spawned) == 1
        spawned[0].wait(timeout=15)                                    # raises if the child is still running
        assert spawned[0].poll() is not None
        assert not conf_exists(e) and not e.is_alive() and e._orphan is None
        e.stop()
    finally:
        for p in spawned:
            if p.poll() is None:
                p.kill()
