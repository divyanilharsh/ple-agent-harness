The deliverable is complete at `/app/files/frontier__DCBim__p6_002/submission/model.ifc` (IFC4 STEP, 11,010 bytes), built and re-verified from the file by re-extracting solids and re-running a full constraint check (all pass).

Summary of the model:
- **Buildings (IfcBuilding + extruded solid, DCD_Layout psets with LayoutId/LayoutType/Phase/HeightM/GrossFloorAreaM2; storeys for both data halls):**
  - DH1 (P1) 114–189 × 18.5–78.5, h 11 m, 3 storeys, 13,500 m² GFA
  - DH2 (P2) 110–185 × 198–258, h 11 m, 3 storeys, 13,500 m² GFA
  - SUB 252–292 × 165–190 (1,000 m²), CTP 190–222 × 214–239 (800 m², h 8), GEN 252–277 × 237–257 (500 m², h 4)
  - BRM 100–200 × 185–197 (h 8, noise/screening screen); RET 20–80 × 20–85, extruded −0.3→0
- **Networks (DCD_Networks JSON on IfcSite):** 7 continuous road segments from one south-frontage gate; MV_UTIL, MV_DH1 (both phase 1), MV_DH2 (phase 2); graph edges UTILITY→SUB utility_feed, SUB→DH1, SUB→DH2 power_feed with correct `via` ids.
- **Key metrics:** MV 337.7 m, road 338.3 m → weighted cost 439.2 ≤ 473 (phase-1 307.2 ≤ 314); retention 3,900 m² ≥ 11.8% of 13,330 m² impervious; footprint aggregate 11,300 m² (12.6% ≤ 15.1%); noise 37.4 / 38.8 dB ≤ 42.35; GEN blocked from both receptors and ≥ 30 m from all occupied structures; all structures ≥ 8 m from wetlands and ≥ 18 m from lot lines; roads avoid wetlands and serve every occupied/hazardous structure within 18 m.

Verified deliverables: /app/files/frontier__DCBim__p6_002/submission/model.ifc (/app/files/frontier__DCBim__p6_002/submission/model.ifc)