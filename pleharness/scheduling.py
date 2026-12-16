"""Scheduling, resource replay and catalogue/quantity search (M4/T13)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


class ScheduleError(ValueError):
    pass


@dataclass
class Task:
    id: str
    duration: int
    predecessors: list[str] = field(default_factory=list)
    resources: dict[str, int] = field(default_factory=dict)


def topological_order(tasks: list[Task]) -> list[Task]:
    by_id = {t.id: t for t in tasks}
    if len(by_id) != len(tasks):
        raise ScheduleError("duplicate task id")
    for t in tasks:
        for p in t.predecessors:
            if p not in by_id:
                raise ScheduleError(f"unknown predecessor {p!r}")
    indeg = {t.id: len(t.predecessors) for t in tasks}
    succ: dict[str, list[str]] = {t.id: [] for t in tasks}
    for t in tasks:
        for p in t.predecessors:
            succ[p].append(t.id)
    ready = sorted([tid for tid, d in indeg.items() if d == 0])
    order: list[Task] = []
    while ready:
        tid = ready.pop(0)
        order.append(by_id[tid])
        for s in sorted(succ[tid]):
            indeg[s] -= 1
            if indeg[s] == 0:
                ready.append(s)
                ready.sort()
    if len(order) != len(tasks):
        raise ScheduleError("precedence cycle")
    return order


def schedule_tasks(tasks: list[Task], capacities: dict[str, int],
                   horizon: int = 10_000) -> list[dict]:
    """Serial schedule generation with precedence + shared resource calendars."""
    order = topological_order(tasks)
    finish: dict[str, int] = {}
    usage: dict[tuple[int, str], int] = {}
    out: list[dict] = []
    for t in order:
        est = max([finish[p] for p in t.predecessors], default=0)
        start = est
        while start + t.duration <= horizon:
            ok = True
            for day in range(start, start + t.duration):
                for res, need in t.resources.items():
                    if usage.get((day, res), 0) + need > capacities.get(res, 0):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                break
            start += 1
        if start + t.duration > horizon:
            raise ScheduleError("horizon exceeded")
        for day in range(start, start + t.duration):
            for res, need in t.resources.items():
                usage[(day, res)] = usage.get((day, res), 0) + need
        finish[t.id] = start + t.duration
        out.append({"id": t.id, "start": start, "finish": start + t.duration,
                    "duration": t.duration, "resources": dict(t.resources)})
    return out


def replay_schedule(schedule: list[dict], tasks: list[Task],
                    capacities: dict[str, int]) -> list[dict]:
    """Replays a declared schedule to detect precedence/resource violations."""
    by_id = {t.id: t for t in tasks}
    rows = {r["id"]: r for r in schedule}
    findings: list[dict] = []
    for tid in sorted(set(by_id) - set(rows)):
        findings.append({"code": "MISSING_TASK", "detail": tid})
    for tid in sorted(set(rows) - set(by_id)):
        findings.append({"code": "UNKNOWN_TASK", "detail": tid})
    for t in tasks:
        r = rows.get(t.id)
        if not r:
            continue
        start, finish = int(r["start"]), int(r["finish"])
        if finish - start != t.duration:
            findings.append({"code": "DURATION_MISMATCH", "detail": t.id})
        for p in t.predecessors:
            pr = rows.get(p)
            if pr and int(pr["finish"]) > start:
                findings.append({"code": "PRECEDENCE_VIOLATION", "detail": f"{p}->{t.id}"})
    usage: dict[tuple[int, str], int] = {}
    for r in schedule:
        t = by_id.get(r["id"])
        if not t:
            continue
        for day in range(int(r["start"]), int(r["finish"])):
            for res, need in t.resources.items():
                usage[(day, res)] = usage.get((day, res), 0) + need
                if usage[(day, res)] > capacities.get(res, 0):
                    findings.append({"code": "RESOURCE_CONFLICT",
                                     "detail": f"{res} day {day}: {usage[(day, res)]} > {capacities.get(res, 0)}"})
    return findings


@dataclass
class CatalogueOption:
    id: str
    cost: float
    capacity: dict[str, float] = field(default_factory=dict)
    feasible: bool = True
    requires: set[str] = field(default_factory=set)


def choose_cheapest(options: list[CatalogueOption], requirements: dict[str, float],
                    selected: set[str] | None = None) -> CatalogueOption | None:
    """Cheapest feasible single option meeting requirements given selected ids."""
    selected = selected or set()
    best = None
    for o in options:
        if not o.feasible or not o.requires.issubset(selected):
            continue
        if all(o.capacity.get(k, 0) >= v for k, v in requirements.items()):
            if best is None or (o.cost, o.id) < (best.cost, best.id):
                best = o
    return best


def choose_cheapest_combination(categories: list[list[CatalogueOption]],
                                requirements: dict[str, float]) -> tuple[float, list[str]] | None:
    """Exhaustive reference search over small catalogue combinations."""
    best: tuple[float, list[str]] | None = None
    def rec(i: int, cost: float, ids: list[str], caps: dict[str, float]) -> None:
        nonlocal best
        if i == len(categories):
            if all(caps.get(k, 0) >= v for k, v in requirements.items()):
                cand = (round(cost, 9), ids[:])
                if best is None or (cand[0], cand[1]) < (best[0], best[1]):
                    best = cand
            return
        selected = set(ids)
        for o in categories[i]:
            if not o.feasible or not o.requires.issubset(selected):
                continue
            new_caps = dict(caps)
            for k, v in o.capacity.items():
                new_caps[k] = new_caps.get(k, 0) + v
            rec(i + 1, cost + o.cost, ids + [o.id], new_caps)
    rec(0, 0.0, [], {})
    return best


def quantity_rollup(items: list[dict]) -> float:
    """Sum of quantity * unit_price with explicit finite checks."""
    total = 0.0
    for it in items:
        q, p = float(it["quantity"]), float(it["unit_price"])
        if q != q or p != p or q < 0 or p < 0:
            raise ValueError("invalid quantity/price")
        total += q * p
    return round(total, 6)
