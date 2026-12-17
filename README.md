# PLE Agent Harness

Autonomous agent harness for the Kaggle competition **Google – Agent Harness on Physical-Engineering's Last Exam (PLE)**.

## Layout

- `serve.py` — entrypoint started by the evaluator (`serve:` in `submission.yaml`); runs `taskbridge.run(harness.solve)` on `$PORT`.
- `harness.py` — runtime agent loop: declared-model calls + tools executed in the task container via `taskbridge.Session`.
- `taskbridge.py` — pinned official serve-protocol implementation and `Session` API (`exec`, `read_file`, `write_file`, `log`, `usage`, MCP client, relay).
- `pleharness/` — controller foundation (M0/M1):
  - `contracts.py` — typed proposal/verdict/receipt validators + session dataclasses.
  - `bridge.py` — policy-enforcing evaluator bridge adapter, frame limits, request correlator, fake evaluator/session.
  - `control.py` — monotonic budget/reserve, scope policy (trusted roots/path containment/advertised apps), cancellation token, finalization lock, state machine.
  - `evidence.py` — task-contract extraction, authority graph, generic synthetic purchasing resolver (no task-name dispatch).
  - `domain.py` — registered deterministic solvers (`min_cost_pack_purchasing`).
  - `render.py` / `verify.py` — staged renderers, independent verification, atomic verified publication with previous-output preservation.
  - `models.py` / `prompts.py` — declared-model gateway (OpenAI-compatible, Argon/Claude effort handling) + deterministic fake model + role prompts.
  - `extractors.py` — stdlib mixed-file extraction (txt/md/json/csv/eml/docx/xlsx; guarded optional PDF fallback), bounded corpus index + authority filtering.
  - `register.py` — evidence coverage, requirement register CSV/Markdown, minimal OOXML memo renderer + reopened claim/heading/negation verification.
  - `apps.py` — scoped MCP client over advertised HTTP (`initialize`, `tools/list`, `tools/call`, SSE parsing), read-only query policy, receipts/idempotency/lost-ack reconciliation via readback.
  - `package.py` — deterministic archive/CSV contracts, placeholder/vocab checks, stdlib XLSX writer/reader, live formula dependency map + independent recalculation/stale-cache verification.
  - `joins.py` — unit conversions, DXF text parser, drawing↔schedule↔narrative cross-file join checks.
  - `repair.py` — dependency invalidation, defect fingerprinting, repair rounds/limits, best-candidate preservation.
  - `scheduling.py` — precedence scheduling with shared resource calendars, schedule replay, catalogue/combo search, quantity rollup.
  - `engineering.py` — civil/mechanical/electrical/structural calculation plugins with unit/boundary/scenario/convergence checks.
  - `bim.py` — grid calibration/reconciliation, deterministic IFC4 STEP generator/parser/verifier, clearance checks, clean-scratch determinism runner.
  - `optimizer.py` — bounded verified search with incumbent trace and interruption semantics.
  - `evaluation.py` — dev-mean/reliability/efficiency metrics, paired bootstrap CI, trial aggregation, UNRUN pilot table, contamination and provenance/replay-delta tools.
  - `release.py` — final entry/artifact validation, manifest/staleness/secret/size/hash checks, release checklist.
  - `pipeline.py` — end-to-end controlled pipeline (Intake → Contract → Resolve → Solve → Stage → Verify → Publish → Act → Finish).
- `submission.yaml` — model declaration (`google-cloud/gemini-4-argon`), build/install command, serve command.
- `requirements.txt` — pinned dependencies (`openai==3.26.1`, `websockets==15.0.1`).
- `PINNED_KIT.md` — pinned competition kit revision (`google-research/ple` `5cf736f8...`).
- `tests/` — offline unit/e2e tests (fake evaluator, negative mutations, cancellation, interrupted transfer, schema checks).
- `LICENSE` — Apache-2.0.

## Offline tests

```bash
# Python 3.10+ (local development)
python -m unittest discover -s tests -p 'test_*.py' -v
```

Tests (97) cover: proposal/verdict/receipt contract validation; reordered concurrent replies and oversized frame rejection; scope/path containment; monotonic budget/reserve phases; cancellation while the model is blocked (exactly one done frame, previous output preserved); authority/revision resolution; generic solver/verification mutations; interrupted/bad replacement preservation; an end-to-end fake-evaluator run with changed IDs, demand, suppliers and paths; mixed-file extraction/indexing; register/memo render+reopen checks; MCP discovery/read-only policy/idempotent action/lost-ack reconciliation; archive/CSV contracts; live workbook formulas/stale cache; drawing-schedule-narrative joins; repair escalation/invalidation; scheduling/resource replay/catalogue search; civil/mechanical/electrical/structural plugins; BIM calibration/IFC generation/determinism/clearances; bounded search/optimizer; evaluation metrics/bootstrap/pilot table/contamination; release validation (stale manifest/secret/size/hash); and runtime integration (controller state machine, deliverable verification anti-premature-completion, adaptive reserve, MCP discovery/invocation, cancellation, official MCP body decoding, MCP mutation dedupe, large-file cumulative-size writes, OOXML structure checks, runtime engineering/optimizer tools).

## Official local validation

```bash
uv run python -m kit check ../harness
uv run python eval/run.py ../harness
uv run python -m kit artifacts ../harness
```

The evaluator injects `MODEL_NAME`, `OPENAI_BASE_URL`, and `OPENAI_API_KEY`; no API keys belong in the repo. The build kit and development progress live outside this entry repository (`../ple-agent-build-kit`, `../ple-agent-dev`).
