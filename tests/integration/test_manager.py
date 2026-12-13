"""End-to-end through DownloadManager + SQLite + aria2 + local server."""
import os

import pytest
from conftest import MB, wait_task, wait_until
from odm.core.models import Status
from odm.downloads.manager import DuplicateUrlError, InvalidUrlError
from support.server import sha256_file, sha256_of

pytestmark = pytest.mark.needs_aria2


def test_add_download_completes_and_is_recorded(manager, server, tmp_path):
    size = 10 * MB
    t = manager.add_url(f"{server.base}/data/{size}/archive.zip", connections=4)
    assert t.status in (Status.QUEUED, Status.DOWNLOADING) and t.category == "archives"
    done = wait_task(manager, t.id, Status.COMPLETED)
    assert done.total_bytes == size and done.completed_bytes == size and done.completed_at
    assert done.filename == "archive.zip" and done.speed == 0 and done.connections == 0
    assert sha256_file(done.file_path) == sha256_of(size)
    assert os.path.samefile(os.path.dirname(done.file_path), tmp_path / "dl")  # same folder, whatever the separators
    assert manager.stats()["completed"] == 1


def test_invalid_url_is_rejected_with_reason(manager):
    with pytest.raises(InvalidUrlError) as e:
        manager.add_url("not a url")
    assert e.value.message
    assert manager.list_tasks() == []


def test_duplicate_link_detected_then_redownload_keeps_both_files(manager, server):
    url = f"{server.base}/data/{2 * MB}/dup.bin"
    a = manager.add_url(url)
    wait_task(manager, a.id, Status.COMPLETED)
    with pytest.raises(DuplicateUrlError) as e:
        manager.add_url(url)
    assert e.value.existing.id == a.id
    assert manager.add_url(url, duplicate="skip").id == a.id
    b = manager.add_url(url, duplicate="redownload")
    b = wait_task(manager, b.id, Status.COMPLETED)
    a = manager.get(a.id)
    assert not os.path.samefile(a.file_path, b.file_path)  # two distinct files, not one path spelled twice
    assert os.path.exists(a.file_path) and os.path.exists(b.file_path)
    assert sha256_file(a.file_path) == sha256_file(b.file_path) == sha256_of(2 * MB)


def test_existing_file_is_never_overwritten(manager, server, tmp_path):
    dl = tmp_path / "dl"
    dl.mkdir(exist_ok=True)
    precious = dl / "keep.bin"
    precious.write_bytes(b"PRECIOUS")
    t = manager.add_url(f"{server.base}/data/{MB}/keep.bin")
    t = wait_task(manager, t.id, Status.COMPLETED)
    assert precious.read_bytes() == b"PRECIOUS"
    assert not os.path.samefile(t.file_path, precious) and sha256_file(t.file_path) == sha256_of(MB)


def test_arabic_and_spaces_in_names(manager, server):
    t1 = manager.add_url(f"{server.base}/arabic/{MB}")
    t1 = wait_task(manager, t1.id, Status.COMPLETED)
    assert t1.filename == "ملف اختبار.bin" and sha256_file(t1.file_path) == sha256_of(MB)
    t2 = manager.add_url(f"{server.base}/data/{MB}/my%20file%20name.bin")
    t2 = wait_task(manager, t2.id, Status.COMPLETED)
    assert t2.filename == "my file name.bin" and sha256_file(t2.file_path) == sha256_of(MB)


def test_path_traversal_in_requested_name_is_neutralised(manager, server, tmp_path):
    t = manager.add_url(f"{server.base}/data/{MB}", filename="../../evil.bin")
    t = wait_task(manager, t.id, Status.COMPLETED)
    assert os.path.samefile(os.path.dirname(t.file_path), tmp_path / "dl") and t.filename == "evil.bin"
    assert not (tmp_path.parent / "evil.bin").exists()


def test_pause_and_resume_via_manager(manager, server):
    size = 12 * MB
    t = manager.add_url(f"{server.base}/slow/{size}?bps=400000", connections=4)
    wait_until(lambda: (manager.sync(), manager.get(t.id).completed_bytes > 300_000)[1], 20, 0.2, "progress")
    manager.pause(t.id)
    manager.sync()
    p = manager.get(t.id)
    assert p.status is Status.PAUSED
    frozen = p.completed_bytes
    import time
    time.sleep(1.5)
    manager.sync()
    assert manager.get(t.id).completed_bytes == frozen and manager.get(t.id).speed == 0
    manager.resume(t.id)
    done = wait_task(manager, t.id, Status.COMPLETED, timeout=60)
    assert sha256_file(done.file_path) == sha256_of(size)


def test_failure_is_recorded_with_friendly_message_and_retry_succeeds(manager, server):
    t = manager.add_url(f"{server.base}/gate/{2 * MB}/gated.bin")
    failed = wait_task(manager, t.id, Status.FAILED)
    assert failed.error_code in (3, 4) and "not found" in failed.error_message.lower()
    assert manager.db.recent_errors(1)[0]["code"] in (3, 4)
    server.gate_open = True
    manager.retry(t.id)
    done = wait_task(manager, t.id, Status.COMPLETED)
    assert sha256_file(done.file_path) == sha256_of(2 * MB)


def test_dns_failure_message(manager):
    t = manager.add_url("http://does-not-exist.invalid/file.bin")
    failed = wait_task(manager, t.id, Status.FAILED, timeout=60)
    assert failed.error_message and "error code" not in failed.error_message.lower()


def test_cancel_removes_partial_but_keeps_completed_files(manager, server):
    ok = manager.add_url(f"{server.base}/data/{MB}/done.bin")
    ok = wait_task(manager, ok.id, Status.COMPLETED)
    slow = manager.add_url(f"{server.base}/slow/{12 * MB}?bps=300000", connections=2)
    wait_until(lambda: (manager.sync(), manager.get(slow.id).file_path)[1], 20, 0.2, "file created")
    partial = manager.get(slow.id).file_path
    assert os.path.exists(partial)
    manager.cancel(slow.id)
    manager.sync()
    assert manager.get(slow.id).status is Status.CANCELED
    assert not os.path.exists(partial) and not os.path.exists(partial + ".aria2")
    manager.cancel(ok.id)  # no-op for completed
    manager.remove_record(ok.id)
    assert os.path.exists(ok.file_path), "removing a record must not delete the file"
    assert manager.get(ok.id) is None


def test_cannot_remove_record_of_active_download(manager, server):
    t = manager.add_url(f"{server.base}/slow/{12 * MB}?bps=100000")
    with pytest.raises(ValueError):
        manager.remove_record(t.id)
    manager.cancel(t.id)


def test_add_paused_then_resume(manager, server):
    t = manager.add_url(f"{server.base}/data/{MB}/later.bin", start_now=False)
    manager.sync()
    assert manager.get(t.id).status is Status.PAUSED
    manager.resume(t.id)
    done = wait_task(manager, t.id, Status.COMPLETED)
    assert sha256_file(done.file_path) == sha256_of(MB)


def test_restore_after_program_restart_resumes_instead_of_restarting(make_manager, server):
    size = 12 * MB
    m1 = make_manager()
    t = m1.add_url(f"{server.base}/slow/{size}?bps=300000", connections=4)
    wait_until(lambda: (m1.sync(), m1.get(t.id).completed_bytes >= size * 0.4)[1], 40, 0.3, "40% progress")
    m1.shutdown()          # graceful close of the program while a download is running
    pre = m1.get(t.id)     # last state persisted by shutdown()
    m1.db.close()
    assert pre.status is not Status.COMPLETED and 0 < pre.completed_bytes < size, "precondition: still unfinished"
    served_before = server.bytes_sent
    m2 = make_manager()    # "restart": new DB connection, new engine, same folders
    restored = m2.get(t.id)
    assert restored.status in (Status.QUEUED, Status.DOWNLOADING, Status.PAUSED) and restored.gid
    done = wait_task(m2, t.id, Status.COMPLETED, timeout=90)
    assert sha256_file(done.file_path) == sha256_of(size)
    # a restart from zero would serve served_before + size (>= 1.4x); resuming serves about 1.0-1.15x
    assert server.bytes_sent < size * 1.3, f"restart re-downloaded too much ({server.bytes_sent} served for {size}, {served_before} before restart)"


def test_engine_crash_is_detected_and_download_still_correct(manager, server):
    size = 12 * MB
    t = manager.add_url(f"{server.base}/slow/{size}?bps=500000", connections=4)
    wait_until(lambda: (manager.sync(), manager.get(t.id).completed_bytes >= 2 * MB)[1], 40, 0.3, "progress")
    manager.engine._proc.kill()   # hard crash (SIGKILL / TerminateProcess): nothing is flushed
    done = wait_task(manager, t.id, Status.COMPLETED, timeout=120)
    assert sha256_file(done.file_path) == sha256_of(size), "file corrupted after engine crash"
    assert any(e["operation"] == "engine" for e in manager.db.recent_errors(20))


def test_pause_all_resume_all(manager, server):
    ids = [manager.add_url(f"{server.base}/slow/{8 * MB}/f{i}.bin?bps=200000").id for i in range(2)]
    wait_until(lambda: (manager.sync(), all(manager.get(i).completed_bytes > 0 for i in ids))[1], 30, 0.3, "progress")
    manager.pause_all()
    manager.sync()
    assert all(manager.get(i).status is Status.PAUSED for i in ids)
    manager.resume_all()
    for i in ids:
        manager.cancel(i)
