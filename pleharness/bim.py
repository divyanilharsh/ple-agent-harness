"""Drawing calibration, deterministic IFC4 STEP generation/reparse, clearances (M4/T15)."""

from __future__ import annotations

import hashlib
import math
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


class CalibrationError(ValueError):
    pass


@dataclass
class Transform:
    scale: float
    dx: float
    dy: float

    def apply(self, p: Iterable[float]) -> tuple[float, float]:
        x, y = p
        return (self.scale * x + self.dx, self.scale * y + self.dy)


def calibrate(local_points: list[tuple[float, float]],
              world_points: list[tuple[float, float]]) -> tuple[Transform, float]:
    """Least-squares uniform scale + translation (no rotation); returns (transform, rms)."""
    if len(local_points) != len(world_points) or len(local_points) < 2:
        raise CalibrationError("need >=2 paired points")
    n = len(local_points)
    lcx = sum(p[0] for p in local_points) / n
    lcy = sum(p[1] for p in local_points) / n
    wcx = sum(p[0] for p in world_points) / n
    wcy = sum(p[1] for p in world_points) / n
    num = sum((lx - lcx) * (wx - wcx) + (ly - lcy) * (wy - wcy)
              for (lx, ly), (wx, wy) in zip(local_points, world_points))
    den = sum((lx - lcx) ** 2 + (ly - lcy) ** 2 for lx, ly in local_points)
    if den <= 1e-12:
        raise CalibrationError("degenerate local points")
    scale = num / den
    if scale <= 0:
        raise CalibrationError("non-positive scale")
    dx = wcx - scale * lcx
    dy = wcy - scale * lcy
    t = Transform(scale, dx, dy)
    errs = [((t.scale * lx + t.dx - wx) ** 2 + (t.scale * ly + t.dy - wy) ** 2)
            for (lx, ly), (wx, wy) in zip(local_points, world_points)]
    return t, math.sqrt(sum(errs) / n)


def reconcile_points(local_points: list[tuple[float, float]],
                     world_points: list[tuple[float, float]],
                     tolerance: float = 1e-3) -> dict:
    t, rms = calibrate(local_points, world_points)
    residuals = [math.hypot(t.scale * lx + t.dx - wx, t.scale * ly + t.dy - wy)
                 for (lx, ly), (wx, wy) in zip(local_points, world_points)]
    return {"transform": t, "rms": rms, "max_residual": max(residuals),
            "ok": max(residuals) <= tolerance, "residuals": residuals}


# ---------------------------------------------------------------------------
# Minimal deterministic IFC4 STEP generation / parsing
# ---------------------------------------------------------------------------

def _guid(seed: str) -> str:
    return hashlib.md5(seed.encode()).hexdigest()[:22]


def _fmt(v: float) -> str:
    s = repr(float(v))
    return s if ("." in s or "e" in s or "E" in s) else s + "."


