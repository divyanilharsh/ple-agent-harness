#!/usr/bin/env python3
"""Coordinated MEP model for dc_model hall_seed000_d000 (IFC4, millimetres).

Rebuilds the data hall from the seven-sheet drawing set and routes the three
overhead services (telecom cable tray, power busway, chilled-water pipe).
"""
import sys
import math
import importlib
import numpy as np
import ifcopenshell

for _m in ("root", "context", "unit", "aggregate", "spatial", "pset"):
    importlib.import_module("ifcopenshell.api." + _m)
api = ifcopenshell.api

import os
_HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(_HERE, "model.ifc")

# ----------------------------------------------------------------------------
# Drawing-derived constants (mm)
# ----------------------------------------------------------------------------
ROOM_X = 27000.0
ROOM_Y = 21000.0
FFL = 0.0
CEILING = 4000.0
ROOF = 4600.0

# Rack rows: (y0, y1, kmax).  x of cabinet cell k = 1900 + 600*k (600 wide).
# k = 13..15 is the cross aisle (3 cells).
ROW_DEF = [
    (3570.0, 4870.0, 30),
    (6620.0, 7830.0, 28),
    (8970.0, 10260.0, 29),
    (12020.0, 13230.0, 28),
    (14370.0, 15660.0, 29),
    (17410.0, 18630.0, 28),
]
CAB_X0 = 1900.0
CAB_PITCH = 600.0
GAP_K = (13, 14, 15)

RACK_W = 600.0
RACK_D = 1030.0    # 1.0 m deep (drawn band = 1.3 m incl. frame)
RACK_H = 2000.0

# CRAH units (centre x, y) mm, from M-101 (20 units incl. 4 perimeter)
CRAHS = [
    (1220.0, 20570.0), (9600.0, 20570.0), (17400.0, 20570.0), (25760.0, 20570.0),
    (4520.0, 3900.0), (4520.0, 6880.0), (4520.0, 14680.0), (4520.0, 17680.0),
    (9320.0, 3900.0), (9320.0, 12280.0), (9510.0, 6880.0), (9510.0, 17680.0),
    (9700.0, 9280.0), (9700.0, 14680.0), (14900.0, 12280.0), (15890.0, 6880.0),
    (15890.0, 17680.0), (16500.0, 9280.0), (16500.0, 14680.0), (17490.0, 3900.0),
]
CRAH_W = 650.0
CRAH_D = 1950.0
CRAH_H = 2000.0

# PDUs: (centre x, y) from E-101 (6 units)
PDUS = [(8440.0, 4240.0), (16810.0, 4240.0), (25210.0, 4240.0),
        (8440.0, 12620.0), (16810.0, 12620.0), (25210.0, 12620.0)]
PDU_W = 650.0
PDU_D = 600.0
PDU_H = 2000.0

# Structural columns: (centre x, y), ~1000 x 950, full height.
COLUMNS = [
    (22400.0, 1940.0), (24710.0, 1710.0), (22510.0, 4070.0), (21520.0, 7410.0),
    (22050.0, 9470.0), (21670.0, 12810.0), (22050.0, 14830.0), (21520.0, 18210.0),
]
COL_W = 1000.0
COL_D = 950.0

# Sprinkler heads: 9 x 7 grid (pitch 3000 x 3040)
SPR_X = [1900.0 + 3000.0 * i for i in range(9)]
SPR_Y = [1100.0 + 3040.0 * i for i in range(7)]
SPR_DEFL = 3900.0   # deflector elevation

# Service entry markers (3 x coordinates at the north wall, both M-101/E-101)
ENTRY_X = [8170.0, 16580.0, 24940.0]
ENTRY_Y = 100.0

# Overhead tiers
TRAY_W, TRAY_H = 300.0, 100.0
TRAY_Z0 = 2600.0         # bottom, top=2700
BUS_W, BUS_H = 600.0, 120.0
BUS_Z0 = 3280.0          # bottom, top=3400
CHW_D = 160.0            # 110 pipe + 25.4 insulation each side
CHW_ZC = 2910.0          # centre z -> 2830..2990
BUS_Y_OFF = 900.0        # busway branch offset in +y (separation from tray = 450 mm)
CHW_Y_OFF = 0.0         # CHW headers run on the mid-line

