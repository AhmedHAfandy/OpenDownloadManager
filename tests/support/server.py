"""Local HTTP test server simulating the situations a download manager meets.

Content is deterministic: any byte range can be regenerated, so SHA-256 of a
file of N bytes can be computed without storing it.
Routes (all take a size in bytes):
  /data/<size>[/<name>]   full Range support
  /norange/<size>         ignores Range, no Accept-Ranges
  /slow/<size>?bps=N      Range support, throttled per connection (default 300 KB/s)
  /drop/<size>            first request dies half-way, later ones succeed
  /gate/<size>            404 while server.gate_open is False, else like /data
  /status/<code>          answers with that HTTP status
  /arabic/<size>          Content-Disposition with an Arabic file name containing spaces
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

BLOCK = 4096


def _block(i: int) -> bytes:
    return hashlib.shake_128(i.to_bytes(8, "little")).digest(BLOCK)


def generate(start: int, end: int):
    """Yield the bytes of [start, end] inclusive, in chunks."""
    pos = start
    while pos <= end:
        blk = _block(pos // BLOCK)
        off = pos % BLOCK
        take = min(BLOCK - off, end - pos + 1)
        yield blk[off:off + take]
        pos += take


def sha256_of(size: int) -> str:
    h = hashlib.sha256()
    for chunk in generate(0, size - 1):
        h.update(chunk)
    return h.hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # silence
        pass

    def _parse_range(self, size: int):
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        if not m or (m.group(1) == "" and m.group(2) == ""):
            return None
        if m.group(1) == "":
            n = int(m.group(2))
            return max(0, size - n), size - 1
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else size - 1
        return start, min(end, size - 1)

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _serve(self, head: bool):
        srv = self.server
        url = urlsplit(self.path)
        parts = url.path.strip("/").split("/")
        kind = parts[0]
        query = parse_qs(url.query)
        with srv.lock:
            srv.requests.append({"method": "HEAD" if head else "GET", "path": self.path,
                                 "range": self.headers.get("Range")})
            srv.active += 1
            srv.max_active = max(srv.max_active, srv.active)
        try:
            if kind == "status":
                self.send_response(int(parts[1]))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            size = int(parts[1])
            if kind == "gate" and not srv.gate_open:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            supports_range = kind != "norange"
            rng = self._parse_range(size) if supports_range else None
            if rng:
                start, end = rng
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                start, end = 0, size - 1
                self.send_response(200)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Content-Type", "application/octet-stream")
            if supports_range:
                self.send_header("Accept-Ranges", "bytes")
            if kind == "arabic":
                self.send_header("Content-Disposition",
                                 "attachment; filename*=UTF-8''%D9%85%D9%84%D9%81%20%D8%A7%D8%AE%D8%AA%D8%A8%D8%A7%D8%B1.bin")
            self.end_headers()
            if head:
                return
            bps = int(query.get("bps", [300_000])[0]) if kind == "slow" else 0
            t0 = time.monotonic()
            drop_after = None
            if kind == "drop":
                with srv.lock:
                    if srv.drops_left > 0:
                        srv.drops_left -= 1
                        drop_after = (end - start + 1) // 2
            sent = 0
            for chunk in generate(start, end):
                if bps:
                    self.wfile.write(chunk)
                    sent += len(chunk)
                    with srv.lock:
                        srv.bytes_sent += len(chunk)
                    # sleep only the deficit against a monotonic schedule: accurate even when
                    # the OS timer granularity is ~15 ms (Windows) and one sleep() would overshoot
                    deficit = t0 + sent / bps - time.monotonic()
                    if deficit > 0.005:
                        time.sleep(deficit)
                else:
                    self.wfile.write(chunk)
                    sent += len(chunk)
                    with srv.lock:
                        srv.bytes_sent += len(chunk)
                if drop_after is not None and sent >= drop_after:
                    self.close_connection = True
                    self.connection.shutdown(2)
                    return
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
        finally:
            with srv.lock:
                srv.active -= 1


class TestServer(ThreadingHTTPServer):
    __test__ = False
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.active = 0
        self.max_active = 0
        self.bytes_sent = 0
        self.gate_open = False
        self.drops_left = 1
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.max_active = 0
            self.bytes_sent = 0
            self.gate_open = False
            self.drops_left = 1

    def ranged_gets(self) -> list[str]:
        with self.lock:
            return [r["range"] for r in self.requests if r["method"] == "GET" and r["range"]]

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()
