I have a complete, valid submission on disk. Final state of deliverables:

**`/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip`** (5 files, built from the latest design in `/tmp/design7.json`):

1. **`lateral_schedule.xlsx`** — 9 worksheets with the template headings, all cells filled: `DeckZones` (12 zones, deck code, G′ used incl. the ×1.15 Z22 4-ft-span adjustment, ASD capacity = nominal/2.35, area, cost), `ChordSchedule` (12 lines), `Piers` (73 legs from the as-built IFC panels/openings: s0/s1, width, thickness, top elevation — 36 ft for the N108–N111 screen wall, k = 1/(h³/3EcI + 1.2h/GA), embeds, tiedown), `ShearWalls` (12×6 scenarios/lines, line load plf + reaction kips, magnitudes), `Diaphragm` (12×6×3 stations at 0.25/0.50/0.75), `Chords` (12×12), `Drift` (12×2 axes), `Convergence` (L1/L2/L3: 396/1584/6336 elements, L2→L3 W-line W01 reaction change 0.14 % ≪ 5 %), `Cost` (deck, chord, embeds, tie-downs → $234,975, under the $310,000 cap, 4 deck types ≤ 4).

2. **`diaphragm_plan.dxf`** — on the required 7 layers, TRANSVERSE (W01) and LONGITUDINAL (W03) plan views with element-centre unit shears, deck-zone boundaries, wall-line reactions, chord/collector lines, building grid and "ALL LOADS ARE ASD (0.6W)" annotation.

3. **`constraint_register.xlsx`** — 104 rows (≤3 clauses, ≤8 numbers per row), all clause references verified to exist in the cited corpus document and none citing superseded/other-building material.

4. **`calculations.pdf`** — 8½ × 11 portrait, sections per criteria 11.1: wind pressures, parapet cantilever transfer, diaphragm reactions, diaphragm shears, chord forces, shear wall loads, embed/tie-down design, acceptance limits, mesh convergence, design basis, cost.

5. **`design_basis.md`** — the design-values table (Kzt 1.19, Ke 0.8671, q_h 28.746 psf, screen wall 36.00 ft, as-built opening panel S14, ASD 0.6W, ω_d 2.35, DIAPH-MT 1.0, L2), the governing-scenario-by-wall-line table, and prose on every resolved conflict (115 mph/RC III vs 105 mph, Kzt, Ke, screen wall, S14 field-cut opening, notch/roof outline, Z43 area, Z22 span, torsional factor, deflection limit, GCpi, Hall B study).

DIAPH-MT was verified against VE-1 exactly (240 elements/273 nodes, 20.00 kip resultant, 10.00 kip reactions, 185.2 plf, 2.57 kip chord, 0.1669 in displacement). The design satisfies the 0.55 in drift limit, zone deck capacities, chord allowables and the 1.40 kip/ft panel base connection capacity.

Verified deliverables: /filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip (/filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip)