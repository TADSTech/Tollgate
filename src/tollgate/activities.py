"""Temporal activities for side effects: notifications, token minting, execution, audit."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from temporalio import activity


@dataclass
class NotifyInput:
    workflow_id: str
    action: dict[str, Any]
    digest: str
    required_approvals: int
    allowlist: list[str]


@dataclass
class MintTokenInput:
    digest: str
    approvers: list[str]


@dataclass
class ExecuteActionInput:
    action: dict[str, Any]
    digest: str
    token: str


class ActivityRuntime:
    """Pluggable runtime handlers used by Temporal activities."""

    def __init__(self) -> None:
        self.notifier: Callable[[NotifyInput], Awaitable[None]] | None = None
        self.token_minter: Callable[[MintTokenInput], dict[str, str]] | None = None
        self.executor: Callable[[ExecuteActionInput], Awaitable[dict[str, Any]]] | None = None
        self.audit_sink: Callable[[dict[str, Any]], None] | None = None


_runtime = ActivityRuntime()


def configure_runtime(
    *,
    notifier: Callable[[NotifyInput], Awaitable[None]] | None = None,
    token_minter: Callable[[MintTokenInput], dict[str, str]] | None = None,
    executor: Callable[[ExecuteActionInput], Awaitable[dict[str, Any]]] | None = None,
    audit_sink: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """Configure activity handlers for the current worker process."""
    _runtime.notifier = notifier
    _runtime.token_minter = token_minter
    _runtime.executor = executor
    _runtime.audit_sink = audit_sink


@activity.defn
async def notify_approvers_activity(inp: NotifyInput) -> None:
    if _runtime.notifier is not None:
        await _runtime.notifier(inp)


@activity.defn
async def mint_token_activity(inp: MintTokenInput) -> dict[str, str]:
    if _runtime.token_minter is not None:
        return _runtime.token_minter(inp)
    # Fallback stub until M3 token minter is configured
    return {"jti": f"stub-{inp.digest[:12]}", "token": f"stub-token-{inp.digest[:12]}"}


@activity.defn
async def execute_action_activity(inp: ExecuteActionInput) -> dict[str, Any]:
    if _runtime.executor is not None:
        return await _runtime.executor(inp)
    return {"status": "ok", "idempotency_key": inp.action["idempotency_key"]}


@activity.defn
async def append_audit_activity(entry: dict[str, Any]) -> None:
    if _runtime.audit_sink is not None:
        _runtime.audit_sink(entry)
