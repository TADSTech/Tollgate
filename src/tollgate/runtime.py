"""Process-wide hooks that the worker's activities call: the notifier and the audit sink."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from tollgate.gate_workflow import AuditEvent, GateRequest, Outcome


class Notifier(Protocol):
    """Tells humans about a request and, later, how it ended."""

    async def notify(self, request: GateRequest) -> None: ...

    async def resolved(self, request: GateRequest, outcome: Outcome) -> None: ...


class AuditSink(Protocol):
    def write(self, event: AuditEvent) -> None: ...


class Runtime:
    """Holds the notifier and audit sink used by this worker process."""

    def __init__(self) -> None:
        self.notifier: Notifier | None = None
        self.audit: AuditSink | None = None


runtime = Runtime()


def configure(*, notifier: Notifier | None = None, audit: AuditSink | None = None) -> None:
    runtime.notifier = notifier
    runtime.audit = audit
