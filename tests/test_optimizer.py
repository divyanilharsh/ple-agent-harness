import unittest

from pleharness.control import FakeClock
from pleharness.optimizer import bounded_search


class OptimizerTests(unittest.TestCase):
    def test_feasible_improvement_and_infeasible_cheaper_rejected(self):
        candidates = {
            "seed": (100.0, True),
            "cheap_infeasible": (10.0, False),
            "improved": (80.0, True),
            "worse": (120.0, True),
        }
        res = bounded_search(
            "seed", seed_objective=100.0,
            neighbors=lambda s: [("cheap_infeasible", 10.0), ("improved", 80.0), ("worse", 120.0)],
            verify=lambda c: candidates[c][1],
            max_evals=10)
        self.assertEqual(res.status, "feasible")
        self.assertEqual(res.incumbent, "improved")
        self.assertAlmostEqual(res.objective, 80.0)
        self.assertFalse(res.interrupted)
        self.assertFalse(res.proven_infeasible)
        self.assertFalse(res.proven_optimal)
        # trace: seed + 3 evals, incumbent flags on seed and improved
        self.assertEqual(res.evaluations, 4)
        self.assertEqual([t.incumbent for t in res.trace], [True, False, True, False])
        self.assertFalse(res.trace[1].feasible)

    def test_budget_interrupt_preserves_incumbent(self):
        candidates = {"seed": (100.0, True), "n1": (90.0, True), "n2": (50.0, True)}
        res = bounded_search(
            "seed", seed_objective=100.0,
            neighbors=lambda s: [("n1", 90.0), ("n2", 50.0)],
            verify=lambda c: candidates[c][1],
            max_evals=2)
        self.assertTrue(res.interrupted)
        self.assertEqual(res.incumbent, "n1")
        self.assertAlmostEqual(res.objective, 90.0)
        self.assertFalse(res.proven_infeasible)

    def test_time_interrupt_and_infeasible_bound(self):
        clock = FakeClock(0.0)

        def verify(c):
            clock.advance(2.0)
            return True

        res = bounded_search(
            "seed", seed_objective=100.0,
            neighbors=lambda s: [(f"n{i}", 99.0 - i) for i in range(10)],
            verify=verify, time_limit_sec=5.0, clock=clock,
            lower_bound=0.0)  # unattainable relaxation bound
        self.assertTrue(res.interrupted)
        self.assertEqual(res.status, "feasible")
        self.assertIsNotNone(res.incumbent)
        self.assertFalse(res.proven_optimal)
        # infeasible seed -> no_seed, never false proven-infeasible
        bad = bounded_search("x", seed_objective=1.0, neighbors=lambda s: [],
                             verify=lambda c: False)
        self.assertEqual(bad.status, "no_seed")
        self.assertFalse(bad.proven_infeasible)


if __name__ == "__main__":
    unittest.main()
