# Verified-Execution Agent Harness for Physical-Engineering's Last Exam

**Repo:** https://github.com/divyanilharsh/ple-agent-harness  
**Commit:** latest `main` (the Kaggle Writeup pins the 40-character `git rev-parse HEAD`)

**Model/judge disclosure:** dev artifacts were produced with a personal DeepSeek API (`model_api: openai-compatible/deepseek-chat`, served as DeepSeek V4.1 Flash non-thinking) and graded with `JUDGE_MODEL=deepseek-chat`. The committed `submission.yaml` declares `google-cloud/gemini-4-argon` for Stage 2. We could not run Gemini locally: the available Gemini key returned HTTP 402 (prepaid credits depleted), so we claim no Gemini score.

## Headline finding

A deterministic verification-and-budget controller around a single declared model scored **0.350 mean on all 29 public dev tasks** under a 30-minute per-task cap (29/29 tasks measured; the two solar tasks were rerun after runner-disk failures and scored 1.00 and 0.42). It reached **1.00 on `data-center-site-model` and `solar-supplemental-review`** and **0.97 on `landscape-sheet-revision`**, but the most instructive result is failure: **all four zero scores were execution/control-plane failures, not visible physics errors.** Three final messages contained raw DeepSeek DSML tool-call markup as plain text at the wrap-up deadline, so our loop saw no parsed tool call and accepted a text-only "final answer" with no deliverable; one task left the original `solution.py` stub in place, which our existence-only gate wrongly accepted because the stub is non-empty. Eight tasks entered the wrap-up reserve near the ~30-minute cap; they averaged **0.11** versus **0.44** for tasks finishing earlier, and spending past ~15 minutes bought little score (runtime correlates negatively with score, r = -0.50). Accuracy plateaus early; the recoverable headroom is mostly execution reliability, not longer runtime.

## Architecture (Figure 1)

![Figure 1 - runtime architecture](figures/fig1_architecture.png)

The harness (`serve.py`, `harness.py`, `taskbridge.py`, `pleharness/`) wraps the official protocol v1 WebSocket server in five layers:

1. **Policy bridge** (`TaskBridge`): validates `exec/read/write/http` frames, enforces 16 MiB frame and 4-outstanding limits, chunks writes at 6 MiB with digest/size readback, allows only advertised HTTP apps, and reports model usage.
2. **Controller + budget**: an explicit state machine `Intake -> Contract -> Resolve -> Solve -> Stage -> Verify -> Finish`; monotonic budget with adaptive reserve `min(25% T, max(15 s, 10% T))`; trusted-root path containment; cancellation token; one finalizer that sends exactly one `done` with a cached summary.
3. **Evidence and deliverable verification**: extracts required deliverable paths from the instruction (content-based, no task-name dispatch), validates existence, non-emptiness, zip/OOXML structure (DOCX/XLSX/PPTX members and XML roots), and rejects candidate completion until deliverables verify, with up to three bounded repair prompts and an explicit `COMPLETION NOT VERIFIED` fallback at wrap-up.
4. **Model + tools**: a single declared `ModelGateway` (environment-injected endpoint/key only), with `bash`, `read_file`, `write_file`, `engineering_calculator` (footing bearing/settlement, Colebrook fixed-point pipe convergence, voltage drop, diaphragm shear/deflection), a bounded `optimize_candidates` search with incumbent trace, and MCP `AppTransaction` calls with read-only policy, receipts, idempotency and lost-ack readback.
5. **Offline verification**: 97 tests with a fake evaluator and fake model cover protocol correlation, scope denial, cancellation while blocked, atomic publish/rollback, stale workbook formulas, OOXML structure, large writes, MCP decoding/dedupe and engineering plugins.

## Dev results and efficiency (Figure 2)

![Figure 2 - dev score vs runtime and estimated API cost](figures/fig2_score_vs_cost.png)

Across 29 dev tasks the mean is **0.350** (Civil 0.52, Electrical 0.31, Mechanical 0.25, Structural 0.24). Outcome buckets: 2 at 1.00, 1 at 0.80-0.99, 4 at 0.50-0.79, 14 at 0.20-0.49, 4 at 0.01-0.19, 4 zeros. The 29-task cloud run consumed **1.76B prompt tokens, 99.5% of them cache hits, and 3.16M output tokens**; the actual DeepSeek balance fell **$10.1** during the main 27-task run (~$0.37/task; full-run published-price estimate ~$12.6). Median agent runtime was 868 s; total CI wall time was ~3 h with 6 parallel jobs, inflated by task image builds not counted in agent seconds.

