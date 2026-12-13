"""Rotating file log. A filter strips URL query strings / credentials from every record."""
from __future__ import annotations

import logging
import logging.handlers
import os
import re

_URL = re.compile(r"(https?|ftp|sftp)://[^\s'\"]+", re.I)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        from odm.security.urlcheck import redact_url
        record.msg = _URL.sub(lambda m: redact_url(m.group(0)), str(record.getMessage()))
        record.args = ()
        return True


def setup(data_dir: str, level: int = logging.INFO) -> None:
    handler = logging.handlers.RotatingFileHandler(os.path.join(data_dir, "odm.log"), maxBytes=1_000_000,
                                                    backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactFilter())
    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(handler)
