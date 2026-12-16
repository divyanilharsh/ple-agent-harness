"""Typed internal contracts for the PLE harness.

The JSON contracts mirror `ple-agent-build-kit/contracts/*.schema.json`
(proposal, verdict, receipt) without requiring an external jsonschema
dependency at runtime. Application-level invariants (unique IDs, reference
integrity, unit compatibility, legal transitions, coverage) live in the
controller / verifier, not in these validators.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_ID = 128
MAX_ITEMS = 200


class ContractError(ValueError):
    """Raised when an internal contract object is malformed."""


def _is_str(v: Any, *, min_len: int = 1, max_len: int = MAX_ID) -> bool:
    return isinstance(v, str) and min_len <= len(v) <= max_len


def _check_keys(obj: Any, allowed: set[str], required: set[str], label: str) -> None:
    if not isinstance(obj, dict):
        raise ContractError(f"{label} must be an object")
    extra = set(obj) - allowed
    missing = required - set(obj)
    if extra:
        raise ContractError(f"{label} has unexpected fields: {sorted(extra)}")
    if missing:
        raise ContractError(f"{label} missing fields: {sorted(missing)}")


def _check_str_list(value: Any, label: str, *, min_items: int = 0) -> list:
    if not isinstance(value, list) or not (min_items <= len(value) <= MAX_ITEMS):
        raise ContractError(f"{label} must be a list of {min_items}..{MAX_ITEMS} items")
    for item in value:
        if not _is_str(item):
            raise ContractError(f"{label} entries must be strings 1..{MAX_ID} chars")
    if len(set(value)) != len(value):
        raise ContractError(f"{label} entries must be unique")
    return value


# ---------------------------------------------------------------------------
# Proposal contract (model-facing typed tool calls)
# ---------------------------------------------------------------------------

_PROPOSAL_TOOLS: dict[str, tuple[set[str], set[str]]] = {
    "inspect_workspace": ({"root", "cursor"}, {"root", "cursor"}),
    "search_records": ({"scope", "query", "limit"}, {"scope", "query", "limit"}),
    "read_span": ({"handle", "start", "length"}, {"handle", "start", "length"}),
    "propose_facts": ({"facts"}, {"facts"}),
    "propose_plan": ({"steps"}, {"steps"}),
    "run_solver": ({"capability", "instance"}, {"capability", "instance"}),
    "render_candidate": ({"candidate", "template"}, {"candidate", "template"}),
    "inspect_findings": ({"candidate"}, {"candidate"}),
    "query_app": ({"tool", "arguments_handle"}, {"tool", "arguments_handle"}),
    "propose_action": (
        {"intent", "target", "payload_handle", "evidence_ids"},
        {"intent", "target", "payload_handle", "evidence_ids"},
    ),
}


def validate_proposal(obj: Any) -> dict:
    """Validates a typed model proposal. Rejects unknown fields/tools."""
    _check_keys(obj, {"call_id", "tool", "args"}, {"call_id", "tool", "args"}, "proposal")
    if not _is_str(obj["call_id"]):
        raise ContractError("proposal.call_id must be a non-empty string")
    tool = obj["tool"]
    if tool not in _PROPOSAL_TOOLS:
        raise ContractError(f"unknown proposal tool: {tool!r}")
    allowed, required = _PROPOSAL_TOOLS[tool]
    args = obj["args"]
    _check_keys(args, allowed, required, f"proposal.args[{tool}]")

    if tool == "inspect_workspace":
        if not _is_str(args["root"]):
            raise ContractError("inspect_workspace.root invalid")
        if type(args["cursor"]) is not int or args["cursor"] < 0:
            raise ContractError("inspect_workspace.cursor invalid")
    elif tool == "search_records":
        if not _is_str(args["scope"]) or not _is_str(args["query"]):
            raise ContractError("search_records scope/query invalid")
        if type(args["limit"]) is not int or not (1 <= args["limit"] <= 20):
            raise ContractError("search_records.limit invalid")
    elif tool == "read_span":
        if not _is_str(args["handle"]):
            raise ContractError("read_span.handle invalid")
        if type(args["start"]) is not int or args["start"] < 0:
            raise ContractError("read_span.start invalid")
        if type(args["length"]) is not int or not (1 <= args["length"] <= 65536):
            raise ContractError("read_span.length invalid")
    elif tool == "propose_facts":
        facts = args["facts"]
        if not isinstance(facts, list) or not (1 <= len(facts) <= 200):
            raise ContractError("propose_facts.facts invalid")
        seen = set()
        for i, fact in enumerate(facts):
            _check_keys(fact, {"id", "source_ids", "unit", "value", "status"},
                        {"id", "source_ids", "unit", "value", "status"}, f"propose_facts.facts[{i}]")
            if not _is_str(fact["id"]) or fact["id"] in seen:
                raise ContractError("propose_facts fact id invalid/duplicate")
            seen.add(fact["id"])
            _check_str_list(fact["source_ids"], "fact.source_ids", min_items=1)
            if not _is_str(fact["unit"]):
                raise ContractError("fact.unit invalid")
            if not (fact["value"] is None or isinstance(fact["value"], (int, float, str))
                    and not isinstance(fact["value"], bool)):
                raise ContractError("fact.value invalid")
            if fact["status"] not in ("observed", "unknown", "conflict"):
                raise ContractError("fact.status invalid")
    elif tool == "propose_plan":
        steps = args["steps"]
        if not isinstance(steps, list) or not (1 <= len(steps) <= 200):
            raise ContractError("propose_plan.steps invalid")
        seen = set()
        for i, step in enumerate(steps):
            _check_keys(step, {"id", "capability", "requires"},
                        {"id", "capability", "requires"}, f"propose_plan.steps[{i}]")
            if not _is_str(step["id"]) or step["id"] in seen:
                raise ContractError("propose_plan step id invalid/duplicate")
            seen.add(step["id"])
            if not _is_str(step["capability"]):
                raise ContractError("propose_plan capability invalid")
            _check_str_list(step["requires"], "step.requires")
    elif tool == "run_solver":
        if not _is_str(args["capability"]) or not _is_str(args["instance"]):
            raise ContractError("run_solver args invalid")
    elif tool == "render_candidate":
        if not _is_str(args["candidate"]) or not _is_str(args["template"]):
            raise ContractError("render_candidate args invalid")
    elif tool == "inspect_findings":
        if not _is_str(args["candidate"]):
            raise ContractError("inspect_findings args invalid")
    elif tool == "query_app":
        if not _is_str(args["tool"]) or not _is_str(args["arguments_handle"]):
            raise ContractError("query_app args invalid")
    elif tool == "propose_action":
        if not _is_str(args["intent"]) or not _is_str(args["target"]) or not _is_str(args["payload_handle"]):
            raise ContractError("propose_action args invalid")
        _check_str_list(args["evidence_ids"], "propose_action.evidence_ids", min_items=1)
    return obj


# ---------------------------------------------------------------------------
# Verdict contract (independent verification output)
# ---------------------------------------------------------------------------

_FINDING_KEYS = {"code", "severity", "check", "locator", "expected", "observed", "owner", "status"}


def validate_verdict(obj: Any) -> dict:
    _check_keys(
        obj,
        {"candidate", "instance", "files", "checks_run", "verdict", "findings"},
        {"candidate", "instance", "files", "checks_run", "verdict", "findings"},
        "verdict",
    )
    if not _is_str(obj["candidate"]) or not _is_str(obj["instance"]):
        raise ContractError("verdict candidate/instance invalid")
    _check_str_list(obj["files"], "verdict.files", min_items=1)
    _check_str_list(obj["checks_run"], "verdict.checks_run")
    if obj["verdict"] not in ("pass", "fail", "unknown"):
        raise ContractError("verdict.verdict invalid")
    findings = obj["findings"]
    if not isinstance(findings, list) or not (0 <= len(findings) <= 200):
        raise ContractError("verdict.findings invalid")
    seen = set()
    for i, f in enumerate(findings):
        _check_keys(f, _FINDING_KEYS, _FINDING_KEYS, f"verdict.findings[{i}]")
        for key in _FINDING_KEYS:
            if key in ("severity", "status"):
                continue
            if not _is_str(f[key]):
                raise ContractError(f"verdict.finding.{key} invalid")
        if f["severity"] not in ("hard", "soft"):
            raise ContractError("finding.severity invalid")
        if f["status"] not in ("unresolved", "failed", "resolved"):
            raise ContractError("finding.status invalid")
        token = tuple(sorted(f.items()))
        if token in seen:
            raise ContractError("verdict.findings must be unique")
        seen.add(token)
    if obj["verdict"] == "pass":
        if len(obj["checks_run"]) < 1:
            raise ContractError("pass verdict requires at least one check")
        for f in findings:
            if f["severity"] == "hard" and f["status"] in ("unresolved", "failed"):
                raise ContractError("pass verdict cannot have unresolved/failed hard findings")
    return obj


# ---------------------------------------------------------------------------
# Receipt contract (app action reconciliation)
# ---------------------------------------------------------------------------

_RECEIPT_KEYS = {"intent", "target", "operation", "precondition", "key", "postcondition", "state", "observation"}


def validate_receipt(obj: Any) -> dict:
    _check_keys(obj, _RECEIPT_KEYS, _RECEIPT_KEYS, "receipt")
    for key in ("intent", "target", "operation", "precondition", "key", "postcondition"):
        if not _is_str(obj[key]):
            raise ContractError(f"receipt.{key} invalid")
    if obj["state"] not in ("planned", "pending", "confirmed", "unknown", "denied", "failed"):
        raise ContractError("receipt.state invalid")
    obs = obj["observation"]
    if obs is not None and not _is_str(obs):
        raise ContractError("receipt.observation invalid")
    if obj["state"] == "confirmed" and not (_is_str(obs)):
        raise ContractError("confirmed receipt requires non-empty observation")
    return obj


# ---------------------------------------------------------------------------
# Session dataclasses
# ---------------------------------------------------------------------------

@dataclass
class SourceSpan:
    id: str
    handle: str
    root: str
    locator: str
    excerpt: str = ""
    confidence: float = 1.0


@dataclass
class Fact:
    id: str
    raw_value: Any
    parsed_value: Any
    source_unit: str
    canonical_unit: str
    scope: str
    evidence_ids: list[str] = field(default_factory=list)
    transformation: str = ""
    status: str = "observed"  # observed | unknown | conflict


@dataclass
class Requirement:
    id: str
    text: str
    binding: bool = True
    comparator: str = ""
    threshold: Any = None
    tolerance: float | None = None
    affected_scopes: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    check_id: str = ""
    exclusions: list[str] = field(default_factory=list)


@dataclass
class Instance:
    id: str
    facts: list[Fact] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    geometry: Any = None
    catalogues: Any = None
    scenarios: list[Any] = field(default_factory=list)
    objective: dict = field(default_factory=lambda: {"direction": "min"})
    units: dict = field(default_factory=dict)
    precision: dict = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)

    def fact_by_id(self, fid: str) -> Fact | None:
        return next((f for f in self.facts if f.id == fid), None)


@dataclass
class Candidate:
    id: str
    instance_id: str
    parent_revision: str = ""
    selected_variables: dict = field(default_factory=dict)
    calculations: list[dict] = field(default_factory=list)
    produced_files: list[str] = field(default_factory=list)
    cost: Any = None
    constraints: list[str] = field(default_factory=list)
    payload: Any = None
    requirements: list[str] = field(default_factory=list)


@dataclass
class Finding:
    code: str
    severity: str
    check: str
    locator: str
    expected: str
    observed: str
    owner: str
    status: str = "unresolved"

    def as_dict(self) -> dict:
        return {
            "code": self.code, "severity": self.severity, "check": self.check,
            "locator": self.locator, "expected": self.expected,
            "observed": self.observed, "owner": self.owner, "status": self.status,
        }


@dataclass
class Receipt:
    intent: str
    target: str
    operation: str
    precondition: str
    key: str
    postcondition: str
    state: str = "planned"
    observation: str | None = None

    def as_dict(self) -> dict:
        return {
            "intent": self.intent, "target": self.target,
            "operation": self.operation, "precondition": self.precondition,
            "key": self.key, "postcondition": self.postcondition,
            "state": self.state, "observation": self.observation,
        }


@dataclass
class TaskContract:
    instruction: str
    workdir: str
    deliverables: list[dict] = field(default_factory=list)  # {"path","media_type","template"?}
    output_paths: list[str] = field(default_factory=list)
    input_paths: list[str] = field(default_factory=list)
    media_types: list[str] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    allowed_edits: list[str] = field(default_factory=list)
    required_actions: list[dict] = field(default_factory=list)
    exclusions: list[str] = field(default_factory=list)
    limits: dict = field(default_factory=dict)
    roots: dict[str, str] = field(default_factory=dict)
    prohibited: list[str] = field(default_factory=list)
    capability: str | None = None
