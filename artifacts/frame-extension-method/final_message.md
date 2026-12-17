The submission is final and on disk. Summary of what was delivered:

## Deliverable

`/filesystem/field_eng__constructability_4d__blind/output/submission.zip` — six files, zip-verified.

| File | Content |
|---|---|
| `construction_sequence.csv` | all **294** issued activities (42 zone-lifts × 7), issued `activity_id`/durations/crane hours/predecessors preserved; `finish_day = start_day + duration`; plus useful extras (`gang_id`, `crew_type`, `strength_age_days`, `effective_predecessors`) |
| `stability_check.csv` | 42 rows (one per zone-lift), `temporary_bracing`, demand = max(12 psf × exposed area, 2 % × shoring design load × area), capacity = braced bays × 4000 lb, all `pass` |
| `occupancy_report.csv` | 42 rows agreeing exactly with the declared programme: occupied (whole zone-lift), shored (SHOR→STRK), crane-hours totals and laydown units |
| `temporary_works.json` | designer + drawing ref, and for each of the 42 zone-lifts the full shoring / reshor / scaffold / bracing / crane block |
| `constraint_register.csv` | **145** rows across TWP-09 rev C, the TWP-09 parameter schedule, the catalogues and the five adopted 29 CFR sections |
| `method_note.md` | 1242 words covering the governing document, striking/reshoring method, governing constraint per zone, margins, and the CC BY 4.0 LivingBIM attribution |

## Key engineering results

- **Rev C governs** (rev B and MS-14 explicitly not applied/cited).
- **Striking**: early strike at 7 d (M40-PUMP) / 4 d (M50-HE) **with RS-16 reshoring at 8 ft centres**, removed at 28 d.
- **Shoring**: SP-16 at 3.5 ft (per-post 4748–4871 lb) or 4.0 ft (5961.6 lb), vs 6000 lb rating; required extension 13.83 ft < 16 ft.
- **Scaffold**: SF-3 (light/medium) and SF-5 (heavy), 4× duty load, 19/28.5/47.5 in planked widths (so plank capacity meets 4×), ties at 13.0 / 32.5 / 52.0 ft (SF-3) and 19.5 / 45.5 ft (SF-5), guardrails at 42 in, worst bearing 1590 psf.
- **Crane**: nearest standing position, radii 38–82 ft, chart capacity interpolated (≥ heaviest pick), Option 3 with 10 ft Table A approach, demarcated radius ≤ 145 ft.
- **Programme**: makespan **196 days** ≤ 250; all site-wide caps respected with margins — crane 9.42/10 h, crew 4/8, soffit yard 3578/3600 sf, scaffold face 110/120 ft, laydown 15/16, ≤ 1 stair core shored per day (also under the wider reading), one zone-lift at a time per zone, all issued precedence honoured.

Verified deliverables: /filesystem/field_eng__constructability_4d__blind/output/submission.zip (/filesystem/field_eng__constructability_4d__blind/output/submission.zip)