"""End-to-end controlled pipeline (M1 vertical slice).

Wires: TaskBridge -> TaskContract -> evidence resolver -> declared model
typed proposals -> bounded solver -> renderer -> independent verifier ->
verified publication -> reconciliation/finish. Handles conflicts, cancelled
model waits and interrupted transfers while preserving the last confirmed output.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

from .bridge import TaskBridge
from .contracts import ContractError, validate_proposal
from .control import Budget, CancellationToken, Controller, Finalizer, ScopePolicy, State
from .domain import CapabilityError, InfeasibleError, SolverError, default_registry
from .evidence import (
    PurchasingResolution, ResolutionError, parse_task_contract, resolve_purchasing,
)
from .render import RenderError, StagedFile, render_candidate
from .verify import ReopenedFile, publish_staged, verify_candidate


async def _await_or_cancel(awaitable, token: CancellationToken):
    task = asyncio.create_task(awaitable)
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


def _summary_for(contract, candidate, paths, verdict) -> str:
    return (
        f"Verified deliverable published at {', '.join(paths)}. "
        f"Order: source={candidate.selected_variables.get('source')}, "
        f"supplier={candidate.selected_variables.get('supplier')}, "
        f"packs={candidate.selected_variables.get('packs')}, "
        f"units={candidate.selected_variables.get('units')}, "
        f"cents={candidate.selected_variables.get('cents')}. "
        f"Independent verification: {verdict.get('verdict')} "
        f"({len(verdict.get('checks_run', []))} checks)."
    )


async def run_controlled_task(session: Any, *, model: Any, registry: Any = None,
                              clock: Callable[[], float] = time.monotonic,
                              cancel_token: CancellationToken | None = None,
                              finalizer: Finalizer | None = None) -> dict:
    """Runs one task session end-to-end under controller policy.

    Returns a result dict (status, summary, done_count, verdict, confirmed_paths).
    """
    bridge = session if isinstance(session, TaskBridge) else TaskBridge(session)
    registry = registry or default_registry()
    contract = parse_task_contract(bridge.instruction, bridge.workdir,
                                   bridge.limits, {"workspace": bridge.workdir})
    time_left = bridge.time_left()
    budget = Budget(time_left if time_left is not None else contract.limits.get("agent_timeout_sec"),
                    clock=clock)
    apps = [str(s.get("name")) for s in bridge.mcp_servers if isinstance(s, dict)]
    policy = ScopePolicy(contract.roots, advertised_apps=apps)
    token = cancel_token or CancellationToken()
    controller = Controller(budget, policy, token)

    done_frames: list[str] = []

    async def default_send_done(text: str) -> None:
        done_frames.append(text)

    finalizer = finalizer or Finalizer(default_send_done, token)
    finalizer.update_summary("Started; no confirmed deliverable yet.")

    result: dict[str, Any] = {
        "status": "incomplete", "confirmed_paths": [], "verdict": None,
        "summary": "", "cancelled": False,
    }
    session_cancelled = getattr(bridge._session, "cancelled", None)
    watcher = None
    if isinstance(session_cancelled, asyncio.Event):
        async def _watch():
            await session_cancelled.wait()
            token.cancel("evaluator cancel")
        watcher = asyncio.create_task(_watch())

    try:
        token.raise_if_cancelled()
        controller.check_not_cancelled()
        await bridge.log("state Intake: task frame accepted")
        controller.transition(State.CONTRACT, "task contract extraction started")
        token.raise_if_cancelled()

        if not contract.output_paths or contract.capability is None:
            controller.transition(State.FINISH, "contract unsupported or ambiguous")
            summary = ("Unable to resolve a supported deliverable contract from the instruction; "
                       "no output published.")
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="unsupported", summary=summary)
            return result

        controller.transition(State.RESOLVE, "contract paths extracted; resolving evidence")
        token.raise_if_cancelled()

        # Read the declared input file (bounded read via bridge).
        input_path = next((p for p in contract.input_paths if p.lower().endswith(".json")), None)
        if input_path is None:
            input_path = next((p for p in contract.input_paths), None)
        if input_path is None:
            input_path = f"{bridge.workdir.rstrip('/')}/input.json"
        try:
            raw_text = await bridge.read_text(input_path)
            raw_data = json.loads(raw_text)
        except Exception as exc:
            controller.transition(State.FINISH, "input evidence unavailable")
            summary = f"Input evidence unavailable ({type(exc).__name__}); no output published."
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="missing_evidence", summary=summary)
            return result

        try:
            resolution: PurchasingResolution = resolve_purchasing(raw_data)
            instance = resolution.instance
        except ResolutionError as exc:
            controller.transition(State.FINISH, f"evidence resolution failed: {exc.code}")
            summary = (f"Evidence conflict/unresolved ({exc.code}); no output published. "
                       "Existing confirmed files preserved.")
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="conflict", summary=summary)
            return result

        controller.transition(State.SOLVE, "evidence resolved; requesting typed plan")
        token.raise_if_cancelled()

        # Model call is fully cancellation-aware.
        proposals = await _await_or_cancel(model.propose(contract, instance), token)
        capability = contract.capability
        try:
            if not isinstance(proposals, list):
                raise ContractError("model proposals must be a list")
            for proposal in proposals:
                validate_proposal(proposal)
                if proposal["tool"] == "propose_plan":
                    steps = proposal["args"]["steps"]
                    if steps and steps[0].get("capability"):
                        capability = steps[0]["capability"]
        except ContractError as exc:
            controller.transition(State.FINISH, "invalid model proposal rejected")
            summary = f"Model proposal rejected by schema policy ({exc}); no output published."
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="proposal_rejected", summary=summary)
            return result
        token.raise_if_cancelled()
        try:
            candidate = registry.solve(capability, instance, budget)
        except (CapabilityError, InfeasibleError, SolverError) as exc:
            controller.transition(State.FINISH, f"solver failed: {type(exc).__name__}")
            summary = f"Solver could not produce a feasible candidate ({type(exc).__name__}); no output published."
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="infeasible", summary=summary)
            return result
        token.raise_if_cancelled()

        controller.transition(State.STAGE, "candidate produced; rendering staged files")
        try:
            staged: list[StagedFile] = render_candidate(contract, candidate)
        except RenderError as exc:
            controller.transition(State.FINISH, f"render failed: {exc}")
            summary = f"Rendering failed ({type(exc).__name__}); no output published."
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="render_failed", summary=summary)
            return result
        token.raise_if_cancelled()

        controller.transition(State.VERIFY, "staged files rendered; independent verification")
        verdict = verify_candidate(contract, instance, candidate.id,
                                   [ReopenedFile(s.path, s.data) for s in staged])
        if verdict["verdict"] != "pass":
            codes = ",".join(f["code"] for f in verdict.get("findings", []))
            controller.transition(State.FINISH, f"verification failed: {codes}")
            summary = f"Staged verification failed ({codes}); no output published."
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="verification_failed", summary=summary, verdict=verdict)
            return result
        token.raise_if_cancelled()

        controller.transition(State.PUBLISH, "candidate verified; publishing with readback")
        pub = await publish_staged(bridge, contract, instance, staged, candidate.id)
        if not pub.ok:
            controller.transition(State.FINISH, f"publish failed: {pub.reason}")
            summary = (f"Publication failed ({pub.reason}); "
                       "previous confirmed output preserved if one existed.")
            finalizer.update_summary(summary)
            await finalizer.finish(summary)
            result.update(status="publish_failed", summary=summary,
                          verdict=pub.verdict, preserved_previous=pub.preserved_previous)
            return result

        controller.update_best(candidate, True)
        controller.transition(State.ACT, "no app mutations required for this contract")
        controller.transition(State.FINISH, "deliverable confirmed; finalizing")
        summary = _summary_for(contract, candidate, pub.confirmed_paths, pub.verdict)
        finalizer.update_summary(summary)
        await finalizer.finish(summary)
        result.update(status="ok", confirmed_paths=pub.confirmed_paths,
                      verdict=pub.verdict, summary=summary)
        return result
    except asyncio.CancelledError:
        # Cancellation: do not perform new operations; send cached summary once.
        summary = finalizer.summary or "Cancelled; no confirmed deliverables."
        try:
            await finalizer.finish()
        except Exception:
            pass
        result.update(status="cancelled", cancelled=True,
                      summary=finalizer.last_sent_summary,
                      confirmed_paths=[])
        return result
    except Exception as exc:  # isolate unexpected failures; preserve confirmed output
        try:
            if controller.state not in (State.FINISH,):
                controller.transition(State.FINISH, f"unexpected error: {type(exc).__name__}")
        except Exception:
            pass
        summary = (f"Run stopped on {type(exc).__name__}; "
                   "previous confirmed output preserved.")
        finalizer.update_summary(summary)
        try:
            await finalizer.finish(summary)
        except Exception:
            pass
        result.update(status="error", summary=finalizer.last_sent_summary)
        return result
    finally:
        if watcher is not None:
            watcher.cancel()
            try:
                await watcher
            except BaseException:
                pass
        result["done_count"] = finalizer.done_count
        result["state_history"] = [(a.value, b.value, why) for a, b, why in controller.history]
        if not result.get("summary"):
            result["summary"] = finalizer.last_sent_summary
        if finalizer.done_count:
            result["done_count"] = finalizer.done_count
