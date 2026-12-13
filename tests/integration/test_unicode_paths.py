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
        assert os.path.samefile(done.file_path, dl / "تقرير نهائي 2026.bin")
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


LONG_NAMES = {
    "arabic_400_chars": ("ن" * 400 + ".bin", ".bin"),
    "english_long_pdf": ("report-" + "x" * 400 + ".pdf", ".pdf"),
    "spaces_long_zip": ("my long file name " * 25 + ".zip", ".zip"),
    "arabic_multipart_ext": ("ملف اختبار طويل " * 30 + ".tar.gz", ".tar.gz"),
}


@pytest.mark.parametrize("label", LONG_NAMES)
def test_long_names_really_download_with_correct_content(label, manager, server, tmp_path):
    name, ext = LONG_NAMES[label]
    t = manager.add_url(f"{server.base}/data/{MB}", filename=name)
    done = wait_task(manager, t.id, Status.COMPLETED)
    # the file exists, has the right content, keeps its extension and the stored name is the real on-disk name
    assert os.path.isfile(done.file_path)
    assert os.path.samefile(os.path.dirname(done.file_path), tmp_path / "dl")
    assert os.path.basename(done.file_path) == done.filename and done.filename.endswith(ext)
    assert len(done.filename.encode()) <= 200
    assert sha256_file(done.file_path) == sha256_of(MB)
    assert os.path.getsize(done.file_path) == MB
    assert not os.path.exists(done.file_path + ".aria2"), "control file must be gone after completion"
