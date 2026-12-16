# PLE Agent Harness

Starter agent harness for the Kaggle competition **Google – Agent Harness on Physical-Engineering's Last Exam (PLE)**.

## Layout

- `serve.py` — entrypoint started by the evaluator (`serve:` in `submission.yaml`); runs `taskbridge.run(harness.solve)` on `$PORT`.
- `harness.py` — agent loop: model calls + tool definitions executed in the task container via `taskbridge.Session`.
- `taskbridge.py` — WebSocket serve-protocol implementation and `Session` API (`exec`, `read_file`, `write_file`, `log`, `usage`, MCP client, relay).
- `submission.yaml` — model declaration, build/install command, and serve command. Default target: `google-cloud/gemini-4-argon` (flagship Gemini, `reasoning_effort="high"`). To compare/switch, set `model_api` to e.g. `google-cloud/claude-opus-5-5` (harness uses `reasoning_effort="max"` and prompt caching for Claude).
- `requirements.txt` — pinned dependencies (`openai`, `websockets`).
- `LICENSE` — Apache-2.0.

## Local validation

```bash
uv run python -m kit check ../harness
uv run python eval/run.py ../harness
uv run python -m kit artifacts ../harness
```

The evaluator injects `MODEL_NAME`, `OPENAI_BASE_URL`, and `OPENAI_API_KEY`; no API keys belong in the repo.
