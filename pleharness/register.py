"""Requirement register and template-preserving memo rendering (M2/T08)."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from typing import Iterable
from xml.sax.saxutils import escape

from .contracts import Fact, Requirement
from .extractors import extract_document


class MissingEvidenceError(ValueError):
    def __init__(self, requirement_ids: list[str]):
        super().__init__("missing evidence for binding requirements: " + ", ".join(requirement_ids))
        self.requirement_ids = requirement_ids


class MemoClaimError(ValueError):
    pass


@dataclass
class RegisterRow:
    req_id: str
    document: str
    clause: str
    requirement: str
    value: str = ""
    unit: str = ""
    items_bound: str = ""


REGISTER_HEADER = ["req_id", "document", "clause", "requirement", "value", "unit", "items_bound"]


def evidence_coverage(requirements: Iterable[Requirement], facts: Iterable[Fact]) -> list[str]:
    """Returns IDs of binding requirements with no observed fact/evidence link."""
    fact_evidence = set()
    fact_ids = set()
    for f in facts:
        if f.status == "observed":
            fact_ids.add(f.id)
            fact_evidence.update(f.evidence_ids)
    uncovered = []
    implemented_checks = {"source", "supplier", "coverage", "total", "objective"}
    for r in requirements:
        if not r.binding:
            continue
        ok = bool(set(r.source_ids) & (fact_evidence | fact_ids))
        if not ok and r.check_id in implemented_checks:
            ok = True
        if not ok:
            uncovered.append(r.id)
    return uncovered


def build_register(requirements: Iterable[Requirement], *, document: str,
                   items_bound: str = "order") -> list[RegisterRow]:
    rows = []
    for r in requirements:
        if not r.binding:
            continue
        if not r.source_ids and r.check_id not in ("source", "supplier", "coverage", "total", "objective"):
            raise MissingEvidenceError([r.id])
        clause = ",".join(r.source_ids) if r.source_ids else f"check:{r.check_id}"
        rows.append(RegisterRow(
            req_id=r.id, document=document, clause=clause, requirement=r.text,
            value="" if r.threshold is None else str(r.threshold),
            unit="", items_bound=items_bound,
        ))
    return rows


def render_register_csv(rows: list[RegisterRow]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(REGISTER_HEADER)
    for row in rows:
        w.writerow([row.req_id, row.document, row.clause, row.requirement,
                    row.value, row.unit, row.items_bound])
    return buf.getvalue().encode("utf-8")


def render_register_markdown(rows: list[RegisterRow]) -> str:
    lines = ["| " + " | ".join(REGISTER_HEADER) + " |",
             "|" + "|".join(["---"] * len(REGISTER_HEADER)) + "|"]
    for r in rows:
        vals = [r.req_id, r.document, r.clause, r.requirement, r.value, r.unit, r.items_bound]
        lines.append("| " + " | ".join(str(v).replace("|", "\\|") for v in vals) + " |")
    return "\n".join(lines) + "\n"


def render_docx(sections: list[tuple[str, list[str]]], title: str = "") -> bytes:
    """Minimal valid WordprocessingML document with ordered headings/paragraphs."""
    def para(text: str, *, bold: bool = False, style: str | None = None) -> str:
        props = ""
        if style:
            props += f'<w:pStyle w:val="{style}"/>'
        if bold and not style:
            props += "<w:rPr><w:b/></w:rPr>"
        return (f"<w:p><w:pPr>{props}</w:pPr><w:r>{'<w:rPr><w:b/></w:rPr>' if bold and style else ''}"
                f"<w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>")

    body = []
    if title:
        body.append(para(title, bold=True, style="Title"))
    for heading, paragraphs in sections:
        body.append(para(heading, bold=True, style="Heading1"))
        for p in paragraphs:
            body.append(para(p))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(body) + "</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


def verify_rendered_memo(data: bytes, *, required_headings: list[str],
                         required_claims: list[str],
                         forbidden_claims: list[str] | None = None) -> list[dict]:
    """Reopens the docx and checks headings order, required claims, negations."""
    doc = extract_document("memo.docx", data)
    text = doc.text
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    findings: list[dict] = []
    pos = 0
    for heading in required_headings:
        try:
            idx = lines.index(heading, pos)
        except ValueError:
            findings.append({"code": "MISSING_HEADING", "detail": heading})
            continue
        pos = idx + 1
    low = text.lower()
    for claim in required_claims:
        if claim.lower() not in low:
            findings.append({"code": "MISSING_CLAIM", "detail": claim})
    for bad in forbidden_claims or []:
        if bad.lower() in low:
            findings.append({"code": "FORBIDDEN_CLAIM", "detail": bad})
    return findings


def render_verified_memo(sections: list[tuple[str, list[str]]], *,
                         requirements: Iterable[Requirement], facts: Iterable[Fact],
                         required_claims: list[str], forbidden_claims: list[str] | None = None,
                         title: str = "") -> bytes:
    """Rejects missing evidence/negated conclusions, renders docx, reopens it."""
    reqs = list(requirements)
    uncovered = evidence_coverage(reqs, facts)
    if uncovered:
        raise MissingEvidenceError(uncovered)
    data = render_docx(sections, title=title)
    headings = [h for h, _ in sections]
    findings = verify_rendered_memo(data, required_headings=headings,
                                    required_claims=required_claims,
                                    forbidden_claims=forbidden_claims)
    if findings:
        codes = {f["code"] for f in findings}
        if "FORBIDDEN_CLAIM" in codes:
            raise MemoClaimError("negated/forbidden conclusion present")
        raise MemoClaimError("rendered memo failed verification: " + str(findings[:2]))
    return data
