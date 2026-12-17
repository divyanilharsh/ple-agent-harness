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



_EXTENSIONS = r"(?:csv|json|md|xlsx|xls|docx|doc|pdf|zip|dxf|ifc|txt|py|pptx|png|eml)"
_DELIVERABLE_EXTS = {"csv", "json", "md", "xlsx", "xls", "docx", "doc", "pdf", "zip", "dxf", "ifc", "txt", "py", "pptx"}

_ABS_PATH_RE = re.compile(r"(?<![\w./-])(/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:" + _EXTENSIONS + r"))(?![\w])")
_REL_PATH_RE = re.compile(r"(?<![\w./-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:" + _EXTENSIONS + r"))(?![\w])")
_BARE_FILE_RE = re.compile(r"(?<![\w./-])([A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:" + _EXTENSIONS + r"))(?![\w])")
_OUTPUT_WORDS = (
    "write", "writes", "written", "save", "saved", "saving", "deliver", "deliverable",
    "output", "submit", "submission", "return your work", "return the", "produce",
    "hand back", "hand in", "package", "final file", "expected output", "put it",
    "store it", "as `", "named", "named `", "is `", "reviewed when you finish",
    "generates", "generate", "create", "creates", "emit", "report at", "saved as",
)
_INPUT_WORDS = (
    "read ", "inputs", "input", "given", "provided", "attached", "template",
    "under `input", "in `input", "review ", "against ", "source", "use the",
    "from `", "from the", "starting files", "in the input",
)


def _classify_context(prefix: str, path: str, instruction: str) -> str | None:
    """Returns 'output', 'input' or None for a candidate path."""
    lowp = path.lower()
    pre = prefix.lower()
    # direct structural signals
    if "/output/" in lowp or lowp.startswith("output/") or lowp in ("output/", "/output/"):
        return "output"
    if ("/input/" in lowp or "/templates/" in lowp or "/tests/" in lowp
            or lowp.startswith(("input/", "templates/", "docs/", "handover/"))):
        return "input"
    # nearest keyword wins
    best_out = max((pre.rfind(k) for k in _OUTPUT_WORDS), default=-1)
    best_in = max((pre.rfind(k) for k in _INPUT_WORDS), default=-1)
    if best_out > best_in and best_out >= 0:
        return "output"
    if best_in > best_out and best_in >= 0:
        return "input"
    # table/bullet listings of deliverable files in tasks that explicitly discuss outputs
    line_start = instruction.rfind("\n", 0, max(0, len(instruction) - 1))
    line = instruction.splitlines()
    # find candidate line via context not needed; conservative fallback:
    if best_out == -1 and best_in == -1:
        ext = PurePosixPath(lowp).suffix.lstrip(".")
        if ext in {"docx", "xlsx", "zip", "ifc", "dxf"} and ("output" in instruction.lower() or "deliverable" in instruction.lower()):
            return "output"
    return None


