import asyncio
import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import harness


class Msg:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []

    def model_dump(self, exclude_none=True):
        out = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            out["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in self.tool_calls
            ]
        return out


def tool_call(name, args, cid="call-1"):
    return SimpleNamespace(id=cid, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


class ScriptModel:
    def __init__(self, script):
        self.script = script
        self.calls = 0
        self.records = []

    async def complete_message(self, messages, *, tools=None, tool_choice="auto",
                               timeout=None, max_completion_tokens=None):
        idx = self.calls
        self.calls += 1
        self.records.append({"messages": [dict(m) for m in messages], "tools": tools,
                             "tool_choice": tool_choice, "timeout": timeout})
        result = self.script(idx, messages, tools, tool_choice)
        if asyncio.iscoroutine(result):
            result = await result
        msg, finish = result if isinstance(result, tuple) else (result, "stop")
        return msg, finish


class RuntimeSession:
    """Real-local-shell fake of taskbridge.Session for runtime integration tests."""

    def __init__(self, instruction, workdir, *, time_left_fn=None, mcp_servers=None):
        self.instruction = instruction
        self.workdir = str(workdir)
        self.limits = {"agent_timeout_sec": 600, "exec_timeout_sec": 120,
                       "max_output_bytes": 100000, "max_write_bytes": 10_000_000}
        self.mcp_servers = list(mcp_servers or [])
        self.logs = []
        self.usages = []
        self.http_calls = []
        self.cancelled = asyncio.Event()
        self.final_message = ""
        self._time_left_fn = time_left_fn or (lambda: 600.0)
        self.packages = {}
        self.create_calls = 0
        self.tools = [
            {"name": "get_work_package", "description": "get a package",
             "annotations": {"readOnlyHint": True},
             "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}},
                             "required": ["target"]}},
            {"name": "list_work_packages", "description": "list packages",
             "annotations": {"readOnlyHint": True},
             "inputSchema": {"type": "object", "properties": {}}},
            {"name": "create_work_package", "description": "create a package",
             "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}},
                             "required": ["target"]}},
        ]

    def time_left(self):
        return self._time_left_fn()

    async def exec(self, command, timeout_sec=120):
        try:
            proc = subprocess.run(["bash", "-c", command], cwd=self.workdir,
                                  capture_output=True, text=True,
                                  timeout=min(float(timeout_sec), 30.0))
            return {"exit_code": proc.returncode, "output": proc.stdout + proc.stderr,
                    "truncated": False, "timed_out": False}
        except subprocess.TimeoutExpired:
            return {"exit_code": 124, "output": "", "truncated": False, "timed_out": True}

    def _resolve(self, path):
        p = Path(path)
        return p if p.is_absolute() else Path(self.workdir) / p

    async def read_file(self, path):
        return self._resolve(path).read_bytes()

    async def write_file(self, path, data, append=False):
        p = self._resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        raw = data.encode() if isinstance(data, str) else bytes(data)
        if append and p.exists():
            p.write_bytes(p.read_bytes() + raw)
        else:
            p.write_bytes(raw)
        return len(raw)

    async def http(self, url, method="POST", headers=None, body=b"", timeout_sec=120):
        self.http_calls.append({"url": url, "method": method})
        msg = json.loads(body.decode())
        if "id" not in msg:
            return {"status": 202, "headers": {}, "body": b"", "truncated": False}
        rid, m = msg["id"], msg.get("method")

        def reply(result=None, error=None, resp_headers=None):
            payload = {"jsonrpc": "2.0", "id": rid}
            if error is not None:
                payload["error"] = error
            else:
                payload["result"] = result
            return {"status": 200, "headers": resp_headers or {},
                    "body": json.dumps(payload).encode(), "truncated": False}

        if m == "initialize":
            return reply({"protocolVersion": "2025-06-18", "capabilities": {}}, resp_headers={"mcp-session-id": "s1"})
        if m == "tools/list":
            return reply({"tools": self.tools})
        if m == "tools/call":
            name = msg["params"]["name"]
            args = msg["params"].get("arguments", {})
            if name == "get_work_package":
                tgt = args.get("target")
                pkg = self.packages.get(tgt)
                return reply({"structuredContent": {"found": pkg is not None, "package": pkg}})
            if name == "list_work_packages":
                return reply({"content": [{"type": "text", "text": json.dumps(sorted(self.packages))}]})
            if name == "create_work_package":
                self.create_calls += 1
                tgt = args.get("target")
                pkg = self.packages.get(tgt) or {"id": f"wp-{len(self.packages) + 1}", "target": tgt, "state": "open"}
                self.packages[tgt] = pkg
                return reply({"content": [{"type": "text", "text": json.dumps(pkg)}]})
        return reply(error={"code": -32601, "message": "method not found"})

    async def log(self, text):
        self.logs.append(text)

    async def usage(self, model, input_tokens, output_tokens, cache_read_tokens=0):
        self.usages.append((model, input_tokens, output_tokens, cache_read_tokens))


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_controller_connected_and_deliverable_verified(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "deliverable.txt"
            instruction = f"Write the verified deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0)
            model = ScriptModel(lambda i, m, t, tc: (
                (Msg(tool_calls=[tool_call("bash", {"command": "mkdir -p out && printf ok > out/deliverable.txt"})]), "tool_calls")
                if i == 0 else Msg("Done. Saved deliverable.txt.")))
            summary, diag = await harness.run_harness(session, model=model)
            self.assertTrue(out.is_file())
            self.assertIn("Verified deliverables:", summary)
            self.assertIn(str(out), summary)
            self.assertTrue(diag["verification"]["ok"])
            self.assertEqual(diag["verification"]["status"], "verified")
            states = [s[1] for s in diag["controller_history"]]
            self.assertEqual(states[0], "Contract")
            self.assertIn("Resolve", states)
            self.assertIn("Solve", states)
            self.assertIn("Stage", states)
            self.assertIn("Verify", states)
            self.assertEqual(states[-1], "Finish")
            self.assertEqual(diag["done_count"], 1)
            self.assertIn("state Intake", " ".join(session.logs))
            self.assertEqual(diag["reserve_sec"], 360.0)  # 10% of 3600, adaptive
            self.assertEqual(session.final_message, summary)

    async def test_premature_completion_rejected_then_repaired(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "answer.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0)

            def script(i, messages, tools, tool_choice):
                if i == 0:
                    return Msg("Done! I saved the answer.")  # false completion claim
                if i == 1:
                    # corrective message should be present
                    last = messages[-1].get("content", "")
                    assert "Completion check failed" in last, last
                    return Msg(tool_calls=[tool_call("bash", {"command": "mkdir -p out && printf 42 > out/answer.txt"})])
                return Msg("Saved and verified.")

            model = ScriptModel(script)
            summary, diag = await harness.run_harness(session, model=model)
            self.assertEqual(model.calls, 3)
            self.assertTrue(out.is_file())
            self.assertIn("Verified deliverables:", summary)
            self.assertEqual(diag["verification"]["status"], "verified")

    async def test_unrepaired_completion_is_never_claimed_verified(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "missing.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0)
            model = ScriptModel(lambda i, m, t, tc: Msg("All done, file created!"))
            summary, diag = await harness.run_harness(session, model=model)
            self.assertEqual(model.calls, 4)  # initial + 3 bounded repair prompts
            self.assertIn("COMPLETION NOT VERIFIED", summary)
            self.assertNotIn("Verified deliverables:", summary)
            self.assertFalse(diag["verification"]["ok"])
            self.assertEqual(diag["verification"]["status"], "missing")
            self.assertEqual(summary, session.final_message)

    async def test_short_deadline_adaptive_reserve_keeps_tools_available(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "result.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 200.0)
            model = ScriptModel(lambda i, m, t, tc: (
                (Msg(tool_calls=[tool_call("bash", {"command": "printf hi > result.txt"})]), "tool_calls")
                if i == 0 else Msg("Saved result.txt.")))
            summary, diag = await harness.run_harness(session, model=model)
            self.assertTrue(out.is_file())
            # 200s task: reserve = min(50, max(15,20)) = 20s (old fixed 240s would wrap immediately)
            self.assertEqual(diag["reserve_sec"], 20.0)
            self.assertEqual(model.records[0]["tool_choice"], "auto")
            self.assertIn("Verified deliverables:", summary)

    async def test_reserve_window_wraps_up_without_tools(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "result.txt"
            instruction = f"Write the deliverable to {out}."
            calls = {"n": 0}

            def left():
                calls["n"] += 1
                return 100.0 if calls["n"] == 1 else 10.0  # start 100s -> reserve 15s, then 10s left

            session = RuntimeSession(instruction, wd, time_left_fn=left)
            model = ScriptModel(lambda i, m, t, tc: Msg("Final summary text."))
            summary, diag = await harness.run_harness(session, model=model)
            self.assertEqual(model.records[0]["tool_choice"], "none")
            self.assertTrue(any("Time is almost up" in str(x.get("content", "")) for x in model.records[0]["messages"]))
            self.assertIn("COMPLETION NOT VERIFIED", summary)
            self.assertEqual(diag["done_count"], 1)

    async def test_runtime_mcp_discovery_and_tool_invocation(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "result.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0,
                                     mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}])
            session.packages["PXA-1"] = {"id": "wp-1", "state": "open"}
            seen_tools = {}

            def script(i, messages, tools, tool_choice):
                names = [t["function"]["name"] for t in tools]
                seen_tools["names"] = names
                if i == 0:
                    assert "mcp_apps_get_work_package" in names, names
                    return Msg(tool_calls=[tool_call("mcp_apps_get_work_package", {"target": "PXA-1"}, "call-mcp")])
                if i == 1:
                    # tool result should include package data
                    tool_msgs = [x for x in messages if x.get("role") == "tool"]
                    assert any("wp-1" in str(x.get("content", "")) for x in tool_msgs), tool_msgs
                    return Msg(tool_calls=[tool_call("bash", {"command": "mkdir -p out && printf ok > out/result.txt"}, "call-bash")])
                return Msg("Completed with app query and deliverable.")

            model = ScriptModel(script)
            summary, diag = await harness.run_harness(session, model=model)
            self.assertTrue(out.is_file())
            self.assertIn("mcp_apps_get_work_package", diag["mcp_tool_names"])
            self.assertGreaterEqual(len(session.http_calls), 3)
            self.assertIn("Verified deliverables:", summary)

    async def test_runtime_cancel_returns_cached_summary_and_preserves_file(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "result.txt"
            out.write_text("previous confirmed content")
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0)
            gate = asyncio.Event()

            async def script(i, m, t, tc):
                await gate.wait()
                return Msg("late")

            model = ScriptModel(script)
            task = asyncio.create_task(harness.run_harness(session, model=model))
            await asyncio.sleep(0.05)
            session.cancelled.set()
            summary, diag = await asyncio.wait_for(task, timeout=2.0)
            self.assertTrue(diag.get("cancelled"))
            self.assertEqual(diag["done_count"], 1)
            self.assertEqual(out.read_text(), "previous confirmed content")
            self.assertEqual(session.final_message, summary)



    async def test_runtime_engineering_and_optimizer_tools(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "result.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0)
            seen_tools = {}

            def script(i, messages, tools, tool_choice):
                names = [t["function"]["name"] for t in tools]
                seen_tools["names"] = names
                if i == 0:
                    return Msg(tool_calls=[
                        tool_call("engineering_calculator",
                                  {"plugin": "electrical_voltage_drop",
                                   "inputs": {"length": 100, "current": 20, "resistance": 0.5,
                                              "reactance": 0.1, "pf": 0.9, "voltage": 240}}, "c1"),
                        tool_call("optimize_candidates",
                                  {"candidates": [
                                      {"id": "cheap_infeasible", "objective": 1, "feasible": False},
                                      {"id": "seed", "objective": 10, "feasible": True},
                                      {"id": "best", "objective": 4, "feasible": True},
                                  ], "max_evals": 10}, "c2"),
                    ])
                if i == 1:
                    tool_msgs = [x for x in messages if x.get("role") == "tool"]
                    eng = json.loads(tool_msgs[0]["content"])
                    opt = json.loads(tool_msgs[1]["content"])
                    assert eng["ok"] and abs(eng["results"]["voltage_drop_pct"] - 0.8225) < 0.01, eng
                    assert opt["incumbent_id"] == "best" and opt["objective"] == 4.0, opt
                    return Msg(tool_calls=[tool_call("bash", {"command": "mkdir -p out && printf ok > out/result.txt"}, "c3")])
                return Msg("Done with engineering and optimizer.")

            model = ScriptModel(script)
            summary, diag = await harness.run_harness(session, model=model)
            self.assertTrue(out.is_file())
            self.assertIn("engineering_calculator", seen_tools["names"])
            self.assertIn("optimize_candidates", seen_tools["names"])
            self.assertIn("Verified deliverables:", summary)

    async def test_mcp_duplicate_mutation_is_deduplicated(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "out" / "result.txt"
            instruction = f"Write the deliverable to {out}."
            session = RuntimeSession(instruction, wd, time_left_fn=lambda: 3600.0,
                                     mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}])

            def script(i, messages, tools, tool_choice):
                if i == 0:
                    return Msg(tool_calls=[
                        tool_call("mcp_apps_create_work_package", {"target": "PXA-9"}, "c1"),
                        tool_call("mcp_apps_create_work_package", {"target": "PXA-9"}, "c2"),
                    ])
                if i == 1:
                    tool_msgs = [x for x in messages if x.get("role") == "tool"]
                    assert len(tool_msgs) == 2 and "wp-1" in tool_msgs[0]["content"]
                    return Msg(tool_calls=[tool_call("bash", {"command": "mkdir -p out && printf ok > out/result.txt"}, "c3")])
                return Msg("Package created once.")

            model = ScriptModel(script)
            summary, diag = await harness.run_harness(session, model=model)
            self.assertTrue(out.is_file())
            self.assertEqual(session.create_calls, 1)
            self.assertEqual(len(session.packages), 1)

    async def test_fake_zip_renamed_docx_rejected(self):
        import zipfile
        from pleharness.deliverables import verify_deliverables
        from pleharness.register import render_docx
        from pleharness.bridge import TaskBridge
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            out = wd / "memo.docx"
            with zipfile.ZipFile(out, "w") as z:
                z.writestr("hello.txt", "not a word document")
            session = RuntimeSession(f"Save as {out}.", wd)
            bridge = TaskBridge(session)
            res = await verify_deliverables(bridge, [{"path": str(out), "kind": "file",
                                                      "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}])
            self.assertFalse(res["ok"])
            self.assertEqual(res["missing"][0]["status"], "bad")
            # valid docx passes
            out.write_bytes(render_docx([("PURPOSE", ["Verified content."])]))
            res2 = await verify_deliverables(bridge, [{"path": str(out), "kind": "file"}])
            self.assertTrue(res2["ok"], res2)


if __name__ == "__main__":
    unittest.main()
