"""Scoped app/MCP transaction policy (receipts and reconciliation).

MCP wire support builds on TaskBridge.http (advertised URLs only). The
policy enforces read-before-write, stable idempotency keys, and confirmed
receipts; a successful transport call alone never confirms a mutation.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .bridge import TaskBridge, ScopeDenied
from .contracts import Receipt, validate_receipt


class AppPolicy:
    def __init__(self, bridge: TaskBridge):
        self.bridge = bridge
        self.advertised: set[str] = set()
        self.receipts: dict[str, Receipt] = {}

    def advertise_tools(self, names: list[str]) -> None:
        self.advertised.update(str(n) for n in names)

    def require_tool(self, tool: str) -> None:
        if tool not in self.advertised:
            raise ScopeDenied(f"unadvertised app tool: {tool!r}")

    @staticmethod
    def action_key(intent: str, target: str, operation: str, payload: Any) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        raw = "|".join([intent, target, operation, canonical]).encode("utf-8")
        return "k-" + hashlib.sha256(raw).hexdigest()[:32]

    def plan(self, *, intent: str, target: str, operation: str,
             precondition: str, postcondition: str, payload: Any) -> Receipt:
        key = self.action_key(intent, target, operation, payload)
        receipt = Receipt(intent=intent, target=target, operation=operation,
                          precondition=precondition, key=key,
                          postcondition=postcondition, state="planned", observation=None)
        validate_receipt(receipt.as_dict())
        self.receipts[key] = receipt
        return receipt

    def mark_pending(self, receipt: Receipt) -> None:
        receipt.state = "pending"
        validate_receipt(receipt.as_dict())

    def confirm(self, receipt: Receipt, observation: str) -> None:
        if not isinstance(observation, str) or not observation.strip():
            raise ValueError("confirmed receipt requires a non-empty observation")
        receipt.state = "confirmed"
        receipt.observation = observation[:128]
        validate_receipt(receipt.as_dict())

    def mark_unknown(self, receipt: Receipt, observation: str | None = None) -> None:
        receipt.state = "unknown"
        receipt.observation = (observation or "")[:128] or None
        validate_receipt(receipt.as_dict())

    def mark_failed(self, receipt: Receipt, observation: str | None = None) -> None:
        receipt.state = "failed"
        receipt.observation = (observation or "")[:128] or None
        validate_receipt(receipt.as_dict())

    async def reconcile(self, receipt: Receipt, reader) -> Receipt:
        """Reads the target after an uncertain write and confirms or marks unknown."""
        state = await reader()
        if isinstance(state, str) and state.strip():
            self.confirm(receipt, state.strip())
        elif receipt.state == "pending":
            self.mark_unknown(receipt, "postcondition not observed")
        return receipt
