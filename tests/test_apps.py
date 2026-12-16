import asyncio
import base64
import json
import unittest

from pleharness.apps import (
    AppTransaction, MCPToolError, _result_text,
)
from pleharness.bridge import FakeSession, ScopeDenied, TaskBridge


class FakeAppSession(FakeSession):
    """Fake in-memory MCP app (work packages) behind Session.http."""

    def __init__(self, **kw):
        super().__init__(mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}], **kw)
        self.packages: dict[str, dict] = {}
        self.create_calls: int = 0
        self.lose_next_ack = False
        self.tools = [
            {"name": "list_work_packages", "description": "list", "inputSchema": {}, "annotations": {"readOnlyHint": True}},
            {"name": "get_work_package", "description": "get", "inputSchema": {}, "annotations": {"readOnlyHint": True}},
            {"name": "create_work_package", "description": "create", "inputSchema": {}},
            {"name": "get_broken", "description": "broken", "inputSchema": {}, "annotations": {"readOnlyHint": True}},
        ]

    def _reply(self, result=None, error=None, rid=None, headers=None):
        payload = {"jsonrpc": "2.0", "id": rid}
        if error is not None:
            payload["error"] = error
        else:
            payload["result"] = result
        return {"ok": True, "status": 200, "headers": headers or {},
                "body_b64": base64.b64encode(json.dumps(payload).encode()).decode()}

    async def http(self, url, method="POST", headers=None, body=b"", timeout_sec=120):
        msg = json.loads(body.decode())
        if "id" not in msg:
            return {"ok": True, "status": 202, "headers": {}, "body_b64": ""}
        rid, m = msg["id"], msg.get("method")
        if m == "initialize":
            return self._reply({"protocolVersion": "2025-06-18", "capabilities": {}}, rid=rid,
                               headers={"mcp-session-id": "sess-1"})
        if m == "tools/list":
            return self._reply({"tools": self.tools}, rid=rid)
        if m == "tools/call":
            name = msg["params"]["name"]
            args = msg["params"].get("arguments", {})
            if name == "list_work_packages":
                return self._reply({"content": [{"type": "text", "text": json.dumps(sorted(self.packages))}]}, rid=rid)
            if name == "get_work_package":
                tgt = args.get("target")
                pkg = self.packages.get(tgt)
                return self._reply({"structuredContent": {"found": pkg is not None, "package": pkg}}, rid=rid)
            if name == "get_broken":
                return self._reply({"isError": True, "content": [{"type": "text", "text": "tool failed"}]}, rid=rid)
            if name == "create_work_package":
                self.create_calls += 1
                key = args.get("idempotency_key")
                target = args.get("target")
                existing = next((p for p in self.packages.values() if p["key"] == key), None)
                if existing:
                    pkg = existing
                else:
                    pkg = {"id": f"wp-{len(self.packages) + 1}", "target": target, "key": key, "state": "open"}
                    self.packages[target] = pkg
                if self.lose_next_ack:
                    self.lose_next_ack = False
                    raise ConnectionError("simulated lost acknowledgment")
                return self._reply({"structuredContent": {"package": pkg}}, rid=rid)
        return self._reply(error={"code": -32601, "message": "method not found"}, rid=rid)


class AppTests(unittest.IsolatedAsyncioTestCase):
    async def make_tx(self):
        session = FakeAppSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        tx = AppTransaction(bridge, "http://127.0.0.1:8000/mcp/")
        names = await tx.discover()
        return session, tx, names

    async def test_discover_and_read_only_policy(self):
        session, tx, names = await self.make_tx()
        self.assertEqual(names, ["create_work_package", "get_broken", "get_work_package", "list_work_packages"])
        out = await tx.query_read("get_work_package", {"target": "PXA-1"})
        self.assertIn('"found": false', out)
        with self.assertRaises(ScopeDenied):
            await tx.query_read("create_work_package", {"target": "PXA-1"})
        with self.assertRaises(ScopeDenied):
            await tx.query_read("unknown_tool", {})
        with self.assertRaises(MCPToolError):
            await tx.query_read("get_broken", {})

    async def test_action_reconciles_and_is_idempotent(self):
        session, tx, _ = await self.make_tx()

        async def read_state():
            raw = await tx.query_read("get_work_package", {"target": "PXA-1"})
            return json.loads(raw)

        def satisfied(state):
            return bool(state.get("found"))

        receipt = await tx.execute_action(
            intent="open work package", target="PXA-1", operation="create_work_package",
            tool="create_work_package", arguments={"target": "PXA-1", "title": "Verify PTO"},
            precondition="no open package for target", postcondition="package exists",
            read_state=read_state, is_satisfied=satisfied,
            state_text=lambda s: f"{s['package']['id']}:{s['package']['state']}",
        )
        self.assertEqual(receipt.state, "confirmed")
        self.assertEqual(receipt.observation, "wp-1:open")
        self.assertEqual(len(session.packages), 1)
        # Repeating same logical intent does not create a second package or call create.
        receipt2 = await tx.execute_action(
            intent="open work package", target="PXA-1", operation="create_work_package",
            tool="create_work_package", arguments={"target": "PXA-1", "title": "Verify PTO"},
            precondition="no open package for target", postcondition="package exists",
            read_state=read_state, is_satisfied=satisfied,
            state_text=lambda s: f"{s['package']['id']}:{s['package']['state']}",
        )
        self.assertEqual(receipt2.state, "confirmed")
        self.assertEqual(session.create_calls, 1)
        self.assertEqual(len(session.packages), 1)

    async def test_lost_acknowledgment_reconciled_by_readback(self):
        session, tx, _ = await self.make_tx()
        session.lose_next_ack = True

        async def read_state():
            return json.loads(await tx.query_read("get_work_package", {"target": "PXA-2"}))

        receipt = await tx.execute_action(
            intent="open work package", target="PXA-2", operation="create_work_package",
            tool="create_work_package", arguments={"target": "PXA-2"},
            precondition="absent", postcondition="exists",
            read_state=read_state, is_satisfied=lambda s: bool(s.get("found")),
            state_text=lambda s: f"{s['package']['id']}:{s['package']['state']}",
        )
        self.assertEqual(receipt.state, "confirmed")
        self.assertEqual(len(session.packages), 1)
        self.assertEqual(session.create_calls, 1)

    async def test_absent_app_and_unadvertised_url_denied(self):
        session = FakeAppSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        with self.assertRaises(ScopeDenied):
            AppTransaction(bridge, "http://127.0.0.1:9999/mcp/")
        tx = AppTransaction(bridge, "http://127.0.0.1:8000/mcp/")
        await tx.discover()
        with self.assertRaises(ScopeDenied):
            await tx.execute_action(
                intent="x", target="t", operation="op", tool="absent_tool", arguments={},
                precondition="p", postcondition="q", read_state=lambda: None,
                is_satisfied=lambda s: False)


if __name__ == "__main__":
    unittest.main()
