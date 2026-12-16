import asyncio
import unittest

from pleharness.bridge import FakeSession, TaskBridge
from pleharness.contracts import Candidate, Instance
from pleharness.domain import (
    CapabilityError, InfeasibleError, default_registry, solve_min_cost_pack_purchasing,
)
from pleharness.evidence import parse_task_contract, resolve_purchasing
from pleharness.render import StagedFile, render_candidate
from pleharness.verify import (
    ReopenedFile, publish_staged, verify_purchasing,
)


def fixture(demand=23, suppliers=None):
    suppliers = suppliers or [
        {"id": "A", "size": 8, "cents": 310},
        {"id": "B", "size": 12, "cents": 470},
    ]
    raw = {
        "records": [
            {"id": "R1", "status": "superseded", "demand": 19},
            {"id": "R2", "status": "issued", "demand": demand},
        ],
        "suppliers": suppliers,
    }
    return resolve_purchasing(raw).instance


class DomainVerifyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.contract = parse_task_contract(
            "Read /app/input.json. Pick one supplier and order whole packs to cover the issued demand. "
            "Write the verified order to /app/out/order.csv.", "/app")
        self.reg = default_registry()

    def test_example_solution_and_generic_changes(self):
        inst = fixture()
        cand = self.reg.solve("min_cost_pack_purchasing", inst)
        self.assertEqual(cand.payload, ["R2", "A", 3, 24, 930])
        # Changed demand -> different optimal supplier (no lookup table).
        inst2 = fixture(demand=10)
        self.assertEqual(self.reg.solve("min_cost_pack_purchasing", inst2).payload,
                         ["R2", "B", 1, 12, 470])
        # Tie breaks to lower supplier id deterministically.
        inst3 = fixture(suppliers=[{"id": "A", "size": 8, "cents": 310},
                                   {"id": "B", "size": 12, "cents": 465}])
        self.assertEqual(self.reg.solve("min_cost_pack_purchasing", inst3).payload,
                         ["R2", "A", 3, 24, 930])
        with self.assertRaises(CapabilityError):
            self.reg.solve("nope", inst)

    def test_solver_rejects_bad_instance(self):
        inst = Instance(id="x", data={"source_record": "R2", "demand": 5, "suppliers": []})
        with self.assertRaises(InfeasibleError):
            solve_min_cost_pack_purchasing(inst)

    def test_verifier_rejects_wrong_units_total_stale_placeholder(self):
        inst = fixture()
        good = ["R2", "A", 3, 24, 930]

        def verdict(row, raw_text=None):
            if raw_text is None:
                import csv, io
                b = io.StringIO(newline="")
                csv.writer(b, lineterminator="\n").writerows([
                    ["source", "supplier", "packs", "units", "cents"], row])
                raw_text = b.getvalue().encode()
            return verify_purchasing(inst, "cand-1", [ReopenedFile("/app/out/order.csv", raw_text)])

        self.assertEqual(verdict(good)["verdict"], "pass")
        cases = [
            (["R2", "A", 3, 23, 930], "COVERAGE"),
            (["R2", "A", 3, 24, 929], "TOTAL"),
            (["R1", "A", 3, 24, 930], "SOURCE_CONFLICT"),
            (["R2", "A", 3, 24, "TBD"], "INVALID_NUMBER"),
            (["R2", "B", 2, 24, 940], "OBJECTIVE"),
            (["R2", "Z", 3, 24, 930], "SUPPLIER"),
            (["R2", "A", 3, 24], "SCHEMA"),
        ]
        for row, code in cases:
            v = verdict(row)
            self.assertEqual(v["verdict"], "fail")
            self.assertIn(code, {f["code"] for f in v["findings"]})
        too_big = b"x" * 2049
        self.assertIn("SIZE", {f["code"] for f in verdict(good, too_big)["findings"]})

    def test_render_and_publish_atomic_preserve_on_failure(self):
        inst = fixture()
        cand = self.reg.solve("min_cost_pack_purchasing", inst)
        staged = render_candidate(self.contract, cand)
        self.assertEqual(staged[0].path, "/app/out/order.csv")
        self.assertEqual(staged[0].data,
                         b"source,supplier,packs,units,cents\nR2,A,3,24,930\n")

        async def scenario():
            session = FakeSession(instruction=self.contract.instruction, workdir="/app")
            bridge = TaskBridge(session)
            # First publish creates file.
            res1 = await publish_staged(bridge, self.contract, inst, staged, cand.id)
            self.assertTrue(res1.ok)
            self.assertEqual(session.files["/app/out/order.csv"], staged[0].data)

            # Interrupted write on replacement: previous output preserved.
            session.fail_next_write = "raise"
            res2 = await publish_staged(bridge, self.contract, inst, staged, "cand-2")
            self.assertFalse(res2.ok)
            self.assertTrue(res2.preserved_previous)
            self.assertEqual(session.files["/app/out/order.csv"], staged[0].data)

            # Bad replacement fails pre-staging verification, previous untouched.
            bad = StagedFile("/app/out/order.csv",
                             b"source,supplier,packs,units,cents\nR2,A,2,16,620\n")
            res3 = await publish_staged(bridge, self.contract, inst, [bad], "cand-3")
            self.assertFalse(res3.ok)
            self.assertEqual(session.files["/app/out/order.csv"], staged[0].data)

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
