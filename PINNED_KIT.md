# Pinned competition references

- Competition kit repository: `google-research/ple`
- Pinned commit: `5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2`
- Commit date: `2026-11-23T15:52:27-08:00`
- Commit subject: `Add Gemini 4 Carbon, Neon, and Hydrogen to the Google-sponsored models.`
- Official coding-agent guide checked: `https://ple-bench.com/competition/agents` (2026-12-17)
- Protocol: serve protocol v1; limits enforced by pinned `taskbridge.py` and `kit/protocol.py`.
- Runtime Python: 3.12 (container via `uv venv --python 3.12 /opt/harness/venv`); offline tests require Python 3.10+.
- Pinned Python dependencies (`requirements.txt`): `openai==3.26.1`, `websockets==15.0.1`.
- Default declared model: `google-cloud/gemini-4-argon` (`google-cloud/claude-opus-5-5` is the alternative tested path).

The build kit (`ple-agent-build-kit/`) and development progress (`ple-agent-dev/`) live outside this entry repository and are not part of the runtime bundle.
