"""Evaluator bridge adapter, frame limits, and fake evaluator helpers.

`TaskBridge` wraps an official `taskbridge.Session` (or a duck-typed fake
with the same async methods) and enforces local transport policy:
bounded concurrency, 16 MiB frame checks, chunked/confirmed writes, and
advertised-app-only HTTP. It never interprets task evidence.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import itertools
import json
import os
import shlex
from typing import Any, Awaitable, Callable

MAX_FRAME_BYTES = 16 << 20  # protocol v1
MAX_OUTSTANDING = 4  # local default, below protocol ceiling of 8
MAX_WRITE_BYTES = 10_000_000
WRITE_CHUNK = 6 << 20  # stage large files in 6 MB chunks
MAX_READ_BYTES = 100_000 * 100


class BridgeError(RuntimeError):
    """Transport or protocol limit failure."""


class ScopeDenied(PermissionError):
    """Operation rejected by local policy."""


def validate_frame_size(frame: str | bytes) -> int:
    """Rejects frames above the protocol 16 MiB ceiling."""
    size = len(frame.encode("utf-8") if isinstance(frame, str) else frame)
    if size > MAX_FRAME_BYTES:
        raise BridgeError(f"frame size {size} exceeds {MAX_FRAME_BYTES} bytes")
    return size


def shq(s: str) -> str:
    return shlex.quote(s)


class TaskBridge:
    """Validated adapter over one evaluator task session."""

    def __init__(self, session: Any):
        self._session = session
        self.instruction: str = getattr(session, "instruction", "")
        self.workdir: str = getattr(session, "workdir", "/") or "/"
        self.limits: dict = dict(getattr(session, "limits", {}) or {})
        self.mcp_servers: list[dict] = list(getattr(session, "mcp_servers", []) or [])
        self._write_lock = asyncio.Lock()

    def time_left(self) -> float | None:
        fn = getattr(self._session, "time_left", None)
        return fn() if callable(fn) else None

    async def log(self, text: str) -> None:
        # Keep logs operation-scoped and bounded; never log task content.
        safe = " ".join(str(text).split())[:2000]
        fn = getattr(self._session, "log", None)
        if callable(fn):
            await fn(safe)

    async def usage(self, model: str, input_tokens: int, output_tokens: int,
                    cache_read_tokens: int = 0) -> None:
        declared = os.environ.get("MODEL_NAME")
        if declared and model != declared:
            raise BridgeError(f"model mismatch: declared {declared!r}, called {model!r}")
        if min(input_tokens, output_tokens, cache_read_tokens) < 0:
            raise BridgeError("negative token usage")
        fn = getattr(self._session, "usage", None)
        if callable(fn):
            await fn(model, int(input_tokens), int(output_tokens), int(cache_read_tokens))

    async def exec(self, command: str, timeout_sec: int = 120) -> dict:
        if not isinstance(command, str) or not command.strip():
            raise BridgeError("exec requires a non-empty command string")
        timeout = int(timeout_sec)
        if not (1 <= timeout <= 600):
            timeout = max(1, min(timeout, 600))
        raw = await self._session.exec(command, timeout_sec=timeout)
        if not isinstance(raw, dict):
            raise BridgeError("exec result must be a mapping")
        return {
            "exit_code": int(raw.get("exit_code", 1)),
            "output": str(raw.get("output", "")),
            "truncated": bool(raw.get("truncated", False)),
            "timed_out": bool(raw.get("timed_out", False)),
        }

    async def read_bytes(self, path: str) -> bytes:
        raw = await self._session.read_file(path)
        data = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        if len(data) > MAX_READ_BYTES:
            raise BridgeError(f"read_file exceeds limit: {len(data)} bytes")
        return data

    async def read_text(self, path: str, encoding: str = "utf-8") -> str:
        return (await self.read_bytes(path)).decode(encoding)

    async def write_bytes(self, path: str, data: bytes, append: bool = False) -> int:
        if not isinstance(data, (bytes, bytearray)):
            raise BridgeError("write_bytes requires bytes")
        data = bytes(data)
        total = 0
        async with self._write_lock:
            first = not append
            for offset in range(0, len(data), WRITE_CHUNK):
                chunk = data[offset:offset + WRITE_CHUNK]
                before = total
                written = await self._session.write_file(path, chunk, append=not first)
                first = False
                total += len(chunk)
                if isinstance(written, int):
                    # Official Session.write_file returns the resulting file size
                    # (cumulative), while lightweight fakes may return chunk size.
                    allowed = {len(chunk), total}
                    if first is False and offset == 0:
                        allowed.add(len(data))
                    if not append and written not in allowed:
                        raise BridgeError(f"short write at offset {offset}: {written} != {len(chunk)}")
                    if append and written < len(chunk) and written not in (len(chunk), total):
                        raise BridgeError(f"short append write at offset {offset}: {written} < {len(chunk)}")
            if not data:
                written = await self._session.write_file(path, b"", append=append)
                total = int(written) if isinstance(written, int) else 0
        return total

    async def write_json(self, path: str, obj: Any) -> int:
        return await self.write_bytes(path, json.dumps(obj, indent=1).encode("utf-8"))

    async def confirm_digest(self, path: str, data: bytes) -> bool:
        """Confirms written bytes by readback or sha256sum for large files."""
        if len(data) <= MAX_READ_BYTES:
            try:
                back = await self.read_bytes(path)
            except Exception:
                return False
            return back == data
        r = await self.exec(f"sha256sum -- {shq(path)}", timeout_sec=60)
        if r["exit_code"] != 0:
            return False
        return r["output"].strip().split()[0].lower() == hashlib.sha256(data).hexdigest()

    async def move(self, src: str, dst: str) -> None:
        r = await self.exec(f"mv -f -- {shq(src)} {shq(dst)}", timeout_sec=60)
        if r["exit_code"] != 0 or r["timed_out"]:
            raise BridgeError(f"move failed: {r['output'][:200]}")

    async def remove(self, path: str) -> None:
        await self.exec(f"rm -f -- {shq(path)}", timeout_sec=60)

    def is_allowed_mcp_url(self, url: str) -> bool:
        for server in self.mcp_servers:
            base = str(server.get("url") or "")
            if not base:
                continue
            if url == base:
                return True
            if "?" not in base and url.startswith(base):
                return True
        return False

    async def http(self, url: str, method: str = "POST", headers: dict | None = None,
                   body: bytes = b"", timeout_sec: int = 120) -> dict:
        if not self.is_allowed_mcp_url(url):
            raise ScopeDenied("http target is not an advertised MCP server url")
        raw = await self._session.http(
            url, method=method, headers=dict(headers or {}), body=body,
            timeout_sec=max(1, min(int(timeout_sec), 600)),
        )
        if not isinstance(raw, dict):
            raise BridgeError("http result must be a mapping")
        return raw


class ProtocolCorrelator:
    """Outstanding-request table with unique IDs and bounded concurrency.

    Used by the transport adapter/tests to correlate concurrent requests;
    a fake peer can complete replies in arbitrary (reordered) order.
    """

    def __init__(self, send: Callable[[dict], Awaitable[None]],
                 max_outstanding: int = MAX_OUTSTANDING):
        self._send = send
        self._max = max_outstanding
        self._pending: dict[str, asyncio.Future] = {}
        self._sem = asyncio.Semaphore(max_outstanding)
        self._ids = itertools.count(1)
        self._closed = False

    async def request(self, frame_type: str, **fields: Any) -> Any:
        async with self._sem:
            if self._closed:
                raise BridgeError("correlator closed")
            rid = f"req-{next(self._ids)}"
            frame = {"type": frame_type, "id": rid, **fields}
            validate_frame_size(json.dumps(frame, separators=(",", ":")))
            fut = asyncio.get_running_loop().create_future()
            self._pending[rid] = fut
            try:
                await self._send(frame)
                return await fut
            finally:
                self._pending.pop(rid, None)

    def on_result(self, message: dict) -> bool:
        if not isinstance(message, dict) or message.get("type") != "result":
            return False
        rid = message.get("id")
        fut = self._pending.get(rid)
        if fut is None or fut.done():
            return False
        fut.set_result(message)
        return True

    def cancel_all(self, reason: str = "cancelled") -> int:
        n = 0
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(asyncio.CancelledError(reason))
                n += 1
        return n

    def close(self) -> None:
        self._closed = True
        self.cancel_all("closed")


# ---------------------------------------------------------------------------
# Fake evaluator / session for offline tests (no network, no model)
# ---------------------------------------------------------------------------

class FakeSession:
    """Duck-typed fake of taskbridge.Session with protocol-faithful methods."""

    def __init__(self, *, instruction: str, workdir: str = "/app",
                 limits: dict | None = None, mcp_servers: list[dict] | None = None,
                 time_budget: float | None = None, clock: Callable[[], float] | None = None):
        self.instruction = instruction
        self.workdir = workdir
        self.limits = dict(limits or {"agent_timeout_sec": 600, "exec_timeout_sec": 120,
                                      "max_output_bytes": 100000, "max_write_bytes": MAX_WRITE_BYTES})
        self.mcp_servers = list(mcp_servers or [])
        self.files: dict[str, bytes] = {}
        self.logs: list[str] = []
        self.usages: list[tuple] = []
        self.exec_calls: list[str] = []
        self.http_calls: list[dict] = []
        self.cancelled = asyncio.Event()
        self._budget = time_budget
        self._clock = clock
        self.fail_next_write: str | None = None  # "raise" | "short"
        self.write_events: list[tuple[str, int]] = []

    # taskbridge Session-compatible API
    async def exec(self, command: str, timeout_sec: int = 120) -> dict:
        self.exec_calls.append(command)
        parts = shlex.split(command)
        if not parts:
            return {"exit_code": 2, "output": "empty command", "truncated": False, "timed_out": False}
        if self.cancelled.is_set():
            return {"exit_code": 124, "output": "cancelled", "truncated": False, "timed_out": True}
        if parts[0] == "mv" and len(parts) == 5 and parts[1] == "-f":
            src, dst = parts[3], parts[4]
            if src not in self.files:
                return {"exit_code": 1, "output": f"mv: cannot stat {src}", "truncated": False, "timed_out": False}
            self.files[dst] = self.files.pop(src)
            return {"exit_code": 0, "output": "", "truncated": False, "timed_out": False}
        if parts[0] == "rm" and len(parts) == 4 and parts[1] == "-f":
            self.files.pop(parts[3], None)
            return {"exit_code": 0, "output": "", "truncated": False, "timed_out": False}
        if parts[0] == "sha256sum" and len(parts) == 4 and parts[1] == "--":
            data = self.files.get(parts[3])
            if data is None:
                return {"exit_code": 1, "output": "missing", "truncated": False, "timed_out": False}
            return {"exit_code": 0, "output": f"{hashlib.sha256(data).hexdigest()}  {parts[3]}",
                    "truncated": False, "timed_out": False}
        if parts[0] == "mkdir" and len(parts) >= 2:
            return {"exit_code": 0, "output": "", "truncated": False, "timed_out": False}
        return {"exit_code": 127, "output": f"fake exec unsupported: {parts[0]}", "truncated": False, "timed_out": False}

    async def read_file(self, path: str) -> bytes:
        if path not in self.files:
            raise KeyError(path)
        return self.files[path]

    async def write_file(self, path: str, data: bytes, append: bool = False) -> int:
        if self.fail_next_write == "raise":
            self.fail_next_write = None
            raise ConnectionError("simulated interrupted transfer")
        if self.fail_next_write == "short":
            self.fail_next_write = None
            return max(0, len(data) - 1)
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        if append and path in self.files:
            self.files[path] += raw
        else:
            self.files[path] = raw
        self.write_events.append((path, len(raw)))
        return len(raw)

    async def http(self, url: str, method: str = "POST", headers: dict | None = None,
                   body: bytes = b"", timeout_sec: int = 120) -> dict:
        self.http_calls.append({"url": url, "method": method, "headers": headers, "body": body})
        return {"ok": True, "status": 200, "headers": {}, "body_b64": base64.b64encode(b"{}").decode()}

    async def log(self, text: str) -> None:
        self.logs.append(text)

    async def usage(self, model: str, input_tokens: int, output_tokens: int,
                    cache_read_tokens: int = 0) -> None:
        self.usages.append((model, input_tokens, output_tokens, cache_read_tokens))

    def time_left(self) -> float | None:
        if self._budget is None:
            return None
        if self._clock is None:
            return self._budget
        return self._budget - self._clock()


class FakePeer:
    """In-memory fake evaluator that can reorder results and delay replies."""

    def __init__(self, delays: dict[str, float] | None = None):
        self.delays = dict(delays or {})
        self.received: list[dict] = []
        self.sent: list[dict] = []
        self._inbox: asyncio.Queue = asyncio.Queue()

    async def send(self, frame: dict) -> None:
        validate_frame_size(json.dumps(frame, separators=(",", ":")))
        self.received.append(frame)
        rid = frame.get("id")
        delay = self.delays.get(rid, 0.0)

        async def respond():
            if delay:
                await asyncio.sleep(delay)
            result = {"type": "result", "id": rid, "ok": True, "value": frame.get("command", frame.get("path", ""))}
            self.sent.append(result)
            await self._inbox.put(result)

        asyncio.create_task(respond())

    async def receive(self) -> dict:
        return await self._inbox.get()
