"""Evaluation metrics, paired uncertainty, provenance and pilot tables (M5/T17/T18)."""

from __future__ import annotations

import hashlib
import math
import random
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

FORBIDDEN_CONTAMINATION_MARKERS = (
    "artifacts/", "tests/canary", "ground_truth", "reference/", "grader/", "solution_canary",
)


def mean_dev_score(scores: dict[str, float | None], task_ids: Iterable[str]) -> float:
    """Official dev mean: missing/None outcomes count as zero."""
    ids = list(task_ids)
    if not ids:
        return 0.0
    total = 0.0
    for tid in ids:
        s = scores.get(tid)
        total += float(s) if s is not None else 0.0
    return total / len(ids)


def combinatorial_reliability(passes: int, trials: int) -> float | None:
    """C(c,3)/C(n,3) estimate for n>=3 (fraction of 3-trial sets all passing)."""
    if trials < 3:
        return None
    if passes < 3:
        return 0.0
    return math.comb(passes, 3) / math.comb(trials, 3)


def pass_all_three_fraction(task_trials: dict[str, list[bool]]) -> float | None:
    if not task_trials:
        return None
    passed = sum(1 for v in task_trials.values() if len(v) >= 3 and all(v[:3]))
    return passed / len(task_trials)


def efficiency_cost_per_success(total_cost: float, verified_successes: int) -> float | None:
    """Undefined (None) with zero verified successes."""
    if verified_successes <= 0:
        return None
    return total_cost / verified_successes


def bootstrap_paired_ci(a_scores: dict[str, float | None], b_scores: dict[str, float | None],
                        *, n_resamples: int = 10_000, seed: int = 12345,
                        alpha: float = 0.05) -> dict:
    """Task-level paired bootstrap CI for mean(A) - mean(B); missing outcomes = 0."""
    ids = sorted(set(a_scores) | set(b_scores))
    deltas = [(a_scores.get(t) or 0.0) - (b_scores.get(t) or 0.0) for t in ids]
    if not deltas:
        return {"n": 0, "estimate": 0.0, "ci_low": None, "ci_high": None, "resamples": n_resamples}
    rng = random.Random(seed)
    n = len(deltas)
    means = []
    for _ in range(n_resamples):
        samp = [deltas[rng.randrange(n)] for _ in range(n)]
        means.append(sum(samp) / n)
    means.sort()
    lo = means[int((alpha / 2) * n_resamples)]
    hi = means[min(n_resamples - 1, int((1 - alpha / 2) * n_resamples))]
    return {"n": n, "estimate": sum(deltas) / n, "ci_low": lo, "ci_high": hi,
            "resamples": n_resamples, "seed": seed}


@dataclass
class TrialRecord:
    task_id: str
    config_id: str
    trial_index: int
    score: float | None = None
    cost_usd: float | None = None
    runtime_sec: float = 0.0
    peak_mem_mb: float = 0.0
    fresh_input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    retries: int = 0
    repair_rounds: int = 0
    failure_code: str | None = None
    judge_status: str = "scored"  # scored | skipped | unavailable
    verified_success: bool = False
    deliverables_ok: bool = False
    hard_checks_passed: bool = False
    unresolved_evidence: int = 0
    app_effects_confirmed: bool = False
    false_pass: bool = False
    contamination: list[str] = field(default_factory=list)


def aggregate_records(records: list[TrialRecord], task_ids: Iterable[str]) -> dict:
    ids = list(task_ids)
    if not records:
        return {"trials": 0, "dev_mean": 0.0, "missing_outcomes": len(ids),
                "judge_skipped": 0, "efficiency": None, "median_runtime_sec": 0.0,
                "p95_runtime_sec": 0.0, "peak_mem_mb": 0.0, "failure_counts": {},
                "total_cost_usd": 0.0, "verified_successes": 0}
    scored = [r for r in records if r.judge_status == "scored" and r.score is not None]
    scores = {r.task_id: r.score for r in records if r.judge_status == "scored"}
    missing = sum(1 for t in ids if scores.get(t) is None)
    runtimes = sorted(r.runtime_sec for r in records)
    p95_idx = min(len(runtimes) - 1, int(math.ceil(0.95 * len(runtimes))) - 1)
    failures: dict[str, int] = {}
    for r in records:
        if r.failure_code:
            failures[r.failure_code] = failures.get(r.failure_code, 0) + 1
    total_cost = sum(r.cost_usd or 0.0 for r in records)
    successes = sum(1 for r in records if r.verified_success)
    return {
        "trials": len(records),
        "dev_mean": mean_dev_score(scores, ids),
        "missing_outcomes": missing,
        "judge_skipped": sum(1 for r in records if r.judge_status != "scored"),
        "efficiency": efficiency_cost_per_success(total_cost, successes),
        "median_runtime_sec": statistics.median(runtimes),
        "p95_runtime_sec": runtimes[p95_idx],
        "peak_mem_mb": max(r.peak_mem_mb for r in records),
        "failure_counts": failures,
        "total_cost_usd": total_cost,
        "verified_successes": successes,
        "correctness": {
            "exact_path_rate": sum(1 for r in records if r.deliverables_ok) / len(records),
            "hard_checks_rate": sum(1 for r in records if r.hard_checks_passed) / len(records),
            "unresolved_evidence": sum(r.unresolved_evidence for r in records),
            "app_effects_rate": sum(1 for r in records if r.app_effects_confirmed) / len(records),
            "false_passes": sum(1 for r in records if r.false_pass),
        },
        "contaminated": any(r.contamination for r in records),
    }


def pilot_table(configs: Iterable[str], tasks: Iterable[str],
                records: list[TrialRecord]) -> dict:
    """Costed pilot grid with unrun cells explicitly marked UNRUN."""
    cfgs, tids = list(configs), list(tasks)
    by = {(r.config_id, r.task_id): r for r in records}
    cells = []
    for c in cfgs:
        for t in tids:
            r = by.get((c, t))
            if r is None:
                cells.append({"config": c, "task": t, "status": "UNRUN"})
            else:
                cells.append({"config": c, "task": t, "status": "RUN",
                              "score": r.score, "judge_status": r.judge_status,
                              "cost_usd": r.cost_usd, "verified_success": r.verified_success})
    return {"configs": cfgs, "tasks": tids, "cells": cells,
            "unrun_cells": sum(1 for c in cells if c["status"] == "UNRUN")}


def find_contamination(file_texts: dict[str, str],
                       markers: Iterable[str] = FORBIDDEN_CONTAMINATION_MARKERS) -> list[dict]:
    """Flags references to exports, grader internals or prior-trial content in runtime files."""
    hits = []
    for name, text in file_texts.items():
        low = (text or "").lower()
        for marker in markers:
            if marker.lower() in low and name.endswith((".py", ".md", ".yaml", ".yml", ".json", ".txt")):
                hits.append({"file": name, "marker": marker})
    return hits


def harness_digest(paths: Iterable[Path], root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(paths, key=lambda x: str(x.relative_to(root))):
        rel = str(p.relative_to(root)).replace("\\", "/")
        h.update(rel.encode() + b"\0")
        h.update(p.read_bytes() + b"\0")
    return h.hexdigest()


def provenance_report(*, kit_commit: str, harness_hash: str, model: str,
                      judge_config: str, limits: dict, trial_index: int) -> dict:
    """Content-free provenance record (no prompts/task files/secrets)."""
    return {
        "kit_commit": kit_commit,
        "harness_digest": harness_hash,
        "model": model,
        "judge_config": judge_config,
        "limits": dict(limits),
        "trial_index": int(trial_index),
    }


def compare_live_vs_replay(live: dict[str, float | None],
                           replay: dict[str, float | None],
                           *, tolerance: float = 1e-6) -> dict:
    rows = []
    for tid in sorted(set(live) | set(replay)):
        a, b = live.get(tid), replay.get(tid)
        av, bv = (a if a is not None else 0.0), (b if b is not None else 0.0)
        delta = bv - av
        if a is None or b is None:
            status = "missing_outcome"
        elif abs(delta) <= tolerance:
            status = "match"
        else:
            status = "delta"
        rows.append({"task_id": tid, "live": a, "replay": b, "delta": delta,
                     "status": status,
                     "explanation": "" if status == "match" else
                     ("missing live or replay result counted as zero" if status == "missing_outcome"
                      else "replay differs from live run (seed/model/judge variance or export drift)")})
    return {"rows": rows, "mean_live": sum((v or 0.0) for v in live.values()) / max(1, len(set(live) | set(replay))),
            "mean_replay": sum((v or 0.0) for v in replay.values()) / max(1, len(set(live) | set(replay))),
            "deltas": sum(1 for r in rows if r["status"] == "delta"),
            "missing": sum(1 for r in rows if r["status"] == "missing_outcome")}
