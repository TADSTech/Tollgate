"""Block Kit messages for approval requests and their resolved form."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from tollgate.gate_workflow import APPROVED, TIMED_OUT, GateRequest, Outcome

APPROVE_ID = "tollgate_approve"
DENY_ID = "tollgate_deny"

_RISK_ICON = {"low": ":large_green_circle:", "medium": ":large_yellow_circle:"}


def _slack_time(iso: str | None) -> str:
    if not iso:
        return ""
    stamp = datetime.fromisoformat(iso)
    return f"<!date^{int(stamp.timestamp())}^{{date_short}} {{time_secs}}|{iso}>"


def _mention(user: str | None) -> str:
    if user and user.startswith(("U", "W")) and user.isalnum():
        return f"<@{user}>"
    return f"`{user}`"


def request_blocks(request: GateRequest, *, buttons: bool = True) -> list[dict[str, Any]]:
    icon = _RISK_ICON.get(request.risk, ":red_circle:")
    # Agent-supplied text must not be able to close the code fence and inject Slack markup.
    args_text = json.dumps(request.args, indent=2, default=str).replace("```", "'''")
    if len(args_text) > 2500:
        args_text = args_text[:2500] + "\n... (truncated)"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": "Approval needed"}},
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Action*\n`{request.action}`"},
                {"type": "mrkdwn", "text": f"*Agent*\n`{request.agent}`"},
                {"type": "mrkdwn", "text": f"*Risk*\n{icon} {request.risk}"},
                {
                    "type": "mrkdwn",
                    "text": f"*Expires*\nin {request.timeout_seconds}s (default: deny)",
                },
            ],
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": f"*Arguments*\n```{args_text}```"}},
    ]
    if buttons:
        value = json.dumps({"request_id": request.request_id})
        blocks.append(
            {
                "type": "actions",
                "block_id": "tollgate_actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "style": "primary",
                        "action_id": APPROVE_ID,
                        "value": value,
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Deny"},
                        "style": "danger",
                        "action_id": DENY_ID,
                        "value": value,
                    },
                ],
            }
        )
    return blocks


def outcome_line(outcome: Outcome, timeout_seconds: int | None = None) -> str:
    when = _slack_time(outcome.decided_at)
    if outcome.state == APPROVED:
        return f":white_check_mark: *Approved* by {_mention(outcome.decided_by)} at {when}"
    if outcome.state == TIMED_OUT:
        waited = f" within {timeout_seconds}s" if timeout_seconds else ""
        return f":hourglass: *Timed out*, no response{waited}. Denied by default at {when}"
    who = _mention(outcome.decided_by)
    return f":no_entry: *Denied* by {who} at {when}"


def resolved_blocks(
    blocks: list[dict[str, Any]], outcome: Outcome, timeout_seconds: int | None = None
) -> list[dict[str, Any]]:
    """Original blocks without the buttons, plus a line saying who decided and when."""
    kept = [b for b in blocks if b.get("type") != "actions"]
    kept.append(
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": outcome_line(outcome, timeout_seconds)}],
        }
    )
    return kept
