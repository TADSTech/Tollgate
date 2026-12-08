"""Base protocol for approval channels."""

from __future__ import annotations

from typing import Protocol

from tollgate.activities import NotifyInput


class ApprovalChannel(Protocol):
    """Channel that notifies approvers about a pending gate request."""

    async def notify(self, inp: NotifyInput) -> None:
        """Send an approval prompt to approvers."""
        ...
