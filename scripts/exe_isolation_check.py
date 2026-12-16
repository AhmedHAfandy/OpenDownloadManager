#!/usr/bin/env python3
"""Black-box isolation checks on the REAL packaged programs (Portable folder and Installed folder).

    python scripts/exe_isolation_check.py --portable-dir <folder with exe + odm-portable.json>
                                          --installed-dir <folder with exe + odm-installed.json>
                                          [--portable-zip <zip>] [--report report.json]

Everything happens in temporary folders and with a FAKE %LOCALAPPDATA% / XDG_DATA_HOME / HOME, so no real
user data is ever read or written. The programs are launched exactly as a user would launch them
(--selftest for the data-layout checks, and a plain start for the "both at once" check).
What it cannot do: click in the window (so "add a download" is covered by tests/integration/test_portable_isolation.py,
which uses the same start-up code). Exit code 0 only if every check passed."""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from odm.core.models import Status  # noqa: E402
from odm.database.db import Database  # noqa: E402

WIN = sys.platform == "win32"
PORTABLE_MARKER, INSTALLED_MARKER = "odm-portable.json", "odm-installed.json"
results: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not ok else ""), flush=True)
    return bool(ok)


def exe_in(folder: Path) -> Path:
    return folder / ("OpenDownloadManager.exe" if WIN else "OpenDownloadManager")


def clean_env(local: Path) -> dict:
    """Fake user-data locations; no Python on PATH; no development overrides."""
    env = dict(os.environ)
    for k in ("ODM_DATA_DIR", "ODM_ARIA2", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(k, None)
    home = local.parent / "fake-home"
    home.mkdir(parents=True, exist_ok=True)
    env.update(LOCALAPPDATA=str(local), APPDATA=str(local), XDG_DATA_HOME=str(local), HOME=str(home), USERPROFILE=str(home))
    if WIN:
        root = env.get("SystemRoot", r"C:\Windows")
        env["PATH"] = rf"{root}\System32;{root}"
    else:
        env["PATH"] = "/nonexistent"
        env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def expected_installed_data(local: Path) -> Path:
    return local / ("OpenDownloadManager" if WIN else "odm")        # written literally: independent of the program's code


def selftest(exe: Path, env: dict, workdir: Path, *args) -> tuple[int, dict]:
    out = workdir / f"selftest-{time.monotonic_ns()}.json"
    proc = subprocess.run([str(exe), "--selftest", "--out", str(out), *args], env=env, cwd=str(workdir),
                          capture_output=True, text=True, timeout=180)
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"error": f"no output: {proc.stderr[:300]}"}
    return proc.returncode, data


def same(a, b) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def dump(db_path) -> tuple:
    con = sqlite3.connect(Path(db_path).as_uri() + "?mode=ro", uri=True)
    try:
        return (con.execute("SELECT * FROM downloads ORDER BY id").fetchall(),
                con.execute("SELECT * FROM settings ORDER BY key").fetchall())
    finally:
        con.close()