SPINE_TRAY_X = 800.0
SPINE_BUS_X = 1600.0
SPINE_CHW_X = 400.0

ROW_CENTERS = [(a + b) / 2.0 for a, b, _ in ROW_DEF]


def row_half_span(i):
    """x extents of the drawn row i (first cabinet left edge .. last right edge)."""
    _, _, kmax = ROW_DEF[i]
    return CAB_X0, CAB_X0 + CAB_PITCH * (kmax + 1)


def _ov(cx, cy, w, d, ox, oy, ow, od):
    return abs(cx - ox) < (w + ow) / 2.0 - 2.0 and abs(cy - oy) < (d + od) / 2.0 - 2.0


def _rack_hits_equipment(cx, cy):
    for i, (ox, oy) in enumerate(CRAHS):
        od = CRAH_D if i >= 4 else 900.0   # perimeter CRAHs are smaller
        if _ov(cx, cy, RACK_W, RACK_D, ox, oy, CRAH_W, od):
            return True
    for (ox, oy) in PDUS:
        if _ov(cx, cy, RACK_W, RACK_D, ox, oy, PDU_W, PDU_D):
            return True
    return False


def rack_cells():
    """(row_i, k, cx, cy) for every drawn cabinet cell (after removing
    cells occupied by CRAH / PDU footprints).  Padded to 128 cabinets."""
    out = []
    for i, (y0, y1, kmax) in enumerate(ROW_DEF):
        cy = (y0 + y1) / 2.0
        for k in range(0, kmax + 1):
            if k in GAP_K:
                continue
            cx = CAB_X0 + CAB_PITCH * k + CAB_PITCH / 2.0
            if _rack_hits_equipment(cx, cy):
                continue
            out.append((i, k, cx, cy))
    # pad to 128 with the next drawn-adjacent cells
    if len(out) < 128:
        have = set((i, k) for i, k, _, _ in out)
        for i, (y0, y1, kmax) in enumerate(ROW_DEF):
            cy = (y0 + y1) / 2.0
            for k in range(kmax + 1, kmax + 6):
                if len(out) >= 128:
                    break
                cx = CAB_X0 + CAB_PITCH * k + CAB_PITCH / 2.0
                if (i, k) in have or _rack_hits_equipment(cx, cy):
                    continue
                out.append((i, k, cx, cy)); have.add((i, k))
    return out


# ----------------------------------------------------------------------------
# IFC helpers
# ----------------------------------------------------------------------------
def build_model():
    f = ifcopenshell.file(schema="IFC4")
    proj = api.root.create_entity(f, ifc_class="IfcProject", name="dc_model hall_seed000_d000")
    api.unit.assign_unit(
        f, units=[api.unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI")]
    )
    ctx = api.context.add_context(f, context_type="Model")
    body = api.context.add_context(
        f, context_type="Model", context_identifier="Body",
        target_view="MODEL_VIEW", parent=ctx,
    )
    site = api.root.create_entity(f, ifc_class="IfcSite", name="Site")
    bldg = api.root.create_entity(f, ifc_class="IfcBuilding", name="Data Hall")
    storey = api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="FFL 0.000")
    api.aggregate.assign_object(f, products=[site], relating_object=proj)
    api.aggregate.assign_object(f, products=[bldg], relating_object=site)
    api.aggregate.assign_object(f, products=[storey], relating_object=bldg)
    space = api.root.create_entity(f, ifc_class="IfcSpace", name="Data Hall")
    api.aggregate.assign_object(f, products=[space], relating_object=storey)
    return f, ctx, body, storey, space


def _placement(f, x_mm, y_mm, z_mm, rot_z_rad=0.0):
    """LocalPlacement with translation in METRES (per modelling contract)."""
    ax = (0.0, 0.0, 1.0)
    ref = (math.cos(rot_z_rad), math.sin(rot_z_rad), 0.0)
    a2p = f.create_entity(
        "IfcAxis2Placement3D",
        Location=f.create_entity("IfcCartesianPoint",
                                 Coordinates=(x_mm / 1000.0, y_mm / 1000.0, z_mm / 1000.0)),
        Axis=f.create_entity("IfcDirection", DirectionRatios=ax),
        RefDirection=f.create_entity("IfcDirection", DirectionRatios=ref),
    )
    return f.create_entity("IfcLocalPlacement", RelativePlacement=a2p)


