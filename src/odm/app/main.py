"""Entry point:  python -m odm   |   OpenDownloadManager.exe [--selftest [--out FILE]]"""
from __future__ import annotations

import argparse
import json
import os
import sys

from odm import __version__


def build_manager(data_dir: str, aria2: str, download_dir: str):
    from odm.database.db import Database
    from odm.downloads.manager import DownloadManager
    from odm.engines.aria2_adapter import Aria2Adapter
    db = Database(os.path.join(data_dir, "odm.db"))
    engine = Aria2Adapter(aria2, data_dir)
    return DownloadManager(db, engine, download_dir)


def selftest(out_path: str | None, gui: bool = False) -> int:
    """Headless check used by CI on the packaged build: Qt importable, DB ok, aria2 starts."""
    import tempfile
    result = {"version": __version__, "ok": False}
    try:
        from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401  (bundle check)
        result["qt"] = QtCore.qVersion()
        from odm.app.config import find_aria2
        aria2 = find_aria2()
        result["aria2_found"] = bool(aria2)
        if not aria2:
            raise RuntimeError("aria2c not found")
        with tempfile.TemporaryDirectory() as tmp:
            mgr = build_manager(tmp, aria2, tmp)
            mgr.start()
            result["aria2_version"] = mgr.engine.version()
            result["db_ok"] = mgr.db.integrity_check()
            mgr.shutdown()
            mgr.db.close()
        result["ok"] = bool(result["db_ok"] and result["aria2_version"])
        if gui:
            result["gui"] = _gui_smoke(aria2, out_path)
            result["ok"] = result["ok"] and result["gui"]["ok"]
    except Exception as exc:  # report, never crash silently
        result["error"] = f"{type(exc).__name__}: {exc}"
    text = json.dumps(result)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return 0 if result["ok"] else 1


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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="odm", description="Open Download Manager")
    p.add_argument("--selftest", action="store_true", help="run a headless self check and exit")
    p.add_argument("--gui-smoke", action="store_true", help="like --selftest but also opens and renders the window")
    p.add_argument("--out", help="write the self-test JSON result to this file")
    p.add_argument("--data-dir", help="override the data directory")
    args = p.parse_args(argv)
    if args.data_dir:
        os.environ["ODM_DATA_DIR"] = args.data_dir
    if args.selftest or args.gui_smoke:
        return selftest(args.out, gui=args.gui_smoke)

    from PySide6.QtWidgets import QApplication, QMessageBox
    from odm.app import config, logging_setup
    app = QApplication(sys.argv)
    app.setApplicationName("Open Download Manager")
    data = config.data_dir()
    logging_setup.setup(data)
    _install_excepthook()
    from odm.app import instance
    lock = instance.acquire(data)
    if lock is None:
        QMessageBox.information(None, "Open Download Manager", "Open Download Manager is already running.")
        return 4
    aria2 = config.find_aria2()
    if not aria2:
        QMessageBox.critical(None, "Open Download Manager",
                             "The download engine (aria2c) was not found.\nReinstall the program or set ODM_ARIA2.")
        return 2
    from PySide6.QtCore import QStandardPaths
    download_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) \
        or config.default_download_dir()
    manager = build_manager(data, aria2, download_dir)
    try:
        manager.start()
    except Exception as exc:
        QMessageBox.critical(None, "Open Download Manager", f"The download engine could not be started:\n{exc}")
        return 3
    from odm.ui.main_window import MainWindow
    window = MainWindow(manager)
    window.show()
    code = app.exec()
    return code


if __name__ == "__main__":
    sys.exit(main())
