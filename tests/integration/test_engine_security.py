"""Security properties of the aria2 engine, checked on the REAL process (Linux and Windows).
Nothing here is skipped for any operating system. See tests/support/procnet.py for how a real process is inspected."""
import logging
import os
import socket
import sqlite3
import sys

import pytest
from conftest import make_engine, wait_task
from odm.app import layout as L
from odm.app import logging_setup
from odm.app.session import open_session
from odm.core.models import Status
from odm.database.db import Database
from odm.downloads.manager import DownloadManager
from odm.engines.aria2_adapter import Aria2Adapter
from odm.engines.aria2_rpc import Aria2Rpc, RpcError
from odm.engines.base import EngineSecurityError, EngineUnavailable
from support import procnet

pytestmark = pytest.mark.needs_aria2


# ---------------------------------------------------------------- loopback only
def test_every_socket_of_the_engine_is_on_loopback_tcp_and_udp(engine):
    socks = procnet.listening_sockets(engine.pid)
    assert socks, "no sockets found for the engine process: the inspection itself failed"
    assert [x for x in socks if procnet.is_loopback(x[1]) and x[0] == "TCP" and x[2] == engine.port], socks
    assert [x for x in socks if not procnet.is_loopback(x[1])] == [], socks          # no 0.0.0.0, no ::, no LAN address
    assert not [x for x in socks if x[0] == "UDP"], f"unexpected UDP listener (DHT/LPD?): {socks}"


def test_rpc_port_is_reachable_on_loopback_but_not_through_a_network_address(engine):
    # (no extra listener is opened by this test; it only connects to the engine's port)
    assert socket.create_connection(("127.0.0.1", engine.port), timeout=5).close() is None   # ODM's own path works
    ip = procnet.non_loopback_ipv4()
    assert ip, "this machine has no non-loopback IPv4 address, so this check cannot run; run it on a networked machine"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(5)
        err = s.connect_ex((ip, engine.port))
    assert err != 0, f"the engine accepted a connection through {ip}:{engine.port}"


def test_odm_talks_to_the_engine_locally_with_the_right_secret(engine):
    assert engine.version().startswith("1.")
    assert Aria2Rpc(engine.port, engine._secret).call("aria2.getVersion")["version"] == engine.version()


# ---------------------------------------------------------------- secret handling
def test_rpc_rejects_missing_empty_wrong_and_altered_secrets(engine):
    good = engine._secret
    for bad in ("", "wrong", good[:-1], good + "x", good.swapcase() if good.swapcase() != good else good[::-1]):
        with pytest.raises(RpcError):
            Aria2Rpc(engine.port, bad).call("aria2.getVersion")
    anonymous = Aria2Rpc(engine.port, good)._post({"jsonrpc": "2.0", "id": "1", "method": "aria2.getVersion", "params": []})
    assert "error" in anonymous and "result" not in anonymous              # no token at all


def test_secret_file_exists_only_while_the_engine_runs_and_is_private(aria2_bin, tmp_path):
    e = make_engine(aria2_bin, tmp_path)
    e.start()
    ok, detail = procnet.private_to_current_user(e._conf)
    assert os.path.exists(e._conf) and ok, detail
    e.stop()
    assert not os.path.exists(e._conf)


def test_secret_file_is_removed_after_a_hard_crash_followed_by_stop(aria2_bin, tmp_path):
    e = make_engine(aria2_bin, tmp_path)
    e.start()
    e._proc.kill()                                  # TerminateProcess / SIGKILL: nothing gets a chance to clean up
    e._proc.wait(10)
    assert os.path.exists(e._conf)                  # the crash itself leaves the file...
    e.stop()
    assert not os.path.exists(e._conf)              # ...and stop() removes it


# ---------------------------------------------------------------- engine failing to start
def secret_files(folder):
    return [f for f in os.listdir(folder) if f.endswith(".conf")]


def test_missing_engine_binary_fails_cleanly_and_leaves_no_secret_file(tmp_path):
    e = Aria2Adapter(str(tmp_path / "no-such-aria2"), str(tmp_path / "data"))
    with pytest.raises(EngineUnavailable) as exc:
        e.start()
    assert not e.is_alive() and secret_files(tmp_path / "data") == []
    e.stop()                                        # stop() after a failed start must be harmless
    assert e._secret not in str(exc.value)


def test_engine_that_exits_immediately_fails_cleanly_and_leaves_no_secret_file(tmp_path):
    e = Aria2Adapter(sys.executable, str(tmp_path / "data"))      # python rejects --conf-path and exits at once
    with pytest.raises(EngineUnavailable) as exc:
        e.start()
    assert not e.is_alive() and secret_files(tmp_path / "data") == []
    assert e._secret not in str(exc.value)
    e.stop()


def test_failed_engine_start_releases_the_lock_and_the_database(aria2_bin, tmp_path):
    layout = L.Layout("custom", str(tmp_path / "data"))
    with pytest.raises(EngineUnavailable):
        open_session(layout, sys.executable, str(tmp_path / "dl"))
    os.remove(tmp_path / "data" / "odm.db")         # impossible on Windows if the database handle was left open
    session = open_session(layout, aria2_bin, str(tmp_path / "dl"))    # impossible if the lock was left held
    session.close()


def test_manager_survives_an_engine_that_cannot_be_restarted(aria2_bin, tmp_path, server):
    db = Database(str(tmp_path / "odm.db"))
    engine = make_engine(aria2_bin, tmp_path / "engine")
    mgr = DownloadManager(db, engine, str(tmp_path / "dl"))
    mgr.start()
    try:
        task = mgr.add_url(f"{server.base}/data/1048576/keep.bin", start_now=False)
        real_binary = engine.binary
        engine._proc.kill()
        engine.binary = str(tmp_path / "gone")
        with pytest.raises(EngineUnavailable):      # a clear, catchable error, not a crash or a hang
            mgr.sync()
        assert mgr.get(task.id).url.endswith("keep.bin") and db.integrity_check()   # data untouched
        engine.binary = real_binary                 # the engine becomes startable again: the manager recovers
        mgr.sync()
        assert engine.is_alive() and mgr.get(task.id).status is Status.PAUSED
    finally:
        mgr.shutdown()
        db.close()


# ---------------------------------------------------------------- leaks
def test_secret_never_appears_in_logs_errors_or_the_database(aria2_bin, server, tmp_path, caplog):
    data = tmp_path / "data"
    data.mkdir()
    root = logging.getLogger()
    before = set(root.handlers)
    logging_setup.setup(str(data))                                  # the real file logger with its redaction filter
    added = [h for h in root.handlers if h not in before]
    caplog.set_level(logging.DEBUG)
    db = Database(str(data / "odm.db"))
    engine = make_engine(aria2_bin, data)
    mgr = DownloadManager(db, engine, str(tmp_path / "dl"))
    mgr.start()
    secrets_seen, messages = {engine._secret}, []
    try:
        for bad in ("wrong-secret", ""):                            # unauthorised calls
            with pytest.raises(RpcError) as exc:
                Aria2Rpc(engine.port, bad).call("aria2.getVersion")
            messages.append(str(exc.value))
        t = mgr.add_url(f"{server.base}/status/404")                # a failed download -> error log + DB rows
        wait_task(mgr, t.id, Status.FAILED)
        engine._proc.kill()                                         # crash -> recovery with a NEW secret
        mgr.sync()
        secrets_seen.add(engine._secret)
        assert len(secrets_seen) == 2
        with pytest.raises(EngineUnavailable) as exc:               # engine that cannot be started
            Aria2Adapter(str(tmp_path / "nope"), str(tmp_path / "d2")).start()
        messages.append(str(exc.value))
    finally:
        mgr.shutdown()
        db.close()
    with pytest.raises(EngineUnavailable) as exc:                   # a call into a stopped engine
        engine.snapshot()
    messages.append(str(exc.value))
    for h in added:
        root.removeHandler(h)
        h.close()

    corpus = [caplog.text, "\n".join(messages)]
    for name in os.listdir(data):                                   # every file the program wrote (conf is gone)
        path = data / name
        if path.is_file() and not name.startswith("odm.db"):
            corpus.append(path.read_bytes().decode("utf-8", "replace"))
    con = sqlite3.connect(data / "odm.db")
    corpus.append("\n".join(con.iterdump()))
    errors = con.execute("SELECT COUNT(*) FROM error_log").fetchone()[0]
    con.close()
    assert errors >= 2 and (data / "odm.log").stat().st_size > 0 and len(caplog.text) > 0     # we really scanned something
    assert not (data / "aria2.conf").exists()
    for secret in secrets_seen:
        leaks = [i for i, text in enumerate(corpus) if secret in text]
        assert not leaks, f"RPC secret found in corpus item(s) {leaks} (0=log records, 1=error messages, rest=files/db)"