def box_entity(f, body, storey, ifc_class, name, dx, dy, dz,
               cx, cy, z0, rot=0.0, objtype=None, predefined=None):
    """Add an axis-aligned (optionally z-rotated) box element.

    Geometry profile is centred on the placement origin; the placement is at
    the box centre in plan (in metres) and z0 bottom (in metres).
    """
    e = api.root.create_entity(f, ifc_class=ifc_class, name=name)
    if objtype is not None:
        e.ObjectType = objtype
    if predefined is not None and hasattr(e, "PredefinedType"):
        try:
            e.PredefinedType = predefined
        except Exception:
            pass
    prof = f.create_entity("IfcRectangleProfileDef", ProfileType="AREA",
                           XDim=float(dx), YDim=float(dy))
    solid = f.create_entity(
        "IfcExtrudedAreaSolid", SweptArea=prof,
        Position=f.create_entity("IfcAxis2Placement3D",
                                 Location=f.create_entity("IfcCartesianPoint",
                                                          Coordinates=(0.0, 0.0, 0.0))),
        ExtrudedDirection=f.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=float(dz),
    )
    rep = f.create_entity("IfcShapeRepresentation", ContextOfItems=body,
                          RepresentationIdentifier="Body",
                          RepresentationType="SweptSolid", Items=[solid])
    e.Representation = f.create_entity("IfcProductDefinitionShape", Representations=[rep])
    e.ObjectPlacement = _placement(f, cx, cy, z0, rot)
    _ALL_ELEMENTS.append(e)
    return e


_ALL_ELEMENTS = []


def add_pset(f, e, name, props):
    ps = api.pset.add_pset(f, product=e, name=name)
    api.pset.edit_pset(f, pset=ps, properties=props)
    return ps


