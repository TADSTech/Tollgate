"""End-to-end tests for @gated: approve, deny, timeout, duplicates, default policy."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from tollgate import runtime
from tollgate.gate_workflow import (
    AuditEvent,
    Decision,
    GateRequest,
    GateWorkflow,
    audit_activity,
    notify_activity,
    resolved_activity,
)
from tollgate.mock_approver import MockApprover
from tollgate.policy import parse_policy
from tollgate.sdk import (
    ActionDenied,
    ApprovalTimedOut,
    DuplicateExecution,
    Tollgate,
)

POLICY = parse_policy(
    """
default:
  rule: require_approval
  approvers: [alice]
  timeout_seconds: 30
rules:
  - match: read_file
    rule: auto_approve
  - match: send_refund
    rule: require_approval
    approvers: [alice, bob]
    timeout_seconds: 30
    redact: [card_number]
  - match: wipe_*
    rule: always_deny
  - match: slow_thing
    rule: require_approval
    approvers: [alice]
    timeout_seconds: 1
"""
)


@dataclass
class MemoryAudit:
    events: list[AuditEvent] = field(default_factory=list)

    def write(self, event: AuditEvent) -> None:
        self.events.append(event)

    def names(self) -> list[str]:
        return [e.event for e in self.events]


@dataclass
class Rig:
    env: WorkflowEnvironment
    tg: Tollgate
    audit: MemoryAudit
    approver_calls: list[GateRequest]
    answer: dict[str, tuple[str, float] | None]


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    async with await WorkflowEnvironment.start_time_skipping() as env:
        audit = MemoryAudit()
        answers: dict[str, tuple[str, float] | None] = {}
        seen: list[GateRequest] = []

        def script(req: GateRequest) -> tuple[str, float] | None:
            seen.append(req)
            return answers.get(req.action)

        approver = MockApprover(env.client, "alice", script=script)
        runtime.configure(notifier=approver, audit=audit)
        tg = Tollgate(env.client, POLICY, agent="agent-1", task_queue="test-q")
        async with Worker(
            env.client,
            task_queue="test-q",
            workflows=[GateWorkflow],
            activities=[notify_activity, resolved_activity, audit_activity],
        ):
            yield Rig(env, tg, audit, seen, answers)
        runtime.configure()


async def test_approve_runs_action_once(rig: Rig) -> None:
    ran: list[float] = []
    rig.answer["send_refund"] = ("approve", 0)

    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        ran.append(amount)
        return "refunded"

    assert await send_refund(25.0, "4111111111111111", tollgate_key="r1") == "refunded"
    await rig.env.client.get_workflow_handle("tollgate-r1").result()
    assert ran == [25.0]
    assert rig.audit.names() == [
        "REQUESTED",
        "NOTIFIED",
        "DECIDED",
        "EXECUTION_CLAIMED",
        "EXECUTED",
    ]
    # Secrets are redacted before leaving the caller, so audit and approvers never see them.
    assert rig.approver_calls[0].args["card_number"] == "[REDACTED]"
    assert "4111" not in repr(rig.audit.events)


async def test_deny_raises_and_does_not_run(rig: Rig) -> None:
    ran: list[int] = []
    rig.answer["send_refund"] = ("deny", 0)

    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        ran.append(1)
        return "refunded"

    with pytest.raises(ActionDenied) as info:
        await send_refund(25.0, "4111")
    assert info.value.decided_by == "alice"
    assert not isinstance(info.value, ApprovalTimedOut)
    assert ran == []


async def test_timeout_defaults_to_deny(rig: Rig) -> None:
    ran: list[int] = []

    @rig.tg.gated()
    async def slow_thing() -> None:
        ran.append(1)

    # No answer scripted: nobody responds.
    with pytest.raises(ApprovalTimedOut):
        await slow_thing(tollgate_key="t1")
    await rig.env.client.get_workflow_handle("tollgate-t1").result()
    assert ran == []
    assert "DECIDED" in rig.audit.names()


async def test_always_deny_never_notifies(rig: Rig) -> None:
    @rig.tg.gated(risk="high")
    async def wipe_disk() -> None:
        raise AssertionError("must not run")

    with pytest.raises(ActionDenied):
        await wipe_disk()
    assert rig.approver_calls == []


async def test_auto_approve_runs_without_human(rig: Rig) -> None:
    @rig.tg.gated(risk="low")
    async def read_file(path: str) -> str:
        return f"contents of {path}"

    assert await read_file("notes.txt") == "contents of notes.txt"
    assert rig.approver_calls == []


async def test_unknown_action_uses_default_policy(rig: Rig) -> None:
    ran: list[int] = []
    rig.answer["mystery_tool"] = ("deny", 0)

    @rig.tg.gated()
    async def mystery_tool() -> None:
        ran.append(1)

    with pytest.raises(ActionDenied):
        await mystery_tool()
    assert rig.approver_calls[0].rule == "default"
    assert rig.approver_calls[0].approvers == ["alice"]
    assert ran == []


async def test_duplicate_signal_and_retry_run_once(rig: Rig) -> None:
    ran: list[int] = []
    rig.answer["send_refund"] = ("approve", 0)

    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        ran.append(1)
        await asyncio.sleep(0.3)
        return "ok"

    key = "refund-123"
    first = asyncio.create_task(send_refund(5.0, "x", tollgate_key=key))
    await asyncio.sleep(0.1)
    # Late duplicate click from Slack: same workflow, extra approve and a deny.
    handle = rig.env.client.get_workflow_handle(f"tollgate-{key}")
    await handle.signal(GateWorkflow.decide, Decision("bob", "approve"))
    await handle.signal(GateWorkflow.decide, Decision("alice", "deny"))
    # Agent retry with the same key while the first call is still running.
    with pytest.raises(DuplicateExecution):
        await send_refund(5.0, "x", tollgate_key=key)

    assert await first == "ok"
    assert ran == [1]
    # Retry after the workflow finished is also refused.
    with pytest.raises(DuplicateExecution):
        await send_refund(5.0, "x", tollgate_key=key)
    assert ran == [1]


async def test_non_approver_and_self_approval_are_ignored(rig: Rig) -> None:
    rig.answer["send_refund"] = None  # nobody answers on their own
    tg = Tollgate(rig.env.client, POLICY, agent="bob", task_queue="test-q")

    @tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        return "ok"

    key = "refund-xyz"
    task = asyncio.create_task(send_refund(1.0, "x", tollgate_key=key))
    await asyncio.sleep(0.2)
    handle = rig.env.client.get_workflow_handle(f"tollgate-{key}")
    await handle.signal(GateWorkflow.decide, Decision("mallory", "approve"))
    await handle.signal(GateWorkflow.decide, Decision("bob", "approve"))
    assert await handle.query(GateWorkflow.state) == "PENDING"
    await handle.signal(GateWorkflow.decide, Decision("alice", "approve"))
    assert await task == "ok"
    await handle.result()
    reasons = [e.details["reason"] for e in rig.audit.events if e.event == "DECISION_REJECTED"]
    assert reasons == ["not_an_approver", "self_approval"]
