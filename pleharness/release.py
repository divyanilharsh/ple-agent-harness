"""Final entry/artifact validation and release checklist (M5/T19)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PER_DELIVERABLE_BYTES = 95 << 20
PER_TASK_BYTES = 256 << 20
PER_TASK_FILES = 2000
OVERALL_BYTES = 512 << 20
OVERALL_FILES = 10_000
REPO_LIMIT_BYTES = 1 << 30

_EXCLUDE_DIRS = {".git", "__pycache__", "plane", ".venv", "venv", "node_modules"}
_EXCLUDE_SUFFIXES = {".pyc", ".pyo"}

# Secret detectors constructed without embedding token literals in source.
_SECRET_PATTERNS = [
    re.compile("sk" + r"-[A-Za-z0-9]{20,}"),
    re.compile("hf" + r"_[A-Za-z0-9]{20,}"),
    re.compile("AIza" + r"[0-9A-Za-z_-]{30,}"),
    re.compile("BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY"),
    re.compile(r"(?i)(?:api[_-]?key|secret[_-]?key|password)\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}['\"]"),
]


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_harness_files(entry_dir: Path) -> list[Path]:
    out = []
    for p in sorted(entry_dir.rglob("*")):
        if any(part in _EXCLUDE_DIRS for part in p.parts):
            continue
        if p.is_dir() or p.suffix in _EXCLUDE_SUFFIXES:
            continue
        rel = p.relative_to(entry_dir)
        if rel.parts and rel.parts[0] == "artifacts":
            continue
        out.append(p)
    return out


def compute_harness_digest(entry_dir: Path) -> str:
    h = hashlib.sha256()
    for p in iter_harness_files(entry_dir):
        rel = str(p.relative_to(entry_dir)).replace("\\", "/")
        h.update(rel.encode() + b"\0")
        h.update(p.read_bytes() + b"\0")
    return h.hexdigest()


def scan_secrets(entry_dir: Path) -> list[dict]:
    findings = []
    for p in iter_harness_files(entry_dir):
        if p.suffix not in (".py", ".md", ".yaml", ".yml", ".txt", ".json", ".toml", ".cfg", ".ini"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat in _SECRET_PATTERNS:
            if pat.search(text):
                findings.append({"code": "SECRET", "file": str(p.relative_to(entry_dir))})
    return findings


def build_manifest(entry_dir: Path, artifacts_dir: Path | None = None) -> dict:
    """Writes/returns a manifest of harness hashes and artifact inventory."""
    entry_dir = Path(entry_dir)
    manifest = {
        "harness_digest": compute_harness_digest(entry_dir),
        "framework": "ple-harness-manifest-v1",
        "artifacts": None,
    }
    if artifacts_dir is not None and Path(artifacts_dir).is_dir():
        artifacts_dir = Path(artifacts_dir)
        tasks: dict[str, dict] = {}
        files_index: dict[str, dict] = {}
        for p in sorted(artifacts_dir.rglob("*")):
            if p.is_dir():
                continue
            rel = str(p.relative_to(artifacts_dir)).replace("\\", "/")
            info = {"size": p.stat().st_size, "sha256": _sha256_file(p)}
            files_index[rel] = info
        manifest["artifacts"] = {"files": files_index}
    return manifest


def write_manifest(entry_dir: Path, artifacts_dir: Path | None = None) -> Path:
    entry_dir = Path(entry_dir)
    manifest = build_manifest(entry_dir, artifacts_dir)
    target = entry_dir / "artifacts" / "manifest.json"
    if artifacts_dir is not None and Path(artifacts_dir) != entry_dir / "artifacts":
        target = Path(artifacts_dir) / "manifest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return target


@dataclass
class ReleaseReport:
    ready_to_submit: bool
    checks: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    live_checks_pending: list[str] = field(default_factory=list)
    manifest: dict | None = None

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            self.findings.append({"code": "CHECK_FAILED", "check": name, "detail": detail})


def validate_release(entry_dir: str | Path, *, artifacts_dir: str | Path | None = None,
                     require_artifacts: bool = True,
                     require_clean_git: bool = False) -> ReleaseReport:
    entry = Path(entry_dir)
    art = Path(artifacts_dir) if artifacts_dir is not None else entry / "artifacts"
    report = ReleaseReport(ready_to_submit=False)

    # Required files and submission.yaml rules
    required = ["submission.yaml", "serve.py", "requirements.txt"]
    missing = [r for r in required if not (entry / r).is_file()]
    report.add("files", not missing, "missing: " + ",".join(missing) if missing else "ok")

    sub_text = (entry / "submission.yaml").read_text(encoding="utf-8") if (entry / "submission.yaml").is_file() else ""
    model_ok = bool(re.search(r"^model_api:\s*google-cloud/[a-z0-9.-]+", sub_text, re.M))
    serve_ok = bool(re.search(r"^serve:.*serve\.py", sub_text, re.M))
    report.add("submission.yaml", model_ok and serve_ok,
               "model/serve declaration " + ("ok" if model_ok and serve_ok else "invalid"))

    # Pinned deps and forbidden packaged files
    req_lines = [l.strip() for l in (entry / "requirements.txt").read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.strip().startswith("#")] if (entry / "requirements.txt").is_file() else []
    pins_ok = bool(req_lines) and all("==" in l for l in req_lines)
    report.add("pins", pins_ok, "requirements pinned" if pins_ok else "unpinned requirements")

    forbidden = []
    for p in entry.rglob("*"):
        if any(part in _EXCLUDE_DIRS for part in p.parts):
            continue
        rel = str(p.relative_to(entry)).replace("\\", "/")
        if rel.startswith("plane/") or rel.endswith(".env") or p.is_symlink():
            forbidden.append(rel)
    report.add("isolation", not forbidden, ",".join(forbidden[:5]) or "ok")

    # Secrets
    sec = scan_secrets(entry)
    report.add("secrets", not sec, str(sec[:3]) if sec else "clean")

    # Repository size limit including .git
    total_repo = 0
    for p in entry.rglob("*"):
        if p.is_file() and not p.is_symlink():
            try:
                total_repo += p.stat().st_size
            except OSError:
                pass
    report.add("repo_size", total_repo <= REPO_LIMIT_BYTES,
               f"{total_repo} bytes <= {REPO_LIMIT_BYTES}" if total_repo <= REPO_LIMIT_BYTES
               else f"repo too large: {total_repo}")

    # Optional git cleanliness check
    if require_clean_git and (entry / ".git").exists():
        import subprocess
        try:
            out = subprocess.check_output(["git", "-C", str(entry), "status", "--porcelain"], text=True)
            report.add("git_clean", out.strip() == "", out.strip()[:200] or "clean")
        except Exception as exc:
            report.add("git_clean", False, type(exc).__name__)
    else:
        report.checks.append({"name": "git_clean", "pass": True, "detail": "not required"})

    # Artifacts validation
    manifest_path = art / "manifest.json"
    if require_artifacts:
        if not manifest_path.is_file():
            report.add("artifacts", False, "artifacts/manifest.json missing (incomplete release state)")
        else:
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as exc:
                manifest = None
                report.add("artifacts", False, f"manifest unreadable: {type(exc).__name__}")
            if manifest is not None:
                report.manifest = manifest
                current = compute_harness_digest(entry)
                fresh = manifest.get("harness_digest") == current
                report.add("artifacts_manifest", fresh,
                           "manifest matches harness" if fresh
                           else "stale manifest: harness changed after artifacts were made")
                files = ((manifest.get("artifacts") or {}).get("files")) or {}
                total_files = len(files)
                total_bytes = sum(int(v.get("size", 0)) for v in files.values())
                per_file_bad = [k for k, v in files.items() if int(v.get("size", 0)) > PER_DELIVERABLE_BYTES]
                limits_ok = (total_files <= OVERALL_FILES and total_bytes <= OVERALL_BYTES
                             and not per_file_bad)
                report.add("artifact_limits", limits_ok,
                           f"{total_files} files, {total_bytes} bytes" if limits_ok
                           else f"limits exceeded: files={total_files} bytes={total_bytes} bad={per_file_bad[:3]}")
                # verify hashes on disk when artifact files exist
                hash_bad = []
                if art.is_dir():
                    for rel, info in files.items():
                        fp = art / rel
                        if not fp.is_file() or _sha256_file(fp) != info.get("sha256"):
                            hash_bad.append(rel)
                report.add("artifact_hashes", not hash_bad,
                           "hashes match" if not hash_bad else f"mismatched: {hash_bad[:3]}")
    else:
        report.checks.append({"name": "artifacts", "pass": True, "detail": "not required"})

    # Live kit stages cannot run offline
    report.live_checks_pending = ["build", "model", "listen", "smoke", "cancel"]
    report.checks.append({"name": "live_kit_checks", "pass": True,
                          "detail": "pending live kit run: " + ",".join(report.live_checks_pending)})
    report.ready_to_submit = all(c["pass"] for c in report.checks)
    return report


def release_checklist() -> list[dict]:
    return [
        {"stage": "submission.yaml", "mode": "offline", "status": "automated"},
        {"stage": "files", "mode": "offline", "status": "automated"},
        {"stage": "secrets/isolation", "mode": "offline", "status": "automated"},
        {"stage": "artifacts", "mode": "offline", "status": "automated"},
        {"stage": "build", "mode": "kit/docker", "status": "requires_live_environment"},
        {"stage": "model", "mode": "kit/proxy", "status": "requires_live_environment"},
        {"stage": "listen", "mode": "kit", "status": "requires_live_environment"},
        {"stage": "smoke", "mode": "kit", "status": "requires_live_environment"},
        {"stage": "cancel", "mode": "kit --cancel-test", "status": "requires_live_environment"},
        {"stage": "official-dev-artifacts", "mode": "eval/run.py", "status": "requires_live_environment"},
    ]
