"""Bounded search with verified incumbents and explicit trace (M4/T16)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable


class InfeasibleBound(ValueError):
    pass


@dataclass
class TraceEntry:
    evaluation: int
    objective: float | None
    feasible: bool
    note: str = ""
    incumbent: bool = False


@dataclass
class SearchResult:
    status: str  # feasible | unknown | no_seed
    incumbent: Any
    objective: float | None
    trace: list[TraceEntry] = field(default_factory=list)
    evaluations: int = 0
    proven_optimal: bool = False
    proven_infeasible: bool = False
    interrupted: bool = False


def bounded_search(seed: Any, *, seed_objective: float,
                   neighbors: Callable[[Any], Iterable[tuple[Any, float]]],
                   verify: Callable[[Any], bool],
                   minimize: bool = True,
                   max_evals: int = 100,
                   time_limit_sec: float | None = None,
                   clock: Callable[[], float] = time.monotonic,
                   lower_bound: float | None = None) -> SearchResult:
    """Verified local search; timeout/budget yields feasible incumbent with unproven optimality.

    A failed search never proves infeasibility; an unattainable relaxation bound
    is reported separately and cannot overturn a verified feasible incumbent.
    """
    start = clock()
    trace: list[TraceEntry] = []
    evals = 0

    def sign(x: float) -> float:
        return x if minimize else -x

    seed_ok = verify(seed)
    evals += 1
    trace.append(TraceEntry(evals, seed_objective if seed_ok else None, seed_ok,
                            "seed", incumbent=seed_ok))
    if not seed_ok:
        return SearchResult("no_seed", None, None, trace, evals,
                            proven_infeasible=False)
    incumbent, incumbent_obj = seed, seed_objective
    interrupted = False
    proven = False
    for cand, obj in neighbors(seed):
        if evals >= max_evals:
            interrupted = True
            break
        if time_limit_sec is not None and clock() - start >= time_limit_sec:
            interrupted = True
            break
        evals += 1
        ok = verify(cand)
        improved = ok and sign(obj) < sign(incumbent_obj) - 1e-12
        if improved:
            incumbent, incumbent_obj = cand, obj
        trace.append(TraceEntry(evals, obj if ok else None, ok,
                                "improved" if improved else "rejected",
                                incumbent=improved))
    if lower_bound is not None and sign(lower_bound) >= sign(incumbent_obj) - 1e-12:
        proven = True
    return SearchResult("feasible", incumbent, incumbent_obj, trace, evals,
                        proven_optimal=proven, proven_infeasible=False,
                        interrupted=interrupted)
