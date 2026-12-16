"""Package/archive contracts and live workbook formula verification (M3/T10)."""

from __future__ import annotations

import csv
import io
import math
import os
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable

PLACEHOLDER_TOKENS = {"tbd", "tba", "to be determined", "to be advised", "nan",
                      "inf", "-inf", "+inf", "xxx", "<fill in>"}
DEFAULT_MAX_FILES = 2000
DEFAULT_MAX_BYTES = 256 << 20
DEFAULT_MAX_FILE_BYTES = 95 << 20


def validate_archive_name(name: str) -> str | None:
    if not isinstance(name, str) or not name:
        return "empty_name"
    if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return "absolute_or_backslash_path"
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "path_traversal_or_empty_component"
    if "\x00" in name:
        return "nul_in_name"
    return None


def build_archive(files: dict[str, bytes | str]) -> bytes:
    """Builds a deterministic zip with normalized timestamps; rejects unsafe names."""
    for name in files:
        err = validate_archive_name(name)
        if err:
            raise ValueError(f"invalid archive member {name!r}: {err}")
    if len({n.lower() for n in files}) != len(files):
        raise ValueError("case-colliding archive members")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            data = files[name]
            raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100644 << 16)
            z.writestr(info, raw)
    return buf.getvalue()


def validate_archive(data: bytes, *, required_files: Iterable[str] | None = None,
                     allowed_paths: Iterable[str] | None = None,
                     max_files: int = DEFAULT_MAX_FILES,
                     max_bytes: int = DEFAULT_MAX_BYTES,
                     max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> tuple[list[dict], dict[str, bytes]]:
    findings: list[dict] = []
    files: dict[str, bytes] = {}
    if len(data) > max_bytes:
        findings.append({"code": "TOTAL_BYTES", "detail": f"{len(data)} > {max_bytes}"})
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        return [{"code": "INVALID_ZIP", "detail": type(exc).__name__}], {}
    with z:
        infos = z.infolist()
        if len(infos) > max_files:
            findings.append({"code": "FILE_COUNT", "detail": f"{len(infos)} > {max_files}"})
        seen: set[str] = set()
        lower_seen: dict[str, str] = {}
        allowed = set(allowed_paths) if allowed_paths is not None else None
        total = 0
        for info in infos:
            name = info.filename
            err = validate_archive_name(name)
            if err:
                findings.append({"code": "BAD_NAME", "detail": f"{name}: {err}"})
                continue
            if name in seen:
                findings.append({"code": "DUPLICATE_ENTRY", "detail": name})
                continue
            seen.add(name)
            if name.lower() in lower_seen:
                findings.append({"code": "CASE_COLLISION", "detail": f"{name} vs {lower_seen[name.lower()]}"})
            lower_seen[name.lower()] = name
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                findings.append({"code": "SYMLINK", "detail": name})
                continue
            if info.is_dir():
                continue
            if allowed is not None and name not in allowed:
                findings.append({"code": "UNEXPECTED_FILE", "detail": name})
            if info.file_size > max_file_bytes:
                findings.append({"code": "FILE_TOO_LARGE", "detail": f"{name}: {info.file_size}"})
            total += info.file_size
            raw = z.read(info)
            files[name] = raw
        if total > max_bytes:
            findings.append({"code": "TOTAL_UNCOMPRESSED_BYTES", "detail": str(total)})
    for req in (required_files or []):
        if req not in files:
            findings.append({"code": "MISSING_FILE", "detail": req})
    return findings, files


def is_placeholder(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return True
    if isinstance(value, (int, float)):
        return False
    return str(value).strip().lower() in PLACEHOLDER_TOKENS


def validate_csv_bytes(data: bytes, *, required_headers: list[str],
                       numeric_columns: Iterable[str] = (),
                       unique_key: str | None = None,
                       closed_values: dict[str, set[str]] | None = None,
                       exact_headers: bool = False) -> tuple[list[dict], list[dict]]:
    findings: list[dict] = []
    try:
        text = data.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except Exception as exc:
        return [{"code": "CSV_PARSE", "detail": type(exc).__name__}], []
    if not rows:
        return [{"code": "EMPTY_CSV", "detail": "no rows"}], []
    header = rows[0]
    low = [h.strip().lower() for h in header]
    if exact_headers and header != required_headers:
        findings.append({"code": "HEADER_MISMATCH", "detail": str(header)})
    missing = [h for h in required_headers if h.lower() not in low]
    if missing:
        findings.append({"code": "MISSING_HEADER", "detail": ",".join(missing)})
    index = {h.strip().lower(): i for i, h in enumerate(header)}
    parsed: list[dict] = []
    seen_keys: set[str] = set()
    num_idx = [index[c.lower()] for c in numeric_columns if c.lower() in index]
    closed = {k.lower(): {str(v).lower() for v in vals} for k, vals in (closed_values or {}).items()}
    for rno, row in enumerate(rows[1:], 2):
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) != len(header):
            findings.append({"code": "ROW_ARITY", "detail": f"row {rno}"})
            continue
        rec = {header[i].strip(): row[i] for i in range(len(header))}
        parsed.append(rec)
        for i in num_idx:
            val = row[i].strip()
            if is_placeholder(val):
                findings.append({"code": "PLACEHOLDER", "detail": f"row {rno} col {header[i]}: {val}"})
                continue
            try:
                f = float(val)
                if not math.isfinite(f):
                    findings.append({"code": "NON_FINITE", "detail": f"row {rno} col {header[i]}"})
            except ValueError:
                findings.append({"code": "NOT_NUMERIC", "detail": f"row {rno} col {header[i]}: {val}"})
        if unique_key and unique_key.lower() in index:
            key = rec[header[index[unique_key.lower()]]]
            if key in seen_keys:
                findings.append({"code": "DUPLICATE_KEY", "detail": f"row {rno}: {key}"})
            seen_keys.add(key)
        for col, vocab in closed.items():
            if col in index:
                val = row[index[col]].strip().lower()
                if val not in vocab:
                    findings.append({"code": "CLOSED_VOCAB", "detail": f"row {rno} {header[index[col]]}: {row[index[col]]}"})
    return findings, parsed


# ---------------------------------------------------------------------------
# Minimal stdlib XLSX writer/reader + independent formula engine
# ---------------------------------------------------------------------------

_COL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)$")
_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _col_to_num(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _num_to_col(n: int) -> str:
    out = ""
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _split_ref(ref: str, default_sheet: str) -> tuple[str, str]:
    if "!" in ref:
        sheet, cell = ref.split("!", 1)
        sheet = sheet.strip("'")
    else:
        sheet, cell = default_sheet, ref
    return sheet, cell.replace("$", "").upper()


def _expand_range(a: str, b: str) -> list[str]:
    ma, mb = _COL_RE.match(a), _COL_RE.match(b)
    if not ma or not mb:
        return []
    c1, r1 = _col_to_num(ma.group(1)), int(ma.group(2))
    c2, r2 = _col_to_num(mb.group(1)), int(mb.group(2))
    out = []
    for c in range(min(c1, c2), max(c1, c2) + 1):
        name = _num_to_col(c)
        for r in range(min(r1, r2), max(r1, r2) + 1):
            out.append(f"{name}{r}")
    return out


def _xml_escape(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def write_workbook_with_formulas(path: str | Path, sheets: dict[str, list[list[Any]]], *,
                                 cached: dict[str, float] | None = None) -> None:
    """Writes a minimal valid XLSX with formulas as formulas (no external deps)."""
    cached = cached or {}
    sheet_xml = []
    for si, (title, rows) in enumerate(sheets.items(), 1):
        row_xml = []
        for rno, row in enumerate(rows, 1):
            cells = []
            for cno, value in enumerate(row, 1):
                if value is None or value == "":
                    continue
                ref = f"{_num_to_col(cno)}{rno}"
                if isinstance(value, str) and value.startswith("="):
                    formula = _xml_escape(value[1:])
                    v = cached.get(f"{title}!{ref}")
                    cached_part = f"<v>{_fmt_num(v)}</v>" if v is not None else ""
                    cells.append(f'<c r="{ref}"><f>{formula}</f>{cached_part}</c>')
                elif isinstance(value, bool):
                    cells.append(f'<c r="{ref}" t="b"><v>{1 if value else 0}</v></c>')
                elif isinstance(value, (int, float)):
                    cells.append(f'<c r="{ref}"><v>{_fmt_num(value)}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{_xml_escape(str(value))}</t></is></c>')
            row_xml.append(f'<row r="{rno}">' + "".join(cells) + "</row>")
        sheet_xml.append(
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{_NS}"><sheetData>' + "".join(row_xml) + "</sheetData></worksheet>")
    wb_sheets = "".join(
        f'<sheet name="{_xml_escape(title)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, title in enumerate(sheets, 1))
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{wb_sheets}</sheets></workbook>")
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        + "</Relationships>")
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>')
    types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1))
        + "</Types>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        for i, xml in enumerate(sheet_xml, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    atomic_write(path, buf.getvalue())


def _fmt_num(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    f = float(v)
    s = repr(f)
    return s[:-2] if s.endswith(".0") else s


def read_workbook_cells(path: str | Path) -> dict[str, dict[str, dict]]:
    """Reads sheet cells: coordinate -> {"formula": str|None, "value": Any, "cached": Any}."""
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(Path(path)) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        names = []
        for sh in wb.iter():
            if sh.tag.endswith("}sheet"):
                names.append(sh.get("name") or "Sheet")
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        out: dict[str, dict[str, dict]] = {}
        for i, name in enumerate(names, 1):
            root = ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml"))
            cells: dict[str, dict] = {}
            for c in root.iter():
                if not c.tag.endswith("}c"):
                    continue
                ref = (c.get("r") or "").upper()
                if not ref:
                    continue
                t = c.get("t")
                formula = None
                cached = None
                value = None
                for child in c:
                    if child.tag.endswith("}f"):
                        formula = "=" + (child.text or "")
                    elif child.tag.endswith("}v"):
                        raw = child.text or ""
                        if t == "s" and raw.isdigit() and int(raw) < len(shared):
                            value = shared[int(raw)]
                        elif t == "b":
                            value = raw == "1"
                        else:
                            try:
                                value = float(raw)
                            except ValueError:
                                value = raw
                        cached = value
                    elif child.tag.endswith("}is"):
                        value = "".join(x.text or "" for x in child.iter() if x.tag.endswith("}t"))
                if formula is not None:
                    cells[ref] = {"formula": formula, "value": None, "cached": cached}
                else:
                    cells[ref] = {"formula": None, "value": value, "cached": cached}
            out[name] = cells
    return out


def formula_dependencies(cells_by_sheet: dict[str, dict[str, dict]] | str | Path) -> dict[str, set[str]]:
    """Returns cell -> direct dependency cells ("Sheet!A1")."""
    sheets = read_workbook_cells(cells_by_sheet) if not isinstance(cells_by_sheet, dict) else cells_by_sheet
    deps: dict[str, set[str]] = {}
    for sheet, cells in sheets.items():
        for coord, info in cells.items():
            formula = info.get("formula")
            if not formula:
                continue
            expr = formula.lstrip("=")
            refs: set[str] = set()
            # ranges first (sheet-qualified or plain)
            for m in re.finditer(r"(?:'([^']+)'|([A-Za-z0-9_]+))?!?\$?([A-Za-z]{1,3})\$?([0-9]+):\$?([A-Za-z]{1,3})\$?([0-9]+)", expr):
                sh = m.group(1) or m.group(2) or sheet
                for r in _expand_range(m.group(3) + m.group(4), m.group(5) + m.group(6)):
                    refs.add(f"{sh}!{r}")
            for m in re.finditer(r"(?:'([^']+)'!)?\$?([A-Za-z]{1,3})\$?([0-9]+)", expr):
                sh = m.group(1) or sheet
                ref = f"{sh}!{m.group(2).upper()}{m.group(3)}"
                # skip pieces already handled as part of a range
                if any(ref in _expand_range(x.group(3) + x.group(4), x.group(5) + x.group(6))
                       for x in re.finditer(r"(?:'([^']+)'|([A-Za-z0-9_]+))?!?\$?([A-Za-z]{1,3})\$?([0-9]+):\$?([A-Za-z]{1,3})\$?([0-9]+)", expr)
                       if (x.group(1) or x.group(2) or sheet) == sh):
                    continue
                refs.add(ref)
            deps[f"{sheet}!{coord}"] = refs
    return deps


def dependents(deps: dict[str, set[str]], changed: str) -> set[str]:
    affected = {changed}
    out: set[str] = set()
    changed_any = True
    while changed_any:
        changed_any = False
        for cell, refs in deps.items():
            if cell not in out and refs & affected:
                out.add(cell)
                affected.add(cell)
                changed_any = True
    return out


class _FormulaParser:
    """Small arithmetic/formula evaluator (numbers, refs, ranges, SUM/ROUND/MIN/MAX/AVERAGE)."""

    TOKEN = re.compile(r"\s*(?:([0-9]+(?:\.[0-9]+)?)|'([^']+)'!([A-Za-z]+[0-9]+)|([A-Za-z_][A-Za-z0-9_]*)!([A-Za-z]+[0-9]+)|([A-Za-z]+[0-9]+):([A-Za-z]+[0-9]+)|([A-Za-z]+[0-9]+)|([A-Za-z_][A-Za-z0-9_]*)|([()+\-*/,]))")

    def __init__(self, expr: str, sheet: str, resolver):
        self.tokens = []
        pos = 0
        while pos < len(expr):
            m = self.TOKEN.match(expr, pos)
            if not m:
                raise ValueError(f"unsupported formula syntax at {expr[pos:pos+20]!r}")
            self.tokens.append(m)
            pos = m.end()
        self.i = 0
        self.sheet = sheet
        self.resolver = resolver

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def parse(self) -> float:
        val = self.expr()
        if self.peek() is not None:
            raise ValueError("trailing tokens")
        return val

    def expr(self):
        val = self.term()
        while self.peek() and self.peek().group(10) in ("+", "-"):
            op = self.take().group(10)
            rhs = self.term()
            val = val + rhs if op == "+" else val - rhs
        return val

    def term(self):
        val = self.unary()
        while self.peek() and self.peek().group(10) in ("*", "/"):
            op = self.take().group(10)
            rhs = self.unary()
            val = val * rhs if op == "*" else val / rhs
        return val

    def unary(self):
        t = self.peek()
        if t and t.group(10) in ("+", "-"):
            op = self.take().group(10)
            v = self.unary()
            return -v if op == "-" else v
        return self.atom()

    def atom(self):
        t = self.take()
        if not t:
            raise ValueError("unexpected end")
        g = t.groups()
        if g[0] is not None:
            return float(g[0])
        if g[1] is not None:
            return self.resolver(g[1], g[2])
        if g[3] is not None:
            return self.resolver(g[3], g[4])
        if g[5] is not None:
            vals = [self.resolver(self.sheet, c) for c in _expand_range(g[5], g[6])]
            return float(len(vals))
        if g[7] is not None:
            return self.resolver(self.sheet, g[7])
        if g[8] is not None:
            name = g[8].upper()
            if self.peek() and self.peek().group(10) == "(":
                self.take()
                args: list[float] = []
                while True:
                    t2 = self.peek()
                    if t2 and t2.group(6) is not None:
                        self.take()
                        args.extend(self.resolver(self.sheet, c) for c in _expand_range(t2.group(6), t2.group(7)))
                    else:
                        args.append(self.expr())
                    if self.peek() and self.peek().group(10) == ",":
                        self.take()
                        continue
                    break
                if not (self.peek() and self.peek().group(10) == ")"):
                    raise ValueError("missing )")
                self.take()
                if name == "SUM":
                    return float(sum(args))
                if name == "AVERAGE":
                    return float(sum(args) / len(args))
                if name == "MIN":
                    return float(min(args))
                if name == "MAX":
                    return float(max(args))
                if name == "ROUND":
                    return round(args[0], int(args[1]) if len(args) > 1 else 0)
                raise ValueError(f"unsupported function {name}")
            raise ValueError(f"unknown name {name}")
        if g[9] == "(":
            val = self.expr()
            if not (self.peek() and self.peek().group(10) == ")"):
                raise ValueError("missing )")
            self.take()
            return val
        raise ValueError("unexpected token")


def recalculate_workbook(path: str | Path, changes: dict[str, Any] | None = None,
                         sheet: str | None = None) -> dict[str, float]:
    """Independently evaluates formulas after applying input changes."""
    sheets = read_workbook_cells(path)
    values: dict[str, Any] = {}
    formulas: dict[str, str] = {}
    for sh, cells in sheets.items():
        for coord, info in cells.items():
            key = f"{sh}!{coord}"
            if info.get("formula"):
                formulas[key] = info["formula"].lstrip("=")
            elif info.get("value") is not None:
                values[key] = info["value"]
    if changes:
        default_sheet = sheet or next(iter(sheets), "Sheet1")
        for k, v in changes.items():
            key = k if "!" in k else f"{default_sheet}!{k}"
            values[key] = v
            formulas.pop(key, None)
    cache: dict[str, float] = {}

    def resolve(sh: str, coord: str, depth: int = 0) -> float:
        key = f"{sh}!{coord}"
        if key in cache:
            return cache[key]
        if depth > 64:
            raise ValueError("formula cycle")
        if key in formulas:
            parser = _FormulaParser(formulas[key], sh, lambda s, c: resolve(s, c, depth + 1))
            val = float(parser.parse())
            cache[key] = val
            return val
        v = values.get(key, 0)
        if isinstance(v, bool):
            return float(v)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                raise ValueError(f"non-numeric cell {key}: {v!r}") from None
        raise ValueError(f"missing cell {key}")

    out: dict[str, float] = {}
    for key in list(values) + list(formulas):
        if key in formulas:
            out[key] = resolve(*key.split("!", 1))
    for key, v in values.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = float(v)
    return out


def verify_live_formulas(path: str | Path, *, formula_cells: Iterable[str],
                         input_changes: dict[str, Any],
                         expected_outputs: dict[str, float],
                         tolerance: float = 1e-6) -> list[dict]:
    """Checks formulas exist, cached values are fresh, and recalc follows input changes."""
    findings: list[dict] = []
    sheets = read_workbook_cells(path)
    first = next(iter(sheets), "Sheet1")

    def get_cell(ref: str):
        sh, cell = ref.split("!", 1) if "!" in ref else (first, ref)
        return sh, cell, sheets.get(sh, {}).get(cell)

    for ref in formula_cells:
        _, _, info = get_cell(ref)
        if not info or not info.get("formula"):
            findings.append({"code": "NOT_FORMULA", "detail": ref})
    deps = formula_dependencies(sheets)
    for ref, expected in expected_outputs.items():
        _, _, info = get_cell(ref)
        cached = info.get("cached") if info else None
        if cached is not None and isinstance(cached, (int, float)) and abs(float(cached) - expected) > tolerance:
            findings.append({"code": "STALE_CACHE", "detail": f"{ref}={cached} expected {expected}"})
    try:
        recalc = recalculate_workbook(path, input_changes)
        for ref, expected in expected_outputs.items():
            sh, cell, _ = get_cell(ref)
            key = f"{sh}!{cell}"
            got = recalc.get(key)
            if got is None or abs(got - expected) > tolerance:
                findings.append({"code": "RECALC_MISMATCH", "detail": f"{ref}: got {got}, expected {expected}"})
        for changed in input_changes:
            key = changed if "!" in changed else f"{first}!{changed}"
            _ = dependents(deps, key)  # dependency map is available to caller/tests
    except Exception as exc:
        findings.append({"code": "RECALC_ERROR", "detail": f"{type(exc).__name__}: {exc}"})
    return findings


def atomic_write(path: str | Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".staged-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
