"""Declared-model adapter and deterministic fake model for offline tests."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from .contracts import validate_proposal


def effort_for(model_name: str) -> str:
    """Highest valid reasoning effort for a sponsored model."""
    name = (model_name or "").lower()
    if any(m in name for m in ("claude", "glm", "gpt-6", "deepseek-v4")):
        return "max"
    if "gemini" in name:
        return "high"
    return "high"


class ModelError(RuntimeError):
    pass


class ModelGateway:
    """OpenAI-compatible client for the single declared Google-sponsored model.

    Reads MODEL_NAME / OPENAI_BASE_URL / OPENAI_API_KEY (or MODEL_*). The
    evaluator proxy only authorizes the declared model; usage is reported
    through the bridge after every completed call.
    """

    def __init__(self, bridge: Any = None):
        import openai  # lazy import
        self._openai = openai
        self.bridge = bridge
        self.model = os.environ["MODEL_NAME"]
        self.effort = os.environ.get("REASONING_EFFORT") or effort_for(self.model)
        self.max_output_tokens = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
        self.client = openai.AsyncOpenAI(max_retries=2, timeout=1800)
        self._cache_mark = "claude" in self.model.lower()

    def _marked(self, messages: list[dict]) -> list[dict]:
        if not self._cache_mark:
            return messages
        out = list(messages)
        for i in {0, len(out) - 1}:
            m, content = out[i], out[i].get("content")
            if isinstance(content, str) and content:
                out[i] = {**m, "content": [{"type": "text", "text": content,
                                            "cache_control": {"type": "ephemeral"}}]}
            else:
                out[i] = {**m, "cache_control": {"type": "ephemeral"}}
        return out

    async def complete_message(self, messages: list[dict], *, tools: list[dict] | None = None,
                               tool_choice: str = "auto",
                               timeout: float | None = None,
                               max_completion_tokens: int | None = None) -> tuple[Any, str]:
        """Calls the declared model once and returns (message, finish_reason).

        Usage is reported through the attached bridge. Transient 429/5xx/network
        errors retry with capped backoff; 400s raise immediately for caller recover.
        """
        import random
        waits = [5, 15, 30]
        last_exc: Exception | None = None
        for attempt in range(len(waits) + 1):
            try:
                kwargs = dict(
                    model=self.model, messages=self._marked(messages),
                    tools=tools or None,
                    tool_choice=(tool_choice if tools else None),
                    max_completion_tokens=max_completion_tokens or self.max_output_tokens,
                )
                # Local DeepSeek OpenAI-compatible endpoints may reject reasoning_effort.
                if not (self.model or "").lower().startswith("deepseek") or os.environ.get("REASONING_EFFORT"):
                    kwargs["reasoning_effort"] = self.effort
                coro = self.client.chat.completions.create(**kwargs)
                reply = await (asyncio.wait_for(coro, timeout) if timeout else coro)
                if reply.usage and self.bridge is not None:
                    details = getattr(reply.usage, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) or 0
                    await self.bridge.usage(self.model, reply.usage.prompt_tokens,
                                            reply.usage.completion_tokens, cached)
                choice = reply.choices[0]
                return choice.message, (choice.finish_reason or "")
            except self._openai.APIError as exc:
                last_exc = exc
                status = getattr(exc, "status_code", None)
                if attempt >= len(waits) or not (
                        status is None or status in (408, 409, 429) or status >= 500):
                    raise
                await asyncio.sleep(min(waits[attempt] + random.random(),
                                        max(1.0, timeout or 1e9)))
        if last_exc:
            raise last_exc
        raise ModelError("unreachable")

    async def complete(self, messages: list[dict], *, tools: list[dict] | None = None,
                       response_format: dict | None = None,
                       timeout: float | None = None) -> dict:
        import random
        waits = [5, 15, 30]
        for attempt in range(len(waits) + 1):
            try:
                coro = self.client.chat.completions.create(
                    model=self.model, messages=self._marked(messages),
                    tools=tools or None, tool_choice="auto" if tools else None,
                    reasoning_effort=self.effort,
                    max_completion_tokens=self.max_output_tokens,
                    **({"response_format": response_format} if response_format else {}),
                )
                reply = await (asyncio.wait_for(coro, timeout) if timeout else coro)
                if reply.usage and self.bridge is not None:
                    details = getattr(reply.usage, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) or 0
                    await self.bridge.usage(self.model, reply.usage.prompt_tokens,
                                            reply.usage.completion_tokens, cached)
                msg = reply.choices[0].message
                return msg.model_dump(exclude_none=True)
            except self._openai.APIError as exc:
                status = getattr(exc, "status_code", None)
                if attempt >= len(waits) or not (
                        status is None or status in (408, 409, 429) or status >= 500):
                    raise
                await asyncio.sleep(waits[attempt] + random.random())
        raise ModelError("unreachable")


class FakeModel:
    """Deterministic typed-proposal model for offline tests.

    Emits proposals from the task contract/instance shape only; no task-name
    dispatch or remembered answers.
    """

    def __init__(self, *, block_gate: asyncio.Event | None = None):
        self.calls: int = 0
        self.received_messages: list[list[dict]] = []
        self.block_gate = block_gate

    async def propose(self, contract: Any, instance_data: Any) -> list[dict]:
        self.calls += 1
        if self.block_gate is not None:
            await self.block_gate.wait()
        out: list[dict] = []
        cid = 0

        def add(tool: str, args: dict) -> None:
            nonlocal cid
            cid += 1
            obj = {"call_id": f"call-{self.calls}-{cid}", "tool": tool, "args": args}
            validate_proposal(obj)
            out.append(obj)

        if contract.capability is not None:
            add("propose_plan", {"steps": [
                {"id": "step-solve", "capability": contract.capability, "requires": []}
            ]})
            add("run_solver", {"capability": contract.capability, "instance": "resolved"})
            add("render_candidate", {"candidate": "cand-1", "template": "default"})
            add("inspect_findings", {"candidate": "cand-1"})
        return out

    @staticmethod
    def render_plan_text(contract: Any, proposals: list[dict]) -> str:
        return json.dumps({"capability": contract.capability,
                           "proposal_count": len(proposals)})