# ---------------------------------------------------------------- fail-closed secret file (REAL, every OS)
def test_a_stale_secret_file_with_loose_permissions_is_replaced_not_reused(aria2_bin, tmp_path):
    """A file left by an older run may have wide-open permissions. Creating a file with mode/ACL 'at creation' does
    nothing for an EXISTING file, so the program must delete it and create a new one. On Windows this makes the OS
    state real: the old file gets an explicit entry for the broad 'Users' group first."""
    data = tmp_path / "data"
    data.mkdir()
    conf = data / "aria2.conf"
    conf.write_text("# old run\nrpc-secret=OLD-SECRET-FROM-AN-EARLIER-RUN\n", encoding="utf-8")
    if procnet.WIN:
        import subprocess
        assert subprocess.run(["icacls", str(conf), "/grant", "*S-1-5-32-545:(R)"], capture_output=True).returncode == 0
    else:
        os.chmod(conf, 0o666)
    assert not procnet.private_to_current_user(str(conf))[0], "precondition: the stale file really is loose"
    e = make_engine(aria2_bin, data)
    e.start()
    try:
        text = conf.read_text(encoding="utf-8")
        assert "OLD-SECRET" not in text and e._secret in text                 # replaced, not appended/reused
        ok, detail = procnet.private_to_current_user(str(conf))
        assert ok, detail                                                      # exact policy, read back from the OS
    finally:
        e.stop()
    assert not conf.exists()


def test_engine_refuses_to_start_when_the_old_secret_file_cannot_be_removed(aria2_bin, tmp_path):
    """Deterministic on every OS: a DIRECTORY sits where the secret file must be created, so it can neither be deleted
    as a file nor replaced. The engine must not start and no secret may be written anywhere."""
    data = tmp_path / "data"
    (data / "aria2.conf").mkdir(parents=True)
    e = make_engine(aria2_bin, data)
    with pytest.raises(EngineSecurityError) as exc:
        e.start()
    assert e.pid is None and not e.is_alive()                                  # no aria2 process was ever started
    assert e._secret not in str(exc.value)
    for root, _dirs, files in os.walk(data):
        for f in files:
            with open(os.path.join(root, f), "rb") as fh:
                assert e._secret.encode() not in fh.read()
    e.stop()


# ---------------------------------------------------------------- life cycle with the REAL aria2 (every OS)
def test_unexpected_error_after_aria2_started_leaves_no_process_and_no_secret_file(aria2_bin, tmp_path, monkeypatch):
    """The real aria2 is started by the real adapter; the RPC step then fails with an UNEXPECTED error type
    (not EngineUnavailable). The aria2 process must be gone and the secret file deleted."""
    import subprocess
    started = []
    real_popen = subprocess.Popen

    def spy(args, *a, **k):
        proc = real_popen(args, *a, **k)
        started.append(proc)
        return proc
    monkeypatch.setattr("odm.engines.aria2_adapter.subprocess.Popen", spy)
    monkeypatch.setattr(Aria2Rpc, "call", lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("unexpected failure")))
    e = make_engine(aria2_bin, tmp_path / "data")
    try:
        with pytest.raises(RuntimeError):
            e.start()
        assert len(started) == 1 and started[0].pid
        started[0].wait(timeout=15)                              # raises TimeoutExpired if aria2 is still running
        assert started[0].poll() is not None, "the real aria2 process was left running"
        assert not os.path.exists(e._conf) and not e.is_alive() and e._orphan is None
        assert e._secret not in (tmp_path / "data" / "aria2.stdout.log").read_text(errors="replace")
        e.stop()                                                  # safe after the failure
    finally:
        for proc in started:
            if proc.poll() is None:
                proc.kill()
