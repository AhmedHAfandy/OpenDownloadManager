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


def selftest(out_path: str | None) -> int:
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
    except Exception as exc:  # report, never crash silently
        result["error"] = f"{type(exc).__name__}: {exc}"
    text = json.dumps(result)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="odm", description="Open Download Manager")
    p.add_argument("--selftest", action="store_true", help="run a headless self check and exit")
    p.add_argument("--out", help="write the self-test JSON result to this file")
    p.add_argument("--data-dir", help="override the data directory")
    args = p.parse_args(argv)
    if args.data_dir:
        os.environ["ODM_DATA_DIR"] = args.data_dir
    if args.selftest:
        return selftest(args.out)

    from PySide6.QtWidgets import QApplication, QMessageBox
    from odm.app import config, logging_setup
    app = QApplication(sys.argv)
    app.setApplicationName("Open Download Manager")
    data = config.data_dir()
    logging_setup.setup(data)
    aria2 = config.find_aria2()
    if not aria2:
        QMessageBox.critical(None, "Open Download Manager",
                             "The download engine (aria2c) was not found.\nReinstall the program or set ODM_ARIA2.")
        return 2
    manager = build_manager(data, aria2, config.default_download_dir())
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