def generate_ifc4_building(spec: dict) -> str:
    bid = str(spec["id"])
    btype = str(spec.get("type", "building"))
    phase = int(spec.get("phase", 1))
    footprint = [(float(x), float(y)) for x, y in spec["footprint"]]
    if len(footprint) < 3:
        raise ValueError("footprint needs >=3 points")
    height = float(spec["height_m"])
    storeys = int(spec.get("storeys", 1))
    if height <= 0 or storeys < 1:
        raise ValueError("invalid height/storeys")
    area = abs(sum(footprint[i][0] * footprint[(i + 1) % len(footprint)][1]
                   - footprint[(i + 1) % len(footprint)][0] * footprint[i][1]
                   for i in range(len(footprint)))) / 2.0
    gfa = area * storeys
    lines = []
    def add(entity: str) -> int:
        lines.append(entity)
        return len(lines)

    proj = add(f"IFCPROJECT('{_guid(bid + ':proj')}',$,'{bid}_project',$,$,$,$,(#10),#5)")
    add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    add("IFCUNITASSIGNMENT((#3,#4,#2))")
    add("IFCCARTESIANPOINT((0.,0.,0.))")
    add("IFCDIRECTION((0.,0.,1.))")
    add("IFCDIRECTION((1.,0.,0.))")
    add("IFCAXIS2PLACEMENT3D(#6,#7,#8)")
    add("IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#9,$)")
    add("IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#10,$,.MODEL_VIEW.,$)")
    site = add(f"IFCSITE('{_guid(bid + ':site')}',$,'SITE',$,$,$,$,$,$,$,$,$,$,$)")
    add(f"IFCRELAGGREGATES('{_guid(bid + ':agg0')}',$,$,$,#{proj},(#{site}))")
    pts = ",".join(f"({_fmt(x)},{_fmt(y)})" for x, y in footprint + [footprint[0]])
    idx = ",".join(str(i) for i in range(1, len(footprint) + 2))
    plist = add(f"IFCCARTESIANPOINTLIST2D(({pts}))")
    curve = add(f"IFCINDEXEDPOLYCURVE(#{plist},(IFCLINEINDEX(({idx}))),$)")
    profile = add(f"IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#{curve})")
    p0 = add("IFCCARTESIANPOINT((0.,0.,0.))")
    d1 = add("IFCDIRECTION((0.,0.,1.))")
    d2 = add("IFCDIRECTION((1.,0.,0.))")
    ax = add(f"IFCAXIS2PLACEMENT3D(#{p0},#{d1},#{d2})")
    dz = add("IFCDIRECTION((0.,0.,1.))")
    solid = add(f"IFCEXTRUDEDAREASOLID(#{profile},#{ax},#{dz},{_fmt(height)})")
    shape = add(f"IFCSHAPEREPRESENTATION(#{11},'Body','SweptSolid',(#{solid}))")
    pds = add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{shape}))")
    building = add(f"IFCBUILDING('{_guid(bid + ':bldg')}',$,'{bid}',$,$,$,#{pds},$,$,$,$,$)")
    storey_ids = []
    step = height / storeys
    for k in range(storeys):
        sid = add(f"IFCBUILDINGSTOREY('{_guid(bid + f':st{k}')}',$,'{bid}_S{k+1}',$,$,$,$,$,$,{_fmt(k * step)})")
        storey_ids.append(sid)
    add(f"IFCRELAGGREGATES('{_guid(bid + ':agg1')}',$,$,$,#{building},({','.join('#' + str(s) for s in storey_ids)}))")
    add(f"IFCRELAGGREGATES('{_guid(bid + ':agg2')}',$,$,$,#{site},(#{building}))")
    pp1 = add(f"IFCPROPERTYSINGLEVALUE('LayoutId',$,IFCLABEL('{bid}'),$)")
    pp2 = add(f"IFCPROPERTYSINGLEVALUE('LayoutType',$,IFCLABEL('{btype}'),$)")
    pp3 = add(f"IFCPROPERTYSINGLEVALUE('Phase',$,IFCINTEGER({phase}),$)")
    pp4 = add(f"IFCPROPERTYSINGLEVALUE('GrossFloorAreaM2',$,IFCREAL({_fmt(gfa)}),$)")
    ps = add(f"IFCPROPERTYSET('{_guid(bid + ':pset')}',$,'DCD_Layout',$,(#{pp1},#{pp2},#{pp3},#{pp4}))")
    add(f"IFCRELDEFINESBYPROPERTIES('{_guid(bid + ':rel')}',$,$,$,(#{building}),#{ps})")
    header = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition[DesignTransferView]'),'2;1');\n"
              "FILE_NAME('/dev/null','2026-07-26T23:00:16+00:00',(''),(''),'ple-harness','ple-harness','Nobody');\n"
              "FILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n")
    body = "\n".join(f"#{i + 1}={line};" for i, line in enumerate(lines))
    return header + body + "\nENDSEC;\nEND-ISO-10303-21;\n"


def parse_ifc_model(text: str) -> dict:
    import re
    schema = "IFC4" if "FILE_SCHEMA(('IFC4'))" in text else "UNKNOWN"
    unit = "METRE" if "IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)" in text else "UNKNOWN"
    buildings = []
    for m in re.finditer(r"IFCBUILDING\('[^']*',\$,'([^']+)'", text):
        bid = m.group(1)
        # find pset linked to this building by searching DCD_Layout propsets with LayoutId == bid
        phase = None
        btype = None
        gfa = None
        for ps in re.finditer(r"IFCPROPERTYSET\('[^']*',\$,'DCD_Layout',\$", text):
            pass
        # simpler: all DCD_Layout propsets in this single-building model
        def prop(name: str):
            mm = re.search(rf"IFCPROPERTYSINGLEVALUE\('{name}',\$,IFC[A-Z]+\(([^)]*)\)", text)
            if not mm:
                return None
            raw = mm.group(1).strip().strip("'")
            return raw
        lid = prop("LayoutId")
        if lid != bid:
            continue
        btype = prop("LayoutType")
        ph = prop("Phase")
        phase = int(ph) if ph is not None else None
        gf = prop("GrossFloorAreaM2")
        gfa = float(gf) if gf is not None else None
        pline = next((l for l in text.splitlines() if "IFCCARTESIANPOINTLIST2D" in l), "")
        coords = re.findall(r"\(([-0-9.eE]+),([-0-9.eE]+)\)", pline)
        footprint = [[float(x), float(y)] for x, y in coords]
        if len(footprint) > 1 and footprint[0] == footprint[-1]:
            footprint = footprint[:-1]
        solid = re.search(r"IFCEXTRUDEDAREASOLID\([^,]+,[^,]+,[^,]+,([-0-9.eE]+)\)", text)
        height = float(solid.group(1)) if solid else None
        storeys = len(re.findall(r"IFCBUILDINGSTOREY\(", text))
        buildings.append({"id": bid, "type": btype, "phase": phase,
                          "footprint": footprint, "height_m": height,
                          "storeys": storeys, "gfa_m2": gfa})
    return {"schema": schema, "unit": unit, "buildings": buildings}


