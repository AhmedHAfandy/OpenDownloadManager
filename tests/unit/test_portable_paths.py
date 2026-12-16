"""Path rewriting when a Portable folder is moved: pure logic + the database transaction."""
import os
import re
import sqlite3

import pytest
from odm.app import portable
from odm.app.layout import Layout
from odm.core.models import Status
from odm.database.db import Database


def parts(p):
    return [x for x in re.split(r"[\\/]+", p) if x]


def test_map_path_windows_flavour_is_case_insensitive_and_keeps_inner_case():
    out = portable.map_path("c:\\port\\Downloads\\ملف Test.zip", "C:\\Port", "D:\\New\\ODM")
    assert parts(out) == ["D:", "New", "ODM", "Downloads", "ملف Test.zip"]
    assert portable.map_path("C:\\Port", "C:\\Port", "D:\\N") == "D:\\N"


def test_map_path_respects_folder_boundaries_and_external_paths():
    assert portable.map_path("C:\\Portable\\x.zip", "C:\\Port", "D:\\N") is None      # 'Portable' is not inside 'Port'
    assert portable.map_path("D:\\Movies\\x.mkv", "C:\\Port", "D:\\N") is None
    assert portable.map_path("", "C:\\Port", "D:\\N") is None


def test_map_path_posix_flavour():
    assert parts(portable.map_path("/mnt/a/ODM/Downloads/f.bin", "/mnt/a/ODM", "/home/u/ODM2")) == \
        ["home", "u", "ODM2", "Downloads", "f.bin"]
    assert portable.map_path("/mnt/a/ODM-other/f.bin", "/mnt/a/ODM", "/x") is None


def test_same_root():
    assert portable.same_root("C:\\Port\\", "c:/port")
    assert not portable.same_root("C:\\Port", "D:\\Port")
    assert not portable.same_root("C:\\Port", "/home/u/Port")     # different flavour = a different machine


def seeded_db(tmp_path, root_old, ext):
    db = Database(str(tmp_path / "odm.db"))
    db.insert_task(url="u1", filename="in.bin", directory=os.path.join(root_old, "Downloads"),
                   file_path=os.path.join(root_old, "Downloads", "in.bin"), status=Status.PAUSED)
    db.insert_task(url="u2", filename="out.bin", directory=ext, file_path=os.path.join(ext, "out.bin"),
                   status=Status.COMPLETED)
    return db


def layout_for(tmp_path, root):
    return Layout("portable", str(tmp_path / "Data"), os.path.join(root, "Downloads"), root)


def test_first_run_records_the_root_and_changes_nothing(tmp_path):
    root = str(tmp_path / "A")
    db = seeded_db(tmp_path, root, str(tmp_path / "ext"))
    before = [(t.directory, t.file_path) for t in db.list_tasks()]
    res = portable.prepare(db, layout_for(tmp_path, root))
    assert res.first_run and not res.moved and db.get_setting("portable_root") == root
    assert [(t.directory, t.file_path) for t in db.list_tasks()] == before


def test_unchanged_root_makes_no_backup_and_no_changes(tmp_path):
    root = str(tmp_path / "A")
    db = seeded_db(tmp_path, root, str(tmp_path / "ext"))
    lay = layout_for(tmp_path, root)
    portable.prepare(db, lay)
    res = portable.prepare(db, lay)
    assert not res.moved and not res.backup and not (tmp_path / "Data" / "backups").exists()


def test_moved_root_backs_up_then_rewrites_only_inside_paths(tmp_path):
    old, new, ext = str(tmp_path / "A"), str(tmp_path / "B"), str(tmp_path / "external")
    db = seeded_db(tmp_path, old, ext)
    db.set_setting("portable_root", old)
    res = portable.prepare(db, layout_for(tmp_path, new))
    assert res.moved and res.rewritten == 1 and os.path.isfile(res.backup)
    inside, outside = db.list_tasks()
    assert inside.directory == os.path.join(new, "Downloads") and inside.file_path == os.path.join(new, "Downloads", "in.bin")
    assert (outside.directory, outside.file_path) == (ext, os.path.join(ext, "out.bin"))     # untouched
    assert db.get_setting("portable_root") == new and res.external_dirs == [ext]
    bk = sqlite3.connect(res.backup)                      # the backup holds the ORIGINAL data and is healthy
    assert bk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert bk.execute("SELECT directory FROM downloads ORDER BY id").fetchall()[0][0] == os.path.join(old, "Downloads")
    assert bk.execute("SELECT value FROM settings WHERE key='portable_root'").fetchone()[0] == old
    bk.close()


def test_rewrite_is_atomic_an_error_midway_changes_nothing(tmp_path):
    old = str(tmp_path / "A")
    db = seeded_db(tmp_path, old, str(tmp_path / "ext"))
    db.set_setting("portable_root", old)
    calls = {"n": 0}

    def flaky(path):
        calls["n"] += 1
        if calls["n"] > 3:
            raise RuntimeError("boom")
        return path.replace("A", "B") if path else None
    before = [(t.directory, t.file_path) for t in db.list_tasks()]
    with pytest.raises(RuntimeError):
        db.rewrite_paths(flaky, setting=("portable_root", "NEW"))
    assert [(t.directory, t.file_path) for t in db.list_tasks()] == before and db.get_setting("portable_root") == old


def test_failed_backup_aborts_before_any_change(tmp_path):
    old, new = str(tmp_path / "A"), str(tmp_path / "B")
    db = seeded_db(tmp_path, old, str(tmp_path / "ext"))
    db.set_setting("portable_root", old)
    (tmp_path / "Data").mkdir()
    (tmp_path / "Data" / "backups").write_text("a file blocks the backup folder")
    before = [(t.directory, t.file_path) for t in db.list_tasks()]
    with pytest.raises(portable.PortableMoveError, match="backup"):
        portable.prepare(db, layout_for(tmp_path, new))
    assert [(t.directory, t.file_path) for t in db.list_tasks()] == before and db.get_setting("portable_root") == old
