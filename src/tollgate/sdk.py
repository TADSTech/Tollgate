"""Agent-facing API: wrap a function with `@gated` and it waits for a human decision."""

from __future__ import annotations

import functools
import inspect
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from temporalio.client import Client, WorkflowUpdateFailedError
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import ApplicationError
from temporalio.service import RPCError

from tollgate.gate_workflow import (
    APPROVED,
    TIMED_OUT,
    ExecReport,
    GateRequest,
    GateWorkflow,
    Outcome,
)
from tollgate.policy import Policy
from tollgate.redact import redact_args

DEFAULT_TASK_QUEUE = "tollgate-tasks"
KEY_PARAM = "tollgate_key"

F = TypeVar("F", bound=Callable[..., Awaitable[Any]])
Observer = Callable[[str, dict[str, Any]], None]


class TollgateError(Exception):
    """Base class for Tollgate errors."""


class ActionDenied(TollgateError):
    """The action was not approved. Agents can catch this and carry on."""

    def __init__(self, action: str, reason: str | None, decided_by: str | None) -> None:
        self.action = action
        self.reason = reason
        self.decided_by = decided_by
        who = f" by {decided_by}" if decided_by else ""
        super().__init__(f"action '{action}' denied{who}: {reason or 'no reason given'}")


class ApprovalTimedOut(ActionDenied):
    """Nobody answered in time, so the default (deny) applied."""


class DuplicateExecution(TollgateError):
    """This approved request was already executed (or is being executed) elsewhere."""


class Tollgate:
    """Binds a Temporal client and a policy to the `gated` decorator."""

    def __init__(
        self,
        client: Client,
        policy: Policy,
        *,
        agent: str = "agent",
        task_queue: str = DEFAULT_TASK_QUEUE,
        observer: Observer | None = None,
    ) -> None:
        self.client = client
        self.policy = policy
        self.agent = agent
        self.task_queue = task_queue
        self._observer = observer

    def _emit(self, event: str, **info: Any) -> None:
        if self._observer is not None:
            self._observer(event, info)

    def gated(self, risk: str = "medium", *, action: str | None = None) -> Callable[[F], F]:
        """Decorate an async function so each call needs a decision under the policy.

        Pass `tollgate_key="..."` when calling to make a retry reuse the same request;
        an approved request can run the function only once.
        """
        return _decorate(lambda: self, risk, action)

    async def _run(
        self,
        fn: Callable[..., Awaitable[Any]],
        action: str,
        risk: str,
        arguments: dict[str, Any],
        key: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        resolved = self.policy.resolve(action)
        s = resolved.settings
        request = GateRequest(
            request_id=key,
            action=action,
            args=redact_args(arguments, s.redact),
            agent=self.agent,
            risk=risk,
            rule=resolved.name,
            mode=s.rule,
            approvers=s.approvers,
            timeout_seconds=s.timeout_seconds,
            allow_self_approve=s.allow_self_approve,
        )
        self._emit("requested", action=action, risk=risk, rule=resolved.name, mode=s.rule)

        handle = await self.client.start_workflow(
            GateWorkflow.run,
            request,
            id=f"tollgate-{key}",
            task_queue=self.task_queue,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
        if s.rule == "require_approval":
            self._emit("waiting", action=action, approvers=s.approvers, timeout=s.timeout_seconds)

        try:
            outcome: Outcome = await handle.execute_update(GateWorkflow.await_outcome)
        except (WorkflowUpdateFailedError, RPCError) as exc:
            raise TollgateError(f"could not read decision for '{action}': {exc}") from exc

        if outcome.state != APPROVED:
            self._emit("denied", action=action, by=outcome.decided_by, reason=outcome.reason)
            exc_type = ApprovalTimedOut if outcome.state == TIMED_OUT else ActionDenied
            raise exc_type(action, outcome.reason, outcome.decided_by)
        self._emit("approved", action=action, by=outcome.decided_by)

        try:
            won = await handle.execute_update(GateWorkflow.claim)
        except (WorkflowUpdateFailedError, RPCError, ApplicationError):
            won = False
        if not won:
            raise DuplicateExecution(f"'{action}' request {key} was already executed")

        try:
            result = await fn(*args, **kwargs)
        except BaseException as exc:
            await handle.signal(GateWorkflow.report, ExecReport(ok=False, error=type(exc).__name__))
            self._emit("failed", action=action, error=type(exc).__name__)
            raise
        await handle.signal(GateWorkflow.report, ExecReport(ok=True))
        self._emit("ran", action=action)
        return result


def _decorate(
    get_tollgate: Callable[[], Tollgate], risk: str, action: str | None
) -> Callable[[F], F]:
    def decorator(fn: F) -> F:
        name = action or fn.__name__
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = kwargs.pop(KEY_PARAM, None) or uuid.uuid4().hex
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            tg = get_tollgate()
            return await tg._run(fn, name, risk, dict(bound.arguments), key, args, kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


_default: Tollgate | None = None


def configure(tollgate: Tollgate) -> None:
    """Set the Tollgate instance used by the module-level `gated` decorator."""
    global _default
    _default = tollgate


def _require_default() -> Tollgate:
    if _default is None:
        raise TollgateError(
            "call tollgate.configure(Tollgate(...)) before calling a gated function"
        )
    return _default


def gated(risk: str = "medium", *, action: str | None = None) -> Callable[[F], F]:
    """Module-level `@gated(risk="high")`; resolved against `configure()` at call time."""
    return _decorate(_require_default, risk, action)
