"""Scoped app/MCP transaction policy (receipts and reconciliation).

MCP wire support builds on TaskBridge.http (advertised URLs only). The
policy enforces read-before-write, stable idempotency keys, and confirmed
receipts; a successful transport call alone never confirms a mutation.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
import json
from typing import Any, Callable

from .bridge import TaskBridge, ScopeDenied
from .contracts import Receipt, validate_receipt


class MCPError(RuntimeError):
    pass


class MCPToolError(MCPError):
    """Tool-level error returned after an HTTP 200 JSON-RPC response."""


READ_PREFIXES = ("read_", "list_", "get_", "search_", "find_", "query_")


class AppPolicy:
    def __init__(self, bridge: TaskBridge):
        self.bridge = bridge
        self.advertised: set[str] = set()
        self.receipts: dict[str, Receipt] = {}

    def advertise_tools(self, names: list[str]) -> None:
        self.advertised.update(str(n) for n in names)

    def require_tool(self, tool: str) -> None:
        if tool not in self.advertised:
            raise ScopeDenied(f"unadvertised app tool: {tool!r}")

    @staticmethod
    def action_key(intent: str, target: str, operation: str, payload: Any) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        raw = "|".join([intent, target, operation, canonical]).encode("utf-8")
        return "k-" + hashlib.sha256(raw).hexdigest()[:32]

    def plan(self, *, intent: str, target: str, operation: str,
             precondition: str, postcondition: str, payload: Any) -> Receipt:
        key = self.action_key(intent, target, operation, payload)
        receipt = Receipt(intent=intent, target=target, operation=operation,
                          precondition=precondition, key=key,
                          postcondition=postcondition, state="planned", observation=None)
        validate_receipt(receipt.as_dict())
        self.receipts[key] = receipt
        return receipt

    def mark_pending(self, receipt: Receipt) -> None:
        receipt.state = "pending"
        validate_receipt(receipt.as_dict())

    def confirm(self, receipt: Receipt, observation: str) -> None:
        if not isinstance(observation, str) or not observation.strip():
            raise ValueError("confirmed receipt requires a non-empty observation")
        receipt.state = "confirmed"
        receipt.observation = observation[:128]
        validate_receipt(receipt.as_dict())

    def mark_unknown(self, receipt: Receipt, observation: str | None = None) -> None:
        receipt.state = "unknown"
        receipt.observation = (observation or "")[:128] or None
        validate_receipt(receipt.as_dict())

    def mark_failed(self, receipt: Receipt, observation: str | None = None) -> None:
        receipt.state = "failed"
        receipt.observation = (observation or "")[:128] or None
        validate_receipt(receipt.as_dict())

    async def reconcile(self, receipt: Receipt, reader) -> Receipt:
        """Reads the target after an uncertain write and confirms or marks unknown."""
        state = await reader()
        if isinstance(state, str) and state.strip():
            self.confirm(receipt, state.strip())
        elif receipt.state == "pending":
            self.mark_unknown(receipt, "postcondition not observed")
        return receipt


def _decode_mcp_body(reply: dict) -> list[dict]:
    # Official taskbridge.Session.http returns decoded "body" bytes; lightweight
    # fakes may provide base64 "body_b64". Accept both transport shapes.
    if isinstance(reply.get("body"), (bytes, bytearray)):
        text = bytes(reply["body"]).decode("utf-8", errors="replace").strip()
    elif isinstance(reply.get("body"), str):
        text = reply["body"].strip()
    elif isinstance(reply.get("body_b64"), str):
        text = base64.b64decode(reply["body_b64"]).decode("utf-8", errors="replace").strip()
    else:
        text = ""
    status = int(reply.get("status", 0) or 0)
    chunks: list[str]
    if text.startswith("{") or text.startswith("["):
        chunks = [text]
    else:
        chunks = ["\n".join(line[5:].lstrip() for line in block.splitlines()
                            if line.startswith("data:"))
                  for block in text.replace("\r\n", "\n").split("\n\n")]
    msgs: list[dict] = []
    for chunk in filter(None, chunks):
        try:
            data = json.loads(chunk)
        except ValueError:
            continue
        for item in (data if isinstance(data, list) else [data]):
            if isinstance(item, dict):
                msgs.append(item)
    if status >= 400:
        raise MCPError(f"HTTP {status}: {text[:200]}")
    if reply.get("ok") is False:
        raise MCPError(f"transport error: {reply.get('error', 'unknown')}")
    return msgs


class MCPClient:
    """Minimal Streamable-HTTP MCP client routed through Session.http."""

    VERSION = "2025-06-18"

    def __init__(self, bridge: TaskBridge, url: str):
        if not bridge.is_allowed_mcp_url(url):
            raise ScopeDenied("MCP server url is not advertised")
        self.bridge = bridge
        self.url = url
        self._ids = itertools.count(1)
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }

    async def rpc(self, method: str, params: dict | None = None,
                  notify: bool = False) -> dict | None:
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            msg["id"] = next(self._ids)
        reply = await self.bridge.http(
            self.url, method="POST", headers=dict(self.headers),
            body=json.dumps(msg).encode("utf-8"), timeout_sec=300,
        )
        msgs = _decode_mcp_body(reply)
        for hkey, hval in (reply.get("headers") or {}).items():
            if hkey.lower() == "mcp-session-id":
                self.headers["Mcp-Session-Id"] = hval
        if notify:
            return None
        for answer in msgs:
            if answer.get("id") == msg["id"]:
                if "error" in answer:
                    raise MCPError(f"{method}: {answer['error']}")
                result = answer.get("result")
                return result if isinstance(result, dict) else {}
        raise MCPError(f"{method}: no response in {len(msgs)} messages")

    async def initialize(self) -> dict:
        result = await self.rpc("initialize", {
            "protocolVersion": self.VERSION, "capabilities": {},
            "clientInfo": {"name": "ple-harness", "version": "0.1"},
        })
        version = result.get("protocolVersion")
        self.headers["MCP-Protocol-Version"] = version if isinstance(version, str) and version else self.VERSION
        await self.rpc("notifications/initialized", notify=True)
        return result

    async def list_tools(self, max_pages: int = 50) -> list[dict]:
        tools, cursor = [], None
        for _ in range(max_pages):
            page = await self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            found = page.get("tools") if isinstance(page.get("tools"), list) else []
            for t in found:
                if isinstance(t, dict) and isinstance(t.get("name"), str) and t["name"]:
                    tools.append({**t, "description": str(t.get("description") or ""),
                                  "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {}})
            cursor = page.get("nextCursor")
            if not cursor:
                break
        return tools

    async def call_tool(self, name: str, arguments: dict) -> dict:
        result = await self.rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise MCPToolError(str(result.get("content"))[:300])
        return result



def _result_text(result: dict) -> str:
    parts = []
    for item in (result.get("content") or []):
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text", "")))
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"]))
    return "\n".join(parts).strip()


class AppTransaction:
    """Discovery + read-only query + reconciled mutation over MCP."""

    def __init__(self, bridge: TaskBridge, server_url: str):
        self.bridge = bridge
        self.client = MCPClient(bridge, server_url)
        self.policy = AppPolicy(bridge)
        self._tools: dict[str, dict] = {}
        self._results: dict[str, str] = {}

    async def discover(self) -> list[str]:
        await self.client.initialize()
        tools = await self.client.list_tools()
        self._tools = {t["name"]: t for t in tools}
        self.policy.advertise_tools(list(self._tools))
        return sorted(self._tools)

    def is_read_only(self, tool: str) -> bool:
        info = self._tools.get(tool) or {}
        ann = info.get("annotations")
        if isinstance(ann, dict) and ann.get("readOnlyHint") is True:
            return True
        return tool.startswith(READ_PREFIXES)

    async def query_read(self, tool: str, arguments: dict) -> str:
        self.policy.require_tool(tool)
        if not self.is_read_only(tool):
            raise ScopeDenied(f"tool {tool!r} is not read-only")
        res = await self.client.call_tool(tool, arguments)
        return _result_text(res)

    async def execute_action(self, *, intent: str, target: str, operation: str,
                             tool: str, arguments: dict,
                             precondition: str, postcondition: str,
                             read_state: Callable[[], Any],
                             is_satisfied: Callable[[Any], bool],
                             state_text: Callable[[Any], str] = lambda s: json.dumps(s, sort_keys=True)) -> Receipt:
        """Executes a mutation with read-before-write and readback reconciliation."""
        self.policy.require_tool(tool)
        if self.is_read_only(tool):
            raise ScopeDenied(f"tool {tool!r} is read-only and cannot be used for actions")
        receipt = self.policy.plan(intent=intent, target=target, operation=operation,
                                   precondition=precondition, postcondition=postcondition,
                                   payload=arguments)
        # 1. Read current state; do not mutate if postcondition already holds.
        before = await read_state()
        if is_satisfied(before):
            self.policy.confirm(receipt, state_text(before))
            return receipt
        # 2. Apply with stable idempotency key.
        self.policy.mark_pending(receipt)
        try:
            result = await self.client.call_tool(tool, {**arguments, "idempotency_key": receipt.key})
        except Exception as exc:
            # Uncertain acknowledgment: read back, never blindly retry.
            try:
                after = await read_state()
            except Exception:
                self.policy.mark_unknown(receipt, f"transport: {type(exc).__name__}")
                return receipt
            if is_satisfied(after):
                self.policy.confirm(receipt, state_text(after))
            else:
                self.policy.mark_unknown(receipt, f"transport: {type(exc).__name__}")
            return receipt
        # 3. Read back to confirm the postcondition.
        after = await read_state()
        if is_satisfied(after):
            self.policy.confirm(receipt, state_text(after))
        else:
            self.policy.mark_unknown(receipt, _result_text(result)[:120] or "postcondition not observed")
        return receipt

    def tool_specs(self) -> list[dict]:
        """Returns discovered tool definitions (name, description, inputSchema)."""
        return [dict(v) for v in self._tools.values()]

    async def invoke(self, tool: str, arguments: dict) -> str:
        """Invokes any advertised MCP tool with receipt tracking; returns text result."""
        self.policy.require_tool(tool)
        intent = f"mcp:{tool}"
        target = str(arguments.get("target") or arguments.get("id") or arguments.get("name") or "app")
        key = self.policy.action_key(intent, target, tool, arguments)
        existing = self.policy.receipts.get(key)
        if existing is not None:
            if existing.state == "confirmed":
                # Session-local idempotency: replay cached result, do not mutate twice.
                return self._results.get(key, existing.observation or "ok")
            if existing.state in ("planned", "pending", "unknown"):
                raise MCPError("previous MCP mutation with same key is pending/unknown; reconcile before retrying")
        receipt = self.policy.plan(
            intent=intent, target=target, operation=tool,
            precondition="advertised MCP tool call requested",
            postcondition="tool call returned without error",
            payload=arguments,
        )
        self.policy.mark_pending(receipt)
        try:
            result = await self.client.call_tool(tool, arguments)
        except MCPToolError as exc:
            self.policy.mark_failed(receipt, str(exc)[:120])
            raise
        except Exception as exc:
            self.policy.mark_unknown(receipt, f"{type(exc).__name__}")
            raise
        text = _result_text(result)
        self._results[receipt.key] = text
        self.policy.confirm(receipt, (text or "ok")[:120])
        return text
