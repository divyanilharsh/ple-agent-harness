"""Independent verification and atomic publication with readback."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from typing import Any

from .bridge import TaskBridge
from .contracts import ContractError, Finding, Instance, TaskContract, validate_verdict
from .render import PURCHASING_HEADER, StagedFile, staged_temp_path

_NUM_RE = re.compile(r"[1-9][0-9]{0,9}")
MAX_PURCHASING_BYTES = 2048
PURCHASING_CHECKS = ["size", "schema", "source", "supplier", "coverage", "total", "objective"]


@dataclass
class ReopenedFile:
    path: str
    data: bytes


class VerificationError(RuntimeError):
    pass


def _finding(code: str, check: str, locator: str, expected: str,
             observed: str, owner: str = "author") -> Finding:
    return Finding(code=code, severity="hard", check=check, locator=locator,
                   expected=expected, observed=observed, owner=owner, status="failed")


def verify_purchasing(instance: Instance, candidate_id: str,
                      files: list[ReopenedFile]) -> dict:
    """Independent verifier for the synthetic purchasing order CSV.

    Re-derives authority from the instance and enumerates all covering
    purchases up to demand; never calls the solver or trusts the author.
    """
    findings: list[Finding] = []
    checks_run = list(PURCHASING_CHECKS)
    locator = files[0].path if files else "output"
    if len(files) != 1:
        findings.append(_finding("MISSING_FILE", "schema", locator, "exactly 1 file", str(len(files))))
        verdict_obj = {
            "candidate": candidate_id, "instance": instance.id,
            "files": [f.path for f in files] or ["missing"], "checks_run": checks_run,
            "verdict": "fail", "findings": [f.as_dict() for f in findings],
        }
        validate_verdict(verdict_obj)
        return verdict_obj

    payload = files[0].data
    path = files[0].path
    if len(payload) > MAX_PURCHASING_BYTES:
        findings.append(_finding("SIZE", "size", path, f"<= {MAX_PURCHASING_BYTES} bytes",
                                 str(len(payload))))
    try:
        text = payload.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        findings.append(_finding("SCHEMA", "schema", path, "UTF-8 CSV", type(exc).__name__))
        rows = []
    if not findings:
        if len(rows) != 2 or rows[0] != PURCHASING_HEADER or len(rows[1]) != 5:
            findings.append(_finding("SCHEMA", "schema", path,
                                     "header + one 5-field row",
                                     f"{len(rows)} rows"))
        else:
            source, seller, *nums = rows[1]
            if not all(_NUM_RE.fullmatch(x) for x in nums):
                findings.append(_finding("INVALID_NUMBER", "schema", path,
                                         "positive integers", ",".join(nums)))
            else:
                packs, units, cost = map(int, nums)
                current = instance.data.get("source_record")
                demand = instance.data.get("demand")
                if source != current or type(demand) is not int:
                    findings.append(_finding("SOURCE_CONFLICT", "source", path,
                                             str(current), source))
                offered = {o["id"]: o for o in instance.data.get("suppliers", [])}
                if seller not in offered:
                    findings.append(_finding("SUPPLIER", "supplier", path,
                                             ",".join(sorted(offered)), seller))
                elif source == current and type(demand) is int:
                    offer = offered[seller]
                    if packs * offer["size"] != units or units < demand:
                        findings.append(_finding(
                            "COVERAGE", "coverage", path,
                            f"units={packs}*{offer['size']} >= {demand}",
                            f"packs={packs},units={units}"))
                    if packs * offer["cents"] != cost:
                        findings.append(_finding("TOTAL", "total", path,
                                                 str(packs * offer["cents"]), str(cost)))
                    optimum = min(
                        (count * o["cents"], o["id"])
                        for o in offered.values()
                        for count in range(1, demand + 1)
                        if count * o["size"] >= demand
                    )
                    if (cost, seller) != optimum:
                        findings.append(_finding(
                            "OBJECTIVE", "objective", path,
                            f"{optimum[0]} cents from {optimum[1]}",
                            f"{cost} cents from {seller}"))
    verdict_obj = {
        "candidate": candidate_id, "instance": instance.id, "files": [path],
        "checks_run": checks_run,
        "verdict": "pass" if not findings else "fail",
        "findings": [f.as_dict() for f in findings],
    }
    validate_verdict(verdict_obj)
    return verdict_obj


def verify_candidate(contract: TaskContract, instance: Instance, candidate_id: str,
                     files: list[ReopenedFile]) -> dict:
    if contract.capability == "min_cost_pack_purchasing":
        return verify_purchasing(instance, candidate_id, files)
    raise VerificationError(f"no verifier registered for capability {contract.capability!r}")


@dataclass
class PublishResult:
    ok: bool
    confirmed_paths: list[str]
    verdict: dict | None
    reason: str = ""
    preserved_previous: bool = False


async def publish_staged(bridge: TaskBridge, contract: TaskContract, instance: Instance,
                         staged_files: list[StagedFile], candidate_id: str) -> PublishResult:
    """Stages, verifies, atomically moves, and reads back deliverable files.

    A failed verification or interrupted transfer leaves the previous final
    file untouched (or restores it if final readback fails).
    """
    if not staged_files:
        return PublishResult(False, [], None, "no staged files")
    allowed = set(contract.output_paths)
    for sf in staged_files:
        if sf.path not in allowed:
            return PublishResult(False, [], None, f"path not declared in contract: {sf.path}")

    # 1. Verify staged bytes before touching destination.
    reopened = [ReopenedFile(sf.path, sf.data) for sf in staged_files]
    verdict = verify_candidate(contract, instance, candidate_id, reopened)
    if verdict["verdict"] != "pass":
        return PublishResult(False, [], verdict, "staged verification failed")

    # 2. Snapshot previous final files in memory (for restore on failure).
    previous: dict[str, bytes | None] = {}
    for sf in staged_files:
        try:
            previous[sf.path] = await bridge.read_bytes(sf.path)
        except Exception:
            previous[sf.path] = None

    temp_paths: dict[str, str] = {}
    try:
        # 3. Write each staged file to a hidden sibling and confirm digest.
        for sf in staged_files:
            tmp = staged_temp_path(sf.path)
            temp_paths[sf.path] = tmp
            await bridge.write_bytes(tmp, sf.data, append=False)
            if not await bridge.confirm_digest(tmp, sf.data):
                raise VerificationError("temp readback mismatch")
        # 4. Atomically move into place, then confirm final readback.
        for sf in staged_files:
            tmp = temp_paths[sf.path]
            await bridge.move(tmp, sf.path)
            back = await bridge.read_bytes(sf.path)
            if back != sf.data:
                raise VerificationError("final readback mismatch")
        # 5. Independently verify reopened final bytes.
        final_files = [ReopenedFile(sf.path, await bridge.read_bytes(sf.path))
                       for sf in staged_files]
        final_verdict = verify_candidate(contract, instance, candidate_id, final_files)
        if final_verdict["verdict"] != "pass":
            raise VerificationError("final verification failed")
        return PublishResult(True, [sf.path for sf in staged_files], final_verdict)
    except Exception as exc:  # rollback/preserve previous confirmed output
        for sf in staged_files:
            tmp = temp_paths.get(sf.path)
            if tmp:
                try:
                    await bridge.remove(tmp)
                except Exception:
                    pass
            prev = previous.get(sf.path)
            try:
                if prev is not None:
                    await bridge.write_bytes(sf.path, prev, append=False)
                else:
                    await bridge.remove(sf.path)
            except Exception:
                pass
        return PublishResult(False, [], None, f"publish failed: {type(exc).__name__}",
                             preserved_previous=any(v is not None for v in previous.values()))
