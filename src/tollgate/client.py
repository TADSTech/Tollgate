"""Client helpers for starting, signaling, and querying Tollgate approval workflows."""

from __future__ import annotations

import uuid

from temporalio.client import Client, WorkflowHandle

from tollgate.action import Action, canonical_digest, validate_action_payload
from tollgate.activities import (
    append_audit_activity,
    execute_action_activity,
    mint_token_activity,
    notify_approvers_activity,
)
from tollgate.workflow import ApprovalGateWorkflow, GateDecision, GateInput, GateStatus

DEFAULT_TASK_QUEUE = "tollgate-tasks"
ALL_WORKFLOWS = [ApprovalGateWorkflow]
ALL_ACTIVITIES = [
    notify_approvers_activity,
    mint_token_activity,
    execute_action_activity,
    append_audit_activity,
]


async def start_gate(
    client: Client,
    action: Action,
    *,
    tier: str,
    required_approvals: int,
    allowlist: list[str],
    timeout_seconds: int = 3600,
    identity_map: dict[str, str] | None = None,
    workflow_id: str | None = None,
    task_queue: str = DEFAULT_TASK_QUEUE,
) -> WorkflowHandle[ApprovalGateWorkflow, GateStatus]:
    """Validate an action and start an ApprovalGateWorkflow."""
    validate_action_payload(action)
    digest = canonical_digest(action)
    wf_id = workflow_id or f"tollgate-{action.action_type}-{uuid.uuid4().hex[:12]}"
    gate_input = GateInput(
        action=action.model_dump(),
        digest=digest,
        tier=tier,
        required_approvals=required_approvals,
        allowlist=allowlist,
        timeout_seconds=timeout_seconds,
        identity_map=identity_map or {},
    )
    return await client.start_workflow(
        ApprovalGateWorkflow.run,
        gate_input,
        id=wf_id,
        task_queue=task_queue,
    )


async def send_decision(
    client: Client,
    workflow_id: str,
    *,
    approver: str,
    decision: str,
    digest: str,
) -> None:
    """Send an approve or reject decision signal to a running gate workflow."""
    handle = client.get_workflow_handle(workflow_id)
    await handle.signal(
        ApprovalGateWorkflow.decide,
        GateDecision(approver=approver, decision=decision, digest=digest),
    )


async def get_status(client: Client, workflow_id: str) -> GateStatus:
    """Query the current status of a gate workflow."""
    handle = client.get_workflow_handle(workflow_id)
    return await handle.query(ApprovalGateWorkflow.status)
