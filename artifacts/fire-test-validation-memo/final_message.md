I've completed the work. Final summary below.

---

## Summary

**Deliverable** (all under `/app/files/output/`):

1. **`CFDME-2025-041_validation_memo_section7_revA_20251010.docx`** — the Section 7 validation memo (Word, rev A, 10/10/2025, 13 numbered sections, 6 tables, page footer with stamp line "CFD thermal analysis only. Fire-resistance rating certified separately by others.")
2. `CFDME-2025-041_validation_memo_section7_revA_20251010.txt` — plain-text mirror
3. `README.md` — index of the deliverables

**Key results in the memo**

- **Not validated.** S = 131 min, D = 118 min, **E = +13 min**, u_val = ±9 min (√(4²+6²+5²) = 8.77 min), criterion |E| ≤ 10% of D = **11.8 min**; |E| = 13 min > 11.8 min **and** > 8.77 min → resolved model error. Largest S that would have cleared the criterion: **129.8 min** (lower limit 106.2 min).
- **Governing criterion:** single-point 181 °C rise — 118 min in the test (TC-6), **131 min** in the run; average criterion 163 min (test) vs **176 min** (run). Section 7 stub's S = 131 min stands; any "validation" implication does not.
- **Assembly conformance:** the run is OAS-WUI-01_revC — matches the certified §1.2 geometry parameter-for-parameter (mesh log, case-setup archive, three-grid study, results header, drawing OAS-WA-305mm-DW); revD (parapet, 3355 mm total) arrived 16:12 on 10/09, after the 07:14–10:26 mesh, and is outside the certification. (A hash-string discrepancy is noted as a record note.)
- **D = 118 min adopted; Bianca's 129 min is inadmissible** under CFDME-QA-VAL-002 rev 2 §6 (no reissued report, no calibration certificate, no superseding statement).
- **Two comparisons:** criterion separation 45 min (test) vs 45 min (run); gap above the nine-TC mean at governance 85 °C (test) vs 91 °C (run) — model gets the relative timing right, ties slightly over-strong, but is uniformly ~13 min (11%) slow through the wall. **Rework belongs in the model (through-wall thermal treatment), and none has been started.**
- Covers: rest-of-Phase-1 implications, E119-vs-wildfire claim limits and what would close the gap, the report form for any future comparison, the 2-hour-rung consequence of 129 min and who may act (Red Butte reissue; Ironwood/M. Kettering PE only), stamp language, **checklist disposition (item 6 closes; 2, 3, 4, 5, 7, 9, 10 stay open — §3 supplies the item 7 answer)**, and a paragraph ready to send Bianca today.

Verified deliverables: /app/files/output/ (/app/files/output/)