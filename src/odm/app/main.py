"""Entry point:  python -m odm   |   OpenDownloadManager.exe [--selftest [--out FILE]]"""
from __future__ import annotations

import argparse
import json
import os
import sys

from odm import __version__


def build_manager(data_dir: str, aria2: str, download_dir: str, strict: bool = False):
    from odm.database.db import Database
    from odm.downloads.manager import DownloadManager
    from odm.engines.aria2_adapter import Aria2Adapter
    db = Database(os.path.join(data_dir, "odm.db"))
    engine = Aria2Adapter(aria2, data_dir)
    return DownloadManager(db, engine, download_dir, require_existing_dirs=strict)


def _layout_info(layout) -> dict:
    return {"mode": layout.mode, "data_dir": layout.data_dir, "download_dir": layout.download_dir}


def _check_real_layout(layout, result: dict) -> None:
    """The same preparation a normal start does (folders, database, portable path rebase) but WITHOUT the
    engine, the instance lock or any window. Needed so tests can verify the real exe's data location.
    NOTE: it creates the data folder and opens/creates odm.db there, exactly like a first start would."""
    from odm.app import layout as layout_mod, portable
    from odm.database.db import Database
    layout_mod.prepare(layout)
    db_path = os.path.join(layout.data_dir, "odm.db")
    existed = os.path.exists(db_path)
    db = Database(db_path)
    try:
        if layout.mode == layout_mod.MODE_PORTABLE:
            prep = portable.prepare(db, layout)
            result.update(moved=prep.moved, rebased=prep.rewritten, backup=prep.backup)
        result.update(db_path=db_path, db_created=not existed, task_count=len(db.list_tasks()))
    finally:
        db.close()


def selftest(out_path: str | None, layout, gui: bool = False) -> int:
    """Headless check used by CI on the packaged build: Qt importable, DB ok, aria2 starts, layout resolved."""
    import tempfile
    result = {"version": __version__, "ok": False, **_layout_info(layout)}
    try:
        from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401  (bundle check)
        result["qt"] = QtCore.qVersion()
        from odm.app.config import find_aria2
        aria2 = find_aria2()
        result["aria2_found"] = bool(aria2)
        if not aria2:
            raise RuntimeError("aria2c not found")
        with tempfile.TemporaryDirectory() as tmp:     # engine/DB checks never touch real user data
            mgr = build_manager(tmp, aria2, tmp)
            mgr.start()
            result["aria2_version"] = mgr.engine.version()
            result["db_ok"] = mgr.db.integrity_check()
            mgr.shutdown()
            mgr.db.close()
        result["ok"] = bool(result["db_ok"] and result["aria2_version"])
        _check_real_layout(layout, result)
        if gui:
            result["gui"] = _gui_smoke(aria2, out_path)
            result["ok"] = result["ok"] and result["gui"]["ok"]
    except Exception as exc:  # report, never crash silently
        result["ok"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
    return _emit(result, out_path)


def _emit(result: dict, out_path: str | None, code: int | None = None) -> int:
    import json
    text = json.dumps(result)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return code if code is not None else (0 if result.get("ok") else 1)


def _gui_smoke(aria2: str, out_path: str | None) -> dict:
    """Create the real window with the real platform plugin, render it, save a screenshot."""
    import tempfile
    from PySide6.QtWidgets import QApplication
    from odm.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        mgr = build_manager(tmp, aria2, tmp)
        mgr.start()
        win = MainWindow(mgr, start_poller=False)
        win.resize(1100, 560)
        win.show()
        for _ in range(5):
            app.processEvents()
        shot = (os.path.splitext(out_path)[0] if out_path else os.path.join(tmp, "window")) + ".png"
        saved = win.grab().save(shot)
        info = {"ok": bool(saved) and win.isVisible(), "platform": app.platformName(), "screenshot": shot if saved else ""}
        win.shutdown()
        mgr.shutdown()
        mgr.db.close()
        win.deleteLater()
        return info


def _install_excepthook() -> None:
    """A windowed exe has no console: log unexpected errors and tell the user."""
    import logging
    import traceback

    def hook(exc_type, exc, tb):
        logging.getLogger("odm").error("unhandled error\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        try:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(None, "Open Download Manager", f"Unexpected error:\n{exc}\n\nDetails are in odm.log.")
        except Exception:
            pass
    sys.excepthook = hook


def _resolve_layout(data_dir_arg: str | None):
    from odm.app import layout as layout_mod
    frozen = bool(getattr(sys, "frozen", False))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if frozen else ""
    return layout_mod.detect(frozen=frozen, exe_dir=exe_dir, env=os.environ, platform=sys.platform,
                             cli_data_dir=data_dir_arg)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="odm", description="Open Download Manager")
    p.add_argument("--selftest", action="store_true", help="run a headless self check and exit")
    p.add_argument("--gui-smoke", action="store_true", help="like --selftest but also opens and renders the window")
    p.add_argument("--out", help="write the self-test JSON result to this file")
    p.add_argument("--data-dir", help="development only: use this data directory (refused by the packaged program)")
    args = p.parse_args(argv)

    from odm.app.layout import LayoutError
    try:
        layout = _resolve_layout(args.data_dir)
    except LayoutError as exc:
        if args.selftest or args.gui_smoke:
            return _emit({"version": __version__, "ok": False, "error_kind": "layout", "error": str(exc)},
                         args.out, code=5)
        return _fatal_dialog(str(exc), 5)
    if args.selftest or args.gui_smoke:
        return selftest(args.out, layout, gui=args.gui_smoke)

    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    from odm.app import config, logging_setup, portable
    from odm.app.session import AlreadyRunning, open_session
    app = QApplication(sys.argv)
    app.setApplicationName("Open Download Manager")
    try:
        from odm.app import layout as layout_mod
        layout_mod.prepare(layout)
    except LayoutError as exc:
        return _fatal_dialog(str(exc), 5)
    logging_setup.setup(layout.data_dir)
    _install_excepthook()
    import logging
    logging.getLogger("odm").info("mode=%s data_dir=%s", layout.mode, layout.data_dir)
    aria2 = config.find_aria2()
    if not aria2:
        return _fatal_dialog("The download engine (aria2c) was not found.\nReinstall the program or set ODM_ARIA2.", 2)
    system_downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) \
        or config.default_download_dir()
    try:
        session = open_session(layout, aria2, system_downloads)
    except AlreadyRunning:
        return _fatal_dialog("Open Download Manager is already running (this copy, using the same data folder).", 4,
                             info=True)
    except (LayoutError, portable.PortableMoveError) as exc:
        return _fatal_dialog(str(exc), 5)
    except Exception as exc:
        return _fatal_dialog(f"The download engine could not be started:\n{exc}", 3)
    if session.prepared and session.prepared.moved:
        logging.getLogger("odm").info("portable folder moved: %d record(s) updated, backup %s",
                                      session.prepared.rewritten, session.prepared.backup)
    from odm.ui.main_window import MainWindow
    window = MainWindow(session.manager)
    window.show()
    code = app.exec()
    try:
        session.lock.unlock()
    except Exception:
        pass
    return code


def _fatal_dialog(message: str, code: int, info: bool = False) -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication(sys.argv)
    box = QMessageBox.information if info else QMessageBox.critical
    box(None, "Open Download Manager", message)
    return code


if __name__ == "__main__":
    sys.exit(main())
