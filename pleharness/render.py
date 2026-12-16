"""Deterministic renderers from typed candidates to staged file bytes."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import PurePosixPath

from .contracts import Candidate, TaskContract

PURCHASING_HEADER = ["source", "supplier", "packs", "units", "cents"]


class RenderError(ValueError):
    pass


@dataclass
class StagedFile:
    path: str
    data: bytes
    media_type: str = "text/csv"

    def size(self) -> int:
        return len(self.data)


def render_purchasing_csv(candidate: Candidate) -> bytes:
    row = candidate.payload
    if not isinstance(row, list) or len(row) != 5:
        raise RenderError("candidate payload must be a 5-field order row")
    source, seller, packs, units, cents = row
    if not isinstance(source, str) or not isinstance(seller, str):
        raise RenderError("source/supplier must be strings")
    for value in (packs, units, cents):
        if type(value) is not int or value <= 0:
            raise RenderError("numeric order fields must be positive integers")
    buf = io.StringIO(newline="")
    csv.writer(buf, lineterminator="\n").writerows([PURCHASING_HEADER, row])
    return buf.getvalue().encode("utf-8")


def render_candidate(contract: TaskContract, candidate: Candidate) -> list[StagedFile]:
    """Renders the candidate for the contract's deliverable paths (staged bytes)."""
    csv_paths = [p for p in contract.output_paths
                 if PurePosixPath(p).suffix.lower() == ".csv"]
    if not csv_paths:
        raise RenderError("no CSV deliverable path in contract")
    if contract.capability not in (None, "min_cost_pack_purchasing"):
        raise RenderError(f"unsupported capability for rendering: {contract.capability}")
    payload = render_purchasing_csv(candidate)
    return [StagedFile(path=csv_paths[0], data=payload, media_type="text/csv")]


def staged_temp_path(final_path: str) -> str:
    """Sibling staging path outside collection naming (never the final path)."""
    final = PurePosixPath(final_path)
    return str(final.with_name(f".{final.name}.ple-staged.tmp"))
