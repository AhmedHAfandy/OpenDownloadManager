"""Automatic file classification by extension."""
from __future__ import annotations

import os

_MAP = {
    "video": {"mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "ts", "3gp"},
    "music": {"mp3", "flac", "wav", "aac", "ogg", "m4a", "wma", "opus"},
    "documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "epub", "odt", "csv", "rtf"},
    "programs": {"exe", "msi", "apk", "dmg", "deb", "rpm", "appimage", "bat", "iso"},
    "archives": {"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz", "zst"},
    "images": {"jpg", "jpeg", "png", "gif", "bmp", "svg", "webp", "tif", "tiff", "ico"},
}
CATEGORIES = ("video", "music", "documents", "programs", "archives", "images", "other")


def categorize(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    for cat, exts in _MAP.items():
        if ext in exts:
            return cat
    return "other"
