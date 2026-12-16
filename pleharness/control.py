"""Controller policy: monotonic budget, scope policy, cancellation, states."""

from __future__ import annotations

import asyncio
import time
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

DEFAULT_CAP_SEC = 6 * 3600  # untimed session default from blueprint
ALLOWED_OPERATIONS = frozenset({
    "inspect_workspace", "search_records", "read_span", "propose_facts",
    "propose_plan", "run_solver", "render_candidate", "inspect_findings",
    "query_app", "propose_action",
})


class State(str, Enum):
    INTAKE = "Intake"
    CONTRACT = "Contract"
    RESOLVE = "Resolve"
    SOLVE = "Solve"
    STAGE = "Stage"
    VERIFY = "Verify"
    PUBLISH = "Publish"
    ACT = "Act"
    FINISH = "Finish"


ALLOWED_TRANSITIONS: dict[State, set[State]] = {
    State.INTAKE: {State.CONTRACT, State.FINISH},
    State.CONTRACT: {State.RESOLVE, State.FINISH},
    State.RESOLVE: {State.SOLVE, State.FINISH},
    State.SOLVE: {State.STAGE, State.RESOLVE, State.FINISH},
    State.STAGE: {State.VERIFY, State.SOLVE, State.FINISH},
    State.VERIFY: {State.PUBLISH, State.SOLVE, State.STAGE, State.FINISH},
    State.PUBLISH: {State.ACT, State.VERIFY, State.STAGE, State.FINISH},
    State.ACT: {State.FINISH, State.PUBLISH},
    State.FINISH: set(),
}


class PolicyError(PermissionError):
    pass


class StateTransitionError(RuntimeError):
    pass


class FakeClock:
    """Deterministic monotonic clock for tests."""

    def __init__(self, start: float = 1000.0):
        self.t = float(start)

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> float:
        self.t += float(seconds)
        return self.t


