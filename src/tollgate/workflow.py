"""Deterministic Temporal workflow for durable human approvals."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from tollgate.activities import (
        ExecuteActionInput,
        MintTokenInput,
        NotifyInput,
        append_audit_activity,
        execute_action_activity,
        mint_token_activity,
        notify_approvers_activity,
    )


@dataclass
class GateInput:
    """Input parameters for ApprovalGateWorkflow."""

    action: dict[str, Any]
    digest: str
    tier: str
    required_approvals: int
    allowlist: list[str]
    timeout_seconds: int = 3600
    identity_map: dict[str, str] = field(default_factory=dict)


@dataclass
class GateDecision:
    """Signal payload sent by an approver channel."""

    approver: str
    decision: str  # "approve" or "reject"
    digest: str


@dataclass
class GateStatus:
    """Queryable and final state of an approval gate."""

    state: str  # PENDING, APPROVED, REJECTED, EXPIRED, DENIED, EXECUTED, FAILED
    digest: str
    approvals: list[str] = field(default_factory=list)
    required_approvals: int = 1
    rejected_by: str | None = None
    token_id: str | None = None
    execution_result: dict[str, Any] | None = None
    error: str | None = None


@workflow.defn
class ApprovalGateWorkflow:
    """Durable approval gate. Strictly free of non-deterministic I/O."""

    def __init__(self) -> None:
        self._state = "PENDING"
        self._digest = ""
        self._requester = ""
        self._allowlist: set[str] = set()
        self._identity_map: dict[str, str] = {}
        self._required_approvals = 1
        self._approvals: list[str] = []
        self._rejected_by: str | None = None
        self._token_id: str | None = None
        self._execution_result: dict[str, Any] | None = None
        self._error: str | None = None

    @workflow.signal
    def decide(self, decision: GateDecision) -> None:
        """Process an approval or rejection signal with security checks."""
        if self._state != "PENDING":
            return

        canonical_approver = self._identity_map.get(decision.approver, decision.approver)

        # 1. No self-approval
        if canonical_approver == self._requester:
            return
        # 2. Approver must be on allowlist
        if canonical_approver not in self._allowlist:
            return
        # 3. Digest must match the original action
        if decision.digest != self._digest:
            return

        if decision.decision == "reject":
            self._state = "REJECTED"
            self._rejected_by = canonical_approver
            return

        if decision.decision == "approve":
            # 4. De-duplicate votes per canonical approver
            if canonical_approver in self._approvals:
                return
            self._approvals.append(canonical_approver)
            if len(self._approvals) >= self._required_approvals:
                self._state = "APPROVED"

    @workflow.query
    def status(self) -> GateStatus:
        """Return current workflow state."""
        return GateStatus(
            state=self._state,
            digest=self._digest,
            approvals=list(self._approvals),
            required_approvals=self._required_approvals,
            rejected_by=self._rejected_by,
            token_id=self._token_id,
            execution_result=self._execution_result,
            error=self._error,
        )

    async def _record_audit(self, event_type: str, details: dict[str, Any]) -> None:
        await workflow.execute_activity(
            append_audit_activity,
            {
                "event_type": event_type,
                "workflow_id": workflow.info().workflow_id,
                "digest": self._digest,
                "state": self._state,
                "details": details,
            },
            start_to_close_timeout=timedelta(seconds=15),
        )

    @workflow.run
    async def run(self, gate_input: GateInput) -> GateStatus:
        """Execute the approval lifecycle."""
        self._digest = gate_input.digest
        self._requester = gate_input.action["requester"]
        self._allowlist = set(gate_input.allowlist)
        self._identity_map = dict(gate_input.identity_map)
        self._required_approvals = gate_input.required_approvals

        await self._record_audit(
            "REQUEST_RECEIVED",
            {"action": gate_input.action, "tier": gate_input.tier},
        )

        if gate_input.tier == "deny":
            self._state = "DENIED"
            await self._record_audit("REQUEST_DENIED", {"reason": "policy_deny"})
            return self.status()

        if gate_input.tier == "auto_approve" or gate_input.required_approvals <= 0:
            self._state = "APPROVED"
        else:
            try:
                await workflow.execute_activity(
                    notify_approvers_activity,
                    NotifyInput(
                        workflow_id=workflow.info().workflow_id,
                        action=gate_input.action,
                        digest=self._digest,
                        required_approvals=self._required_approvals,
                        allowlist=list(gate_input.allowlist),
                    ),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                )
            except ActivityError as exc:
                # Fail closed: notification failure must never result in execution
                self._state = "FAILED"
                self._error = f"notification_failed: {exc}"
                await self._record_audit("NOTIFICATION_FAILED", {"error": self._error})
                return self.status()

            try:
                await workflow.wait_condition(
                    lambda: self._state != "PENDING",
                    timeout=timedelta(seconds=gate_input.timeout_seconds),
                )
            except TimeoutError:
                self._state = "EXPIRED"
                await self._record_audit("REQUEST_EXPIRED", {})
                return self.status()

        if self._state == "REJECTED":
            await self._record_audit("REQUEST_REJECTED", {"rejected_by": self._rejected_by})
            return self.status()

        # Approved: mint single-use token and execute action
        token_result = await workflow.execute_activity(
            mint_token_activity,
            MintTokenInput(
                digest=self._digest,
                approvers=list(self._approvals),
            ),
            start_to_close_timeout=timedelta(seconds=15),
        )
        self._token_id = token_result["jti"]
        await self._record_audit(
            "TOKEN_MINTED",
            {"jti": self._token_id, "approvers": list(self._approvals)},
        )

        try:
            exec_result = await workflow.execute_activity(
                execute_action_activity,
                ExecuteActionInput(
                    action=gate_input.action,
                    digest=self._digest,
                    token=token_result["token"],
                ),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
            self._state = "EXECUTED"
            self._execution_result = exec_result
            await self._record_audit("ACTION_EXECUTED", {"result": exec_result})
        except ActivityError as exc:
            self._state = "FAILED"
            self._error = f"execution_failed: {exc}"
            await self._record_audit("EXECUTION_FAILED", {"error": self._error})

        return self.status()
