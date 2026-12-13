import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from odm.app.config import find_aria2
from odm.database.db import Database
from odm.downloads.manager import DownloadManager
from odm.engines.aria2_adapter import Aria2Adapter
from odm.core.models import Status
from support.server import TestServer

MB = 1024 * 1024


@pytest.fixture(scope="session")
def server():
    s = TestServer().start()
    yield s
    s.stop()


@pytest.fixture(autouse=True)
def _reset_server(request):
    if "server" in request.fixturenames:
        request.getfixturevalue("server").reset()


@pytest.fixture(scope="session")
def aria2_bin():
    path = find_aria2()
    if not path:
        pytest.skip("aria2c not available: test NOT executed")
    return path


def make_engine(aria2_bin, data_dir, **kw):
    kw.setdefault("max_tries", 2)
    kw.setdefault("retry_wait", 1)
    kw.setdefault("max_file_not_found", 1)
    return Aria2Adapter(aria2_bin, str(data_dir), **kw)


@pytest.fixture
def engine(aria2_bin, tmp_path):
    e = make_engine(aria2_bin, tmp_path / "engine")
    e.start()
    yield e
    e.stop()


@pytest.fixture
def make_manager(aria2_bin, tmp_path):
    """Factory so a test can build a second manager on the same folders (restart tests)."""
    created = []

    def factory(**engine_kw):
        db = Database(str(tmp_path / "odm.db"))
        eng = make_engine(aria2_bin, tmp_path / "engine", **engine_kw)
        mgr = DownloadManager(db, eng, str(tmp_path / "dl"))
        mgr.start()
        created.append(mgr)
        return mgr

    yield factory
    for m in created:
        try:
            m.engine.stop()
            m.db.close()
        except Exception:
            pass


@pytest.fixture
def manager(make_manager):
    return make_manager()


def wait_until(cond, timeout=30.0, step=0.1, msg="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = cond()
        if value:
            return value
        time.sleep(step)
    raise AssertionError(f"timed out waiting for {msg}")


def wait_task(manager, task_id, *statuses, timeout=40.0):
    def check():
        manager.sync()
        t = manager.get(task_id)
        return t if t.status in statuses else None
    return wait_until(check, timeout, 0.2, f"task {task_id} -> {[s.value for s in statuses]}")
