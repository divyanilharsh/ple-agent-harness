import asyncio
import json
import unittest

from pleharness.bridge import FakeSession
from pleharness.control import Finalizer
from pleharness.models import FakeModel
from pleharness.pipeline import run_controlled_task


def make_instruction():
    return (
        "Read /app/input.json. Pick one supplier and order whole packs to cover the "
        "issued demand at minimum total spend. Write the verified order to /app/out/order.csv."
    )


def make_input(demand=23):
    return {
        "records": [
            {"id": "R1", "status": "superseded", "demand": 19},
            {"id": "R2", "status": "issued", "demand": demand},
        ],
        "suppliers": [
            {"id": "A", "size": 8, "cents": 310},
            {"id": "B", "size": 12, "cents": 470},
        ],
    }


class FakeBlockingModel(FakeModel):
    def __init__(self, proposals):
        super().__init__()
        self._proposals = proposals

    async def propose(self, contract, instance_data):
        self.calls += 1
        return self._proposals


class E2ETests(unittest.IsolatedAsyncioTestCase):
    async def run_task(self, session, model=None):
        frames = []

        async def send_done(text):
            frames.append(text)

        from pleharness.control import CancellationToken
        fin = Finalizer(send_done, CancellationToken())
        result = await run_controlled_task(session, model=model or FakeModel(), finalizer=fin)
        return result, frames

    async def test_end_to_end_fresh_variation(self):
        # Changed identifiers, demand, suppliers and output path: no lookup table.
        session = FakeSession(instruction=make_instruction(), workdir="/app", time_budget=3600)
        raw = {
            "records": [
                {"id": "OLD-1", "status": "superseded", "demand": 99},
                {"id": "REQ-42", "status": "issued", "demand": 17},
            ],
            "suppliers": [
                {"id": "X", "size": 6, "cents": 205},
                {"id": "Y", "size": 10, "cents": 333},
            ],
        }
        session.files["/app/input.json"] = json.dumps(raw).encode()
        model = FakeModel()
        result, frames = await self.run_task(session, model=model)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["verdict"]["verdict"], "pass")
        self.assertEqual(result["confirmed_paths"], ["/app/out/order.csv"])
        self.assertEqual(result["done_count"], 1)
        self.assertEqual(len(frames), 1)
        # X: ceil(17/6)=3 packs*205=615; Y: 2*333=666 -> X wins.
        self.assertEqual(session.files["/app/out/order.csv"],
                         b"source,supplier,packs,units,cents\nREQ-42,X,3,18,615\n")
        self.assertEqual(model.calls, 1)
        self.assertIn("Verified deliverable published", frames[0])

    async def test_conflicting_active_records_publish_nothing(self):
        session = FakeSession(instruction=make_instruction(), workdir="/app")
        raw = make_input()
        raw["records"][0]["status"] = "issued"  # now two issued records
        session.files["/app/input.json"] = json.dumps(raw).encode()
        result, frames = await self.run_task(session)
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(result["done_count"], 1)
        self.assertNotIn("/app/out/order.csv", session.files)
        self.assertIn("SOURCE_CONFLICT", frames[0])

    async def test_missing_input_evidence(self):
        session = FakeSession(instruction=make_instruction(), workdir="/app")
        result, frames = await self.run_task(session)
        self.assertEqual(result["status"], "missing_evidence")
        self.assertEqual(result["done_count"], 1)
        self.assertEqual(len(frames), 1)
        self.assertNotIn("/app/out/order.csv", session.files)

    async def test_interrupted_transfer_keeps_previous_confirmed_output(self):
        session = FakeSession(instruction=make_instruction(), workdir="/app")
        session.files["/app/input.json"] = json.dumps(make_input(10)).encode()
        previous = b"source,supplier,packs,units,cents\nOLD,A,1,8,310\n"
        session.files["/app/out/order.csv"] = previous
        session.fail_next_write = "raise"
        result, frames = await self.run_task(session)
        self.assertEqual(result["status"], "publish_failed")
        self.assertEqual(result["done_count"], 1)
        self.assertEqual(len(frames), 1)
        self.assertEqual(session.files["/app/out/order.csv"], previous)

    async def test_invalid_model_proposal_rejected(self):
        class BadModel(FakeBlockingModel):
            pass
        bad_props = [{"call_id": "c1", "tool": "exec", "args": {"command": "rm -rf /"}}]
        session = FakeSession(instruction=make_instruction(), workdir="/app")
        session.files["/app/input.json"] = json.dumps(make_input()).encode()
        result, frames = await self.run_task(session, model=FakeBlockingModel(bad_props))
        self.assertEqual(result["status"], "proposal_rejected")
        self.assertEqual(result["done_count"], 1)
        self.assertEqual(len(frames), 1)
        self.assertNotIn("/app/out/order.csv", session.files)

    async def test_direct_short_task_and_state_history(self):
        session = FakeSession(instruction=make_instruction(), workdir="/app", time_budget=120)
        session.files["/app/input.json"] = json.dumps(make_input()).encode()
        result, frames = await self.run_task(session)
        self.assertEqual(result["status"], "ok")
        states = [s[1] for s in result["state_history"]]
        self.assertEqual(states, ["Contract", "Resolve", "Solve", "Stage", "Verify",
                                  "Publish", "Act", "Finish"])
        self.assertTrue(all(s[2] for s in result["state_history"]))


if __name__ == "__main__":
    unittest.main()
