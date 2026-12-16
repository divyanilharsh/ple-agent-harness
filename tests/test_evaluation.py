import tempfile
import unittest
from pathlib import Path

from pleharness.evaluation import (
    TrialRecord, aggregate_records, bootstrap_paired_ci,
    combinatorial_reliability, compare_live_vs_replay,
    efficiency_cost_per_success, find_contamination, harness_digest,
    mean_dev_score, pass_all_three_fraction, pilot_table, provenance_report,
)


class EvaluationTests(unittest.TestCase):
    def test_metrics_missing_outcomes_and_reliability(self):
        scores = {"t1": 1.0, "t2": 0.5, "t3": None}
        self.assertAlmostEqual(mean_dev_score(scores, ["t1", "t2", "t3", "t4"]), 1.5 / 4)
        self.assertEqual(combinatorial_reliability(4, 4), 1.0)
        self.assertEqual(combinatorial_reliability(2, 4), 0.0)
        self.assertIsNone(combinatorial_reliability(2, 2))
        self.assertAlmostEqual(pass_all_three_fraction(
            {"a": [True, True, True], "b": [True, False, True]}), 0.5)
        self.assertEqual(efficiency_cost_per_success(10.0, 0), None)
        self.assertAlmostEqual(efficiency_cost_per_success(10.0, 2), 5.0)

    def test_bootstrap_and_aggregate(self):
        a = {"t1": 1.0, "t2": 0.5, "t3": 0.25, "t4": None}
        b = {"t1": 0.5, "t2": 0.5, "t3": 0.0, "t4": None}
        boot = bootstrap_paired_ci(a, b, n_resamples=2000, seed=7)
        self.assertEqual(boot["n"], 4)
        self.assertAlmostEqual(boot["estimate"], (0.5 + 0.0 + 0.25 + 0.0) / 4)
        self.assertLessEqual(boot["ci_low"], boot["estimate"])
        self.assertGreaterEqual(boot["ci_high"], boot["estimate"])
        recs = [
            TrialRecord("t1", "cfg", 0, score=1.0, cost_usd=2.0, runtime_sec=10, peak_mem_mb=100,
                        verified_success=True, deliverables_ok=True, hard_checks_passed=True,
                        app_effects_confirmed=True),
            TrialRecord("t2", "cfg", 0, score=None, cost_usd=1.0, runtime_sec=30, peak_mem_mb=200,
                        failure_code="timeout", judge_status="skipped", verified_success=False),
        ]
        agg = aggregate_records(recs, ["t1", "t2", "t3"])
        self.assertEqual(agg["trials"], 2)
        self.assertAlmostEqual(agg["dev_mean"], 1.0 / 3)
        self.assertEqual(agg["missing_outcomes"], 2)
        self.assertEqual(agg["judge_skipped"], 1)
        self.assertEqual(agg["verified_successes"], 1)
        self.assertAlmostEqual(agg["efficiency"], 3.0)
        self.assertEqual(agg["median_runtime_sec"], 20.0)
        self.assertEqual(agg["failure_counts"], {"timeout": 1})
        self.assertAlmostEqual(agg["correctness"]["exact_path_rate"], 0.5)
        self.assertFalse(agg["contaminated"])

    def test_pilot_table_unrun_and_contamination(self):
        recs = [TrialRecord("t1", "base", 0, score=0.5, cost_usd=1.0),
                TrialRecord("t2", "cfg", 0, score=0.8, cost_usd=2.0, contamination=[
                    {"file": "x.py", "marker": "artifacts/"}])]
        table = pilot_table(["base", "cfg"], ["t1", "t2", "t3"], recs)
        self.assertEqual(len(table["cells"]), 6)
        self.assertEqual(table["unrun_cells"], 4)
        self.assertTrue(all(c["status"] == "UNRUN" for c in table["cells"]
                            if c["config"] == "cfg" and c["task"] == "t3"))
        hits = find_contamination({"runtime.py": "reads tests/canary/solution.py",
                                   "ok.py": "print('hello')"})
        self.assertEqual(hits[0]["file"], "runtime.py")
        self.assertTrue(aggregate_records(recs, ["t1", "t2"])["contaminated"])

    def test_provenance_and_replay_deltas(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.py").write_text("one")
            (root / "b.py").write_text("two")
            h1 = harness_digest([root / "a.py", root / "b.py"], root)
            (root / "b.py").write_text("changed")
            h2 = harness_digest([root / "a.py", root / "b.py"], root)
            self.assertNotEqual(h1, h2)
        prov = provenance_report(kit_commit="abc", harness_hash="h", model="google-cloud/gemini-4-argon",
                                 judge_config="claude-opus-5-5", limits={"agent_timeout_sec": 21600},
                                 trial_index=0)
        self.assertEqual(prov["kit_commit"], "abc")
        self.assertNotIn("prompt", str(prov).lower())
        cmp = compare_live_vs_replay({"t1": 1.0, "t2": None, "t3": 0.5},
                                     {"t1": 1.0, "t2": 0.0, "t3": 0.4})
        statuses = {r["task_id"]: r["status"] for r in cmp["rows"]}
        self.assertEqual(statuses, {"t1": "match", "t2": "missing_outcome", "t3": "delta"})
        self.assertEqual(cmp["deltas"], 1)
        self.assertEqual(cmp["missing"], 1)


if __name__ == "__main__":
    unittest.main()
