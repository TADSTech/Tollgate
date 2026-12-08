"""Slack Socket Mode approval channel (requires `tollgate[slack]`)."""

from __future__ import annotations

import json
from typing import Any

from temporalio.client import Client

from tollgate.activities import NotifyInput
from tollgate.client import send_decision


def build_approval_blocks(inp: NotifyInput) -> list[dict[str, Any]]:
    """Build Slack Block Kit payload with Approve and Reject buttons."""
    button_value = json.dumps({"workflow_id": inp.workflow_id, "digest": inp.digest})
    payload_preview = json.dumps(inp.action.get("payload", {}), indent=2)
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Tollgate Approval Request"},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Action:*\n`{inp.action.get('action_type')}`"},
                {"type": "mrkdwn", "text": f"*Requester:*\n`{inp.action.get('requester')}`"},
                {"type": "mrkdwn", "text": f"*Required:*\n{inp.required_approvals}"},
                {"type": "mrkdwn", "text": f"*Digest:*\n`{inp.digest[:16]}...`"},
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"```{payload_preview}```"},
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "style": "primary",
                    "action_id": "tollgate_approve",
                    "value": button_value,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "style": "danger",
                    "action_id": "tollgate_reject",
                    "value": button_value,
                },
            ],
        },
    ]


class SlackChannel:
    """Posts Block Kit approval prompts to a Slack channel."""

    def __init__(self, client: Any, channel_id: str) -> None:
        self.client = client
        self.channel_id = channel_id

    async def notify(self, inp: NotifyInput) -> None:
        await self.client.chat_postMessage(
            channel=self.channel_id,
            text=f"Tollgate approval requested for {inp.action.get('action_type')} ({inp.workflow_id})",
            blocks=build_approval_blocks(inp),
        )


def register_slack_handlers(app: Any, temporal_client: Client) -> None:
    """Register Approve/Reject action handlers on a slack_bolt AsyncApp.

    Security: Approver identity is always taken from `body["user"]["id"]`
    (authenticated by Slack), never from the button payload.
    """

    async def _handle(ack: Any, body: dict[str, Any], client: Any, decision: str) -> None:
        await ack()
        approver_id = body["user"]["id"]
        action_payload = json.loads(body["actions"][0]["value"])
        workflow_id = action_payload["workflow_id"]
        digest = action_payload["digest"]

        await send_decision(
            temporal_client,
            workflow_id,
            approver=approver_id,
            decision=decision,
            digest=digest,
        )

        # Replace buttons with status note on click
        channel = body["channel"]["id"]
        ts = body["message"]["ts"]
        await client.chat_update(
            channel=channel,
            ts=ts,
            text=f"Decision `{decision}` submitted by <@{approver_id}> for `{workflow_id}`.",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"Decision *{decision}* recorded by <@{approver_id}> for `{workflow_id}`.",
                    },
                }
            ],
        )

    @app.action("tollgate_approve")
    async def on_approve(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle(ack, body, client, "approve")

    @app.action("tollgate_reject")
    async def on_reject(ack: Any, body: dict[str, Any], client: Any) -> None:
        await _handle(ack, body, client, "reject")
