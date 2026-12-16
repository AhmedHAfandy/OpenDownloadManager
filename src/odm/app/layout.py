"""Which data folder does THIS copy of ODM use?  (Installed vs Portable)

Rules (approved design):
* A packaged (frozen) exe must find EXACTLY ONE marker file next to it:
    odm-portable.json  -> Portable mode (data in <exe folder>\\Data, downloads in <exe folder>\\Downloads)
    odm-installed.json -> Installed mode (data in %LOCALAPPDATA%\\OpenDownloadManager, as before)
  No marker, both markers, or a damaged marker => refuse to start. Never guess, never fall back silently.
* The file name of the exe plays no role.
* --data-dir / ODM_DATA_DIR exist for development and tests only; a packaged exe refuses --data-dir and
  ignores ODM_DATA_DIR, so no mode can be pointed at the other mode's data by accident.
* Portable mode never falls back to %LOCALAPPDATA%: if its own folder is not writable it stops with a message.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Mapping

PORTABLE_MARKER = "odm-portable.json"
INSTALLED_MARKER = "odm-installed.json"
MODE_PORTABLE, MODE_INSTALLED, MODE_CUSTOM, MODE_DEV = "portable", "installed", "custom", "dev"


class LayoutError(Exception):
    """The mode or the data folder cannot be determined/used. The message is meant for the user."""


@dataclass(frozen=True)
class Layout:
    mode: str
    data_dir: str
    download_dir: str | None = None   # None = use the system Downloads folder (Installed/dev)
    root: str = ""                    # Portable only: the folder that contains the exe


def installed_data_dir(env: Mapping[str, str], platform: str, home: str | None = None) -> str:
    """The folder Installed mode has always used (unchanged, so existing data keeps working)."""
    home = home or os.path.expanduser("~")
    if platform == "win32":
        return os.path.join(env.get("LOCALAPPDATA") or env.get("APPDATA", home), "OpenDownloadManager")
    return os.path.join(env.get("XDG_DATA_HOME", os.path.join(home, ".local", "share")), "odm")


def _read_marker(path: str, expected_mode: str) -> None:
    name = os.path.basename(path)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise LayoutError(f"The file '{name}' next to the program is damaged or unreadable ({exc}).\n"
                          f"Reinstall the program or extract the Portable ZIP again.") from exc
    if not isinstance(data, dict) or data.get("mode") != expected_mode:
        raise LayoutError(f"The file '{name}' does not describe the '{expected_mode}' mode.\n"
                          f"Reinstall the program or extract the Portable ZIP again.")


def detect(*, frozen: bool, exe_dir: str, env: Mapping[str, str], platform: str,
           cli_data_dir: str | None = None, home: str | None = None) -> Layout:
    if frozen:
        if cli_data_dir:
            raise LayoutError("--data-dir is not available in the packaged program: it could point one mode "
                              "at the other mode's data. Use the Portable ZIP for a self-contained copy.")
        portable = os.path.join(exe_dir, PORTABLE_MARKER)
        installed = os.path.join(exe_dir, INSTALLED_MARKER)
        has_p, has_i = os.path.isfile(portable), os.path.isfile(installed)
        if has_p and has_i:
            raise LayoutError(f"Both '{PORTABLE_MARKER}' and '{INSTALLED_MARKER}' were found next to the program.\n"
                              "A copy must be either Portable or Installed, not both. "
                              "Reinstall the program or extract a fresh Portable ZIP.")
        if not has_p and not has_i:
            raise LayoutError(f"Neither '{PORTABLE_MARKER}' nor '{INSTALLED_MARKER}' was found next to the program, "
                              "so it cannot tell where its data belongs.\n"
                              "Reinstall the program, or extract the Portable ZIP again without deleting files.")
        if has_p:
            _read_marker(portable, MODE_PORTABLE)
            root = os.path.abspath(exe_dir)
            return Layout(MODE_PORTABLE, os.path.join(root, "Data"), os.path.join(root, "Downloads"), root)
        _read_marker(installed, MODE_INSTALLED)
        return Layout(MODE_INSTALLED, installed_data_dir(env, platform, home))
    # not packaged: development / tests
    if cli_data_dir:
        return Layout(MODE_CUSTOM, os.path.abspath(cli_data_dir))
    if env.get("ODM_DATA_DIR"):
        return Layout(MODE_CUSTOM, os.path.abspath(env["ODM_DATA_DIR"]))
    return Layout(MODE_DEV, installed_data_dir(env, platform, home))


def prepare(layout: Layout) -> None:
    """Create the folders and prove they are writable. Portable has no fallback: it stops instead."""
    dirs = [layout.data_dir] + ([layout.download_dir] if layout.mode == MODE_PORTABLE and layout.download_dir else [])
    for d in dirs:
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, f".odm-write-test-{os.getpid()}")
            with open(probe, "wb") as fh:
                fh.write(b"x")
            os.remove(probe)
        except OSError as exc:
            if layout.mode == MODE_PORTABLE:
                raise LayoutError(f"The portable folder cannot be written to:\n{d}\n({exc})\n\n"
                                  "Copy the folder to a writable place (not a read-only disk or Program Files). "
                                  "ODM will never use another data folder in Portable mode.") from exc
            raise LayoutError(f"The data folder cannot be used:\n{d}\n({exc})") from exc
