"""Cross-file joins: drawing entities, workbook schedules, narrative claims (M3/T11)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


class UnitError(ValueError):
    pass


_UNIT_TABLE = {
    # dimension: unit -> factor to base
    "length": {"m": 1.0, "mm": 0.001, "ft": 0.3048, "in": 0.0254},
    "force": {"n": 1.0, "kn": 1000.0, "lb": 4.4482216152605, "kip": 4448.2216152605},
    "pressure": {"pa": 1.0, "kpa": 1000.0, "psf": 47.88025898033584, "psi": 6894.757293168361},
    "area": {"m2": 1.0, "mm2": 1e-6, "ft2": 0.09290304, "in2": 0.00064516},
    "volume": {"m3": 1.0, "ft3": 0.028316846592, "gal": 0.003785411784},
    "temperature": {"c": 1.0, "f": 5.0 / 9.0},  # offset handled separately
}


def unit_dimension(unit: str) -> str:
    u = (unit or "").strip().lower()
    for dim, table in _UNIT_TABLE.items():
        if u in table:
            return dim
    raise UnitError(f"unknown unit: {unit!r}")


def convert_unit(value: float, from_unit: str, to_unit: str) -> float:
    """Converts a quantity between compatible units; raises on dimension mismatch."""
    a, b = from_unit.strip().lower(), to_unit.strip().lower()
    if a == b:
        return float(value)
    da, db = unit_dimension(a), unit_dimension(b)
    if da != db:
        raise UnitError(f"incompatible units: {from_unit} ({da}) vs {to_unit} ({db})")
    if da == "temperature":
        # value is interpreted as an absolute temperature only if converting C/F offsets
        f = float(value)
        c = (f - 32.0) * 5.0 / 9.0 if a == "f" else f
        return c * 9.0 / 5.0 + 32.0 if b == "f" else c
    return float(value) * _UNIT_TABLE[da][a] / _UNIT_TABLE[da][b]


@dataclass
class Entity:
    tag: str
    layer: str
    unit: str = ""
    quantity: float | None = None  # numeric quantity for join


@dataclass
class JoinReport:
    findings: list[dict] = field(default_factory=list)
    matched: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings


def parse_dxf_text(text: str) -> list[Entity]:
    """Parses simple ASCII DXF TEXT/MTEXT entities: tag=text, layer, optional unit."""
    lines = text.splitlines()
    pairs: list[tuple[int, str]] = []
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i].strip())
        except ValueError:
            continue
        pairs.append((code, lines[i + 1].strip()))
    entities: list[Entity] = []
    current: dict | None = None
    for code, val in pairs:
        if code == 0:
            if current and current.get("type") in ("TEXT", "MTEXT"):
                txt = current.get("text", "")
                m = re.match(r"^([A-Za-z0-9_-]+)\s*[:=]?\s*(?:([0-9.]+)\s*([A-Za-z0-9/°]+))?$", txt)
                tag = m.group(1) if m else txt
                qty = float(m.group(2)) if m and m.group(2) else None
                unit = m.group(3) if m and m.group(3) else ""
                entities.append(Entity(tag=tag, layer=current.get("layer", "0"),
                                       unit=unit, quantity=qty))
            current = {"type": val}
        elif current is not None:
            if code == 8:
                current["layer"] = val
            elif code == 1:
                current["text"] = current.get("text", "") + val
    if current and current.get("type") in ("TEXT", "MTEXT"):
        txt = current.get("text", "")
        m = re.match(r"^([A-Za-z0-9_-]+)\s*[:=]?\s*(?:([0-9.]+)\s*([A-Za-z0-9/°]+))?$", txt)
        entities.append(Entity(tag=m.group(1) if m else txt, layer=current.get("layer", "0"),
                               unit=m.group(3) if m and m.group(3) else "",
                               quantity=float(m.group(2)) if m and m.group(2) else None))
    return entities


def check_joins(geometry: list[Entity], schedule: list[dict], narrative: str,
                *, expected_layers: dict[str, str] | None = None,
                tolerance: float = 1e-3) -> JoinReport:
    """Joins drawing tags/layers/units to schedule rows and narrative claims."""
    report = JoinReport()
    geo_by_id = {e.tag: e for e in geometry}
    sched_by_id = {str(r.get("id")): r for r in schedule}
    for tag in sorted(set(geo_by_id) - set(sched_by_id)):
        report.findings.append({"code": "MISSING_TAG", "detail": f"{tag} in drawing only"})
    for tag in sorted(set(sched_by_id) - set(geo_by_id)):
        report.findings.append({"code": "MISSING_TAG", "detail": f"{tag} in schedule only"})
    for tag in sorted(set(geo_by_id) & set(sched_by_id)):
        e, r = geo_by_id[tag], sched_by_id[tag]
        if expected_layers is not None:
            want = expected_layers.get(tag)
            if want is not None and e.layer != want:
                report.findings.append({"code": "LAYER_MISMATCH",
                                        "detail": f"{tag}: layer {e.layer!r} != {want!r}"})
        unit = r.get("unit", "")
        if e.unit and unit:
            try:
                if unit_dimension(e.unit) != unit_dimension(unit):
                    report.findings.append({"code": "UNIT_MISMATCH",
                                            "detail": f"{tag}: {e.unit} vs {unit}"})
            except UnitError as exc:
                report.findings.append({"code": "UNIT_MISMATCH", "detail": f"{tag}: {exc}"})
        qty_s = r.get("quantity")
        if qty_s is not None and e.quantity is not None:
            try:
                converted = convert_unit(e.quantity, e.unit or unit, unit) if (e.unit or unit) else e.quantity
            except UnitError:
                converted = e.quantity
            if abs(float(converted) - float(qty_s)) > tolerance:
                report.findings.append({"code": "QUANTITY_MISMATCH",
                                        "detail": f"{tag}: drawing {converted} vs schedule {qty_s}"})
        # narrative claim check: tag followed by number matches schedule quantity
        m = re.search(r"\b" + re.escape(tag) + r"\b[^\n]*?([-+]?[0-9]+(?:\.[0-9]+)?)", narrative or "")
        if qty_s is not None:
            if not m:
                report.findings.append({"code": "NARRATIVE_MISMATCH",
                                        "detail": f"{tag} missing from narrative"})
            elif abs(float(m.group(1)) - float(qty_s)) > tolerance:
                report.findings.append({"code": "NARRATIVE_MISMATCH",
                                        "detail": f"{tag}: narrative {m.group(1)} vs schedule {qty_s}"})
        report.matched.append(tag)
    return report