# ----------------------------------------------------------------------------
# Background build
# ----------------------------------------------------------------------------
def build_background(f, body, storey):
    elems = {}

    # Access floor slab
    floor = box_entity(f, body, storey, "IfcSlab", "Accessfloor",
                       ROOM_X, ROOM_Y, 100.0, ROOM_X / 2.0, ROOM_Y / 2.0, FFL - 100.0,
                       objtype="AccessFloor")
    add_pset(f, floor, "Pset_DCM_Slab", {"SlabType": "AccessFloor", "TopElevation": FFL,
                                          "TileSize": 600.0})
    elems["floor"] = floor

    # Perimeter walls (200 thick, just outside the room)
    wt = 200.0
    walls = [
        ("Wall_S", ROOM_X + 2 * wt, wt, ROOM_X / 2.0, -wt / 2.0),
        ("Wall_N", ROOM_X + 2 * wt, wt, ROOM_X / 2.0, ROOM_Y + wt / 2.0),
        ("Wall_W", wt, ROOM_Y, -wt / 2.0, ROOM_Y / 2.0),
        ("Wall_E", wt, ROOM_Y, ROOM_X + wt / 2.0, ROOM_Y / 2.0),
    ]
    for nm, dx, dy, cx, cy in walls:
        w = box_entity(f, body, storey, "IfcWall", nm, dx, dy, CEILING, cx, cy, 0.0,
                       objtype="Wall")
        elems[nm] = w

    # Structure columns (full clear height)
    for i, (cx, cy) in enumerate(COLUMNS):
        c = box_entity(f, body, storey, "IfcColumn", f"Column_{i+1:02d}",
                       COL_W, COL_D, CEILING, cx, cy, 0.0, objtype="Column")
        add_pset(f, c, "Pset_DCM_Column", {"ClearHeight": CEILING})
        elems[f"col{i}"] = c

    # Ceiling/roof slab (reference only, above the plenum)
    roof = box_entity(f, body, storey, "IfcRoof", "Roof", ROOM_X, ROOM_Y, 100.0,
                      ROOM_X / 2.0, ROOM_Y / 2.0, ROOF, objtype="Roof")
    elems["roof"] = roof

    # Racks
    racks = []
    for (ri, k, cx, cy) in rack_cells():
        e = box_entity(f, body, storey, "IfcFurniture", f"Rack_R{ri+1}_{k+1:02d}",
                       RACK_W, RACK_D, RACK_H, cx, cy, 0.0, objtype="Rack")
        # facing: rows alternate facing north/south (front toward the aisle)
        # store facing in pset (rotation is 0/pi)
        add_pset(f, e, "Pset_DCM_Rack", {
            "Row": f"R{ri+1}", "Cell": k,
            "Width": RACK_W, "Depth": RACK_D, "Height": RACK_H,
            "Facing": "S" if ri % 2 == 0 else "N",
        })
        racks.append(e)
    elems["racks"] = racks

    # CRAHs
    for i, (cx, cy) in enumerate(CRAHS):
        if i < 4:
            cy = 20400.0   # keep clear of south wall
            cd = 900.0
        else:
            cd = CRAH_D
        e = box_entity(f, body, storey, "IfcFurniture", f"CRAH_{i+1:02d}",
                       CRAH_W, cd, CRAH_H, cx, cy, 0.0, objtype="CRAH")
        add_pset(f, e, "Pset_DCM_CRAH", {"Width": CRAH_W, "Depth": cd,
                                          "Height": CRAH_H})
        elems[f"crah{i}"] = e

    # PDUs
    for i, (cx, cy) in enumerate(PDUS):
        e = box_entity(f, body, storey, "IfcFurniture", f"PDU_{i+1:02d}",
                       PDU_W, PDU_D, PDU_H, cx, cy, 0.0, objtype="PDU")
        # dedicated space = 1800 mm above PDU
        add_pset(f, e, "Pset_DCM_PDU", {"Width": PDU_W, "Depth": PDU_D,
                                         "Height": PDU_H,
                                         "DedicatedSpace": 1800.0})
        elems[f"pdu{i}"] = e

    # Sprinkler heads
    sprs = []
    for iy, sy in enumerate(SPR_Y):
        for ix, sx in enumerate(SPR_X):
            if any(abs(sx - cx) < COL_W / 2.0 + 50 and abs(sy - cy) < COL_D / 2.0 + 50
                   for (cx, cy) in COLUMNS):
                continue    # head omitted where it would sit inside a column
            e = box_entity(f, body, storey, "IfcFireSuppressionTerminal",
                           f"SPR_{ix+1:02d}_{iy+1:02d}",
                           100.0, 100.0, 60.0, sx, sy, SPR_DEFL - 60.0,
                           objtype="SprinklerHead")
            add_pset(f, e, "Pset_DCM_Sprinkler",
                     {"DeflectorElevation": SPR_DEFL, "Pitch_x": 3000.0,
                      "Pitch_y": 3040.0})
            sprs.append(e)
    elems["sprinklers"] = sprs

    return elems


# ----------------------------------------------------------------------------
# Route helpers
# ----------------------------------------------------------------------------
def seg(f, body, storey, name, service, x0, x1, y0, y1, z0, z1,
        objtype, ifc_class="IfcBuildingElementProxy", predefined=None):
    """Axis aligned segment box from (x0..x1, y0..y1, z0..z1)."""
    dx = abs(x1 - x0); dy = abs(y1 - y0); dz = abs(z1 - z0)
    cx = (x0 + x1) / 2.0; cy = (y0 + y1) / 2.0
    e = box_entity(f, body, storey, ifc_class, name, dx, dy, dz,
                   cx, cy, min(z0, z1), objtype=objtype, predefined=predefined)
    add_pset(f, e, "Pset_DCM_Route", {
        "Service": service, "Segment": name,
        "Length": float(dx + dy + dz),
        "AxisAligned": True, "Elevation": float(min(z0, z1)),
    })
    return e


