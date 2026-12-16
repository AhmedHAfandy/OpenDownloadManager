"""Locations: data directory and the aria2 binary."""
from __future__ import annotations

import os
import shutil
import sys


def data_dir() -> str:
    """Installed-style data folder (kept for compatibility; the program itself now uses app.layout)."""
    from odm.app.layout import installed_data_dir
    override = os.environ.get("ODM_DATA_DIR")
    base = override if override else installed_data_dir(os.environ, sys.platform)
    os.makedirs(base, exist_ok=True)
    return base


def default_download_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads")


def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def find_aria2() -> str | None:
    """Order: ODM_ARIA2 env var, bundled copy, PATH."""
    env = os.environ.get("ODM_ARIA2")
    if env and os.path.isfile(env):
        return env
    exe = "aria2c.exe" if sys.platform == "win32" else "aria2c"
    exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ""
    for candidate in (os.path.join(app_dir(), "bin", exe), os.path.join(exe_dir, "bin", exe),
                      os.path.join(app_dir(), "packaging", "bin", exe)):
        if os.path.isfile(candidate):
            return candidate
    return shutil.which("aria2c")
