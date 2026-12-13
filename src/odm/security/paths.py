"""Filename / path safety: traversal protection, Windows reserved names, limits."""
from __future__ import annotations

import os
import re
import shutil
from urllib.parse import unquote, urlsplit

_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
MAX_NAME = 180


def sanitize_filename(name: str, default: str = "download") -> str:
    """Return a single safe path component. Never contains separators or '..'."""
    name = (name or "").replace("\\", "/").split("/")[-1]  # drop any directory part
    name = _BAD_CHARS.sub("_", name).strip(" .")
    if not name:
        return default
    stem, dot, ext = name.partition(".")
    if stem.upper() in _RESERVED:
        name = "_" + name
    if len(name) > MAX_NAME:
        base, ext = os.path.splitext(name)
        name = base[: MAX_NAME - len(ext)] + ext
    return name


def guess_filename(url: str) -> str:
    """Display name derived from the URL (the server may later give a better one)."""
    try:
        path = urlsplit(url).path
    except ValueError:
        return "download"
    return sanitize_filename(unquote(path.rsplit("/", 1)[-1]))


def ensure_within(base: str, path: str) -> str:
    """Return the absolute path or raise ValueError if it escapes `base`."""
    base_abs = os.path.realpath(base)
    target = os.path.realpath(path)
    if os.path.commonpath([base_abs, target]) != base_abs:
        raise ValueError("path escapes the download directory")
    return target


def check_directory(directory: str) -> None:
    """Create the directory if needed and verify it is writable. Raises OSError."""
    os.makedirs(directory, exist_ok=True)
    if not os.access(directory, os.W_OK):
        raise PermissionError(f"The folder is not writable: {directory}")


def free_space(directory: str) -> int:
    probe = directory
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)
    return shutil.disk_usage(probe or ".").free
