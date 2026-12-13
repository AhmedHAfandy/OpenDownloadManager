"""Human readable messages for engine error codes (aria2 exit codes)."""
from __future__ import annotations

_ARIA2 = {
    1: "Unknown error.",
    2: "The connection timed out.",
    3: "The file was not found on the server (HTTP 404).",
    4: "The file was not found on the server (HTTP 404).",
    5: "The download was too slow and was aborted.",
    6: "Network problem: could not connect to the server.",
    7: "The download was interrupted before it finished.",
    8: "The server does not support resuming this download.",
    9: "Not enough free disk space.",
    10: "The partial file does not match its control data.",
    11: "The same file is already being downloaded.",
    13: "A file with this name already exists.",
    14: "Could not rename the file.",
    15: "Could not open the existing file.",
    16: "Could not create the file (check permissions, the folder, and that the path is not too long).",
    17: "Disk write error.",
    18: "Could not create the destination folder.",
    19: "DNS lookup failed: the server name could not be resolved.",
    21: "FTP command failed.",
    22: "The server sent an unexpected HTTP response.",
    23: "Too many redirects.",
    24: "Authorization failed (HTTP 401/403).",
    29: "The server is temporarily unavailable (HTTP 503) or is throttling requests.",
    32: "Checksum verification failed.",
}


def friendly_error(code: int, raw: str = "") -> str:
    """Return a user-facing message. The raw engine text is NOT included because it
    may contain URLs with access tokens; it is only written (redacted) to the log."""
    low = (raw or "").lower()
    if code in (0, 1) and low:
        if any(k in low for k in ("refused", "unreachable", "connection reset", "actively refused")):
            return _ARIA2[6]
        if any(k in low for k in ("resolve", "name or service", "no address", "no such host", "host is known", "getaddrinfo")):
            return _ARIA2[19]
        if "timed out" in low or "timeout" in low:
            return _ARIA2[2]
        if "ssl" in low or "certificate" in low or "tls" in low:
            return "Secure connection failed: the server certificate could not be verified."
    if code in _ARIA2:
        return _ARIA2[code]
    return f"Download failed (error code {code})." if code else "Download failed."
