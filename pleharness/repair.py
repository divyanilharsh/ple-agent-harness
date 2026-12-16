"""Scenario dependency tracking and bounded repair controller (M3/T12)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class OutputNode:
    id: str
    inputs: set[str]
    verified: bool = False
    stale: bool = False
    value: Any = None


class DependencyTracker:
    """Tracks derived outputs and invalidates all descendants of changed facts."""

    def __init__(self):
        self.nodes: dict[str, OutputNode] = {}

    def add(self, output_id: str, inputs: set[str], value: Any = None,
            verified: bool = False) -> OutputNode:
        if output_id in self.nodes:
            raise ValueError(f"duplicate output {output_id!r}")
        node = OutputNode(id=output_id, inputs=set(inputs), value=value, verified=verified)
        self.nodes[output_id] = node
        return node

    def dependents(self, changed: str) -> set[str]:
        affected: set[str] = {changed}
        out: set[str] = set()
        changed_any = True
        while changed_any:
            changed_any = False
            for nid, node in self.nodes.items():
                if nid not in out and (node.inputs & affected):
                    out.add(nid)
                    affected.add(nid)
                    changed_any = True
        return out

    def invalidate(self, changed_input: str) -> set[str]:
        affected = self.dependents(changed_input)
        for nid in affected:
            node = self.nodes[nid]
            node.stale = True
            node.verified = False
        return affected

    def refresh(self, output_id: str, value: Any, verified: bool) -> None:
        if output_id not in self.nodes:
            raise KeyError(output_id)
        node = self.nodes[output_id]
        node.value = value
        node.verified = verified
        node.stale = False

    def stale_outputs(self) -> list[str]:
        return sorted(nid for nid, n in self.nodes.items() if n.stale)


@dataclass(frozen=True)
class Defect:
    code: str
    check: str
    entity: str
    expected: str
    observed: str
    proposed_operation: str = ""

    def fingerprint(self) -> tuple:
        return (self.code, self.check, self.entity,
                str(self.expected).strip().lower(), str(self.observed).strip().lower(),
                self.proposed_operation)


@dataclass
class RepairDecision:
    action: str  # retry | change_method | stop_retain_best
    reason: str
    defect_rounds: int


class RepairController:
    """Fingerprints defects, enforces repair limits and preserves best result."""

    def __init__(self, *, max_identical: int = 2, max_rounds_per_defect: int = 3):
        self.max_identical = max_identical
        self.max_rounds_per_defect = max_rounds_per_defect
        self._counts: dict[tuple, int] = {}
        self._rounds: dict[tuple, int] = {}
        self.limitations: list[str] = []
        self.best_candidate: Any = None
        self.best_verified: bool = False

    def offer_candidate(self, candidate: Any, *, verified: bool, feasible: bool) -> bool:
        """Only a verified feasible candidate may replace the best confirmed result."""
        if verified and feasible:
            self.best_candidate = candidate
            self.best_verified = True
            return True
        return False

    def record_failure(self, defect: Defect, *, progress: bool = False,
                       budget: Any = None) -> RepairDecision:
        fp = defect.fingerprint()
        if budget is not None and hasattr(budget, "remaining") and budget.remaining() <= 0:
            self.limitations.append("budget exhausted; retained best allowed result")
            return RepairDecision("stop_retain_best", "budget exhausted", self._rounds.get(fp, 0))
        if progress:
            # Progress resets the no-progress counters for this defect.
            self._counts[fp] = 0
            self._rounds[fp] = 1
            return RepairDecision("retry", "progress recorded; continue repair", 1)
        rounds = self._rounds.get(fp, 0) + 1
        self._rounds[fp] = rounds
        self._counts[fp] = self._counts.get(fp, 0) + 1
        if rounds >= self.max_rounds_per_defect:
            self.limitations.append(f"defect {defect.code} {defect.entity} exceeded repair rounds")
            return RepairDecision("stop_retain_best", "max repair rounds per defect reached", rounds)
        if self._counts.get(fp, 0) >= self.max_identical and not progress:
            return RepairDecision("change_method",
                                  "identical failure without progress; change method or retrieve evidence",
                                  rounds)
        return RepairDecision("retry", "repair attempt allowed", rounds)

    def record_success(self, defect: Defect) -> None:
        fp = defect.fingerprint()
        self._counts.pop(fp, None)
        self._rounds.pop(fp, None)

    def retain_best_on_publication_failure(self, publication_ok: bool) -> Any:
        if not publication_ok:
            return self.best_candidate
        return self.best_candidate
