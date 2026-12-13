"""URL validation with user-facing reasons, and redaction for logs."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

ALLOWED_SCHEMES = ("http", "https", "ftp", "sftp")
MAX_URL = 8192


@dataclass(frozen=True)
class UrlCheck:
    ok: bool
    code: str = ""
    message: str = ""


def validate_url(url: str) -> UrlCheck:
    url = (url or "").strip()
    if not url:
        return UrlCheck(False, "empty", "Enter a download link.")
    if len(url) > MAX_URL:
        return UrlCheck(False, "too_long", "The link is too long.")
    if any(c.isspace() for c in url) or any(ord(c) < 32 for c in url):
        return UrlCheck(False, "whitespace", "The link contains spaces or control characters.")
    try:
        parts = urlsplit(url)
        port = parts.port  # raises ValueError if invalid
    except ValueError:
        return UrlCheck(False, "malformed", "The link is malformed (check the port number).")
    if not parts.scheme:
        return UrlCheck(False, "no_scheme", "The link must start with http://, https:// or ftp://.")
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        return UrlCheck(False, "scheme", f"The '{parts.scheme}' protocol is not supported. "
                                         f"Supported: {', '.join(ALLOWED_SCHEMES)}.")
    if not parts.hostname:
        return UrlCheck(False, "no_host", "The link has no server name.")
    if port is not None and not (0 < port < 65536):
        return UrlCheck(False, "port", "The port number is out of range.")
    return UrlCheck(True)


def redact_url(url: str) -> str:
    """Remove credentials, query and fragment so tokens never reach logs."""
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        if p.port:
            host += f":{p.port}"
        return urlunsplit((p.scheme, host, p.path, "", ""))
    except ValueError:
        return "<invalid-url>"