Figure 2 plots score against both agent wall time and estimated API cost. The plateau is clear: tasks needing >=25 minutes average 0.11, while tasks finishing under 25 minutes average 0.44. The best scores came from a 3.9-minute task (0.97), a 7.1-minute task (1.00), and a 15.4-minute task (1.00); several tasks finishing in 3-9 minutes still scored only 0.07-0.54, and long tasks cluster at 0.15-0.35. More compute does not fix missing content or wrong deliverables. Remaining headroom to 1.0 is **0.65**; the four zeros are execution/recovery items, and most remaining loss is spread across 23 partially scoring tasks.

## Engineering reasoning: a pass and a failure (Criterion 2)

`data-center-site-model` (checks, 318 model steps, 922 s, 35.4M prompt tokens/154.7k output) shows the harness working like an engineer. The agent read `Task.md`, the IFC deliverable contract and example, then wrote pure-Python geometry, noise-propagation and feasibility checkers. It searched layouts for two data halls, substation, generators, CTP, berm and retention under wetland setbacks, noise limits at two receptors, phasing and weighted road/MV cost caps (473 full, 314 phase 1), using line-of-sight calculations to place noise barriers. It iterated candidates, generated a deterministic IFC4 STEP file (166 entities, 11.0 kB), then **re-extracted solids and networks from its own output and re-ran a clause-by-clause checker** before finishing. Final numbers: weighted cost 437.7 <= 473; phase-1 244.3 <= 314; max noise 36.1/36.3 <= 42.35 dB(A); retention 1820 m^2 >= 1674 m^2; 18 m setbacks and 8 m wetland buffers met; score 1.00. A licensed engineer follows the same constraint -> concept -> code check -> model QA loop. Where the agent shortcuts: it wrote its own grader emulator from prose (shared misreadings are invisible), kept thin margins (2.8 weighted points under the phase-1 cap), and emitted minimal STEP rather than testing interoperability in a real CAD/BIM tool.

`data-hall-mep-routing-offset` (checks, 591 steps, 142.7M prompt tokens, 1630 s, score 0) shows the failure mode. Its input was seven PNG drawing sheets; the container lacked Pillow. Instead of scaffolding the required `solution.py` early, the agent wrote its own PNG decoder and blob/OCR tooling, and genuinely recovered geometry: a 7.2 m column grid, ~104 sprinklers, 16 CRAHs, 4 PDUs, 94 racks, service entry and room scale. Then time expired; `solution.py` remained the original stub. A licensed engineer imports drawings into CAD/BIM tools rather than hand-decoding pixels, and a time-aware engineer delivers a partial model first and refines it. Domain skill alone was not the separator - **budget-aware deliverable construction** was. By contrast, `landscape-sheet-revision` (95 steps, 233 s, 0.974) had readable text/xlsx inputs and available PDF tools, and succeeded.

## Failure breakdown and ablations (Criterion 1, Figure 3)

![Figure 3 - failure breakdown](figures/fig3_failure_breakdown.png)

Failures split into four mechanisms:

- **Missing/unchanged deliverable (4 zero tasks)**: `data-hall-mep-routing-offset` left the stub; `data-hall-device-takeoff` and `heat-rejection-life-cycle-cost` produced no `submission.zip`; `data-hall-mep-routing` wrote `solution.py` but scored 0. Three of these final messages contained raw DSML tool syntax (`<|DSML| calls>`), meaning model tool-call drift at/after the wrap-up deadline bypassed our tool parser.
- **Existence-only verification failed**: the non-empty stub passed our gate. A baseline-hash or stub-sentinel check would have flagged it; better, rejecting XML tool markers in final text prevents the DSML class.
- **Time cap**: 8 tasks reached >=25 min, mean 0.11; several delivered partial memos/models. Early-finishing tasks also lost points (e.g., `permission-to-operate-memo`, 191 s, 0.07), so the cap is not the only cause.
- **Rubric/check misses**: Most mid-range tasks (0.20-0.79; 18 tasks) produced valid deliverables that met only part of the rubric or checked quantities (e.g., emergency-spillway-check 0.62, footing-settlement-verification 0.55, fire-test-validation-memo 0.54, solar-witness-test-package 0.42). Many finished in 3-20 minutes, so their loss is content/coverage, not budget.

