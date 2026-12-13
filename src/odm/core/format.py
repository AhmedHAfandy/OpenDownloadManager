"""Formatting helpers for sizes, speeds and durations."""
from __future__ import annotations


def human_size(n: int | float | None) -> str:
    if n is None or n < 0:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "—"


def human_speed(bps: int | float) -> str:
    return f"{human_size(bps)}/s" if bps and bps > 0 else ""


def human_eta(seconds: int | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s % 3600) // 60:02d}m"
