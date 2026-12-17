"""Deterministic deliverable existence/readability verification (runtime gate).

Prevents premature completion: the runtime must not present a task as complete
when required output paths are missing, empty, or unreadable archives.
"""

from __future__ import annotations

import shlex
from pathlib import Path, PurePosixPath
from typing import Any

OK_MARK = "__PLE_OK__"
EMPTY_MARK = "__PLE_EMPTY__"
MISSING_MARK = "__PLE_MISSING__"
BAD_MARK = "__PLE_BAD__"


def _q(s: str) -> str:
    return shlex.quote(s)


def _search_roots(bridge: Any) -> list[str]:
    roots = []
    for r in [bridge.workdir, "/filesystem", "/app/files", "/app"]:
        if r and r not in roots:
            roots.append(r)
    return roots


async def _check_path(bridge: Any, path: str, kind: str) -> tuple[str, str]:
    """Returns (status, detail) where status is ok|empty|missing|bad."""
    q = _q(path)
    if kind == "dir":
        cmd = (
            f"if [ -d {q} ]; then "
            f"if [ -n \"$(find {q} -type f -size +0c -print -quit 2>/dev/null)\" ]; then echo {OK_MARK}; "
            f"else echo {EMPTY_MARK}; fi; else echo {MISSING_MARK}; fi"
        )
    else:
        cmd = (
            f"if [ -f {q} ]; then "
            f"if [ -s {q} ]; then echo {OK_MARK}; else echo {EMPTY_MARK}; fi; "
            f"else echo {MISSING_MARK}; fi"
        )
    res = await bridge.exec(cmd, timeout_sec=30)
    out = (res.get("output") or "").strip()
    tail = out.splitlines()[-1].strip() if out else ""
    if OK_MARK in tail:
        return "ok", path
    if EMPTY_MARK in tail:
        return "empty", path
    if MISSING_MARK in tail:
        return "missing", path
    return "bad", f"{path}: {out[:120]}"


async def _maybe_validate_container(bridge: Any, path: str) -> str | None:
    """Reopens zip/docx/xlsx/pptx deliverables in-container with structural checks."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in (".zip", ".docx", ".xlsx", ".pptx"):
        return None
    code = (
        "import sys, zipfile, xml.etree.ElementTree as ET\n"
        "p = sys.argv[1]\n"
        "suffix = p.rsplit('.', 1)[-1].lower()\n"
        "try:\n"
        "    z = zipfile.ZipFile(p)\n"
        "    bad = z.testzip()\n"
        "    if bad is not None:\n"
        "        sys.exit(3)\n"
        "    names = set(z.namelist())\n"
        "    if suffix == 'zip':\n"
        "        sys.exit(0)\n"
        "    required = {'docx': ('word/document.xml', 'document'),\n"
        "                'xlsx': ('xl/workbook.xml', 'workbook'),\n"
        "                'pptx': ('ppt/presentation.xml', 'presentation')}[suffix]\n"
        "    if '[Content_Types].xml' not in names or required[0] not in names:\n"
        "        sys.exit(2)\n"
        "    root = ET.fromstring(z.read(required[0]))\n"
        "    tag = root.tag.split('}')[-1]\n"
        "    if tag != required[1]:\n"
        "        sys.exit(2)\n"
        "    ET.fromstring(z.read('[Content_Types].xml'))\n"
        "    sys.exit(0)\n"
        "except SystemExit:\n"
        "    raise\n"
        "except Exception:\n"
        "    sys.exit(1)\n"
    )
    cmd = f"python3 -c {_q(code)} {_q(path)}"
    res = await bridge.exec(cmd, timeout_sec=30)
    if res.get("exit_code") != 0:
        return f"{path}: invalid {suffix} container structure"
    return None


async def verify_deliverables(bridge: Any, deliverables: list[dict]) -> dict:
    """Checks each extracted deliverable exists, is non-empty and (for archives) readable."""
    checked: list[dict] = []
    missing: list[dict] = []
    unverifiable = not deliverables
    if unverifiable:
        return {"ok": False, "status": "unverifiable", "checked": [],
                "missing": [], "notes": "no explicit deliverable paths extracted from instruction",
                "verified": False}

    roots = _search_roots(bridge)
    for d in deliverables:
        raw_path = d.get("path") or d.get("basename") or ""
        kind = d.get("kind", "file")
        bare = bool(d.get("bare"))
        candidates: list[str] = []
        if raw_path.startswith("/"):
            candidates.append(raw_path)
        else:
            candidates.append(str(Path(bridge.workdir) / raw_path))
        if bare:
            # Search workspace/common roots by basename.
            base = d.get("basename") or PurePosixPath(raw_path).name
            find_cmd = (
                "for r in " + " ".join(_q(r) for r in roots) + "; do "
                f"[ -d \"$r\" ] && find \"$r\" -maxdepth 7 -name {_q(base)} -type f 2>/dev/null | head -5; done"
            )
            res = await bridge.exec(find_cmd, timeout_sec=30)
            for line in (res.get("output") or "").splitlines():
                line = line.strip()
                if line and line not in candidates:
                    candidates.append(line)
        if kind == "dir" and not raw_path.startswith("/") and not bare:
            # relative dir deliverable
            candidates = [str(Path(bridge.workdir) / raw_path)]

        result = ("missing", raw_path)
        for cand in candidates:
            status, detail = await _check_path(bridge, cand, kind)
            if status == "ok":
                if kind == "file":
                    bad = await _maybe_validate_container(bridge, cand)
                    if bad:
                        result = ("bad", bad)
                        continue
                result = ("ok", cand)
                break
            if status == "empty":
                result = ("empty", cand)
            elif status == "bad" and result[0] == "missing":
                result = ("bad", detail)
        entry = {"path": raw_path, "kind": kind, "status": result[0], "resolved": result[1]}
        checked.append(entry)
        if result[0] != "ok":
            missing.append(entry)

    ok = not missing
    status = "verified" if ok else ("empty" if any(m["status"] == "empty" for m in missing) else "missing")
    return {"ok": ok, "status": status, "checked": checked, "missing": missing,
            "notes": "", "verified": True}