def extract_deliverables(instruction: str, workdir: str) -> list[dict]:
    """Extracts deterministic deliverable checks from task instruction text.

    Returns list of dicts: {path, kind: file|dir, media_type, basename, search_roots}.
    Bare filenames are kept searchable under the workspace root.
    """
    text = instruction or ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    found: dict[str, dict] = {}

    def add_path(raw: str, kind: str = "file") -> None:
        raw = raw.strip().strip("`\"'()[].,;:")
        if not raw:
            return
        if kind == "file":
            suffix = PurePosixPath(raw).suffix.lower()
            if suffix.lstrip(".") not in _DELIVERABLE_EXTS:
                return
        is_abs = raw.startswith("/")
        has_slash = "/" in raw
        if kind == "file" and not is_abs and not has_slash:
            key = "basename:" + raw
            found[key] = {"path": raw, "kind": "file", "basename": raw,
                          "media_type": media_type_for(raw), "relative": True, "bare": True}
            return
        norm = raw if is_abs else (f"{workdir.rstrip('/')}/{raw.lstrip('./')}" if workdir else raw)
        if norm not in found:
            found[norm] = {"path": norm, "kind": kind, "basename": PurePosixPath(norm).name,
                           "media_type": media_type_for(norm) if kind == "file" else "inode/directory",
                           "relative": not is_abs, "bare": False}

    # Scan each line for path candidates with local context inside the line + previous line.
    lines = text.splitlines()
    for li, line in enumerate(lines):
        ctx_base = ((lines[li - 1] if li > 0 else "") + "\n")
        matches: list[tuple[int, int, str, str]] = []
        for m in _ABS_PATH_RE.finditer(line):
            matches.append((m.start(), m.end(), m.group(1), "file"))
        for m in _REL_PATH_RE.finditer(line):
            # avoid re-matching tail of absolute path
            if m.start() > 0 and line[m.start() - 1] == "/":
                continue
            matches.append((m.start(), m.end(), m.group(1), "file"))
        for m in _BARE_FILE_RE.finditer(line):
            # skip if part of a longer path
            if m.start() > 0 and line[m.start() - 1] in "/._-":
                continue
            matches.append((m.start(), m.end(), m.group(1), "file"))
        # directory deliverables like output/ or specs/ mentioned as destinations
        for m in re.finditer(r"(?<![\w/.-])((?:[A-Za-z0-9_.-]+/)+)(?![\w/])", line):
            raw = m.group(1)
            if raw.lower() in ("output/", "specs/") or raw.rstrip("/").lower() == "output":
                matches.append((m.start(), m.end(), raw, "dir"))
        seen_spans = set()
        for start, end, raw, kind in sorted(matches, key=lambda x: x[0]):
            if (start, end) in seen_spans:
                continue
            seen_spans.add((start, end))
            suffix_l = PurePosixPath(raw).suffix.lower()
            if kind == "file" and not raw.lower().endswith(suffix_l):
                continue
            # context: 140 chars before and the line itself
            prefix = line[max(0, start - 140):start]
            if ctx_base.strip() and not prefix.strip():
                prefix = ctx_base + prefix
            if kind == "file" and suffix_l == ".md":
                # Markdown files are usually instructions/notes; require local write/save context.
                local = line[max(0, start - 70):start].lower()
                if raw.lower() in ("task.md", "instruction.md", "readme.md", "design_basis.md") and raw.lower() != "design_basis.md":
                    continue
                if not any(k in local for k in ("write", "save", "output", "deliver", "named", "as `", "as ", "hand back")):
                    if not raw.lower() == "design_basis.md":
                        continue
            cls = "output" if kind == "dir" else _classify_context(prefix, raw, line)
            if kind == "dir":
                # only explicit output-like destination dirs
                if raw.lower() in ("output/", "specs/"):
                    norm = f"{workdir.rstrip('/')}/{raw}" if workdir else raw
                    # `specs/` only counts when paired with a zip in an instruction; keep dir check soft
                    if raw.lower() == "output/":
                        add_path(norm, "dir")
                continue
            if cls == "output":
                add_path(raw, "file")

    items = list(found.values())
    # If explicit absolute deliverables exist, drop relative/bare duplicate guesses.
    abs_files = [d for d in items if d["kind"] == "file" and not d.get("relative") and not d.get("bare")]
    if abs_files:
        abs_names = {d["basename"].lower() for d in abs_files}
        items = abs_files + [d for d in items if d["kind"] == "dir"]
    # Deduplicate by basename when a more specific path exists.
    seen_base: set[tuple[str, str]] = set()
    deduped = []
    for d in items:
        key = (d["kind"], d["basename"].lower() if d["kind"] == "file" else d["path"])
        if key in seen_base:
            continue
        seen_base.add(key)
        deduped.append(d)
    items = deduped
    # Tasks whose required deliverable is a solution script may also mention generated
    # diagnostic outputs (model.ifc / reconciliation.json) that graders run the script to create.
    if any(d["kind"] == "file" and d["basename"].lower() == "solution.py" for d in items):
        items = [d for d in items if d["kind"] == "file" and d["basename"].lower() == "solution.py"]
    # Prefer explicit archive deliverable: drop files that are likely members inside that archive
    zips = [d for d in items if d["kind"] == "file" and d["media_type"] == "application/zip"]
    if zips:
        out = []
        znames = {d["basename"].lower() for d in zips}
        for d in zips:
            out.append(d)
        # keep any explicit docx/pdf/md outside zip only if absolute under /filesystem or /app/files and not typical zip member
        for d in items:
            if d in zips:
                continue
            if d["kind"] == "dir":
                continue
            if d["relative"] and d["media_type"] in ("text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                                     "application/dxf", "application/pdf", "text/markdown"):
                continue
            if d["basename"].lower() not in znames:
                # keep separate explicit file only when instruction clearly separately saves it
                if not d["bare"]:
                    out.append(d)
        items = out
    return items


def parse_task_contract(instruction: str, workdir: str, limits: dict | None = None,
                        root_handles: dict[str, str] | None = None) -> TaskContract:
    """Extracts a typed contract including deterministic deliverable checks."""
    text = instruction or ""
    output_paths: list[str] = []
    input_paths: list[str] = []
    deliverables = extract_deliverables(text, workdir)
    for d in deliverables:
        if d["kind"] == "file" and d["path"] not in output_paths:
            output_paths.append(d["path"])
    for m in _PATH_RE.finditer(text):
        p = m.group(1)
        if not p.startswith("/") and workdir:
            p = str(PurePosixPath(workdir) / p)
        if p in output_paths:
            continue
        prefix = text[max(0, m.start() - 70):m.start()].lower()
        is_output = any(k in prefix for k in (
            "write", "save", "saved as", "deliver", "output", "return your work",
            "put it", "store it", "submit"))
        is_input = any(k in prefix for k in (
            "read ", "from ", "input", "source", "review ", "open "))
        if is_output and not is_input:
            if p not in output_paths:
                output_paths.append(p)
        else:
            if p not in input_paths:
                input_paths.append(p)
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
