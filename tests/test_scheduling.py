import unittest

from pleharness.scheduling import (
    CatalogueOption, ScheduleError, Task, choose_cheapest,
    choose_cheapest_combination, quantity_rollup, replay_schedule, schedule_tasks,
)


class SchedulingTests(unittest.TestCase):
    def test_resource_replay_and_shared_conflict(self):
        tasks = [Task("A", 2, resources={"crane": 1}),
                 Task("B", 2, resources={"crane": 1}),
                 Task("C", 1, predecessors=["A", "B"], resources={"crew": 1})]
        caps = {"crane": 1, "crew": 1}
        sched = schedule_tasks(tasks, caps)
        # A and B share the single crane and cannot overlap; C follows both.
        rows = {r["id"]: r for r in sched}
        self.assertTrue(rows["A"]["finish"] <= rows["B"]["start"] or
                        rows["B"]["finish"] <= rows["A"]["start"])
        self.assertGreaterEqual(rows["C"]["start"], max(rows["A"]["finish"], rows["B"]["finish"]))
        self.assertEqual(replay_schedule(sched, tasks, caps), [])
        # injected conflict: both start day 0 -> RESOURCE_CONFLICT
        bad = [dict(rows["A"], start=0, finish=2),
               dict(rows["B"], start=0, finish=2),
               dict(rows["C"], start=2, finish=3)]
        findings = replay_schedule(bad, tasks, caps)
        self.assertIn("RESOURCE_CONFLICT", {f["code"] for f in findings})
        # precedence violation
        bad_prec = [dict(rows["A"], start=0, finish=2),
                    dict(rows["B"], start=2, finish=4),
                    dict(rows["C"], start=1, finish=2)]
        self.assertIn("PRECEDENCE_VIOLATION",
                      {f["code"] for f in replay_schedule(bad_prec, tasks, caps)})
        # cycle rejected
        cyclic = [Task("X", 1, predecessors=["Y"]), Task("Y", 1, predecessors=["X"])]
        with self.assertRaises(ScheduleError):
            schedule_tasks(cyclic, caps)

    def test_catalogue_cheapest_feasible_rejects_cheaper_infeasible(self):
        opts = [
            CatalogueOption("cheap", 10, {"cap": 5}, feasible=False),
            CatalogueOption("mid", 20, {"cap": 10}),
            CatalogueOption("best", 15, {"cap": 10}),
            CatalogueOption("overkill", 99, {"cap": 100}),
            CatalogueOption("needs_x", 1, {"cap": 10}, requires={"X"}),
        ]
        self.assertEqual(choose_cheapest(opts, {"cap": 10}).id, "best")
        self.assertEqual(choose_cheapest(opts, {"cap": 11}).id, "overkill")
        self.assertEqual(choose_cheapest(opts, {"cap": 10}, selected={"X"}).id,
                         "needs_x")

    def test_combination_exhaustive_equivalence(self):
        cats = [
            [CatalogueOption("a1", 10, {"p": 5}), CatalogueOption("a2", 6, {"p": 3}),
             CatalogueOption("a3", 1, {"p": 9}, feasible=False)],
            [CatalogueOption("b1", 8, {"p": 4}), CatalogueOption("b2", 12, {"p": 8})],
        ]
        best = choose_cheapest_combination(cats, {"p": 10})
        # a1+b2=22 (5+8>=10), a2+b2=18 (3+8>=10), a1+b1=18 (5+4=9 no) -> 18 with a2+b2
        self.assertEqual(best, (18.0, ["a2", "b2"]))
        self.assertIsNone(choose_cheapest_combination(cats, {"p": 50}))

    def test_quantity_rollup(self):
        total = quantity_rollup([{"quantity": 2, "unit_price": 10.5},
                                 {"quantity": 3, "unit_price": 1.25}])
        self.assertAlmostEqual(total, 24.75)
        with self.assertRaises(ValueError):
            quantity_rollup([{"quantity": float("nan"), "unit_price": 1}])


if __name__ == "__main__":
    unittest.main()
