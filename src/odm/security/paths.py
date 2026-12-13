"""Filename / path safety: traversal protection, Windows reserved names, limits."""
from __future__ import annotations

import os
import re
import shutil
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Bidirectional override/embedding/isolate controls let "photo\u202Egnp.exe" display as "photoexe.png".
_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069]")
MAX_NAME_BYTES = 200    # upper bound for one name in UTF-8 bytes (Arabic letters take 2 each)
PATH_LIMIT = 250        # classic Windows MAX_PATH (260) minus a safety margin, counted in UTF-16 units
_ENGINE_SUFFIX = len(".aria2") + 2   # control file + room for aria2's ".1" auto-rename
_COMPOUND_EXT = re.compile(r"(\.tar\.(?:gz|bz2|xz|zst|lz|lzma|z))$", re.I)


def utf16_len(text: str) -> int:
    """Length in UTF-16 code units: what Windows counts against its 255 / 260 limits."""
    return len(text.encode("utf-16-le")) // 2


def _existing_ancestor(directory: str) -> str:
    probe = os.path.abspath(directory)
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    return probe or "."


MIN_NAME_BYTES = 32      # never shrink a name below this, whatever the file system reports
DEFAULT_FS_NAME_MAX = 255


def _fs_name_max(directory: str) -> int:
    """Maximum length in BYTES of one file name on the file system holding `directory`.

    os.pathconf exists only on Unix, so it is looked up with getattr: on Windows (or any platform
    without it, or when it fails or returns a nonsensical value) the common default of 255 is used."""
    pathconf = getattr(os, "pathconf", None)
    if pathconf is None:
        return DEFAULT_FS_NAME_MAX
    try:
        value = pathconf(_existing_ancestor(directory), "PC_NAME_MAX")
    except (OSError, ValueError, TypeError):
        return DEFAULT_FS_NAME_MAX
    return value if isinstance(value, int) and value >= MIN_NAME_BYTES else DEFAULT_FS_NAME_MAX


def name_limits(directory: str, *, windows: bool | None = None) -> tuple[int, int]:
    """Return (max UTF-16 units, max UTF-8 bytes) for ONE file name created inside `directory`.

    Combines every limit that can bite: the per-name limit of the file system (255 bytes on ext4,
    143 on eCryptfs, queried with pathconf), the whole-path limit (260 units on Windows), the room
    aria2 needs for its '.aria2' control file and its '.1' renaming, and our own byte cap."""
    windows = (sys.platform == "win32") if windows is None else windows
    sep = "\\" if windows else "/"
    base = directory if windows else os.path.abspath(directory)
    prefix_units = utf16_len(base.rstrip("\\/") + sep)
    by_path = PATH_LIMIT - prefix_units - _ENGINE_SUFFIX
    if windows:
        name_units = 255 - _ENGINE_SUFFIX
        name_bytes = MAX_NAME_BYTES
    else:
        fs_name_max = _fs_name_max(directory)
        name_units = 255 - _ENGINE_SUFFIX
        name_bytes = max(MIN_NAME_BYTES, min(MAX_NAME_BYTES, fs_name_max - _ENGINE_SUFFIX - 8))
    return min(by_path, name_units), name_bytes


def _split_ext(name: str) -> tuple[str, str]:
    m = _COMPOUND_EXT.search(name)
    if m:
        return name[: m.start()], m.group(1)
    base, ext = os.path.splitext(name)
    return (name, "") if len(ext) > 16 else (base, ext)


def _cap(name: str, max_units: int, max_bytes: int) -> str:
    """Shorten `name` to both limits, keeping the (possibly compound) extension. Works on whole
    characters, so a UTF-8 sequence or surrogate pair is never cut in half."""
    def fits(n: str) -> bool:
        return utf16_len(n) <= max_units and len(n.encode("utf-8")) <= max_bytes
    if fits(name):
        return name
    base, ext = _split_ext(name)
    if not fits("x" + ext):          # absurdly long extension: drop it rather than fail
        base, ext = name, ""
    while base and not fits(base + ext):
        base = base[:-1]
    # do not leave a dangling combining mark / joiner / space / dot at the cut
    while base and (unicodedata.combining(base[-1]) or unicodedata.category(base[-1]) in ("Mn", "Cf", "Zs")
                    or base[-1] in " ."):
        base = base[:-1]
    return (base + ext) or "download"


def sanitize_filename(name: str, default: str = "download", directory: str | None = None) -> str:
    """Return a single safe path component: no separators, no '..', no Windows-reserved names,
    no bidi overrides, and short enough for the file system (see name_limits)."""
    name = (name or "").replace("\\", "/").split("/")[-1]  # drop any directory part
    name = _BIDI.sub("", name)
    name = _BAD_CHARS.sub("_", name).strip(" .")
    if not name:
        return default
    stem, dot, ext = name.partition(".")
    if stem.upper() in _RESERVED:
        name = "_" + name
    units, nbytes = name_limits(directory) if directory else (255 - _ENGINE_SUFFIX, MAX_NAME_BYTES)
    return _cap(name, units, nbytes)


def fit_name(directory: str, name: str) -> str:
    """Final, central step before a name is handed to the engine: shorten it so that
    directory + name (+ '.aria2' and '.1') respects every limit. Idempotent."""
    units, nbytes = name_limits(directory)
    if units < 8:
        raise ValueError("The destination folder path is too long. Choose a shorter folder.")
    return _cap(name, units, nbytes)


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
    try:
        # normcase: Windows paths are case-insensitive; commonpath raises ValueError across drives
        inside = os.path.commonpath([os.path.normcase(base_abs), os.path.normcase(target)]) == os.path.normcase(base_abs)
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("path escapes the download directory")
    return target


def normalize_engine_path(path: str, mod=os.path) -> str:
    """aria2 on Windows reports 'C:\\dl/file.bin' (mixed separators). Store one consistent form.
    `mod` can be ntpath/posixpath so both behaviours are unit-testable on any OS."""
    return mod.normpath(path) if path else path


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


def remove_with_retry(path: str, attempts: int = 15, delay: float = 0.2) -> bool:
    """Delete a file, retrying: on Windows a file the engine just released can stay locked for a moment
    (also by antivirus scanners). Returns True when the file is gone."""
    import time
    for _ in range(attempts):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(delay)
    return not os.path.exists(path)