def seed(db_path: Path, *rows: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(str(db_path))
    try:
        for r in rows:
            db.insert_task(**r)
    finally:
        db.close()


def copy_program(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, symlinks=True)
    return dst


def run(args) -> int:
    portable_src, installed_src = Path(args.portable_dir).resolve(), Path(args.installed_dir).resolve()
    work = Path(tempfile.mkdtemp(prefix="odm-isolation-"))
    print(f"working in {work}  (platform {sys.platform})", flush=True)
    try:
        # ---- 0. what ships: markers only where they belong, no pre-existing data
        check("package: Portable folder has the portable marker only", (portable_src / PORTABLE_MARKER).is_file()
              and not (portable_src / INSTALLED_MARKER).exists())
        check("package: Installed folder has the installed marker only", (installed_src / INSTALLED_MARKER).is_file()
              and not (installed_src / PORTABLE_MARKER).exists())
        check("package: no Data/Downloads folder is shipped", not any((d / n).exists() for d in (portable_src, installed_src)
                                                                      for n in ("Data", "Downloads")))
        if args.portable_zip:
            with zipfile.ZipFile(args.portable_zip) as z:
                names = z.namelist()
            check("zip: contains odm-portable.json, not odm-installed.json, no Data folder",
                  any(n.endswith("/" + PORTABLE_MARKER) or n == PORTABLE_MARKER for n in names)
                  and not any(n.endswith(INSTALLED_MARKER) for n in names)
                  and not any("/Data/" in n or n.startswith("Data/") for n in names))

        local = work / "FakeLocal"                      # the "installed" user-data location for every run
        inst_exe = exe_in(installed_src)
        inst_data = expected_installed_data(local)

        # ---- 1. first run of Portable, no Python on PATH, nothing installed on the machine
        pa = copy_program(portable_src, work / "Portable A")
        rc, r = selftest(exe_in(pa), clean_env(local), work)
        check("1/7 Portable first run works with no installation and no Python on PATH", rc == 0 and r.get("ok"), json.dumps(r)[:300])
        check("1 mode is portable", r.get("mode") == "portable")
        check("1 data dir is <portable>/Data", same(r.get("data_dir", ""), pa / "Data"), str(r.get("data_dir")))
        check("1 a NEW empty database was created inside the portable folder",
              r.get("db_created") is True and r.get("task_count") == 0 and (pa / "Data" / "odm.db").is_file())
        check("1 default download folder is <portable>/Downloads", same(r.get("download_dir", ""), pa / "Downloads"))
        check("7 nothing was created in the installed data location", not local.exists(), str(list(local.rglob("*"))[:5]) if local.exists() else "")
        check("1 portable root recorded in its own database", dump(pa / "Data" / "odm.db")[1] == [("portable_root", str(pa))]
              or any(k == "portable_root" and same(v, pa) for k, v in dump(pa / "Data" / "odm.db")[1]))

        # ---- 2/3. Installed has downloads; Portable must not see them; Installed must stay unchanged
        seed(inst_data / "odm.db",
             dict(url="http://x/a", filename="a.bin", directory=str(local / "dl"), file_path=str(local / "dl" / "a.bin"), status=Status.COMPLETED),
             dict(url="http://x/b", filename="b.bin", directory=str(local / "dl"), file_path="", status=Status.PAUSED))
        inst_before = dump(inst_data / "odm.db")
        rc, ri = selftest(inst_exe, clean_env(local), work)
        check("2 Installed exe uses %LOCALAPPDATA%-style folder and sees ITS downloads",
              rc == 0 and ri.get("mode") == "installed" and same(ri.get("data_dir", ""), inst_data) and ri.get("task_count") == 2, json.dumps(ri)[:300])
        check("2 Installed does not create Portable state", dump(inst_data / "odm.db") == inst_before)
        rc, rp = selftest(exe_in(pa), clean_env(local), work)
        check("2 Portable does NOT show the Installed downloads", rc == 0 and rp.get("task_count") == 0 and rp.get("db_created") is False, json.dumps(rp)[:300])
        pb = copy_program(portable_src, work / "Portable B")
        rc, rb = selftest(exe_in(pb), clean_env(local), work)
        check("2 a second, fresh Portable copy is also empty and separate", rc == 0 and rb.get("task_count") == 0 and not same(rb["data_dir"], rp["data_dir"]))
        check("2/3 Installed database is unchanged after all Portable runs", dump(inst_data / "odm.db") == inst_before)

        # ---- 4. a download recorded in Portable does not appear in / change Installed
        seed(pa / "Data" / "odm.db", dict(url="http://x/p", filename="p.bin", directory=str(pa / "Downloads"),
                                          file_path=str(pa / "Downloads" / "p.bin"), status=Status.COMPLETED))
        rc, rp = selftest(exe_in(pa), clean_env(local), work)
        rc2, ri = selftest(inst_exe, clean_env(local), work)
        check("4 Portable shows only its own download; Installed still shows only its own",
              rp.get("task_count") == 1 and ri.get("task_count") == 2 and dump(inst_data / "odm.db") == inst_before)

        # ---- 5. restart keeps data
        before = dump(pa / "Data" / "odm.db")
        rc, rp2 = selftest(exe_in(pa), clean_env(local), work)
        check("5 closing and starting Portable again keeps its data", rc == 0 and rp2.get("task_count") == 1 and rp2.get("db_created") is False
              and dump(pa / "Data" / "odm.db") == before)

        # ---- 6. move the folder (to a path with Arabic and a space), keep data, rewrite inside paths only
        ext = work / "external drive"
        ext.mkdir()
        seed(pa / "Data" / "odm.db",
             dict(url="http://x/ext", filename="e.bin", directory=str(ext), file_path=str(ext / "e.bin"), status=Status.COMPLETED))
        moved = work / "منقول جديد" / "ODM Portable"
        moved.parent.mkdir()
        shutil.move(str(pa), str(moved))
        rc, rm = selftest(exe_in(moved), clean_env(local), work)
        rows = dump(moved / "Data" / "odm.db")[0]
        inside = [r for r in rows if r[2] == "p.bin"][0]
        outside = [r for r in rows if r[2] == "e.bin"][0]
        check("6 after moving the folder the program uses the data in the NEW place", rc == 0 and rm.get("moved") is True and same(rm.get("data_dir", ""), moved / "Data"), json.dumps(rm)[:300])
        check("6 paths inside the old root were rewritten to the new root", same(inside[4], moved / "Downloads") and str(pa) not in inside[5], str(inside[4:6]))
        check("6 paths OUTSIDE the old root were not changed", outside[4] == str(ext) and outside[5] == str(ext / "e.bin"))
        bk = list((moved / "Data" / "backups").glob("odm-before-move-*.db")) if (moved / "Data" / "backups").exists() else []
        check("6 a verified backup of the old database exists", len(bk) == 1 and sqlite3.connect(bk[0]).execute("PRAGMA integrity_check").fetchone()[0] == "ok")
        check("6 nothing was left or re-created at the old location", not pa.exists())
        check("6 Installed untouched by the move", dump(inst_data / "odm.db") == inst_before)

        # ---- 8a. mode conflicts: refuse, never guess
        c = copy_program(portable_src, work / "Conflict")
        (c / INSTALLED_MARKER).write_text(json.dumps({"mode": "installed", "format": 1}))
        rc, r = selftest(exe_in(c), clean_env(local), work)
        check("8 both markers -> refuses with exit code 5 and a clear message", rc == 5 and r.get("error_kind") == "layout" and "Both" in r.get("error", ""), json.dumps(r)[:300])
        (c / PORTABLE_MARKER).unlink()
        rc, r = selftest(exe_in(c), clean_env(local), work)
        check("8 only the installed marker -> Installed mode (never Portable data)", rc == 0 and r.get("mode") == "installed" and same(r.get("data_dir", ""), inst_data))
        (c / INSTALLED_MARKER).unlink()
        rc, r = selftest(exe_in(c), clean_env(local), work)
        check("8 no marker -> refuses with exit code 5 (no silent fallback to Installed)", rc == 5 and "Neither" in r.get("error", ""), json.dumps(r)[:300])
        (c / PORTABLE_MARKER).write_text("{ not json")
        rc, r = selftest(exe_in(c), clean_env(local), work)
        check("8 damaged marker -> refuses", rc == 5 and r.get("error_kind") == "layout")
        (c / PORTABLE_MARKER).write_text(json.dumps({"mode": "portable", "format": 1}))
        rc, r = selftest(exe_in(c), clean_env(local), work, "--data-dir", str(inst_data))
        check("8 --data-dir (pointing at Installed data) is refused by the packaged program", rc == 5 and "--data-dir" in r.get("error", ""))
        env = clean_env(local)
        env["ODM_DATA_DIR"] = str(inst_data)
        rc, r = selftest(exe_in(c), env, work)
        check("8 ODM_DATA_DIR cannot redirect Portable to Installed data", rc == 0 and r.get("mode") == "portable" and same(r.get("data_dir", ""), c / "Data") and r.get("task_count") == 0)
        check("8 Installed database still unchanged after every conflict test", dump(inst_data / "odm.db") == inst_before)

        # ---- 8b. both real programs running at the same time (full start-up: lock, engine, logs)
        gl = work / "GuiLocal"
        gp = copy_program(portable_src, work / "Gui Portable")
        env = clean_env(gl)
        procs = [subprocess.Popen([str(exe_in(gp))], env=env, cwd=str(work), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
                 subprocess.Popen([str(inst_exe)], env=env, cwd=str(work), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        gdata = {"portable": gp / "Data", "installed": expected_installed_data(gl)}
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and not all((d / "aria2.conf").exists() and (d / "odm.lock").exists() for d in gdata.values()):
                time.sleep(0.5)
            ready = all((d / "aria2.conf").exists() and (d / "odm.lock").exists() for d in gdata.values())
            check("8 Installed and Portable run at the same time, each with its own lock and engine", ready and all(p.poll() is None for p in procs))
            if ready:
                def kv(d, key):
                    return [x for x in (d / "aria2.conf").read_text().splitlines() if x.startswith(key + "=")][0]
                check("8 each engine has its own RPC port and secret",
                      kv(gdata["portable"], "rpc-listen-port") != kv(gdata["installed"], "rpc-listen-port")
                      and kv(gdata["portable"], "rpc-secret") != kv(gdata["installed"], "rpc-secret"))
                time.sleep(2)
                check("8 each has its own database, log and no foreign files",
                      all((d / "odm.db").exists() and (d / "odm.log").exists() for d in gdata.values())
                      and not (gdata["installed"] / "backups").exists() and not (gdata["installed"] / "Downloads").exists())
                check("8 Portable keeps its default download folder inside its own folder", (gp / "Downloads").is_dir())
        finally:
            for p in procs:
                p.terminate()
            for p in procs:
                try:
                    p.wait(15)
                except subprocess.TimeoutExpired:
                    p.kill()
            time.sleep(4)   # the engines exit by themselves (stop-with-process)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    failed = [x for x in results if not x["ok"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed" + (f"; FAILED: {[x['check'] for x in failed]}" if failed else ""))
    if args.report:
        Path(args.report).write_text(json.dumps({"platform": sys.platform, "results": results}, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--portable-dir", required=True)
    ap.add_argument("--installed-dir", required=True)
    ap.add_argument("--portable-zip")
    ap.add_argument("--report")
    sys.exit(run(ap.parse_args()))
