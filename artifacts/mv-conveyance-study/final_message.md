The deliverable is in place: `/filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/submission.zip` (zip root: `conveyance_study.xlsx` + `conveyance_study_report.md`).

**What's in it**

- **`conveyance_study.xlsx`** – all 11 template sheets with the template headers: Items (7), Segments (46), Structures (20 – manholes, C06 poles/riser poles, C05 pull box), Pulls (21), Alternatives (34 rows = 5 types × 6 site items + 4 types for C05), Takeoff (1,264 priced lines), LaborRates (9 classes, loaded-rate formula), EquipmentRates (6 EP fuel-adjusted + 4 rentals), Markups (9 parameters), Register (85 requirements), Findings (23 document defects).
- Live formulas: Alternatives F–J are `SUMIFS` to the Takeoff; K–U are the full roll-up from the Markups cells (DC → JOOH 9.5 % → HOOH 4.5 % → profit 7.9714 % → bond 1.2507 % → escalation 1.9388 % → contingency 5 % → SIOH 5.7 % → $/LF); LaborRates loaded rate = `base×(1+burden)+fringe`.
- **`conveyance_study_report.md`** – per-item recommendation and tables of labour hours, rates and $/LF for every type evaluated, route/segment/design description, pulling table, findings and rates used.

**Key results**

| Item | Recommended | Cable / sets | Route ft | Total project $ | $/LF |
|---|---|---|---|---|---|
| C01 | CEDB | 500 kcmil ×2 | 828 | 263,101 | 318 |
| C02 | CEDB | 500 kcmil ×2 | 1,174 | 412,429 | 351 |
| C03 | CEDB | 500 kcmil ×1 | 490 | 132,525 | 270 |
| C04 | CEDB | 250 kcmil ×1 | 1,331 | 369,843 | 278 |
| C05 | RMC | 500 kcmil ×1 | 400 | 117,618 | 294 |
| C06 | OH (1/0 ACSR) | 250 kcmil ×1 | 1,799 | 108,284 | 60 |
| C07 | CEDB | 250 kcmil ×1 | 680 | 199,761 | 294 |

Admissibility: CEDB permitted (IEDS 4.2 / UFC 3-550-01 3-11.2.1); UEDB, DBC, HDD-as-entire-run excluded (IEDS 4.2 / 4.3); OH permitted only for C06 (IEDS 4.1, route outside the congested area) and it is the cheaper permitted option there; C05 RMC permitted (UFGS 26 20 00 3.1.6.7), EMT excluded by that clause, TRAY-LD by UFC 3-520-01 Table 3-1 Art. 328, TRAY-EN by the 14 in COR-1D / 16 in MR-2 ceiling space (A-501, IEDS 5.1).

Findings reported include: W-12 depth 72 in record vs 56 in SUE; T-208 missing from C-101 vs arborist survey; GEO Table 2 vs B-7/B-10 logs (Type C); E-001 F1 pickup 560 vs Rev D 640 A; TD-15AL-133 SWBP 1000 vs approved 600 lb/ft; Amd 0001 vs 0002 JOOH/midpoint; IEDS Rev 2 vs 3; Attachment J-3 Mod 2 vs current Mod 5 (electrician rate); transmittal date mismatches; the Government template's ACF 1.16 not applied per UFS 3-701-01 4-1.1.

Verified deliverables: /filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/submission.zip (/filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/submission.zip)