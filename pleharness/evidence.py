"""Evidence contracts: task contract extraction, source authority, and
the synthetic purchasing resolver used by the M1 vertical slice.

The resolver is generic over identifiers, quantities, suppliers, units and
output paths. It never dispatches on a task name or remembered project id.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .contracts import Fact, Instance, Requirement, TaskContract

_MEDIA_BY_EXT = {
    ".csv": "text/csv",
    ".json": "application/json",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".dxf": "application/dxf",
    ".ifc": "application/x-step",
}

_PATH_RE = re.compile(r"(?<![\w/])(/(?:app|filesystem|tmp|home|work|data)[A-Za-z0-9_./-]*\.[A-Za-z0-9]+|(?:output/)?[A-Za-z0-9_./-]+\.(?:csv|json|md|xlsx|docx|pdf|zip|dxf|ifc|txt))")


def media_type_for(path: str) -> str:
    return _MEDIA_BY_EXT.get(PurePosixPath(path).suffix.lower(), "application/octet-stream")


def parse_task_contract(instruction: str, workdir: str, limits: dict | None = None,
                        root_handles: dict[str, str] | None = None) -> TaskContract:
    """Extracts a minimal typed contract from a task instruction.

    For M1 this uses deterministic patterns for explicit output paths and
    prohibitions; M2/M3 extend it with format/template/action extraction.
    """
    text = instruction or ""
    output_paths: list[str] = []
    input_paths: list[str] = []
    for m in _PATH_RE.finditer(text):
        p = m.group(1)
        if not p.startswith("/") and workdir:
            p = str(PurePosixPath(workdir) / p)
        prefix = text[max(0, m.start() - 70):m.start()].lower()
        is_output = any(k in prefix for k in (
            "write", "save", "saved as", "deliver", "output", "return your work",
            "put it", "store it", "submit"))
        is_input = any(k in prefix for k in (
            "read ", "from ", "input", "source", "review ", "open "))
        if is_output and not is_input:
            target = output_paths
        elif is_input and not is_output:
            target = input_paths
        else:
            target = output_paths if p.lower().endswith(
                (".csv", ".xlsx", ".docx", ".pdf", ".zip", ".dxf", ".ifc", ".md")) else input_paths
        if p not in target:
            target.append(p)
    deliverables = [{"path": p, "media_type": media_type_for(p)} for p in output_paths]
    prohibited: list[str] = []
    for phrase in ("web search", "external services", "hosted tools", "train", "fine-tune"):
        if phrase in text.lower():
            prohibited.append(phrase)
    capability = None
    low = text.lower()
    if ("supplier" in low and ("pack" in low or "packs" in low)
            and ("demand" in low or "units" in low)
            and any(p.lower().endswith(".csv") for p in output_paths)):
        capability = "min_cost_pack_purchasing"
    exclusions = []
    for m in re.finditer(r"\b(?:Do not|Never|Don't)\s+([^.;\n]+)", text, re.I):
        exclusions.append(m.group(1).strip())
    roots = dict(root_handles or {"workspace": workdir})
    return TaskContract(
        instruction=text, workdir=workdir, deliverables=deliverables,
        output_paths=output_paths, input_paths=input_paths,
        media_types=[d["media_type"] for d in deliverables],
        limits=dict(limits or {}), roots=roots, prohibited=prohibited,
        exclusions=exclusions, capability=capability,
    )


# ---------------------------------------------------------------------------
# Generic authority graph (project/revision/status precedence)
# ---------------------------------------------------------------------------

@dataclass
class SourceRecord:
    id: str
    project: str
    status: str  # issued | superseded | draft | cancelled | record_only
    revision: str = ""
    effective_date: str = ""
    confidence: float = 1.0


@dataclass
class AuthorityGraph:
    records: list[SourceRecord] = field(default_factory=list)

    def add(self, record: SourceRecord) -> None:
        if any(r.id == record.id for r in self.records):
            raise ValueError(f"duplicate source id {record.id!r}")
        self.records.append(record)

    def governing(self, project: str) -> tuple[list[SourceRecord], list[SourceRecord]]:
        """Returns (active, conflicts) for a project.

        Issued records are active; superseded/draft/cancelled/record_only are
        excluded from binding calculations. Equally binding active peers are
        returned as a conflict rather than silently choosing one.
        """
        active = [r for r in self.records if r.project == project and r.status == "issued"]
        if len(active) > 1:
            return [], sorted(active, key=lambda r: r.id)
        return active, []

    def low_confidence(self, threshold: float = 0.8) -> list[SourceRecord]:
        return [r for r in self.records if r.confidence < threshold]


# ---------------------------------------------------------------------------
# Purchasing resolver (vertical-slice domain fixture)
# ---------------------------------------------------------------------------

class ResolutionError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")


def _require(cond: bool, code: str, detail: str = "") -> None:
    if not cond:
        raise ResolutionError(code, detail)


def validate_purchasing_input(data: Any) -> None:
    _require(isinstance(data, dict), "INPUT")
    for table, fields in (("records", ["demand"]), ("suppliers", ["size", "cents"])):
        rows = data.get(table)
        _require(isinstance(rows, list) and 1 <= len(rows) <= 50, "TABLE")
        seen: set[str] = set()
        for row in rows:
            _require(isinstance(row, dict), "ROW")
            key = row.get("id")
            _require(isinstance(key, str) and bool(_ID_RE.fullmatch(key)), "ID")
            _require(key not in seen, "DUPLICATE_ID")
            seen.add(key)
            for field in fields:
                value = row.get(field)
                _require(type(value) is int and 1 <= value <= 10000, "RANGE")
            if table == "records":
                _require(row.get("status") in ("issued", "superseded"), "STATUS")


@dataclass
class PurchasingResolution:
    instance: Instance
    facts: list[Fact]
    requirements: list[Requirement]
    conflicts: list[str]


def resolve_purchasing(raw: Any, *, instance_id: str = "inst-purchasing-1") -> PurchasingResolution:
    """Resolves active issued record/suppliers into a typed purchasing instance.

    Conflicting active records or zero active records return an explicit
    SOURCE_CONFLICT / UNKNOWN resolution error.
    """
    validate_purchasing_input(raw)
    active = [r for r in raw["records"] if r["status"] == "issued"]
    if len(active) != 1:
        raise ResolutionError("SOURCE_CONFLICT" if active else "UNKNOWN", "active issued record count != 1")
    record = active[0]
    suppliers = [{"id": s["id"], "size": s["size"], "cents": s["cents"]} for s in raw["suppliers"]]
    facts: list[Fact] = [
        Fact(id="demand", raw_value=record["demand"], parsed_value=record["demand"],
             source_unit="units", canonical_unit="units", scope="order",
             evidence_ids=[f"record:{record['id']}"], status="observed")
    ]
    requirements: list[Requirement] = [
        Requirement(id="R-ISSUED-SOURCE", text="Use the single issued record.",
                    comparator="eq", threshold=record["id"], source_ids=[f"record:{record['id']}"],
                    check_id="source"),
        Requirement(id="R-SINGLE-SUPPLIER", text="Use one supplier for the order.",
                    comparator="eq", check_id="supplier"),
        Requirement(id="R-COVERAGE", text="Ordered units must cover the issued demand.",
                    comparator="ge", threshold=record["demand"], source_ids=["demand"],
                    check_id="coverage"),
        Requirement(id="R-COST", text="Order cost equals packs times supplier price.",
                    comparator="eq", check_id="total"),
        Requirement(id="R-OPTIMAL", text="Minimize total cents among covering single-supplier orders.",
                    comparator="min", check_id="objective"),
    ]
    for s in suppliers:
        facts.append(Fact(id=f"supplier.{s['id']}.size", raw_value=s["size"],
                          parsed_value=s["size"], source_unit="units/pack",
                          canonical_unit="units/pack", scope="suppliers",
                          evidence_ids=[f"supplier:{s['id']}"]))
        facts.append(Fact(id=f"supplier.{s['id']}.cents", raw_value=s["cents"],
                          parsed_value=s["cents"], source_unit="cents/pack",
                          canonical_unit="cents/pack", scope="suppliers",
                          evidence_ids=[f"supplier:{s['id']}"]))
    instance = Instance(
        id=instance_id, facts=facts, requirements=requirements,
        objective={"direction": "min", "metric": "cents"},
        units={"demand": "units", "cents": "cents"},
        precision={"cents": 0},
        data={"source_record": record["id"], "demand": record["demand"],
              "suppliers": suppliers},
    )
    return PurchasingResolution(instance=instance, facts=facts,
                                requirements=requirements, conflicts=[])
