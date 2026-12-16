"""Registered deterministic solvers.

M1 provides the generic single-supplier pack-purchasing solver used by the
worked example. Selection is by declared capability/instance shape, never by
task name, filenames, or remembered identifiers.
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .contracts import Candidate, Instance


class SolverError(RuntimeError):
    pass


class CapabilityError(SolverError):
    pass


class InfeasibleError(SolverError):
    pass


class BudgetExceeded(SolverError):
    pass


class SolverRegistry:
    def __init__(self):
        self._solvers: dict[str, Callable[[Instance, Any], Candidate]] = {}

    def register(self, capability: str, solver: Callable[[Instance, Any], Candidate]) -> None:
        if not isinstance(capability, str) or not capability:
            raise CapabilityError("capability must be a non-empty string")
        self._solvers[capability] = solver

    def capabilities(self) -> list[str]:
        return sorted(self._solvers)

    def solve(self, capability: str, instance: Instance, budget: Any = None) -> Candidate:
        if capability not in self._solvers:
            raise CapabilityError(f"unknown capability: {capability!r}")
        if budget is not None and hasattr(budget, "remaining") and budget.remaining() <= 0:
            raise BudgetExceeded("no budget remaining before solve")
        return self._solvers[capability](instance, budget)


def solve_min_cost_pack_purchasing(instance: Instance, budget: Any = None) -> Candidate:
    """Solves the synthetic single-supplier pack purchasing problem.

    Generic over record/supplier IDs, demand, pack sizes and prices. Tie-break:
    lowest total cents, then lexicographic supplier ID, then fewer packs.
    """
    if budget is not None and hasattr(budget, "remaining") and budget.remaining() <= 0:
        raise BudgetExceeded("budget exhausted before solve")
    data = instance.data or {}
    source = data.get("source_record")
    demand = data.get("demand")
    suppliers = data.get("suppliers")
    if not isinstance(source, str) or type(demand) is not int or demand < 1:
        raise InfeasibleError("missing/invalid issued demand in instance")
    if not isinstance(suppliers, list) or not suppliers:
        raise InfeasibleError("no suppliers in instance")
    options: list[dict] = []
    for offer in suppliers:
        sid, size, cents = offer.get("id"), offer.get("size"), offer.get("cents")
        if not isinstance(sid, str) or type(size) is not int or type(cents) is not int:
            raise InfeasibleError("invalid supplier supplier entry")
        if size <= 0 or cents <= 0:
            raise InfeasibleError("supplier pack size and price must be positive")
        packs = math.ceil(demand / size)
        units = packs * size
        total = packs * cents
        options.append({"supplier": sid, "packs": packs, "units": units, "cents": total})
    best = min(options, key=lambda o: (o["cents"], o["supplier"], o["packs"]))
    row = [source, best["supplier"], best["packs"], best["units"], best["cents"]]
    req_ids = [r.id for r in instance.requirements if r.binding]
    return Candidate(
        id="cand-1",
        instance_id=instance.id,
        parent_revision="rev-0",
        selected_variables={
            "source": source, "supplier": best["supplier"],
            "packs": best["packs"], "units": best["units"], "cents": best["cents"],
        },
        calculations=[{"supplier": o["supplier"], "packs": o["packs"],
                       "units": o["units"], "cents": o["cents"]} for o in options],
        cost=best["cents"],
        constraints=req_ids,
        payload=row,
        requirements=req_ids,
    )


def default_registry() -> SolverRegistry:
    reg = SolverRegistry()
    reg.register("min_cost_pack_purchasing", solve_min_cost_pack_purchasing)
    return reg