Controlled ablations:

- **Budget ablation**: five tasks rerun with a 300 s cap scored 0.247 versus 0.548 at 1800 s on the same tasks and harness. One 300 s run (fire-solve) hit a transient judge DNS failure and scored 0; on the four comparable tasks the means were 0.31 vs 0.56. Three of four improved with time; one rubric task scored higher at 300 s (0.82 vs 0.54), showing rubric variance, not monotonic scaling.
- **Model/mode ablation**: the same five tasks under `deepseek-v4-pro` (thinking) scored 0.204 versus 0.664 for Flash non-thinking; see the table below.
- **Offline mutation ablations**: with verification enabled, tampered workbook units/totals/stale caches, renamed fake OOXML, duplicate MCP mutations, interrupted writes and premature completion are rejected or repaired (97/97 tests); without those checks the current harness would publish them. Ideas that failed: existence-only gate; treating text-only "final" content as completion; letting image decoding consume the budget before a scaffold exists; assuming a 30-minute cap alone fixes long tasks.

## Cross-model generalizability (Criterion 3)

| Model / mode | Tasks | Mean | Agent time | Cost | Notes |
|---|---|---|---|---|---|
| DeepSeek V4.1 Flash, non-thinking (`deepseek-chat`) | 29 | 0.350 | median 868 s | ~$10.1 actual / ~$12.6 est. | full dev; judge deepseek-chat |
| DeepSeek V4.1 Flash, non-thinking (same 5-task subset) | 5 | 0.664 | median 376 s | ~$1.26 est. | subset baseline |
| DeepSeek V4 Pro, thinking (`deepseek-v4-pro`) | 5 subset | 0.204 | median 567 s | ~$2.08 est. | 1/5 better; data-center errored at 1801 s |
| Gemini 4 Argon (`google-cloud/gemini-4-argon`) | 0 | n/a | n/a | n/a | Gemini key HTTP 402; no score claimed |

On the 5-task subset, DeepSeek V4 Pro (thinking) scored 0.204 versus 0.664 for non-thinking Flash on the same tasks: it was better only on `pre-application-capacity-response` (0.33 vs 0.31), much worse on `landscape-sheet-revision` (0.12 vs 0.97), `footing-settlement-verification` (0.31 vs 0.55), and `fire-solve-convergence` (0.26 vs 0.49), and `data-center-site-model` ended with a harness error at 1801 s (0 vs 1.00). Pro used 23.2M prompt tokens versus 148.7M for Flash on the subset (249k vs 400k output tokens); estimated cost was higher (~$2.08 vs ~$1.26). Thinking mode generated fewer, longer calls and stalled/under-delivered here; the deterministic controller behaved identically. We could not obtain a second model family: Hugging Face router and Gemini keys returned HTTP 402 (no prepaid credits), so cross-family generalizability is unmeasured; we report the subset and disclose the gap rather than extrapolate. The deterministic controller, deliverable gate and budget reserve are model-agnostic; model choice and thinking mode changed score on the subset as shown.

## Reproducibility

- Repo/commit at top contains `submission.yaml`, `serve.py`, `harness.py`, `pleharness/`, Apache-2.0 `LICENSE`, 97 offline tests, and unpacked `artifacts/` produced by `uv run python eval/run.py` on the 29 dev tasks (manifest merged with the kit; solar tasks rerun and merged).
- Local pilot `kit check` passed build/model/listen/smoke/MCP with the DeepSeek provider; `kit artifacts` accepts the committed artifacts with expected provenance warnings (artifacts were made before restoring `submission.yaml` from the local DeepSeek provider to `google-cloud/gemini-4-argon`). No API keys are committed.
- Rerun: `python -m unittest discover -s tests -p 'test_*.py' -v` (97 tests); raw per-task results are in `docs/full-run-results.json`.
