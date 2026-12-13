"""Traces a long name from DownloadManager.add_url to the engine call (no aria2 needed): the name that is
SENT to the engine must be the stored name, short enough, and keep its extension."""
import os

import pytest
from odm.core.models import Status
from odm.database.db import Database
from odm.downloads.manager import DownloadManager
from odm.engines.base import DownloadEngine
from odm.security.paths import name_limits, utf16_len


class RecordingEngine(DownloadEngine):
    def __init__(self):
        self.calls = []
    def start(self): pass
    def stop(self): pass
    def is_alive(self): return True
    def version(self): return "fake"
    def add(self, url, directory, out="", connections=8, speed_limit=0, paused=False):
        self.calls.append({"url": url, "dir": directory, "out": out})
        return f"gid{len(self.calls)}"
    def pause(self, gid): pass
    def resume(self, gid): pass
    def remove(self, gid): pass
    def forget(self, gid): pass
    def snapshot(self): return []


@pytest.mark.parametrize("name,ext", [("ن" * 400 + ".bin", ".bin"), ("a" * 400 + ".pdf", ".pdf"),
                                      ("word " * 100 + ".zip", ".zip"), ("ملف " * 120 + ".tar.gz", ".tar.gz")])
def test_name_sent_to_engine_equals_stored_name_and_fits(name, ext, tmp_path):
    engine = RecordingEngine()
    mgr = DownloadManager(Database(str(tmp_path / "t.db")), engine, str(tmp_path / "dl"))
    task = mgr.add_url("http://127.0.0.1:1/file", filename=name)
    sent = engine.calls[0]["out"]
    assert sent == task.requested_name == task.filename == mgr.get(task.id).requested_name  # one single truth
    units, nbytes = name_limits(str(tmp_path / "dl"))
    assert len(sent.encode()) <= nbytes and utf16_len(sent) <= units
    assert sent.endswith(ext) and sent != ext
    assert os.sep not in sent and "/" not in sent
    assert engine.calls[0]["dir"] == str(tmp_path / "dl")
    assert task.status is Status.QUEUED
