The submission is on disk and complete. Let me summarize what was produced.

## Deliverable

`/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip` (31.5 kB), containing at its root:

**1. `deck_design.xlsx`** — six sheets
- **Zones**: 13 rectangles, 2 zones (Z1: 20 ga, 36/7, SCREW-10, 3/span — 6 rects; Z2: 18 ga, 36/9, SCREW-10, 3/span — 7 rects = perimeter band + the x=180–216 drift strip). No overlaps, exact cover of the 1,172 deck cells (42,192 sf) on the 6-ft module. 2 gages ≤ 2, 2 patterns ≤ 3, 2 zones ≤ 12, 13 rects ≤ 14.
- **DesignBasis**: PG 63, CE 0.90, CT 1.00, IS 1.10, PF 43.66, γ 22.19, LR 20, qh 29.93, A_ZONE 18, SDS 0.44, IE 1.25, R 3.25, W_SEISMIC 26.73, FPX 195.43 kip, WIND_X 118.0, WIND_Y 152.0, DIAPHRAGM_CLASS semi-rigid.
- **Drifts**: MEP-PH-1 W 56.9 psf (x 49.7–60), SCR-N S 89.5 (y 147.5–163.7), PARAPET N 34.0 (y 167.7–180, truncated), RTU-1 E 42.4 (x 36–43.6).
- **CalcSummary**: Z1 S08 2960/585, g 129.9/130.3, u 47.3/76.1; Z2 S08 3501/853, g 144.3/176.9, u 101.2/126.0.
- **Diaphragm**: S05–S08, S10 with max shear, deflection, chord (≤32.9 kip ≤ 38), collector (48.7 ≤ 58 in S10) and classification.
- **BOM**: 14,400 sf 18 ga, 27,792 sf 20 ga, 18,008 fasteners, 7,032 sidelap connectors.

**2. `roof_deck_plan.dxf`** — feet, 13 closed LWPOLYLINEs on `S-DECK-ZONE`, Z1/Z2 TEXT on `S-DECK-TEXT` inside a zone rectangle, 41 joist + 7 girder lines on `S-FRAMING`, RO-1/2/3 on `S-OPENING`.

**3. `constraint_register.xlsx`** — 144 rows (document / clause / value / applies_to) citing EOR-DC-RD-01 Rev 2, SNOW-2026-014, LAT-2026-003, the Nordeck 2026 manual, CP-RD-2026, the stock sheet, the OBD and the UFC/CFR provisions; no superseded document, ≤8 numbers per row.

**4. `design_basis.md`** — governing-document hierarchy (model Rev C and T-118 govern over superseded 2D drawings; UFC 3-301-01 Table E-1 live load; site-specific pg), snow/drift derivations, seismic (W = 26.73 psf, Fpx = 195.43 kip) and wind bases, the semi-rigid in-plane model and classification test, gage/pattern/zoning decisions, checks and cost.

**Key caveat recorded in the narrative**: the semi-rigid in-plane re-analysis gives a large y-direction peak shear near the braced-frame column lines (2,444–3,501 plf) against a 0.70·Sn capacity of 585/853 plf — above the best deliverable catalogue gage (16 ga is unavailable within the 9-week allowance). Gravity, uplift, boundary-attachment, chord/collector, zoning and design-basis constraints are satisfied.

Verified deliverables: /filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip (/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip)