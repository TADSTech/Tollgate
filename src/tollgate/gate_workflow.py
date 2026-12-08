"""Durable workflow behind a gated agent action.

The workflow only decides. It never sees real arguments, only the redacted
display copy, and it never runs the action. The caller runs the action after
winning the single `claim` update, which is what makes execution at-most-once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

CLAIM_TIMEOUT = timedelta(minutes=10)
EXECUTION_TIMEOUT = timedelta(hours=1)

PENDING = "PENDING"
APPROVED = "APPROVED"
DENIED = "DENIED"
TIMED_OUT = "TIMED_OUT"


@dataclass
class GateRequest:
    """What the workflow knows about a request. Arguments are already redacted."""

    request_id: str
    action: str
    args: dict[str, Any]
    agent: str
    risk: str
    rule: str
    mode: str  # auto_approve | require_approval | always_deny
    approvers: list[str]
    timeout_seconds: int
    allow_self_approve: bool = False


@dataclass
class Decision:
    """Approver decision, sent as a signal. `decision` is 'approve' or 'deny'."""

    approver: str
    decision: str


@dataclass
class Outcome:
    """Result of the approval step."""

    state: str  # APPROVED | DENIED | TIMED_OUT
    reason: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None


@dataclass
class ExecReport:
    """Caller's report after running (or failing to run) the action."""

    ok: bool
    error: str | None = None


@dataclass
class AuditEvent:
    """One audit record emitted by the workflow."""

    request_id: str
    event: str
    at: str
    details: dict[str, Any] = field(default_factory=dict)


@activity.defn
async def notify_activity(request: GateRequest) -> None:
    from tollgate.runtime import runtime

    if runtime.notifier is not None:
        await runtime.notifier.notify(request)


@dataclass
class Resolved:
    """Payload for the resolved notification."""

    request: GateRequest
    outcome: Outcome


@activity.defn
async def resolved_activity(arg: Resolved) -> None:
    """Tell the notifier a request was resolved."""
    from tollgate.runtime import runtime

    if runtime.notifier is not None:
        await runtime.notifier.resolved(arg.request, arg.outcome)


@activity.defn
async def audit_activity(event: AuditEvent) -> None:
    from tollgate.runtime import runtime

    if runtime.audit is not None:
        runtime.audit.write(event)


@workflow.defn
class GateWorkflow:
    """Approval gate for one agent action."""

    def __init__(self) -> None:
        self._request: GateRequest | None = None
        self._state = PENDING
        self._outcome: Outcome | None = None
        self._claimed = False
        self._report: ExecReport | None = None
        self._pending_audit: list[AuditEvent] = []

    def _event(self, name: str, **details: Any) -> None:
        assert self._request is not None
        self._pending_audit.append(
            AuditEvent(
                request_id=self._request.request_id,
                event=name,
                at=workflow.now().isoformat(),
                details=details,
            )
        )

    async def _flush_audit(self) -> None:
        events, self._pending_audit = self._pending_audit, []
        for ev in events:
            await workflow.execute_activity(
                audit_activity,
                ev,
                start_to_close_timeout=timedelta(seconds=15),
                retry_policy=RetryPolicy(maximum_attempts=5),
            )

    @workflow.signal
    def decide(self, decision: Decision) -> None:
        """Handle an approver click. Only the first valid decision counts."""
        req = self._request
        if req is None or self._state != PENDING:
            if req is not None:
                self._event("DECISION_IGNORED", approver=decision.approver, reason="not_pending")
            return
        if decision.approver not in req.approvers:
            self._event("DECISION_REJECTED", approver=decision.approver, reason="not_an_approver")
            return
        if decision.approver == req.agent and not req.allow_self_approve:
            self._event("DECISION_REJECTED", approver=decision.approver, reason="self_approval")
            return
        if decision.decision not in ("approve", "deny"):
            self._event("DECISION_REJECTED", approver=decision.approver, reason="bad_decision")
            return

        state = APPROVED if decision.decision == "approve" else DENIED
        self._outcome = Outcome(
            state=state,
            reason=None if state == APPROVED else "denied_by_approver",
            decided_by=decision.approver,
            decided_at=workflow.now().isoformat(),
        )
        self._state = state

    @workflow.update
    async def await_outcome(self) -> Outcome:
        """Block until the approval step resolves."""
        await workflow.wait_condition(lambda: self._outcome is not None)
        assert self._outcome is not None
        return self._outcome

    @workflow.update
    def claim(self) -> bool:
        """Return True exactly once, to the caller that may run the approved action."""
        if self._state != APPROVED or self._claimed:
            return False
        self._claimed = True
        return True

    @workflow.signal
    def report(self, report: ExecReport) -> None:
        if self._claimed and self._report is None:
            self._report = report

    @workflow.query
    def state(self) -> str:
        return self._state

    def _resolve(self, state: str, reason: str | None, by: str | None) -> None:
        self._state = state
        self._outcome = Outcome(
            state=state, reason=reason, decided_by=by, decided_at=workflow.now().isoformat()
        )

    @workflow.run
    async def run(self, request: GateRequest) -> Outcome:
        self._request = request
        self._event(
            "REQUESTED",
            action=request.action,
            args=request.args,
            agent=request.agent,
            risk=request.risk,
            rule=request.rule,
            mode=request.mode,
        )

        if request.mode == "always_deny":
            self._resolve(DENIED, "policy_always_deny", "policy")
        elif request.mode == "auto_approve":
            self._resolve(APPROVED, None, "policy")
        else:
            try:
                await workflow.execute_activity(
                    notify_activity,
                    request,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                )
            except ActivityError:
                # Fail closed: if no human can be reached, nothing runs.
                self._resolve(DENIED, "notification_failed", "system")
            else:
                self._event("NOTIFIED", approvers=request.approvers)
                try:
                    await workflow.wait_condition(
                        lambda: self._state != PENDING,
                        timeout=timedelta(seconds=request.timeout_seconds),
                    )
                except TimeoutError:
                    self._resolve(TIMED_OUT, "no_response_default_deny", "system")

        assert self._outcome is not None
        self._event(
            "DECIDED",
            state=self._outcome.state,
            decided_by=self._outcome.decided_by,
            reason=self._outcome.reason,
        )
        await self._flush_audit()
        if request.mode == "require_approval":
            await self._notify_resolved(request)

        if self._outcome.state == APPROVED:
            await self._await_execution()
        await self._flush_audit()
        return self._outcome

    async def _notify_resolved(self, request: GateRequest) -> None:
        assert self._outcome is not None
        try:
            await workflow.execute_activity(
                resolved_activity,
                Resolved(request, self._outcome),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
        except ActivityError:
            self._event("RESOLVE_NOTIFY_FAILED")

    async def _await_execution(self) -> None:
        try:
            await workflow.wait_condition(lambda: self._claimed, timeout=CLAIM_TIMEOUT)
        except TimeoutError:
            self._event("NEVER_CLAIMED")
            return
        self._event("EXECUTION_CLAIMED")
        try:
            await workflow.wait_condition(
                lambda: self._report is not None, timeout=EXECUTION_TIMEOUT
            )
        except TimeoutError:
            self._event("EXECUTION_UNREPORTED")
            return
        assert self._report is not None
        if self._report.ok:
            self._event("EXECUTED")
        else:
            self._event("EXECUTION_FAILED", error=self._report.error)
