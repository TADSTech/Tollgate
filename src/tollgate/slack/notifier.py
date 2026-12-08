"""Posts approval requests to Slack and updates them when resolved."""

from __future__ import annotations

from typing import Any

from tollgate.gate_workflow import GateRequest, Outcome
from tollgate.slack.blocks import outcome_line, request_blocks, resolved_blocks


class SlackNotifier:
    """Notifier for the worker process. `client` is a slack_sdk AsyncWebClient."""

    def __init__(self, client: Any, channel: str) -> None:
        self.client = client
        self.channel = channel
        self._messages: dict[str, tuple[str, str]] = {}

    async def notify(self, request: GateRequest) -> None:
        resp = await self.client.chat_postMessage(
            channel=self.channel,
            text=f"Approval needed: {request.action} from {request.agent} (risk: {request.risk})",
            blocks=request_blocks(request),
        )
        self._messages[request.request_id] = (resp["channel"], resp["ts"])

    async def resolved(self, request: GateRequest, outcome: Outcome) -> None:
        """Replace the buttons with the result. Covers timeouts, where nobody clicked."""
        location = self._messages.pop(request.request_id, None)
        if location is None:
            return
        channel, ts = location
        await self.client.chat_update(
            channel=channel,
            ts=ts,
            text=outcome_line(outcome, request.timeout_seconds),
            blocks=resolved_blocks(
                request_blocks(request, buttons=False), outcome, request.timeout_seconds
            ),
        )
