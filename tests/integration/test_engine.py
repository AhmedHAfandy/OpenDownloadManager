"""Tests the aria2 adapter + JSON-RPC against the local test server."""
import os
import sys
import time

import pytest
from conftest import MB, wait_until
from odm.engines.aria2_rpc import Aria2Rpc, RpcError
from odm.engines.base import EngineUnavailable
from support import procnet
from support.server import sha256_file, sha256_of

pytestmark = pytest.mark.needs_aria2


def item(engine, gid):
    return next(i for i in engine.snapshot() if i.gid == gid)


def wait_state(engine, gid, *states, timeout=40):
    return wait_until(lambda: (lambda i: i if i.state in states else None)(item(engine, gid)), timeout, 0.2,
                      f"engine state {states}")


def test_engine_connects_and_reports_version(engine):
    assert engine.is_alive()
    assert engine.version().startswith("1.")


def test_wrong_rpc_secret_is_rejected(engine):
    bad = Aria2Rpc(engine.port, "not-the-secret")
    with pytest.raises(RpcError):
        bad.call("aria2.getVersion")


def test_rpc_client_refuses_non_loopback_host():
    with pytest.raises(ValueError):
        Aria2Rpc(6800, "x", host="192.168.1.5")


def test_rpc_listens_on_loopback_only(engine):
    # Works on Linux (/proc) and Windows (netstat -ano): the sockets are looked up BY PROCESS ID, so another
    # program listening on the same port number cannot make this pass or fail by accident.
    socks = procnet.listening_sockets(engine.pid)
    assert ("TCP" in {p for p, _a, _port in socks}), f"no listening TCP socket found for the engine: {socks}"
    assert any(p == "TCP" and port == engine.port for p, _a, port in socks), \
        f"the RPC port {engine.port} is not among the engine's listening sockets: {socks}"
    not_local = [x for x in socks if not procnet.is_loopback(x[1])]
    assert not not_local, f"engine is reachable from other interfaces: {not_local}"
    assert not [x for x in socks if x[1] in procnet.WILDCARD], f"wildcard listener found: {socks}"


def test_secret_is_not_on_the_command_line(engine):
    cmdline = procnet.command_line(engine.pid)
    # prove the OS really returned THIS process's command line before concluding anything from its content
    assert "--conf-path" in cmdline and os.path.basename(engine.binary).lower().replace(".exe", "") in cmdline.lower(), cmdline
    assert engine._secret not in cmdline
    ok, detail = procnet.private_to_current_user(engine._conf)     # POSIX mode 0600 / Windows ACL
    assert ok, detail


def test_secret_file_removed_on_stop(aria2_bin, tmp_path):
    from conftest import make_engine
    e = make_engine(aria2_bin, tmp_path)
    e.start()
    assert os.path.exists(e._conf)
    e.stop()
    assert not os.path.exists(e._conf) and not e.is_alive()


def test_multi_connection_download_matches_sha256(engine, server, tmp_path):
    size = 20 * MB
    gid = engine.add(f"{server.base}/data/{size}", str(tmp_path), out="multi.bin", connections=4)
    done = wait_state(engine, gid, "complete", "error")
    assert done.state == "complete", done
    assert os.path.getsize(tmp_path / "multi.bin") == size
    assert sha256_file(tmp_path / "multi.bin") == sha256_of(size)
    assert len(server.ranged_gets()) >= 2, "file was not split into parallel range requests"
    assert server.max_active >= 2, "no parallel connections observed on the server"


def test_server_without_range_support_uses_single_connection_and_stays_intact(engine, server, tmp_path):
    size = 8 * MB
    gid = engine.add(f"{server.base}/norange/{size}", str(tmp_path), out="norange.bin", connections=4)
    done = wait_state(engine, gid, "complete", "error")
    assert done.state == "complete", done
    assert sha256_file(tmp_path / "norange.bin") == sha256_of(size)
    # aria2 optimistically probes with Range requests; a server that ignores them answers 200 with the
    # full body and aria2 must discard the extra streams. Requirement: file intact, waste bounded.
    assert server.bytes_sent < size * 2, f"too much wasted traffic: {server.bytes_sent} bytes for {size}"


def test_pause_stops_progress_and_resume_finishes_intact(engine, server, tmp_path):
    size = 12 * MB
    gid = engine.add(f"{server.base}/slow/{size}?bps=400000", str(tmp_path), out="p.bin", connections=4)
    wait_until(lambda: item(engine, gid).completed > 300_000, 20, 0.1, "some progress")
    engine.pause(gid)
    paused = wait_state(engine, gid, "paused")
    time.sleep(1.5)
    after = item(engine, gid)
    assert after.state == "paused"  # (aria2 keeps a stale speed value here; the manager zeroes it)
    assert after.completed == paused.completed, "bytes kept arriving while paused"
    assert 0 < after.completed < size
    engine.resume(gid)
    done = wait_state(engine, gid, "complete", "error", timeout=60)
    assert done.state == "complete", done
    assert sha256_file(tmp_path / "p.bin") == sha256_of(size)


def test_http_404_is_reported_as_error(engine, server, tmp_path):
    gid = engine.add(f"{server.base}/status/404", str(tmp_path), out="nf.bin")
    done = wait_state(engine, gid, "error", "complete", timeout=30)
    assert done.state == "error" and done.error_code in (3, 4)  # 4 = max-file-not-found reached


def test_connection_refused_is_an_error(engine, tmp_path):
    gid = engine.add("http://127.0.0.1:9/never.bin", str(tmp_path), out="x.bin")
    done = wait_state(engine, gid, "error", "complete", timeout=40)
    from odm.core.errors import friendly_error
    assert done.state == "error"
    assert "could not connect" in friendly_error(done.error_code, done.error_message).lower()


def test_connection_dropped_midway_is_retried_and_file_is_correct(engine, server, tmp_path):
    size = 6 * MB
    gid = engine.add(f"{server.base}/drop/{size}", str(tmp_path), out="drop.bin", connections=1)
    done = wait_state(engine, gid, "complete", "error", timeout=60)
    assert done.state == "complete", done
    assert sha256_file(tmp_path / "drop.bin") == sha256_of(size)
    assert server.drops_left == 0


def test_operations_fail_cleanly_when_engine_is_stopped(aria2_bin, tmp_path):
    from conftest import make_engine
    e = make_engine(aria2_bin, tmp_path)
    with pytest.raises(EngineUnavailable):
        e.snapshot()
