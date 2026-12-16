import asyncio
import os
import tempfile
import unittest
from pathlib import Path

from pleharness.bridge import FakeSession
from pleharness.control import (
    Budget, CancellationToken, Controller, FakeClock, Finalizer, PolicyError,
    ScopePolicy, State, StateTransitionError,
)
from pleharness.models import FakeModel
from pleharness.pipeline import run_controlled_task


class ControlTests(unittest.IsolatedAsyncioTestCase):
    def test_budget_math_and_phases(self):
        clock = FakeClock(100.0)
        b = Budget(3600.0, clock=clock)
        self.assertEqual(b.total, 3600.0)
        self.assertEqual(b.reserve, 360.0)  # min(900, max(15,360))
        self.assertAlmostEqual(b.first_candidate, 100.0 + 1080.0)
        self.assertAlmostEqual(b.repair_deadline, 100.0 + 2520.0)
        self.assertAlmostEqual(b.publication_deadline, 100.0 + 3240.0)
        self.assertEqual(b.phase(), "first_candidate")
        clock.advance(1100)
        self.assertEqual(b.phase(), "repair")
        clock.advance(1500)
        self.assertEqual(b.phase(), "improve")
        clock.advance(700)  # t=3400, remaining 300 <= reserve 360
        self.assertTrue(b.in_reserve())
        self.assertEqual(b.phase(), "reserve")
        self.assertEqual(b.call_timeout(), 1.0)
        self.assertFalse(b.can_spend(0.0))

    def test_untimed_default_and_short_direct_path(self):
        b = Budget(None, clock=FakeClock(0.0))
        self.assertEqual(b.total, 6 * 3600)
        self.assertFalse(b.short_task)
        short = Budget(120.0, clock=FakeClock(0.0))
        self.assertTrue(short.short_task)
        self.assertAlmostEqual(short.reserve, 15.0)
        capped = Budget(999999.0, clock=FakeClock(0.0))
        self.assertEqual(capped.total, 6 * 3600)

    def test_scope_policy_paths_and_apps(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            outside = Path(td) / "outside"
            root.mkdir()
            outside.mkdir()
            (root / "ok.txt").write_text("ok")
            (outside / "secret.txt").write_text("secret")
            (root / "link").symlink_to(outside)
            policy = ScopePolicy({"workspace": root}, advertised_apps=["docs"])
            self.assertEqual(policy.resolve_path("workspace", "ok.txt"), (root / "ok.txt").resolve())
            for bad in ("../outside/secret.txt", "/etc/passwd", "link/secret.txt", ""):
                with self.assertRaises(PolicyError):
                    policy.resolve_path("workspace", bad)
            with self.assertRaises(PolicyError):
                policy.resolve_path("unknown", "ok.txt")
            policy.require_app("docs")
            with self.assertRaises(PolicyError):
                policy.require_app("mail")
            with self.assertRaises(PolicyError):
                policy.authorize_operation("raw_exec")
            policy.authorize_operation("query_app", app_tool="docs")

    def test_controller_transitions_require_reason(self):
        controller = Controller(Budget(600, clock=FakeClock(0)), ScopePolicy({"w": "/tmp"}))
        with self.assertRaises(StateTransitionError):
            controller.transition(State.VERIFY, "skip")
        with self.assertRaises(StateTransitionError):
            controller.transition(State.CONTRACT, " ")
        controller.transition(State.CONTRACT, "contract extracted")
        self.assertEqual(controller.state, State.CONTRACT)
        self.assertEqual(len(controller.history), 1)

    async def test_finalizer_exactly_once(self):
        frames = []

        async def send(text):
            await asyncio.sleep(0.01)
            frames.append(text)

        token = CancellationToken()
        fin = Finalizer(send, token)
        fin.update_summary("cached summary")
        res = await asyncio.gather(*[fin.finish() for _ in range(5)])
        self.assertEqual(res.count(True), 1)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0], "cached summary")
        self.assertEqual(fin.done_count, 1)

    async def test_cancel_while_model_blocked_preserves_previous_output(self):
        gate = asyncio.Event()
        model = FakeModel(block_gate=gate)
        instruction = (
            "Read /app/input.json. Use the issued record and one supplier with whole packs to "
            "minimize total spend while covering demand. Write the verified order to /app/out/order.csv."
        )
        session = FakeSession(instruction=instruction, workdir="/app", time_budget=600)
        session.files["/app/input.json"] = (
            b'{"records":[{"id":"Q1","status":"issued","demand":10}],'
            b'"suppliers":[{"id":"A","size":8,"cents":310},{"id":"B","size":12,"cents":470}]}'
        )
        previous = b"source,supplier,packs,units,cents\nQ0,A,1,8,310\n"
        session.files["/app/out/order.csv"] = previous
        frames = []

        async def send_done(text):
            frames.append(text)

        token = CancellationToken()
        fin = Finalizer(send_done, token)
        task = asyncio.create_task(run_controlled_task(
            session, model=model, cancel_token=token, finalizer=fin))
        await asyncio.sleep(0.02)
        session.cancelled.set()
        result = await asyncio.wait_for(task, timeout=1.0)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["done_count"], 1)
        self.assertEqual(len(frames), 1)
        # Previous confirmed output intact, no new writes occurred.
        self.assertEqual(session.files["/app/out/order.csv"], previous)
        self.assertEqual(model.calls, 1)


if __name__ == "__main__":
    unittest.main()