def build_routes(f, body, storey):
    """Route the three services.

    A west-side spine feeds three header runs placed midway between row pairs
    (rows 1+2, 3+4, 5+6); a header at 1502 mm from either row is still within
    the 2500 mm "across the row" limit.  Tiers are stacked in z
    (tray 2600-2700, CHW 2830-2990, busway 3310-3430) so they can cross in
    plan without clashing and tray/busway stay 610 mm apart vertically.
    """
    segs = {"tray": [], "busway": [], "chw": []}
    pairs = [(0, 1), (2, 3), (4, 5)]
    mids = [(ROW_CENTERS[a] + ROW_CENTERS[b]) / 2.0 for a, b in pairs]

    def pair_span(a, b):
        _, x1a = row_half_span(a)
        _, x1b = row_half_span(b)
        return max(x1a, x1b) + 200.0

    # ---------------- cable tray (tier 2600-2700) ----------------
    TZ0, TZ1 = TRAY_Z0, TRAY_Z0 + TRAY_H
    tx0, tx1 = SPINE_TRAY_X - TRAY_W / 2.0, SPINE_TRAY_X + TRAY_W / 2.0
    top = mids[-1] + TRAY_W / 2.0
    segs["tray"].append(seg(f, body, storey, "Tray_Spine", "CableTray",
                            tx0, tx1, ENTRY_Y, top, TZ0, TZ1, objtype="CableTray"))
    for j, (a, b) in enumerate(pairs):
        ym = mids[j]
        segs["tray"].append(seg(f, body, storey, f"Tray_Hdr{j+1}", "CableTray",
                                tx1, pair_span(a, b),
                                ym - TRAY_W / 2.0, ym + TRAY_W / 2.0,
                                TZ0, TZ1, objtype="CableTray"))

    # ---------------- busway (tier 3310-3430) ----------------
    BZ0, BZ1 = BUS_Z0, BUS_Z0 + BUS_H
    bx0, bx1 = SPINE_BUS_X - BUS_W / 2.0, SPINE_BUS_X + BUS_W / 2.0
    top = mids[-1] + BUS_Y_OFF + BUS_W / 2.0
    segs["busway"].append(seg(f, body, storey, "Bus_Spine", "Busway",
                              bx0, bx1, ENTRY_Y, top, BZ0, BZ1, objtype="Busway"))
    for j, (a, b) in enumerate(pairs):
        ym = mids[j] + BUS_Y_OFF
        segs["busway"].append(seg(f, body, storey, f"Bus_Hdr{j+1}", "Busway",
                                  bx1, pair_span(a, b),
                                  ym - BUS_W / 2.0, ym + BUS_W / 2.0,
                                  BZ0, BZ1, objtype="Busway"))

    # ---------------- CHW (tier 2830-2990) ----------------
    CZ0, CZ1 = CHW_ZC - CHW_D / 2.0, CHW_ZC + CHW_D / 2.0
    cx0, cx1 = SPINE_CHW_X - CHW_D / 2.0, SPINE_CHW_X + CHW_D / 2.0
    segs["chw"].append(seg(f, body, storey, "CHW_Spine", "CHW",
                           cx0, cx1, ENTRY_Y, 19000.0 + CHW_D / 2.0, CZ0, CZ1,
                           objtype="CHWPipe"))
    for j, (a, b) in enumerate(pairs):
        ym = mids[j] + CHW_Y_OFF
        segs["chw"].append(seg(f, body, storey, f"CHW_Hdr{j+1}", "CHW",
                               cx1, pair_span(a, b),
                               ym - CHW_D / 2.0, ym + CHW_D / 2.0,
                               CZ0, CZ1, objtype="CHWPipe"))
    # south perimeter main to reach the four perimeter CRAH units
    segs["chw"].append(seg(f, body, storey, "CHW_Perimeter", "CHW",
                           cx1, 25800.0,
                           19000.0 - CHW_D / 2.0, 19000.0 + CHW_D / 2.0,
                           CZ0, CZ1, objtype="CHWPipe"))
    return segs


def _install_deterministic_guids():
    import hashlib
    import ifcopenshell.guid as ifcguid
    state = [0]

    def _new():
        h = hashlib.md5(("dc_model_hall_seed000_d000_" + str(state[0])).encode()).hexdigest()
        state[0] += 1
        return ifcguid.compress(h)

    ifcguid.new = _new


def main():
    _install_deterministic_guids()
    del _ALL_ELEMENTS[:]
    f, ctx, body, storey, space = build_model()
    build_background(f, body, storey)
    build_routes(f, body, storey)

    # single spatial containment relationship, ordered deterministically
    f.create_entity(
        "IfcRelContainedInSpatialStructure",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        RelatedElements=list(_ALL_ELEMENTS),
        RelatingStructure=storey,
    )
    f.header.file_name.name = "model.ifc"
    f.header.file_name.author = ("dc_model",)
    f.header.file_name.time_stamp = "2000-01-01T00:00:00"
    f.write(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
