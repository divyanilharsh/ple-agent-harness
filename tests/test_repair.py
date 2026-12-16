import unittest

from pleharness.control import Budget, FakeClock
from pleharness.repair import (
    Defect, DependencyTracker, RepairController,
)


class RepairTests(unittest.TestCase):
    def test_dependency_invalidation(self):
        t = DependencyTracker()
        t.add("resolved", {"raw_record"}, value=1, verified=True)
        t.add("candidate", {"resolved"}, value=2, verified=True)
        t.add("report", {"candidate"}, value=3, verified=True)
        t.add("other", {"static_fact"}, value=4, verified=True)
        self.assertEqual(t.dependents("raw_record"), {"resolved", "candidate", "report"})
        affected = t.invalidate("raw_record")
        self.assertEqual(affected, {"resolved", "candidate", "report"})
        self.assertEqual(t.stale_outputs(), ["candidate", "report", "resolved"])
        self.assertFalse(t.nodes["report"].verified)
        self.assertTrue(t.nodes["other"].verified)
        t.refresh("report", value=5, verified=True)
        self.assertNotIn("report", t.stale_outputs())

    def test_repeated_defect_escalation_and_limits(self):
        ctrl = RepairController(max_identical=2, max_rounds_per_defect=3)
        d = Defect("TOTAL", "total", "order.csv", "930", "929", "recompute")
        d1 = ctrl.record_failure(d)
        self.assertEqual(d1.action, "retry")
        d2 = ctrl.record_failure(d)
        self.assertEqual(d2.action, "change_method")
        d3 = ctrl.record_failure(d)
        self.assertEqual(d3.action, "stop_retain_best")
        self.assertTrue(ctrl.limitations)
        # a different defect has its own counter
        other = Defect("SCHEMA", "schema", "order.csv", "5 cols", "4 cols")
        self.assertEqual(ctrl.record_failure(other).action, "retry")
        # progress resets identical counter
        ctrl.record_failure(d, progress=True)
        self.assertEqual(ctrl.record_failure(d).action, "retry")

    def test_budget_exhaustion_retains_best(self):
        clock = FakeClock(0)
        b = Budget(100, clock=clock)
        clock.advance(200)  # past deadline -> remaining 0
        ctrl = RepairController()
        ctrl.offer_candidate("verified-best", verified=True, feasible=True)
        d = Defect("X", "x", "e", "a", "b")
        dec = ctrl.record_failure(d, budget=b)
        self.assertEqual(dec.action, "stop_retain_best")
        self.assertEqual(ctrl.best_candidate, "verified-best")

    def test_best_candidate_only_replaced_by_verified_feasible(self):
        ctrl = RepairController()
        self.assertTrue(ctrl.offer_candidate("v1", verified=True, feasible=True))
        self.assertFalse(ctrl.offer_candidate("bad", verified=False, feasible=True))
        self.assertFalse(ctrl.offer_candidate("infeasible", verified=True, feasible=False))
        self.assertEqual(ctrl.best_candidate, "v1")
        self.assertEqual(ctrl.retain_best_on_publication_failure(False), "v1")


if __name__ == "__main__":
    unittest.main()
