"""Runtime PLE agent harness.

Connects the advanced controller architecture to the competition execution
path: policy bridge, adaptive monotonic budget, state machine, typed model
gateway, MCP discovery/transactions, deterministic deliverable verification
and cancellation-safe single finalization.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from types import SimpleNamespace
from typing import Any

try:
    import openai
except Exception:  # allow offline runtime tests without provider SDK installed
    openai = None
try:
    import taskbridge
except Exception:  # taskbridge is present in the serve container; optional for offline tests
    taskbridge = None

APIError = openai.APIError if openai is not None else type("APIError", (Exception,), {})
TASKBRIDGE_TASK_ERROR = getattr(taskbridge, "TaskError", Exception) if taskbridge is not None else Exception

from pleharness.apps import AppTransaction, MCPError, MCPToolError
from pleharness.bridge import BridgeError, ScopeDenied, TaskBridge
from pleharness.control import (
    Budget, CancellationToken, Controller, Finalizer, ScopePolicy, State,
    StateTransitionError,
)
from pleharness.deliverables import verify_deliverables
from pleharness.engineering import (
    ConvergenceError, engineering_tool_definition, run_engineering_tool,
)
from pleharness.evidence import parse_task_contract
from pleharness.models import ModelGateway, effort_for
from pleharness.optimizer import bounded_search

MODEL = os.environ.get("MODEL_NAME", "")
EFFORT = os.environ.get("REASONING_EFFORT") or effort_for(MODEL)
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
RESULT_CHARS = 20_000
CUT_KEEP = 1000
MAX_NUDGES = 3
MAX_COMPLETION_FAILURES = 3
RETRY_WAITS = (5, 15, 30, 60, 120)
CONTEXT_FULL = re.compile(
    r"context.?(length|window)|prompt is too long|maximum prompt length"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
WRAP_UP = {
    "role": "user",
    "content": "Time is almost up. Stop and reply with your summary.",
}
CACHE_MARK = "claude" in MODEL.lower()

SYSTEM = """You are an expert engineer working on a task in a Linux container with no internet access. Your tools act inside it, and bash starts in {workdir}. Read the task and the files it points to before you start. Compute with code, not by hand. Write each deliverable exactly where and in the format the task asks, then open it again to check it. The controller will verify that every required deliverable exists and is non-empty before accepting completion. When you are done, reply without calling a tool: a short summary of each deliverable, where it is, and the key results."""


def clip(text: str, limit: int = RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return (
        f"{text[:half]}\n[... {len(text) - limit} characters cut ...]\n{text[-half:]}"
    )


def marked(messages: list[dict]) -> list[dict]:
    if not CACHE_MARK:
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


def tool(name: str, description: str, **params: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": v} for k, v in params.items()},
                "required": list(params),
            },
        },
    }


BUILTIN_TOOLS = [
    tool("bash", "Run a bash command (120 s limit) and return its exit code and output.", command="string"),
    tool("read_file", "Read a text file.", path="string"),
    tool("write_file", "Create or overwrite a file; parent folders are created.", path="string", content="string"),
]


def optimizer_tool_definition() -> dict:
    return {
        "type": "function",
        "function": {
            "name": "optimize_candidates",
            "description": (
                "Run the bounded verified optimizer over supplied candidate records. "
                "Returns the best independently verified feasible incumbent and trace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "candidates": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "objective": {"type": "number"},
                                "feasible": {"type": "boolean"},
                            },
                            "required": ["id", "objective", "feasible"],
                        },
                    },
                    "max_evals": {"type": "integer"},
                    "time_limit_sec": {"type": "number"},
                },
                "required": ["candidates"],
            },
        },
    }


def run_optimizer_tool(inputs: dict) -> dict:
    """Runtime adapter onto pleharness.optimizer.bounded_search."""
    raw = inputs.get("candidates")
    if not isinstance(raw, list) or not (1 <= len(raw) <= 500):
        raise ValueError("candidates must be a list of 1..500 records")
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("candidate must be an object")
        cid = item.get("id")
        obj = item.get("objective")
        feas = item.get("feasible")
        if not isinstance(cid, str) or not cid or cid in by_id:
            raise ValueError("candidate id must be a unique non-empty string")
        if not isinstance(obj, (int, float)) or isinstance(obj, bool):
            raise ValueError("candidate objective must be numeric")
        if not isinstance(feas, bool):
            raise ValueError("candidate feasible must be boolean")
        by_id[cid] = {"id": cid, "objective": float(obj), "feasible": feas}
        order.append(cid)
    seed_id = next((cid for cid in order if by_id[cid]["feasible"]), order[0])
    rest = [cid for cid in order if cid != seed_id]
    max_evals = inputs.get("max_evals", len(order) + 1)
    if type(max_evals) is not int or max_evals < 1:
        raise ValueError("max_evals must be a positive integer")
    time_limit = inputs.get("time_limit_sec")
    if time_limit is not None and (not isinstance(time_limit, (int, float)) or time_limit <= 0):
        raise ValueError("time_limit_sec must be positive")
    res = bounded_search(
        seed_id,
        seed_objective=by_id[seed_id]["objective"],
        neighbors=lambda _s: [(cid, by_id[cid]["objective"]) for cid in rest],
        verify=lambda cid: bool(by_id[cid]["feasible"]),
        max_evals=max_evals,
        time_limit_sec=float(time_limit) if time_limit is not None else None,
    )
    return {
        "status": res.status,
        "incumbent_id": res.incumbent,
        "objective": res.objective,
        "evaluations": res.evaluations,
        "proven_optimal": res.proven_optimal,
        "proven_infeasible": res.proven_infeasible,
        "interrupted": res.interrupted,
        "trace": [{"evaluation": t.evaluation, "objective": t.objective,
                   "feasible": t.feasible, "note": t.note, "incumbent": t.incumbent}
                  for t in res.trace],
    }


def _sanitize_mcp_name(server: str, name: str, used: set[str]) -> str:
    raw = f"mcp_{server}_{name}"
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", raw)
    if len(clean) > 60:
        clean = clean[:50] + "_" + hashlib.sha1(raw.encode()).hexdigest()[:8]
    candidate = clean
    idx = 2
    while candidate in used:
        candidate = (clean[:55] + f"_{idx}")[:64]
        idx += 1
    used.add(candidate)
    return candidate


async def discover_mcp_tools(bridge: TaskBridge, policy: ScopePolicy,
                             logs: list[str]) -> tuple[list[dict], dict[str, tuple[Any, str]], list[Any]]:
    """Discovers advertised MCP servers/tools and builds OpenAI function tools."""
    tools: list[dict] = []
    registry: dict[str, tuple[Any, str]] = {}
    transactions: list[Any] = []
    used: set[str] = set()
    for idx, spec in enumerate(bridge.mcp_servers):
        if not isinstance(spec, dict):
            continue
        server = str(spec.get("name") or f"server{idx}")
        url = spec.get("url")
        if not url:
            continue
        try:
            tx = AppTransaction(bridge, str(url))
            names = await tx.discover()
            policy.advertise_apps(names)
            specs = {t["name"]: t for t in tx.tool_specs()}
            for tname in names:
                info = specs.get(tname, {})
                safe = _sanitize_mcp_name(server, tname, used)
                schema = info.get("inputSchema")
                if not isinstance(schema, dict) or schema.get("type") != "object":
                    schema = {"type": "object", "properties": {}}
                desc = (info.get("description") or f"MCP tool {tname} on {server}")[:300]
                tools.append({"type": "function", "function": {
                    "name": safe, "description": desc, "parameters": schema}})
                registry[safe] = (tx, tname)
            transactions.append(tx)
            logs.append(f"mcp {server}: {len(names)} tools discovered")
        except Exception as exc:  # unavailable server never aborts task
            logs.append(f"mcp {server}: unavailable ({type(exc).__name__})")
            try:
                await bridge.log(f"mcp {server} unavailable: {type(exc).__name__}")
            except Exception:
                pass
    return tools, registry, transactions


async def run_tool(bridge: TaskBridge, fn: dict, mcp_registry: dict[str, tuple[Any, str]] | None = None) -> str:
    """Executes one model tool call via the policy bridge/MCP transaction layer."""
    name = fn.get("name", "")
    raw_args = fn.get("arguments") or "{}"
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        if not isinstance(args, dict):
            raise TypeError("not a JSON object")
        fn["arguments"] = json.dumps(args, allow_nan=False)
    except (TypeError, ValueError) as exc:
        fn["arguments"] = "{}"
        return f"error: the arguments are not a JSON object ({exc}); send the call again"
    try:
        if name == "bash":
            result = await bridge.exec(args["command"], timeout_sec=120)
            flags = ""
            if result.get("timed_out"):
                flags += " [timed_out]"
            if result.get("truncated"):
                flags += " [truncated]"
            return clip(f"exit code {result['exit_code']}{flags}\n{result['output']}")
        if name == "read_file":
            data = await bridge.read_bytes(args["path"])
            return clip(data.decode("utf-8", "replace"))
        if name == "write_file":
            content = args["content"]
            data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
            written = await bridge.write_bytes(args["path"], data)
            return f"wrote {written} bytes to {args['path']}"
        if name == "engineering_calculator":
            return clip(json.dumps(run_engineering_tool(args["plugin"], args["inputs"])))
        if name == "optimize_candidates":
            return clip(json.dumps(run_optimizer_tool(args)))
        registry = mcp_registry or {}
        if name in registry:
            tx, original = registry[name]
            out = await tx.invoke(original, args)
            return clip(out or "(no content)")
        return f"error: there is no tool named {name}"
    except (BridgeError, ScopeDenied, MCPError, MCPToolError, TASKBRIDGE_TASK_ERROR,
            ConvergenceError, KeyError, ValueError, ConnectionError, OSError) as exc:
        return f"error: {type(exc).__name__}: {exc}"


async def shorten(bridge: TaskBridge, messages: list[dict]) -> bool:
    long = [n for n, m in enumerate(messages)
            if m.get("role") == "tool" and len(str(m.get("content", ""))) > 2 * CUT_KEEP]
    if not long:
        return False
    cut = long[: max(1, len(long) // 2)]
    for n in cut:
        messages[n]["content"] = (
            str(messages[n]["content"])[:CUT_KEEP]
            + "\n[... cut to save context; run the tool again if needed]"
        )
    try:
        await bridge.log(f"context full: cut {len(cut)} old tool results")
    except Exception:
        pass
    return True


async def recover(bridge: TaskBridge, messages: list[dict], exc: Exception,
                  waits: Any, budget: Budget) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 400 and CONTEXT_FULL.search(str(exc)):
        return await shorten(bridge, messages)
    wait = next(waits, None)
    if wait is None or not (status is None or status in (408, 409, 429) or status >= 500):
        return False
    left = bridge.time_left()
    if left is not None and left > budget.reserve:
        wait = min(wait, max(0.1, left - budget.reserve))
    try:
        await bridge.log(f"model call failed ({str(exc)[:180]}); again in {wait:.0f} s")
    except Exception:
        pass
    await asyncio.sleep(wait)
    return True


async def _await_or_cancel(coro, token: CancellationToken):
    task = asyncio.create_task(coro)
    waiter = asyncio.create_task(token.wait())
    try:
        done, _ = await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        if token.is_set():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
            raise asyncio.CancelledError(token.reason or "cancelled")
        waiter.cancel()
        return await task
    finally:
        if not waiter.done():
            waiter.cancel()


def _message_parts(message: Any) -> tuple[str, list[dict], dict]:
    """Normalizes provider message objects/dicts into text, tool calls, stored turn."""
    if isinstance(message, dict):
        content = message.get("content") or ""
        calls = message.get("tool_calls") or []
        turn = dict(message)
        turn.pop("role", None)
        turn = {"role": "assistant", **turn}
    else:
        content = getattr(message, "content", None) or ""
        calls = getattr(message, "tool_calls", None) or []
        if hasattr(message, "model_dump"):
            turn = {"role": "assistant", **message.model_dump(exclude_none=True)}
        else:
            turn = {"role": "assistant", "content": content}
    norm_calls = []
    for c in calls:
        if isinstance(c, dict):
            fn = c.get("function") or {}
            norm_calls.append({"id": c.get("id") or "call", "name": fn.get("name") or c.get("name", ""),
                               "arguments": fn.get("arguments") or c.get("arguments", "{}")})
        else:
            fn = getattr(c, "function", None)
            norm_calls.append({
                "id": getattr(c, "id", None) or "call",
                "name": getattr(fn, "name", "") if fn else "",
                "arguments": getattr(fn, "arguments", "{}") if fn else "{}",
            })
    return str(content), norm_calls, turn


def _normalize_call_for_history(call_names: list[str], turn: dict) -> None:
    # Ensure assistant turn contains the same tool calls regardless of provider shape.
    return None


def _verified_summary(text: str, verification: dict) -> str:
    resolved = [f"{c['path']} ({c['resolved']})" for c in verification.get("checked", [])
                if c.get("status") == "ok"]
    lines = [text.strip()] if text.strip() else []
    lines.append("Verified deliverables: " + (", ".join(resolved) if resolved else "none"))
    return "\n\n".join(lines)


def _incomplete_summary(text: str, verification: dict) -> str:
    missing = [f"{m['path']} ({m['status']})" for m in verification.get("missing", [])]
    lines = [text.strip()] if text.strip() else []
    lines.append("COMPLETION NOT VERIFIED — missing/empty required deliverables: "
                 + (", ".join(missing) if missing else "; ".join(
                     c["path"] + " (" + c["status"] + ")" for c in verification.get("checked", [])) or "unknown"))
    return "\n\n".join(lines)


async def run_harness(session: Any, *, model: Any = None,
                      clock: Any = None) -> tuple[str, dict]:
    """Runs one task session with the full controller and returns (summary, diagnostics)."""
    bridge = TaskBridge(session)
    total_in = bridge.time_left()
    if total_in is None:
        total_in = bridge.limits.get("agent_timeout_sec")
    env_cap = os.environ.get("PLE_TASK_BUDGET_SEC", "").strip()
    if env_cap:
        try:
            cap_val = float(env_cap)
            if cap_val > 0:
                total_in = cap_val if total_in is None else min(float(total_in), cap_val)
        except ValueError:
            pass
    budget = Budget(total_in, clock=clock or time.monotonic)
    token = CancellationToken()
    contract = parse_task_contract(bridge.instruction, bridge.workdir, bridge.limits,
                                   {"workspace": bridge.workdir})
    apps = [str(s.get("name")) for s in bridge.mcp_servers if isinstance(s, dict)]
    policy = ScopePolicy(contract.roots, advertised_apps=apps)
    controller = Controller(budget, policy, token)
    diagnostics: dict[str, Any] = {
        "reserve_sec": budget.reserve, "total_budget_sec": budget.total,
        "short_task": budget.short_task, "contract_deliverables": contract.deliverables,
        "mcp_tools": [], "state_history": [], "done_count": 0,
        "verification": None, "model_calls": 0, "tool_calls": 0,
    }
    done_frames: list[str] = []

    async def send_done(text: str) -> None:
        done_frames.append(text)

    finalizer = Finalizer(send_done, token)
    finalizer.update_summary("Started; no verified deliverable yet.")
    if model is None:
        model = ModelGateway(bridge)

    watcher = None
    session_cancelled = getattr(session, "cancelled", None)
    if isinstance(session_cancelled, asyncio.Event):
        async def _watch():
            await session_cancelled.wait()
            token.cancel("evaluator cancel")
        watcher = asyncio.create_task(_watch())

    state = controller.state
    try:
        await bridge.log("state Intake: task frame accepted")
        controller.transition(State.CONTRACT, "task frame parsed; extracting contract")
        diagnostics["state_history"].append(("Intake", "Contract", "task frame parsed"))
        controller.transition(State.RESOLVE, "contract extracted; resolving apps and evidence")
        diagnostics["state_history"].append(("Contract", "Resolve", "contract extracted"))

        mcp_tools, mcp_registry, _txs = await discover_mcp_tools(bridge, policy, diagnostics["mcp_tools"])
        diagnostics["mcp_tool_names"] = sorted(mcp_registry)
        all_tools = BUILTIN_TOOLS + [engineering_tool_definition(), optimizer_tool_definition()] + mcp_tools

        controller.transition(State.SOLVE, "tools and evidence ready; entering solve loop")
        diagnostics["state_history"].append(("Resolve", "Solve", "tools ready"))

        system_prompt = SYSTEM.format(workdir=bridge.workdir)
        if contract.deliverables:
            dl = "\n".join(f"- {d.get('path')}" for d in contract.deliverables)
            system_prompt += f"\n\nRequired deliverables verified by the controller:\n{dl}"
        messages: list[dict] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": session.instruction},
        ]
        nudges, head, waits = 0, "", iter(RETRY_WAITS)
        completion_failures = 0
        final_summary = ""

        while True:
            if token.is_set():
                raise asyncio.CancelledError(token.reason or "cancelled")
            raw_left = bridge.time_left()
            budget_left = budget.remaining()
            if raw_left is None:
                left = budget_left
            else:
                left = min(float(raw_left), budget_left)
            wrap_up = left <= budget.reserve
            if wrap_up and messages[-1:] != [WRAP_UP]:
                messages.append(dict(WRAP_UP))
            if left is None:
                call_timeout = None
            elif wrap_up:
                call_timeout = max(1.0, left - 2.0)
            else:
                call_timeout = max(1.0, min(1800.0, left - budget.reserve))
            try:
                message, finish_reason = await _await_or_cancel(
                    model.complete_message(
                        marked(messages), tools=all_tools,
                        tool_choice="none" if wrap_up else "auto",
                        timeout=call_timeout,
                        max_completion_tokens=MAX_OUTPUT_TOKENS,
                    ),
                    token,
                )
            except asyncio.TimeoutError:
                if wrap_up:
                    break
                continue
            except APIError as exc:
                if await recover(bridge, messages, exc, waits, budget):
                    continue
                raise
            waits = iter(RETRY_WAITS)
            diagnostics["model_calls"] += 1
            text, norm_calls, turn = _message_parts(message)
            full_text = head + text
            if full_text:
                session.final_message = full_text
            cut = finish_reason == "length" or (isinstance(turn.get("content"), str) and len(text) > 0 and finish_reason == "length")
            if text:
                session.final_message = full_text
                finalizer.update_summary(full_text)

            if wrap_up:
                # Reserve window: no more tools; verify existing deliverables and finalize honestly.
                controller.transition(State.STAGE, "reserve window: accepting summary")
                controller.transition(State.VERIFY, "reserve window: verifying deliverables")
                verification = await verify_deliverables(bridge, contract.deliverables)
                diagnostics["verification"] = verification
                if verification["ok"] and verification.get("verified"):
                    final_summary = _verified_summary(full_text, verification)
                elif verification.get("status") == "unverifiable":
                    final_summary = full_text + "\n\n[Controller note: completion unverified — no explicit deliverable path extracted.]"
                else:
                    final_summary = _incomplete_summary(full_text, verification)
                controller.transition(State.FINISH, "reserve window elapsed; finalized")
                diagnostics["state_history"].append(("Solve", "Stage", "wrap-up"))
                await finalizer.finish(final_summary)
                return finalizer.last_sent_summary, diagnostics

            if not norm_calls:
                # Candidate completion: deterministic verification gate before accepting.
                if controller.state == State.SOLVE:
                    controller.transition(State.STAGE, "candidate final answer produced")
                    controller.transition(State.VERIFY, "verifying required deliverables")
                verification = await verify_deliverables(bridge, contract.deliverables)
                diagnostics["verification"] = verification
                if verification["ok"] and verification.get("verified"):
                    final_summary = _verified_summary(full_text, verification)
                    finalizer.update_summary(final_summary)
                    if controller.state != State.FINISH:
                        controller.transition(State.FINISH, "deliverables verified; complete")
                    await finalizer.finish(final_summary)
                    diagnostics["state_history"].append(("Verify", "Finish", "deliverables verified"))
                    return finalizer.last_sent_summary, diagnostics
                if verification.get("status") == "unverifiable":
                    final_summary = (full_text +
                                     "\n\n[Controller note: completion unverified — no explicit deliverable path extracted from the instruction.]")
                    finalizer.update_summary(final_summary)
                    if controller.state != State.FINISH:
                        controller.transition(State.FINISH, "completed with unverifiable deliverable contract")
                    await finalizer.finish(final_summary)
                    return finalizer.last_sent_summary, diagnostics

                # Missing/empty/corrupt deliverables -> bounded repair loop.
                if (completion_failures >= MAX_COMPLETION_FAILURES or
                        (left is not None and left <= budget.reserve)):
                    final_summary = _incomplete_summary(full_text, verification)
                    finalizer.update_summary(final_summary)
                    if controller.state != State.FINISH:
                        controller.transition(State.FINISH, "completion unverified; repair limit reached")
                    await finalizer.finish(final_summary)
                    return finalizer.last_sent_summary, diagnostics
                completion_failures += 1
                controller.transition(State.SOLVE, "deliverable verification failed; repairing")
                missing_desc = "; ".join(
                    f"{m['path']} ({m['status']})" for m in verification.get("missing", []))
                messages.append({
                    "role": "user",
                    "content": (
                        "Completion check failed. Required deliverables are missing, empty, or unreadable: "
                        f"{missing_desc}. Create or repair the actual files at the required paths using your tools, "
                        "then reply again with your summary. Do not claim success without the files."
                    ),
                })
                continue

            # Execute tool calls.
            nudges, head = 0, ""
            messages.append(turn)
            for call in norm_calls:
                if token.is_set():
                    raise asyncio.CancelledError(token.reason or "cancelled")
                fn = {"name": call["name"], "arguments": call["arguments"]}
                await bridge.log(f"tool {call['name']} {str(call['arguments'])[:160]}")
                content = await _await_or_cancel(run_tool(bridge, fn, mcp_registry), token)
                diagnostics["tool_calls"] += 1
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
            if left is not None:
                try:
                    ll = bridge.time_left()
                    if ll is not None:
                        # Keep tool result payloads intact (e.g. JSON) and put time context in a separate user note.
                        messages.append({"role": "user", "content": f"[{int(max(ll, 0) // 60)} minutes left]"})
                except Exception:
                    pass
    except asyncio.CancelledError:
        if controller.state != State.FINISH:
            try:
                controller.transition(State.FINISH, "cancelled")
            except Exception:
                pass
        summary = finalizer.summary or "Cancelled before verified completion; partial files preserved."
        try:
            await finalizer.finish()
        except Exception:
            pass
        try:
            session.final_message = finalizer.last_sent_summary or summary
        except Exception:
            pass
        diagnostics["cancelled"] = True
        return finalizer.last_sent_summary or summary, diagnostics
    except Exception as exc:
        if controller.state != State.FINISH:
            try:
                controller.transition(State.FINISH, f"error: {type(exc).__name__}")
            except Exception:
                pass
        summary = f"Run stopped on {type(exc).__name__}; partial files preserved; completion not verified."
        try:
            await finalizer.finish(summary)
        except Exception:
            pass
        diagnostics["error"] = type(exc).__name__
        return finalizer.last_sent_summary or summary, diagnostics
    finally:
        if watcher is not None:
            watcher.cancel()
            try:
                await watcher
            except BaseException:
                pass
        diagnostics["done_count"] = finalizer.done_count
        diagnostics["controller_state"] = controller.state.value
        diagnostics["controller_history"] = [(a.value, b.value, why) for a, b, why in controller.history]
        if finalizer.done_count and finalizer.last_sent_summary:
            try:
                session.final_message = finalizer.last_sent_summary
            except Exception:
                pass


async def solve(session: Any, **kwargs: Any) -> str:
    """Official taskbridge serve handler."""
    summary, _diag = await run_harness(session, **kwargs)
    try:
        session.final_message = summary
    except Exception:
        pass
    return summary


if __name__ == "__main__":
    if taskbridge is None:
        raise SystemExit("taskbridge/websockets not installed")
    taskbridge.run(solve)
