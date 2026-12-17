The submission is complete and internally consistent. Final summary:

## Deliverable

**`/filesystem/final_batch4__structural_task6_seismic_diaphragm_shear__blind/output/submission.zip`** (48 kB, 5 files, no enclosing folder).

### Contents

| file | what it holds |
|---|---|
| `design_record.json` | SFRS = intermediate precast shear walls (R=4, Ω₀=2.5 → **2.0** for collectors via the flexible-diaphragm footnote), LRFD, ASCE/SEI 7-22 §12.10.1/12.10.2; S_DS=0.44, S_D1=0.24, Site D, RC III, SDC D, I_e=1.25, T=0.263 s, C_s=0.1375, W=2286.5 kip, V=314.4 kip; as-built piers for all 4 wall lines; 12 deck zones (P4/P3/P2); 20 collector lines (C2 chords+drags, C1 opening frames); wall-line connector/anchor selections; 12 conflicts resolved; per-case wall forces, unit shears, A_x, k_a, parapet transfer, anchor force, installed cost **$330,013**. |
| `diaphragm_plan.dxf` | E-W and N-S plan views on the 7 required layers (DIAPHRAGM_SHEAR, WALL_FORCE, CHORD, COLLECTOR, DECK_ZONE, GRID, TITLE) with w_px (947/1105 plf), per-zone design shears, F_x per wall line, chord/collector axial envelopes, zone patterns, revision block and a **LRFD** statement. |
| `seismic_calculations.xlsx` | `WEIGHTS`, `BASE_SHEAR`, `DIAPHRAGM_FORCES`, `WALL_FORCES`, `PARAPET_ANCHORAGE`, `CHORD_FORCES` — effective weight build-up (FEMA P-2192 §7.6.1 lever form, 1716 plf), C_s, vertical distribution, zone shears per case, 12-case wall-line forces with A_x, parapet transfer 300 plf, F_p = 1510 plf, connector/tie-down checks. |
| `constraint_register.xlsx` | 109 requirements (≈83 hard) with document, clause, value and items bound — from SDC-02 Rev 2, DAP-2 Rev 1, BDS-2026-DT Rev 6, RPC-CAT-2026 Rev 3, PROC-114 Rev 2, ERC-07, OBD-CDDC-B, RFI-041, CDDC-SV-2026-041, GEO-2026-071, A-101 Rev 3, S-201 Rev 2, PC-101/PC-301 Rev 2, PCS-014, ERL-2026-08, M-601 Rev 3, UFC 3-301-01 Table 3-1/Fig 3-1, 29 CFR 1926.704(a). |
| `design_basis.md` | LRFD; SFRS selection and cost argument; all document conflicts (RC III vs RC II, Site D vs C, as-built vs record openings, 12.10.1/12.10.2 not the precast exception, wind vs seismic, Building A); Stage A/B DAP-2 analysis incl. the VP-1 verification (k_seg = 1279.4 and 769.2 kip/in reproduced exactly); diaphragm and wall forces; parapet/anchorage; governing check per wall line; cost vs cap; rejected alternatives. |

### Key results
- **Design:** χ1 connector (RPC-24) 1 per joint, BA2 on the south wall / BA1 elsewhere, WA2 at 8 ft, JC1, deck P4/P3/P2 by zone, C2 chords & drag struts, C1 opening framing.
- **Envelope diaphragm shear ≤ 755 plf** (P4 852 plf), **wall-line forces** 131 kip max (N), **F_p = 1510 plf**, **design deflection 3.4 in < 4.0 in**; **cost $330,013 vs $395,000 cap** (16% under).

Verified deliverables: /filesystem/final_batch4__structural_task6_seismic_diaphragm_shear__blind/output/submission.zip (/filesystem/final_batch4__structural_task6_seismic_diaphragm_shear__blind/output/submission.zip)