"""Replay determinism test using Temporal's Replayer."""

from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from tollgate.action import Action, canonical_digest
from tollgate.activities import ExecuteActionInput, configure_runtime
from tollgate.client import ALL_ACTIVITIES, ALL_WORKFLOWS, send_decision, start_gate
from tollgate.workflow import ApprovalGateWorkflow


async def test_workflow_history_replays_deterministically() -> None:
    async def fake_exec(inp: ExecuteActionInput) -> dict:
        return {"po_id": 42, "digest": inp.digest}

    configure_runtime(executor=fake_exec)
    action = Action(
        action_type="purchase_order",
        payload={
            "vendor": "Acme Corp",
            "amount": 50000.0,
            "currency": "USD",
            "description": "Replay test PO",
        },
        requester="agent-1",
        idempotency_key="replay-po-1",
    )
    digest = canonical_digest(action)

    async with (
        await WorkflowEnvironment.start_time_skipping() as env,
        Worker(
            env.client,
            task_queue="replay-q",
            workflows=ALL_WORKFLOWS,
            activities=ALL_ACTIVITIES,
        ),
    ):
        handle = await start_gate(
            env.client,
            action,
            tier="require_2",
            required_approvals=2,
            allowlist=["alice", "bob"],
            task_queue="replay-q",
        )
        await send_decision(
            env.client, handle.id, approver="alice", decision="approve", digest=digest
        )
        await send_decision(
            env.client, handle.id, approver="bob", decision="approve", digest=digest
        )
        result = await handle.result()
        assert result.state == "EXECUTED"

        history = await handle.fetch_history()

    replayer = Replayer(workflows=[ApprovalGateWorkflow])
    await replayer.replay_workflow(history)
