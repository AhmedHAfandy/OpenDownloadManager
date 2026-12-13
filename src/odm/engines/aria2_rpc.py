"""Minimal aria2 JSON-RPC client over HTTP (stdlib only, loopback only)."""
from __future__ import annotations

import itertools
import json
import urllib.error
import urllib.request

from odm.engines.base import EngineUnavailable

_ids = itertools.count(1)


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"aria2 RPC error {code}: {message}")
        self.code = code
        self.message = message


class Aria2Rpc:
    def __init__(self, port: int, secret: str, host: str = "127.0.0.1", timeout: float = 5.0):
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("The RPC endpoint must be a loopback address.")
        self.url = f"http://{host}:{port}/jsonrpc"
        self._secret = secret
        self.timeout = timeout
        # ProxyHandler({}) = never route local RPC through a system proxy.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _post(self, payload: dict):
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:  # aria2 answers 4xx with a JSON body for RPC errors
            try:
                return json.loads(exc.read())
            except Exception:
                raise EngineUnavailable(f"RPC HTTP {exc.code}") from exc
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            raise EngineUnavailable(f"cannot reach the download engine: {exc}") from exc

    def call(self, method: str, *params):
        full = [f"token:{self._secret}", *params] if method.startswith("aria2.") else list(params)
        reply = self._post({"jsonrpc": "2.0", "id": str(next(_ids)), "method": method, "params": full})
        if "error" in reply:
            raise RpcError(reply["error"].get("code", 0), reply["error"].get("message", ""))
        return reply["result"]

    def multicall(self, calls: list[tuple[str, list]]) -> list:
        methods = [{"methodName": m, "params": [f"token:{self._secret}", *p]} for m, p in calls]
        results = self.call("system.multicall", methods)
        out = []
        for r in results:
            if isinstance(r, dict) and "faultCode" in r:
                raise RpcError(r["faultCode"], r.get("faultString", ""))
            out.append(r[0])
        return out
