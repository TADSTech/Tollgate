"""Security and lifecycle tests for ApprovalGateWorkflow."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from tollgate.action import Action, canonical_digest
from tollgate.activities import ExecuteActionInput, NotifyInput, configure_runtime
from tollgate.client import ALL_ACTIVITIES, ALL_WORKFLOWS, get_status, send_decision, start_gate


def _sample_action(requester: str = "agent-1", amount: float = 5000.0) -> Action:
    return Action(
        action_type="purchase_order",
        payload={
            "vendor": "Acme Corp",
            "amount": amount,
            "currency": "USD",
            "description": "Cloud servers",
        },
        requester=requester,
        idempotency_key=f"po-{amount}-{requester}",
    )


@pytest.fixture
async def temporal_env():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


async def test_valid_single_approval_executes_once(temporal_env: WorkflowEnvironment) -> None:
    executions: list[ExecuteActionInput] = []

    async def fake_exec(inp: ExecuteActionInput) -> dict:
        executions.append(inp)
        return {"po_id": 1}

    configure_runtime(executor=fake_exec)
    action = _sample_action()
    digest = canonical_digest(action)

    async with Worker(
        temporal_env.client,
        task_queue="test-q",
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        handle = await start_gate(
            temporal_env.client,
            action,
            tier="require_1",
            required_approvals=1,
            allowlist=["alice", "bob"],
            task_queue="test-q",
        )
        await send_decision(
            temporal_env.client, handle.id, approver="alice", decision="approve", digest=digest
        )
        result = await handle.result()

    assert result.state == "EXECUTED"
    assert result.approvals == ["alice"]
    assert len(executions) == 1
    assert executions[0].digest == digest


async def test_two_approvers_and_duplicate_vote_ignored(temporal_env: WorkflowEnvironment) -> None:
    executions: list[ExecuteActionInput] = []

    async def fake_exec(inp: ExecuteActionInput) -> dict:
        executions.append(inp)
        return {"po_id": 2}

    configure_runtime(executor=fake_exec)
    action = _sample_action(amount=50000.0)
    digest = canonical_digest(action)

    async with Worker(
        temporal_env.client,
        task_queue="test-q",
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        handle = await start_gate(
            temporal_env.client,
            action,
            tier="require_2",
            required_approvals=2,
            allowlist=["alice", "bob"],
            task_queue="test-q",
        )
        # Alice votes twice -> should count only once
        await send_decision(
            temporal_env.client, handle.id, approver="alice", decision="approve", digest=digest
        )
        await send_decision(
            temporal_env.client, handle.id, approver="alice", decision="approve", digest=digest
        )
        status = await get_status(temporal_env.client, handle.id)
        assert status.state == "PENDING"
        assert status.approvals == ["alice"]

        # Bob provides second unique approval
        await send_decision(
            temporal_env.client, handle.id, approver="bob", decision="approve", digest=digest
        )
        result = await handle.result()

    assert result.state == "EXECUTED"
    assert result.approvals == ["alice", "bob"]
    assert len(executions) == 1


async def test_self_approval_stranger_and_tampered_digest_ignored(
    temporal_env: WorkflowEnvironment,
) -> None:
    executions: list[ExecuteActionInput] = []

    async def fake_exec(inp: ExecuteActionInput) -> dict:
        executions.append(inp)
        return {"po_id": 3}

    configure_runtime(executor=fake_exec)
    action = _sample_action(requester="alice")
    digest = canonical_digest(action)

    async with Worker(
        temporal_env.client,
        task_queue="test-q",
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        handle = await start_gate(
            temporal_env.client,
            action,
            tier="require_1",
            required_approvals=1,
            allowlist=["alice", "bob"],
            task_queue="test-q",
        )
        # 1. Self-approval ignored even though alice is on allowlist
        await send_decision(
            temporal_env.client, handle.id, approver="alice", decision="approve", digest=digest
        )
        # 2. Stranger ignored
        await send_decision(
            temporal_env.client, handle.id, approver="mallory", decision="approve", digest=digest
        )
        # 3. Tampered digest ignored
        await send_decision(
            temporal_env.client,
            handle.id,
            approver="bob",
            decision="approve",
            digest="0" * 64,
        )
        status = await get_status(temporal_env.client, handle.id)
        assert status.state == "PENDING"
        assert status.approvals == []
        assert len(executions) == 0

        # Valid approval from Bob succeeds
        await send_decision(
            temporal_env.client, handle.id, approver="bob", decision="approve", digest=digest
        )
        result = await handle.result()

    assert result.state == "EXECUTED"
    assert len(executions) == 1


async def test_rejection_and_expiry_never_execute(temporal_env: WorkflowEnvironment) -> None:
    executions: list[ExecuteActionInput] = []

    async def fake_exec(inp: ExecuteActionInput) -> dict:
        executions.append(inp)
        return {"po_id": 4}

    configure_runtime(executor=fake_exec)
    a1 = _sample_action(requester="agent-1", amount=1000.0)
    a2 = _sample_action(requester="agent-2", amount=2000.0)

    async with Worker(
        temporal_env.client,
        task_queue="test-q",
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        # Rejection case
        h1 = await start_gate(
            temporal_env.client,
            a1,
            tier="require_1",
            required_approvals=1,
            allowlist=["alice"],
            task_queue="test-q",
        )
        await send_decision(
            temporal_env.client,
            h1.id,
            approver="alice",
            decision="reject",
            digest=canonical_digest(a1),
        )
        r1 = await h1.result()
        assert r1.state == "REJECTED"
        assert r1.rejected_by == "alice"

        # Expiry case (time-skipping)
        h2 = await start_gate(
            temporal_env.client,
            a2,
            tier="require_1",
            required_approvals=1,
            allowlist=["alice"],
            timeout_seconds=60,
            task_queue="test-q",
        )
        await asyncio.sleep(0.05)
        await temporal_env.sleep(timedelta(seconds=61))
        r2 = await h2.result()
        assert r2.state == "EXPIRED"

    assert len(executions) == 0


async def test_auto_approve_and_deny_and_notification_fail_closed(
    temporal_env: WorkflowEnvironment,
) -> None:
    executions: list[ExecuteActionInput] = []

    async def fake_exec(inp: ExecuteActionInput) -> dict:
        executions.append(inp)
        return {"po_id": 5}

    configure_runtime(executor=fake_exec)

    async with Worker(
        temporal_env.client,
        task_queue="test-q",
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        # Auto approve
        h_auto = await start_gate(
            temporal_env.client,
            _sample_action(amount=50.0),
            tier="auto_approve",
            required_approvals=0,
            allowlist=[],
            task_queue="test-q",
        )
        r_auto = await h_auto.result()
        assert r_auto.state == "EXECUTED"
        assert len(executions) == 1

        # Deny
        h_deny = await start_gate(
            temporal_env.client,
            _sample_action(amount=2_000_000.0),
            tier="deny",
            required_approvals=0,
            allowlist=[],
            task_queue="test-q",
        )
        r_deny = await h_deny.result()
        assert r_deny.state == "DENIED"
        assert len(executions) == 1

        # Notification failure -> fail closed
        async def broken_notifier(_inp: NotifyInput) -> None:
            raise RuntimeError("Slack down")

        configure_runtime(executor=fake_exec, notifier=broken_notifier)
        h_fail = await start_gate(
            temporal_env.client,
            _sample_action(amount=500.0),
            tier="require_1",
            required_approvals=1,
            allowlist=["alice"],
            task_queue="test-q",
        )
        r_fail = await h_fail.result()
        assert r_fail.state == "FAILED"
        assert r_fail.error is not None and "notification_failed" in r_fail.error
        assert len(executions) == 1
