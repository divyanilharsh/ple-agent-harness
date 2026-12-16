"""Bounded mixed-file extractors and an in-memory retrieval index.

Stdlib fallbacks handle UTF-8 text/JSON/CSV/EML and minimal DOCX/XLSX XML.
Optional PDF/Office libraries are used only if already installed. Missing
pages or low-confidence extraction are recorded explicitly, never invented.
"""

from __future__ import annotations

import csv
import email
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import PurePosixPath


class ExtractionError(ValueError):
    pass


@dataclass
class ExtractedDocument:
    handle: str
    text: str
    media_type: str
    confidence: float = 1.0
    pages: int | None = None
    missing_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def _docx_text(data: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
    except Exception as exc:
        raise ExtractionError(f"invalid docx: {type(exc).__name__}")
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paras = []
    for p in root.findall(".//w:p", ns):
        texts = [t.text or "" for t in p.findall(".//w:t", ns)]
        if texts:
            paras.append("".join(texts))
    # comments/footnotes are returned too if present
    for extra in ("word/comments.xml", "word/footnotes.xml"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xroot = ET.fromstring(z.read(extra))
            extra_text = ["".join(t.text or "" for t in p.findall(".//w:t", ns))
                          for p in xroot.findall(".//w:p", ns)]
            if any(extra_text):
                paras.append("[%s] " % PurePosixPath(extra).stem + " | ".join(x for x in extra_text if x))
        except Exception:
            pass
    return "\n".join(paras), warnings


def _xlsx_text(data: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                sroot = ET.fromstring(z.read("xl/sharedStrings.xml"))
                for si in sroot:
                    shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
            sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheets:
                raise ExtractionError("xlsx has no worksheets")
            out = []
            for sheet in sheets:
                root = ET.fromstring(z.read(sheet))
                rows = []
                for row in root.iter():
                    if not row.tag.endswith("}row"):
                        continue
                    vals = []
                    for c in row:
                        if not c.tag.endswith("}c"):
                            continue
                        t = c.get("t")
                        v = next((x.text for x in c if x.tag.endswith("}v")), None)
                        if t == "s" and v is not None and v.isdigit():
                            vals.append(shared[int(v)] if int(v) < len(shared) else "")
                        elif t == "inlineStr":
                            vals.append("".join(x.text or "" for x in c.iter() if x.tag.endswith("}t")))
                        else:
                            vals.append(v or "")
                    if any(vals):
                        rows.append(",".join(vals))
                out.append(f"[{PurePosixPath(sheet).stem}] " + "\n".join(rows))
            return "\n".join(out), warnings
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"invalid xlsx: {type(exc).__name__}")


def _eml_text(data: bytes) -> str:
    msg = email.message_from_bytes(data)
    parts = [f"From: {msg.get('From','')}", f"To: {msg.get('To','')}",
             f"Subject: {msg.get('Subject','')}", f"Date: {msg.get('Date','')}"]
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True) or b""
                parts.append(_decode_text(payload))
    else:
        payload = msg.get_payload(decode=True) or b""
        parts.append(_decode_text(payload))
    return "\n".join(parts)


def _csv_text(data: bytes, max_rows: int = 2000) -> str:
    text = _decode_text(data)
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = []
    for i, row in enumerate(reader):
        if i >= max_rows:
            rows.append("[truncated]")
            break
        rows.append(",".join(row))
    return "\n".join(rows)


def extract_document(handle: str, data: bytes) -> ExtractedDocument:
    suffix = PurePosixPath(handle).suffix.lower()
    if suffix == ".pdf":
        # Reject obvious non-PDF payloads before handing them to native parsers.
        if not data.lstrip()[:5].startswith(b"%PDF"):
            return ExtractedDocument(handle, "", "application/pdf", confidence=0.0,
                                     warnings=["pdf_invalid_signature"])
        # Try optional PDF libraries; otherwise record low confidence rather than fabricate.
        try:
            import fitz  # type: ignore
            doc = fitz.open(stream=data, filetype="pdf")
            pages = [p.get_text() for p in doc]
            return ExtractedDocument(handle, "\n".join(pages), "application/pdf",
                                     confidence=0.95, pages=len(pages), missing_pages=[])
        except Exception:
            try:
                import pypdf  # type: ignore
                r = pypdf.PdfReader(io.BytesIO(data))
                pages = [(p.extract_text() or "") for p in r.pages]
                return ExtractedDocument(handle, "\n".join(pages), "application/pdf",
                                         confidence=0.9, pages=len(pages))
            except Exception:
                return ExtractedDocument(handle, "", "application/pdf", confidence=0.0,
                                         warnings=["pdf_extractor_unavailable_or_unreadable"])
    if suffix == ".docx":
        text, warns = _docx_text(data)
        return ExtractedDocument(handle, text, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                 confidence=0.95, warnings=warns)
    if suffix == ".xlsx":
        text, warns = _xlsx_text(data)
        return ExtractedDocument(handle, text, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                 confidence=0.95, warnings=warns)
    if suffix == ".eml":
        return ExtractedDocument(handle, _eml_text(data), "message/rfc822", confidence=0.95)
    if suffix == ".csv":
        return ExtractedDocument(handle, _csv_text(data), "text/csv", confidence=0.98)
    if suffix == ".json":
        obj = json.loads(_decode_text(data))
        return ExtractedDocument(handle, json.dumps(obj, indent=1), "application/json", confidence=1.0)
    if suffix in (".txt", ".md", ".yaml", ".yml", ".toml", ".ini"):
        return ExtractedDocument(handle, _decode_text(data), "text/plain", confidence=0.99)
    return ExtractedDocument(handle, "", "application/octet-stream", confidence=0.0,
                             warnings=["unsupported_binary"])


@dataclass
class IndexedSpan:
    id: str
    handle: str
    locator: str
    text: str
    project: str = ""
    status: str = "issued"
    revision: str = ""
    confidence: float = 1.0


class CorpusIndex:
    """Session-only in-memory index (never persisted across tasks)."""

    def __init__(self):
        self.docs: dict[str, ExtractedDocument] = {}
        self.spans: list[IndexedSpan] = []

    def add_document(self, handle: str, data: bytes, *, project: str = "",
                     status: str = "issued", revision: str = "") -> ExtractedDocument:
        doc = extract_document(handle, data)
        self.docs[handle] = doc
        lines = doc.text.splitlines() or [""]
        for i, line in enumerate(lines, 1):
            if line.strip():
                self.spans.append(IndexedSpan(
                    id=f"{handle}:L{i}", handle=handle, locator=f"line {i}",
                    text=line, project=project, status=status,
                    revision=revision, confidence=doc.confidence))
        return doc

    def search(self, query: str, *, scope: str = "", limit: int = 10,
               governing_only: bool = True) -> list[IndexedSpan]:
        terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if t]
        if not terms:
            return []
        hits = []
        for sp in self.spans:
            if scope and not sp.handle.startswith(scope):
                continue
            if governing_only and sp.status not in ("issued",):
                continue
            low = sp.text.lower()
            score = sum(low.count(t) for t in terms)
            if score:
                hits.append((score, sp.confidence, sp))
        hits.sort(key=lambda x: (-x[0], -x[1], x[2].id))
        return [h[2] for h in hits[:max(1, min(int(limit), 20))]]
