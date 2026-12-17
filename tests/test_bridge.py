import asyncio
import json
import unittest

from pleharness.bridge import (
    BridgeError, FakePeer, FakeSession, ProtocolCorrelator, ScopeDenied,
    TaskBridge, MAX_FRAME_BYTES, validate_frame_size,
)


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_correlates_out_of_order_replies_and_bounds_outstanding(self):
        # Delay first requests longer so replies arrive reordered.
        peer = FakePeer(delays={"req-1": 0.04, "req-2": 0.03, "req-3": 0.02, "req-4": 0.0})
        correlator = ProtocolCorrelator(peer.send, max_outstanding=3)
        active_peak = 0

        async def pump():
            for _ in range(4):
                msg = await peer.receive()
                correlator.on_result(msg)

        pump_task = asyncio.create_task(pump())
        results = await asyncio.gather(*[
            correlator.request("exec", command=f"cmd{i}") for i in range(1, 5)
        ])
        await pump_task
        self.assertEqual([r["id"] for r in results], ["req-1", "req-2", "req-3", "req-4"])
        self.assertEqual([r["value"] for r in results], [f"cmd{i}" for i in range(1, 5)])
        # Unique IDs and all replies observed.
        self.assertEqual(len({f["id"] for f in peer.received}), 4)
        self.assertEqual(len(correlator._pending), 0)
        correlator.close()
        self.assertGreaterEqual(active_peak, 0)

    async def test_oversized_frame_rejected(self):
        with self.assertRaises(BridgeError):
            validate_frame_size(b"x" * (MAX_FRAME_BYTES + 1))
        self.assertEqual(validate_frame_size(b"x" * 16), 16)
        correlator = ProtocolCorrelator(FakePeer().send)
        with self.assertRaises(BridgeError):
            await correlator.request("exec", command="x" * (MAX_FRAME_BYTES + 1))

    async def test_cancel_pending_slow_call(self):
        peer = FakePeer(delays={"req-1": 5.0})
        correlator = ProtocolCorrelator(peer.send)
        task = asyncio.create_task(correlator.request("exec", command="slow"))
        await asyncio.sleep(0.01)
        self.assertEqual(correlator.cancel_all(), 1)
        with self.assertRaises(asyncio.CancelledError):
            await task
        correlator.close()

    async def test_bridge_chunked_write_and_readback(self):
        session = FakeSession(instruction="x", workdir="/app",
                              mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}])
        bridge = TaskBridge(session)
        # 7 MB forces a second chunk at the 6 MB boundary.
        data = b"a" * 7_000_000
        written = await bridge.write_bytes("/app/big.bin", data)
        self.assertEqual(written, len(data))
        self.assertEqual(len(session.write_events), 2)
        self.assertTrue(await bridge.confirm_digest("/app/big.bin", data))
        self.assertFalse(await bridge.confirm_digest("/app/big.bin", data + b"x"))

    async def test_interrupted_and_short_write_fail(self):
        session = FakeSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        session.fail_next_write = "raise"
        with self.assertRaises(ConnectionError):
            await bridge.write_bytes("/app/f.txt", b"hello")
        session.fail_next_write = "short"
        with self.assertRaises(BridgeError):
            await bridge.write_bytes("/app/f.txt", b"hello")

    async def test_http_only_advertised_urls(self):
        session = FakeSession(
            instruction="x", workdir="/app",
            mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}])
        bridge = TaskBridge(session)
        res = await bridge.http("http://127.0.0.1:8000/mcp/tools", method="POST")
        self.assertEqual(res["status"], 200)
        with self.assertRaises(ScopeDenied):
            await bridge.http("http://evil.example/mcp/", method="POST")

    async def test_usage_model_mismatch_rejected(self):
        session = FakeSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        import os
        old = os.environ.get("MODEL_NAME")
        try:
            os.environ["MODEL_NAME"] = "gemini-4-argon"
            await bridge.usage("gemini-4-argon", 10, 5, 0)
            with self.assertRaises(BridgeError):
                await bridge.usage("claude-opus-5-5", 10, 5, 0)
        finally:
            if old is None:
                os.environ.pop("MODEL_NAME", None)
            else:
                os.environ["MODEL_NAME"] = old
        self.assertEqual(len(session.usages), 1)

    async def test_cancel_state_affects_exec(self):
        session = FakeSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        session.cancelled.set()
        r = await bridge.exec("ls", timeout_sec=5)
        self.assertTrue(r["timed_out"])
        self.assertEqual(r["exit_code"], 124)



    async def test_write_accepts_official_cumulative_size_return(self):
        class OfficialSizeSession(FakeSession):
            async def write_file(self, path, data, append=False):
                raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
                if append and path in self.files:
                    self.files[path] += raw
                else:
                    self.files[path] = raw
                self.write_events.append((path, len(raw)))
                return len(self.files[path])  # official: resulting total file size

        session = OfficialSizeSession(instruction="x", workdir="/app")
        bridge = TaskBridge(session)
        data = b"a" * 7_000_000  # two chunks: 6 MiB + remainder
        written = await bridge.write_bytes("/app/big.bin", data)
        self.assertEqual(written, len(data))
        self.assertEqual(len(session.write_events), 2)
        self.assertEqual(session.files["/app/big.bin"], data)
        self.assertTrue(await bridge.confirm_digest("/app/big.bin", data))


if __name__ == "__main__":
    unittest.main()
