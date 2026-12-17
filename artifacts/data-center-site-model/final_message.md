**Deliverable:** `/app/files/frontier__DCBim__p6_002/submission/model.ifc` (IFC4 STEP text, 11.3 kB, 166 entities — 1 IfcProject, 1 IfcSite, 7 IfcBuilding with SweptSolid extrusions, 9 IfcBuildingStorey, DCD_Layout psets, DCD_Networks JSON pset on the site).

**Layout (m, local CRS)**
- DH1 (phase 1, data hall) 155–245 × 190–240, 90×50 = 4500 m², 2 storeys, h=9 (GFA 9000)
- DH2 (phase 2, data hall) 60–152 × 190–240, 92×50 = 4600 m², 2 storeys, h=9 (GFA 9200)
- SUB 252–302 × 170–190 (1000 m², h=5); CTP 200–240 × 242–262 (800 m², h=5); GEN 277–302 × 242–262 (500 m², h=3.5); BERM 255–285 × 205–215 (300 m², h=5) – blocks GEN view/LOS from R2; RET 20–111 × 20–40 (1820 m², extruded −0.3→0)
- Roads: entrance at (181,0) → corridor x=181 to y=186, branches west (DH1/DH2 split at phase boundary), east to SUB, and north-east loop to GEN/CTP (total 464.5 m, width 6 m)
- MV: mv1 (320,195)→SUB centroid (45.5 m, P1), mv2 SUB→DH1 (84.6 m, P1), mv3 SUB boundary→DH1 bypass→DH2 centroid (168.3 m, P2); graph: utility_feed, two power_feed, plus vehicle_access edges from GATE

**Key verification numbers (self-checked from the IFC text)**
- Weighted cost 437.7 ≤ 473; phase-1 weighted 244.3 ≤ 314
- Max noise 36.1 / 36.3 dB(A) ≤ 42.35 (9 dB margin); GEN screened from both receptors; GEN 28 m+ from all occupied structures (closest 32.1 m)
- 18 m setbacks, 8 m wetland buffers (min 12.6 m building, 9.3+ m road centreline), road network connected from sole south-frontage entrance, all occupied/hazard buildings within 18 m of road
- Retention 1820 m² ≥ 11.8% × (11400 + 464.5×6 = 14187) = 1674 m²; total footprint 11400 ≤ 15.1% of 89 600 m²
- MV drawn length 298.4 ≥ greatest straight-line served (174.5); no MV line enters a different-phase building footprint; all segments ≥ 0.5 m; joined within 2 m; connections within 5 m; entrance on frontage line

Verified deliverables: /app/files/frontier__DCBim__p6_002/submission/model.ifc (/app/files/frontier__DCBim__p6_002/submission/model.ifc)