"""Portable vs Installed isolation, through the real start-up path (open_session) with real aria2 and SHA-256.
Every folder is a temporary test folder; no real user data is ever touched."""
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest
from conftest import MB, wait_task, wait_until
from odm.app import layout as L
from odm.app.session import AlreadyRunning, open_session
from odm.core.models import Status
from support.server import sha256_file, sha256_of

pytestmark = pytest.mark.needs_aria2


# ---------------------------------------------------------------- helpers
def fake_env(local: Path) -> dict:
    return {"LOCALAPPDATA": str(local), "APPDATA": str(local), "XDG_DATA_HOME": str(local)}


def portable_layout(root: Path, local: Path) -> L.Layout:
    root.mkdir(parents=True, exist_ok=True)
    (root / L.PORTABLE_MARKER).write_text(json.dumps({"mode": "portable", "format": 1}), encoding="utf-8")
    return L.detect(frozen=True, exe_dir=str(root), env=fake_env(local), platform=sys.platform)


def installed_layout(exe: Path, local: Path) -> L.Layout:
    exe.mkdir(parents=True, exist_ok=True)
    (exe / L.INSTALLED_MARKER).write_text(json.dumps({"mode": "installed", "format": 1}), encoding="utf-8")
    return L.detect(frozen=True, exe_dir=str(exe), env=fake_env(local), platform=sys.platform)


def dump(db_path) -> tuple:
    con = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True)
    try:
        return (con.execute("SELECT * FROM downloads ORDER BY id").fetchall(),
                con.execute("SELECT * FROM settings ORDER BY key").fetchall())
    finally:
        con.close()


def listing(folder) -> list:
    out = []
    for base, _dirs, files in os.walk(folder):
        out += [(os.path.relpath(os.path.join(base, f), folder), os.path.getsize(os.path.join(base, f))) for f in files]
    return sorted(out)


@pytest.fixture
def world(tmp_path, aria2_bin):
    """Opens program sessions and always closes them, so temp folders can be removed on Windows too."""
    class World:
        pass
    w = World()
    w.tmp, w.local, w.sysdl = tmp_path, tmp_path / "Local", tmp_path / "SystemDownloads"
    w.sessions = []

    def open_(layout):
        s = open_session(layout, aria2_bin, str(w.sysdl))
        w.sessions.append(s)
        return s

    def close(s):
        s.close()
        w.sessions.remove(s)
    w.open, w.close = open_, close
    yield w
    for s in list(w.sessions):
        try:
            s.close()
        except Exception:
            pass


def finish(session, url_path, server, name, size=MB):
    t = session.manager.add_url(f"{server.base}/data/{size}/{name}")
    return wait_task(session.manager, t.id, Status.COMPLETED)


# ---------------------------------------------------------------- the 8 required scenarios
def test_1_first_portable_run_creates_a_new_empty_database(world):
    root = world.tmp / "نسخة محمولة ODM"
    s = world.open(portable_layout(root, world.local))
    assert os.path.isfile(root / "Data" / "odm.db")
    assert s.manager.list_tasks() == [] and s.prepared.first_run
    assert s.manager.db.get_setting("portable_root") == str(root)
    assert os.path.isdir(root / "Downloads")
    assert not world.local.exists(), "Portable must not create or touch the installed data folder"


def test_2_installed_downloads_do_not_appear_in_portable(world, server):
    inst = world.open(installed_layout(world.tmp / "Prog", world.local))
    done = finish(inst, None, server, "installed-only.bin")
    world.close(inst)
    s = world.open(portable_layout(world.tmp / "P1", world.local))
    assert s.manager.list_tasks() == [] and not any("installed-only" in x[0] for x in listing(world.tmp / "P1"))
    assert os.path.exists(done.file_path)


def test_3_download_in_portable_does_not_affect_installed(world, server):
    inst = world.open(installed_layout(world.tmp / "Prog", world.local))
    finish(inst, None, server, "i.bin")
    inst_data = inst.layout.data_dir
    world.close(inst)
    db_before, files_before = dump(os.path.join(inst_data, "odm.db")), listing(inst_data)
    sysdl_before = listing(world.sysdl)
    root = world.tmp / "P1"
    p = world.open(portable_layout(root, world.local))
    done = finish(p, None, server, "portable.bin")
    assert os.path.samefile(os.path.dirname(done.file_path), root / "Downloads")
    assert sha256_file(done.file_path) == sha256_of(MB)
    world.close(p)
    assert dump(os.path.join(inst_data, "odm.db")) == db_before, "installed database changed"
    assert listing(inst_data) == files_before and listing(world.sysdl) == sysdl_before


def test_4_download_in_installed_does_not_affect_portable(world, server):
    root = world.tmp / "P1"
    p = world.open(portable_layout(root, world.local))
    finish(p, None, server, "p.bin")
    world.close(p)
    db_before, files_before = dump(root / "Data" / "odm.db"), listing(root)
    inst = world.open(installed_layout(world.tmp / "Prog", world.local))
    done = finish(inst, None, server, "installed.bin")
    assert os.path.samefile(os.path.dirname(done.file_path), world.sysdl)       # system Downloads, as before
    assert inst.manager.db.get_setting("portable_root") is None                 # installed never gets portable state
    assert not os.path.exists(os.path.join(inst.layout.data_dir, "backups"))
    world.close(inst)
    assert dump(root / "Data" / "odm.db") == db_before and listing(root) == files_before


def test_5_closing_and_reopening_portable_keeps_its_data(world, server):
    root = world.tmp / "P1"
    p = world.open(portable_layout(root, world.local))
    done = finish(p, None, server, "keep.bin")
    world.close(p)
    p2 = world.open(portable_layout(root, world.local))
    again = p2.manager.get(done.id)
    assert again.status is Status.COMPLETED and os.path.exists(again.file_path)
    assert not p2.prepared.moved and not (root / "Data" / "backups").exists()
    assert sha256_file(again.file_path) == sha256_of(MB)


def test_6_moving_the_portable_folder_keeps_data_and_resumes_the_partial_download(world, server):
    size = 12 * MB
    a, b = world.tmp / "Drive-A" / "ODM Portable", world.tmp / "هدف جديد" / "ODM Portable"
    external = world.tmp / "external-drive"
    external.mkdir()
    p = world.open(portable_layout(a, world.local))
    done = finish(p, None, server, "complete.bin")
    t = p.manager.add_url(f"{server.base}/slow/{size}/partial.bin?bps=300000", connections=2)
    wait_until(lambda: (p.manager.sync(), p.manager.get(t.id).completed_bytes >= size * 0.4)[1], 60, 0.3, "40% progress")
    p.manager.pause(t.id)
    p.manager.sync()
    ext = p.manager.db.insert_task(url="http://x/ext", filename="ext.bin", directory=str(external),
                                   file_path=str(external / "ext.bin"), status=Status.COMPLETED)
    (external / "ext.bin").write_bytes(b"external file")
    world.close(p)
    originals_before = sorted(os.listdir(a / "Downloads"))
    ext_before = (ext.directory, ext.file_path)

    b.parent.mkdir(parents=True)
    shutil.move(str(a), str(b))                                               # the user moves the whole folder
    assert not a.exists() and b.exists()
    served_before = server.bytes_sent
    p2 = world.open(portable_layout(b, world.local))
    pr = p2.prepared
    assert pr.moved and pr.rewritten >= 2 and os.path.isfile(pr.backup)
    assert os.path.dirname(pr.backup) == str(b / "Data" / "backups")
    chk = sqlite3.connect(pr.backup)                                          # backup holds the OLD paths, intact
    assert chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert str(a) in chk.execute("SELECT directory FROM downloads WHERE id=?", (t.id,)).fetchone()[0]
    chk.close()
    moved_done, moved_part = p2.manager.get(done.id), p2.manager.get(t.id)
    assert moved_done.status is Status.COMPLETED and os.path.samefile(moved_done.file_path, b / "Downloads" / "complete.bin")
    assert os.path.samefile(os.path.dirname(moved_part.file_path), b / "Downloads")
    assert (p2.manager.get(ext.id).directory, p2.manager.get(ext.id).file_path) == ext_before   # outside: unchanged
    assert set(originals_before) <= set(os.listdir(b / "Downloads")), "files must be moved with the folder, not lost"
    p2.manager.resume(t.id)
    fin = wait_task(p2.manager, t.id, Status.COMPLETED, timeout=120)
    assert os.path.samefile(fin.file_path, b / "Downloads" / "partial.bin")
    assert sha256_file(fin.file_path) == sha256_of(size)                      # partial resumed correctly after the move
    assert not a.exists(), "nothing may be re-created at the old location"
    assert not os.path.exists(fin.file_path + ".aria2")
    assert server.bytes_sent - served_before < size * 0.8, "the move made the download restart from zero"
    assert (external / "ext.bin").read_bytes() == b"external file"


def test_7_portable_works_without_any_installed_copy(world, server):
    assert not world.local.exists()
    root = world.tmp / "USB Stick" / "ODM"
    p = world.open(portable_layout(root, world.local))
    done = finish(p, None, server, "standalone.bin")
    assert sha256_file(done.file_path) == sha256_of(MB)
    world.close(p)
    assert not world.local.exists() and not world.sysdl.exists()


def test_8_no_interference_between_modes_running_at_the_same_time(world, server):
    root = world.tmp / "P1"
    pl, il = portable_layout(root, world.local), installed_layout(world.tmp / "Prog", world.local)
    p, i = world.open(pl), world.open(il)                     # BOTH running at once: separate locks, no refusal
    assert p.layout.data_dir != i.layout.data_dir
    for s in (p, i):
        assert os.path.exists(os.path.join(s.layout.data_dir, "odm.lock"))
        assert os.path.exists(os.path.join(s.layout.data_dir, "aria2.conf"))      # while the engine runs
    conf = lambda s: Path(s.layout.data_dir, "aria2.conf").read_text()
    port = lambda s: [x for x in conf(s).splitlines() if x.startswith("rpc-listen-port=")][0]
    secret = lambda s: [x for x in conf(s).splitlines() if x.startswith("rpc-secret=")][0]
    assert p.manager.engine.port != i.manager.engine.port and port(p) != port(i) and secret(p) != secret(i)
    assert p.manager.engine.pid != i.manager.engine.pid
    tp = p.manager.add_url(f"{server.base}/data/{3 * MB}/both-p.bin")
    ti = i.manager.add_url(f"{server.base}/data/{3 * MB}/both-i.bin")
    dp, di = wait_task(p.manager, tp.id, Status.COMPLETED), wait_task(i.manager, ti.id, Status.COMPLETED)
    assert sha256_file(dp.file_path) == sha256_file(di.file_path) == sha256_of(3 * MB)
    assert os.path.samefile(os.path.dirname(dp.file_path), root / "Downloads") and os.path.samefile(os.path.dirname(di.file_path), world.sysdl)
    assert [t.filename for t in p.manager.list_tasks()] == ["both-p.bin"] and [t.filename for t in i.manager.list_tasks()] == ["both-i.bin"]
    with pytest.raises(AlreadyRunning):                       # the SAME copy still cannot start twice
        open_session(pl, p.manager.engine.binary, str(world.sysdl))
    world.close(p)
    world.close(i)
    for lay in (pl, il):                                      # each kept its own logs/engine files in its own folder
        assert os.path.exists(os.path.join(lay.data_dir, "odm.db")) and not os.path.exists(os.path.join(lay.data_dir, "aria2.conf"))
    rows_p, rows_i = dump(os.path.join(pl.data_dir, "odm.db"))[0], dump(os.path.join(il.data_dir, "odm.db"))[0]
    assert [r[2] for r in rows_p] == ["both-p.bin"] and [r[2] for r in rows_i] == ["both-i.bin"]   # separate databases
    assert not [f for f, _ in listing(pl.data_dir) if "both-i" in f] and not [f for f, _ in listing(il.data_dir) if "both-p" in f]


# ---------------------------------------------------------------- additional safety cases
def test_missing_external_folder_gives_a_clear_error_in_portable_but_installed_behaviour_is_unchanged(world):
    gone = world.tmp / "unplugged-drive" / "dl"
    def seed(session):
        return session.manager.db.insert_task(url="http://127.0.0.1:1/x", filename="x.bin", directory=str(gone),
                                              file_path=str(gone / "x.bin"), status=Status.PAUSED).id
    pl = portable_layout(world.tmp / "P1", world.local)
    s = world.open(pl)
    tid = seed(s)
    world.close(s)
    s = world.open(pl)                                        # restore runs again
    t = s.manager.get(tid)
    assert t.status is Status.FAILED
    assert "not accessible" in t.error_message and str(gone) in t.error_message   # names the folder it could not reach
    assert not gone.exists(), "nothing may be created at the missing external location"
    il = installed_layout(world.tmp / "Prog", world.local)
    i = world.open(il)
    tid = seed(i)
    world.close(i)
    i = world.open(il)
    assert i.manager.get(tid).status is Status.PAUSED and i.manager.get(tid).gid, "Installed restore is unchanged"


def test_packaged_layout_conflicts_never_open_any_data(world):
    exe = world.tmp / "Both"
    exe.mkdir()
    (exe / L.PORTABLE_MARKER).write_text(json.dumps({"mode": "portable"}))
    (exe / L.INSTALLED_MARKER).write_text(json.dumps({"mode": "installed"}))
    with pytest.raises(L.LayoutError):
        L.detect(frozen=True, exe_dir=str(exe), env=fake_env(world.local), platform=sys.platform)
    assert not world.local.exists() and not (exe / "Data").exists()
