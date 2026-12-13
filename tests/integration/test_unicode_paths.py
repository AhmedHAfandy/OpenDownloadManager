"""Arabic / spaces everywhere: data dir, download dir and requested file name go through RPC."""
import os

import pytest
from conftest import MB, make_engine, wait_until
from odm.core.models import Status
from odm.database.db import Database
from odm.downloads.manager import DownloadManager
from conftest import wait_task
from support.server import sha256_file, sha256_of

pytestmark = pytest.mark.needs_aria2


def test_arabic_data_dir_download_dir_and_requested_name(aria2_bin, server, tmp_path):
    data = tmp_path / "بيانات المستخدم ODM"          # Arabic + space, like a Windows profile with an Arabic name
    dl = tmp_path / "تنزيلات عربية" / "مجلد فرعي"
    db = Database(str(data / "odm.db")) if data.mkdir() is None else None
    mgr = DownloadManager(db, make_engine(aria2_bin, data / "engine"), str(dl))
    mgr.start()
    try:
        t = mgr.add_url(f"{server.base}/data/{2 * MB}", filename="تقرير نهائي 2026.bin")
        done = wait_task(mgr, t.id, Status.COMPLETED)
        assert done.filename == "تقرير نهائي 2026.bin"
        assert done.file_path == str(dl / "تقرير نهائي 2026.bin")
        assert sha256_file(done.file_path) == sha256_of(2 * MB)
        # the config file with the secret was written as UTF-8 in the Arabic folder and removed afterwards
    finally:
        mgr.shutdown()
        mgr.db.close()
    assert not os.path.exists(data / "engine" / "aria2.conf")


def test_overlong_requested_name_is_shortened_not_failed(manager, server, tmp_path):
    t = manager.add_url(f"{server.base}/data/{MB}", filename="ن" * 400 + ".bin")
    done = wait_task(manager, t.id, Status.COMPLETED)
    assert done.filename.endswith(".bin") and sha256_file(done.file_path) == sha256_of(MB)