class Budget:
    """Monotonic task budget with reserve and phase thresholds."""

    def __init__(self, total_sec: float | None, *, cap: float = DEFAULT_CAP_SEC,
                 clock: Callable[[], float] = time.monotonic):
        received = cap if total_sec is None else max(0.0, float(total_sec))
        self.total = min(received, cap) if total_sec is not None else cap
        if self.total <= 0:
            self.total = 1.0
        self.cap = cap
        self.clock = clock
        self.start = clock()
        self.deadline = self.start + self.total
        self.reserve = min(0.25 * self.total, max(15.0, 0.10 * self.total))
        self.first_candidate = self.start + 0.30 * self.total
        self.repair_deadline = self.start + 0.70 * self.total
        self.publication_deadline = self.deadline - self.reserve
        # Very short tasks take the direct-file path immediately.
        self.short_task = self.total <= max(120.0, 4.0 * self.reserve)

    def elapsed(self) -> float:
        return self.clock() - self.start

    def remaining(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def in_reserve(self) -> bool:
        return self.remaining() <= self.reserve

    def past_first_candidate(self) -> bool:
        return self.clock() >= self.first_candidate

    def past_repair_deadline(self) -> bool:
        return self.clock() >= self.repair_deadline

    def phase(self) -> str:
        now = self.clock()
        if now >= self.publication_deadline:
            return "reserve"
        if now >= self.repair_deadline:
            return "improve"
        if now >= self.first_candidate:
            return "repair"
        return "first_candidate"

    def call_timeout(self, *, hard_cap: float = 1800.0) -> float:
        """Timeout for one expensive call: remaining minus reserve, floored to 1 s."""
        left = self.remaining() - self.reserve
        if left <= 0:
            return 1.0
        return max(1.0, min(left, hard_cap))

    def can_spend(self, seconds: float = 0.0) -> bool:
        return self.remaining() - seconds > self.reserve


class CancellationToken:
    """Cancellation flag set by the evaluator's cancel frame / transport loop."""

    def __init__(self):
        self._event = asyncio.Event()
        self.reason: str = ""

    def cancel(self, reason: str = "cancelled") -> None:
        if not self._event.is_set():
            self.reason = reason
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> None:
        await self._event.wait()

    def raise_if_cancelled(self) -> None:
        if self.is_set():
            raise asyncio.CancelledError(self.reason or "cancelled")


class ScopePolicy:
    """Trusted root handles, path containment and advertised-app allowlist."""

    def __init__(self, roots: dict[str, str | Path], *, advertised_apps: Iterable[str] = ()):
        self._roots: dict[str, Path] = {}
        for handle, root in roots.items():
            if not isinstance(handle, str) or not handle:
                raise PolicyError("root handle must be a non-empty string")
            self._roots[handle] = Path(root).resolve()
        self._apps: set[str] = set(advertised_apps)

    @property
    def root_handles(self) -> list[str]:
        return sorted(self._roots)

    def set_roots(self, roots: dict[str, str | Path]) -> None:
        self._roots = {h: Path(r).resolve() for h, r in roots.items()}

    def advertise_apps(self, tools: Iterable[str]) -> None:
        self._apps.update(str(t) for t in tools)

    def is_app_advertised(self, tool: str) -> bool:
        return tool in self._apps

    def require_app(self, tool: str) -> None:
        if tool not in self._apps:
            raise PolicyError(f"unadvertised app/tool: {tool!r}")

    def authorize_operation(self, operation: str, *, app_tool: str | None = None) -> None:
        if operation not in ALLOWED_OPERATIONS:
            raise PolicyError(f"unknown/denied operation: {operation!r}")
        if operation in ("query_app", "propose_action") and app_tool is not None:
            self.require_app(app_tool)

    def resolve_path(self, root_handle: str, rel: str) -> Path:
        """Resolves a model-supplied relative path strictly inside a trusted root."""
        if root_handle not in self._roots:
            raise PolicyError(f"unknown root handle: {root_handle!r}")
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise PolicyError("invalid relative path")
        root = self._roots[root_handle]
        p = Path(rel)
        if p.is_absolute():
            raise PolicyError("absolute paths are not accepted from the model")
        candidate = (root / p).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise PolicyError(f"path escapes trusted root: {rel!r}") from None
        # Reject symlinks that resolve outside root (resolve() already follows).
        if candidate == root:
            raise PolicyError("path must name a file/dir below the root")
        return candidate

    def is_inside(self, root_handle: str, absolute_path: str) -> bool:
        if root_handle not in self._roots:
            return False
        try:
            Path(absolute_path).resolve().relative_to(self._roots[root_handle])
            return True
        except ValueError:
            return False


class Finalizer:
    """Guarantees exactly one done frame using the best cached summary."""

    def __init__(self, send_done: Callable[[str], Awaitable[None]],
                 cancel_token: CancellationToken | None = None):
        self._send_done = send_done
        self.cancel_token = cancel_token or CancellationToken()
        self._lock = asyncio.Lock()
        self._sent = False
        self._summary = ""
        self.done_count = 0
        self.last_sent_summary = ""

    def update_summary(self, summary: str) -> None:
        if isinstance(summary, str) and summary:
            self._summary = summary

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def sent(self) -> bool:
        return self._sent

    async def finish(self, summary: str | None = None) -> bool:
        """Sends done once. Cancellation uses cached summary without waiting."""
        if summary:
            self.update_summary(summary)
        async with self._lock:
            if self._sent:
                return False
            text = self._summary or "No confirmed deliverables."
            if self.cancel_token.is_set() and self._summary:
                text = self._summary
            await self._send_done(text)
            self._sent = True
            self.done_count += 1
            self.last_sent_summary = text
            return True


class Controller:
    """State-machine bookkeeping. Only the controller advances state."""

    def __init__(self, budget: Budget, policy: ScopePolicy,
                 cancel_token: CancellationToken | None = None):
        self.budget = budget
        self.policy = policy
        self.cancel_token = cancel_token or CancellationToken()
        self.state = State.INTAKE
        self.history: list[tuple[State, State, str]] = []
        self.best_confirmed: Any = None
        self.summary = ""

    def transition(self, new_state: State, reason: str) -> None:
        if not isinstance(new_state, State):
            raise StateTransitionError("target must be a State")
        if not isinstance(reason, str) or not reason.strip():
            raise StateTransitionError("transition requires a checkable reason")
        if new_state not in ALLOWED_TRANSITIONS[self.state]:
            raise StateTransitionError(f"illegal transition {self.state.value} -> {new_state.value}")
        old = self.state
        self.state = new_state
        self.history.append((old, new_state, reason))

    def check_not_cancelled(self) -> None:
        self.cancel_token.raise_if_cancelled()

    def update_best(self, candidate: Any, verified: bool) -> None:
        if verified:
            self.best_confirmed = candidate
