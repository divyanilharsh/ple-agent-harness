The deliverable is in place. Let me summarize.

## Summary

**Deliverable:** `/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` — the seven-file turnover package (also left unzipped under `work/out/`).

### What's in it
| file | rows | content |
|---|---:|---|
| `flush_plan.csv` | 52 | 8 circuits × 6–7 stages (HYDRO where owed, INITIAL_FLUSH, CHEM_CLEAN, DRAIN_RINSE, PASSIVATE, HOLD, FINAL_FILL) with flow, governing segment, velocity, Re, required/available head, duration, volumes, passes, water source (cascade), discharge route/volume/pH/T, test pressure, protection, turnover method |
| `chemistry_plan.csv` | 40 | cleaner (CL‑100/CL‑210 volumetric), PD‑45 dispersant (5 ppm), PS‑330 polysilicate (passivation 40 ppm SiO₂, maintenance 80 ppm), TA‑90 azole (10 ppm where copper), whole-package counts |
| `acceptance_matrix.csv` | 101 | RINSE (cond ≤ 676.5 µS/cm, pH 7.5–7.9), PASSIVATION (≥40 ppm SiO₂, ≥10 ppm TTA), DISCHARGE (pH ≥6.0, T ≤104 °F, TSS/Cu/Zn), TURNOVER (≥80 ppm SiO₂, <10³ CFU/ml), HYDROSTATIC (127.5 psig, 120 min) |
| `schedule.csv` | 100 | activities with predecessors, start/finish h, skid, crew, water draw |
| `resources.json` | 6 keys | skid/crew assignment, water & discharge profiles, power check, chemical orders, cost breakdown |
| `constraint_register.csv` | 186 | every requirement applied with document + clause (no superseded documents cited as authority) |
| `MOP.md` | ~26 kB | design basis, governing constraint + margin per circuit, conflicts, defects, safety (1910.1200) |

### Key engineering results
- **Circuits** read from the Rev C P&IDs: C1 1041‑1044+PMP/BT; C2 2011‑2013+HX‑201A; C3 2021‑2023+HX‑201B; C4 4021‑4024+CDU‑301/CP‑311; C5 4031‑4034+CDU‑302/CP‑321; C6 4041‑4043+CP‑331; C7 5011‑5013+CL‑401; C8 6011‑6013+ST‑601.
- **Flushing flows** 1181 / 624 / 720 / 360 / 476 / 360 / 295 / 151 gpm (3.28 ft/s or 4.0 ft/s project minimum); C1, C2, C3 on FS‑1200‑A, C4–C8 on FS‑600‑A; all within curve and tie‑in kW.
- **Programme**: Polysilicate‑azole everywhere (Al‑wetted C6; galvanized C8 pH ≤8.5; nitrite programmes excluded by Cl+SO₄ 860 ppm; no Mo by local limit); passivation 40 ppm SiO₂ / 10 ppm TTA at pH 7.5–7.9, hold 14 days; turnover **RETAIN_AND_TOP_UP**.
- **Rinse**: n = 6 (η 0.62) / 8 (η 0.45); full cascade chain C1→C5→C3→C4→C8→C2→C6→C7; total draw 607 259 gal, effluent 522 750 gal; 496 284 gal to MH‑14 (≤ 500 000 cap), 26 466 gal hauled (Cu/Zn above local limits).
- **Hydrostatic**: C3, C5, C6, C7 retested (charts TR‑0414/16/17/18 not on file); C1, C2, C4, C8 accepted from CX‑02.
- **Cost**: skid $10 620 + crew $18 040 + water $4 813 + effluent $9 111 + chemicals $6 854 = **$49 438**; schedule finishes hour 638 (TM‑4 = 1128).
- **Governing constraint** (stated for every circuit) — the rinse endpoint, margin 0.0107–0.0359 in conductivity (0.0000 in displacements).

Verified deliverables: /filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip (/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip)