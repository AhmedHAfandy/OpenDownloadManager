import sqlite3
import pytest
from odm.core.models import LIVE_STATES, Status
from odm.database.db import SCHEMA_VERSION, Database


def test_schema_and_integrity(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    assert db.schema_version() == SCHEMA_VERSION
    assert db.integrity_check()
    db.close()


def test_insert_get_update_delete(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    t = db.insert_task(url="http://a/b", filename="b", directory="/x")
    assert t.id == 1 and t.status is Status.QUEUED and t.added_at
    db.update_task(t.id, status=Status.DOWNLOADING, completed_bytes=5, total_bytes=10)
    t2 = db.get_task(t.id)
    assert t2.status is Status.DOWNLOADING and t2.progress == 50.0
    db.delete_task(t.id)
    assert db.get_task(t.id) is None


def test_unknown_column_rejected(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    t = db.insert_task(url="http://a/b")
    with pytest.raises(KeyError):
        db.update_task(t.id, **{"status=1; DROP TABLE downloads; --": 1})


def test_persists_across_reopen_and_migration_is_idempotent(tmp_path):
    p = str(tmp_path / "t.db")
    db = Database(p)
    db.insert_task(url="http://a/1")
    db.set_setting("lang", "ar")
    db.close()
    db = Database(p)
    assert len(db.list_tasks()) == 1 and db.get_setting("lang") == "ar"
    assert db.schema_version() == SCHEMA_VERSION


def test_newer_schema_refused(tmp_path):
    p = str(tmp_path / "t.db")
    Database(p).close()
    c = sqlite3.connect(p)
    c.execute("PRAGMA user_version=99")
    c.commit()
    c.close()
    with pytest.raises(RuntimeError):
        Database(p)


def test_one_corrupt_row_does_not_hide_the_others(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    db.insert_task(url="http://a/1")
    db.conn.execute("INSERT INTO downloads(url,status,added_at) VALUES('http://bad','garbage','x')")
    db.conn.commit()
    db.insert_task(url="http://a/3")
    urls = [t.url for t in db.list_tasks()]
    assert urls == ["http://a/1", "http://a/3"]


def test_filter_by_status(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    db.insert_task(url="u1", status=Status.COMPLETED)
    db.insert_task(url="u2", status=Status.PAUSED)
    assert [t.url for t in db.list_tasks(LIVE_STATES)] == ["u2"]


def test_error_log_bounded_and_recent(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    for i in range(1100):
        db.log_error("op", "E", i, f"m{i}")
    assert len(db.recent_errors(5000)) <= 1001
    assert db.recent_errors(1)[0]["code"] == 1099