def verify_bim(text: str, expected: dict, *, tolerance: float = 1e-6) -> list[dict]:
    findings: list[dict] = []
    parsed = parse_ifc_model(text)
    if parsed["schema"] != "IFC4":
        findings.append({"code": "SCHEMA", "detail": parsed["schema"]})
    if parsed["unit"] != "METRE":
        findings.append({"code": "UNIT_SCALE", "detail": parsed["unit"]})
    if not parsed["buildings"]:
        findings.append({"code": "NO_BUILDING", "detail": "no building parsed"})
        return findings
    b = parsed["buildings"][0]
    if b["id"] != expected.get("id"):
        findings.append({"code": "ID_MISMATCH", "detail": f"{b['id']} != {expected.get('id')}"})
    if b["phase"] != expected.get("phase"):
        findings.append({"code": "PHASE_MISMATCH", "detail": f"{b['phase']} != {expected.get('phase')}"})
    if expected.get("height_m") is not None and (b["height_m"] is None or abs(b["height_m"] - expected["height_m"]) > tolerance):
        findings.append({"code": "HEIGHT_MISMATCH", "detail": f"{b['height_m']}"})
    if expected.get("storeys") is not None and b["storeys"] != expected["storeys"]:
        findings.append({"code": "STOREY_MISMATCH", "detail": f"{b['storeys']} != {expected['storeys']}"})
    if expected.get("footprint") is not None:
        exp = expected["footprint"]
        got = b["footprint"]
        if len(exp) != len(got) or any(abs(float(ex[0]) - g[0]) > tolerance or abs(float(ex[1]) - g[1]) > tolerance for ex, g in zip(exp, got)):
            findings.append({"code": "COORD_MISMATCH", "detail": f"{got}"})
    if expected.get("gfa_m2") is not None and (b["gfa_m2"] is None or abs(b["gfa_m2"] - expected["gfa_m2"]) > 1e-3 * max(1.0, expected["gfa_m2"])):
        findings.append({"code": "GFA_MISMATCH", "detail": f"{b['gfa_m2']}"})
    return findings


def _seg_dist(p, a, b) -> float:
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    den = dx * dx + dy * dy
    if den <= 1e-18:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / den))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _point_in_poly(p, poly) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xint = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < xint:
                inside = not inside
    return inside


def poly_distance(poly_a, poly_b) -> float:
    """Minimum boundary distance; 0 if intersecting/nested (hard clash)."""
    for p in poly_a:
        if _point_in_poly(p, poly_b):
            return 0.0
    for p in poly_b:
        if _point_in_poly(p, poly_a):
            return 0.0
    best = float("inf")
    for i in range(len(poly_a)):
        a1, a2 = poly_a[i], poly_a[(i + 1) % len(poly_a)]
        for j in range(len(poly_b)):
            b1, b2 = poly_b[j], poly_b[(j + 1) % len(poly_b)]
            # segment intersection check
            def cross(o, u, v):
                return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])
            d1, d2 = cross(b1, b2, a1), cross(b1, b2, a2)
            d3, d4 = cross(a1, a2, b1), cross(a1, a2, b2)
            if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
                return 0.0
            best = min(best, _seg_dist(a1, b1, b2), _seg_dist(a2, b1, b2),
                       _seg_dist(b1, a1, a2), _seg_dist(b2, a1, a2))
    return best


def clearance_check(footprint: list[tuple[float, float]],
                    obstacles: list[list[tuple[float, float]]],
                    min_clearance: float = 0.0) -> dict:
    findings = []
    distances = []
    for i, obs in enumerate(obstacles):
        d = poly_distance(footprint, obs)
        distances.append(d)
        if d <= 1e-12:
            findings.append({"code": "HARD_CLASH", "detail": f"obstacle {i}"})
        elif d < min_clearance - 1e-9:
            findings.append({"code": "CLEARANCE_VIOLATION", "detail": f"obstacle {i}: {d:.3f} < {min_clearance}"})
    return {"ok": not findings, "findings": findings,
            "min_distance": min(distances) if distances else None}


def run_generator_deterministic(script_code: str, *, output_name: str = "model.ifc",
                                timeout_sec: float = 300.0) -> dict:
    """Runs a generator in two clean scratch dirs and compares normalized outputs."""
    outputs = []
    timings = []
    for _ in range(2):
        with tempfile.TemporaryDirectory() as td:
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": td, "TMPDIR": td}
            t0 = time.monotonic()
            proc = subprocess.run([sys.executable, "-I", "-c", script_code], cwd=td,
                                  env=env, capture_output=True, text=True, timeout=timeout_sec)
            elapsed = time.monotonic() - t0
            if proc.returncode != 0:
                raise RuntimeError(f"generator failed: {proc.stderr[:300]}")
            p = Path(td) / output_name
            if not p.is_file():
                raise RuntimeError(f"generator did not write {output_name}")
            outputs.append(p.read_bytes())
            timings.append(elapsed)
    return {"identical": outputs[0] == outputs[1],
            "bytes": outputs[0], "size": len(outputs[0]),
            "run_seconds": timings, "within_timeout": max(timings) <= timeout_sec}
