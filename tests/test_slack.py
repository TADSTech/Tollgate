"""Slack request signing, message building and the interaction handler."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import pytest
from aiohttp.test_utils import TestClient, TestServer
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from tollgate import runtime
from tollgate.gate_workflow import (
    GateRequest,
    GateWorkflow,
    Outcome,
    audit_activity,
    notify_activity,
    resolved_activity,
)
from tollgate.policy import parse_policy
from tollgate.sdk import ActionDenied, Tollgate
from tollgate.slack.blocks import request_blocks, resolved_blocks
from tollgate.slack.notifier import SlackNotifier
from tollgate.slack.security import SignatureError, compute_signature, verify_request
from tollgate.slack.server import HandlerSettings, SlackHandler

SECRET = "test-signing-secret"
POLICY = parse_policy(
    """
rules:
  - match: send_refund
    rule: require_approval
    approvers: [U_ALICE, U_BOB]
    timeout_seconds: 30
    redact: [card_number]
"""
)


def _request() -> GateRequest:
    return GateRequest(
        request_id="r1",
        action="send_refund",
        args={"amount": 5, "card_number": "[REDACTED]"},
        agent="agent-1",
        risk="high",
        rule="send_refund",
        mode="require_approval",
        approvers=["U_ALICE"],
        timeout_seconds=30,
    )


def test_signature_accepts_valid_request() -> None:
    now = 1_800_000_000
    sig = compute_signature(SECRET, str(now), b"payload=1")
    verify_request(SECRET, str(now), sig, b"payload=1", now=now)


@pytest.mark.parametrize(
    ("ts_offset", "tamper", "message"),
    [(0, True, "mismatch"), (301, False, "stale"), (-301, False, "stale")],
)
def test_signature_rejects_bad_requests(ts_offset: int, tamper: bool, message: str) -> None:
    now = 1_800_000_000
    sent = now + ts_offset
    sig = compute_signature(SECRET, str(sent), b"payload=1")
    body = b"payload=2" if tamper else b"payload=1"
    with pytest.raises(SignatureError, match=message):
        verify_request(SECRET, str(sent), sig, body, now=now)


def test_signature_rejects_missing_headers_and_empty_secret() -> None:
    with pytest.raises(SignatureError, match="missing"):
        verify_request(SECRET, None, None, b"x")
    with pytest.raises(SignatureError, match="not configured"):
        verify_request("", "1", "v0=x", b"x")


def test_blocks_show_request_and_hide_buttons_when_resolved() -> None:
    blocks = request_blocks(_request())
    text = json.dumps(blocks)
    assert "send_refund" in text and "agent-1" in text and "high" in text
    assert "[REDACTED]" in text
    assert {e["action_id"] for e in blocks[-1]["elements"]} == {"tollgate_approve", "tollgate_deny"}
    outcome = Outcome("APPROVED", None, "U_ALICE", "2026-12-08T10:00:00+00:00")
    done = resolved_blocks(blocks, outcome)
    assert all(b["type"] != "actions" for b in done)
    assert "Approved" in json.dumps(done) and "U_ALICE" in json.dumps(done)


class FakeSlack:
    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []

    async def chat_postMessage(self, **kw: Any) -> dict[str, str]:
        self.posts.append(kw)
        return {"channel": "C1", "ts": "111.222"}

    async def chat_update(self, **kw: Any) -> None:
        self.updates.append(kw)


@dataclass
class Rig:
    client: TestClient
    tg: Tollgate
    slack: FakeSlack
    ephemeral: list[str] = field(default_factory=list)
    env: WorkflowEnvironment | None = None

    def signed(self, user: str, action_id: str, request_id: str, *, ts: int | None = None) -> Any:
        payload = {
            "type": "block_actions",
            "user": {"id": user},
            "channel": {"id": "C1"},
            "message": {"ts": "111.222", "blocks": request_blocks(_request())},
            "response_url": "https://hooks.slack.test/response",
            "actions": [{"action_id": action_id, "value": json.dumps({"request_id": request_id})}],
        }
        body = urlencode({"payload": json.dumps(payload)}).encode()
        stamp = str(ts if ts is not None else int(time.time()))
        headers = {
            "X-Slack-Request-Timestamp": stamp,
            "X-Slack-Signature": compute_signature(SECRET, stamp, body),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        return self.client.post("/slack/interactions", data=body, headers=headers)


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    async with await WorkflowEnvironment.start_time_skipping() as env:
        slack = FakeSlack()
        runtime.configure(notifier=SlackNotifier(slack, "C1"))
        ephemeral: list[str] = []

        async def post_json(url: str, body: dict[str, Any]) -> None:
            ephemeral.append(body["text"])

        handler = SlackHandler(
            HandlerSettings(SECRET, "xoxb-test"),
            env.client,
            slack,
            post_json=post_json,
            outcome_wait=1.0,
        )
        async with (
            TestServer(handler.app()) as server,
            TestClient(server) as client,
            Worker(
                env.client,
                task_queue="test-q",
                workflows=[GateWorkflow],
                activities=[notify_activity, resolved_activity, audit_activity],
            ),
        ):
            tg = Tollgate(env.client, POLICY, agent="agent-1", task_queue="test-q")
            yield Rig(client, tg, slack, ephemeral, env)
        runtime.configure()


async def _wait_for(predicate: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)


async def test_unsigned_and_stale_requests_are_rejected(rig: Rig) -> None:
    resp = await rig.client.post("/slack/interactions", data=b"payload={}")
    assert resp.status == 401
    resp = await rig.signed("U_ALICE", "tollgate_approve", "x", ts=int(time.time()) - 3600)
    assert resp.status == 401


async def test_listed_approver_approves_via_slack(rig: Rig) -> None:
    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        return "refunded"

    task = asyncio.create_task(send_refund(5.0, "4111", tollgate_key="r1"))
    await _wait_for(lambda: rig.slack.posts)
    assert "4111" not in json.dumps(rig.slack.posts)

    resp = await rig.signed("U_ALICE", "tollgate_approve", "r1")
    assert resp.status == 200
    assert await task == "refunded"
    await _wait_for(lambda: rig.slack.updates)
    assert "U_ALICE" in json.dumps(rig.slack.updates[0]["blocks"])


async def test_unlisted_user_is_refused_and_listed_user_can_still_decide(rig: Rig) -> None:
    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        return "refunded"

    task = asyncio.create_task(send_refund(5.0, "4111", tollgate_key="r1"))
    await _wait_for(lambda: rig.slack.posts)

    await rig.signed("U_MALLORY", "tollgate_approve", "r1")
    await _wait_for(lambda: rig.ephemeral)
    assert "not accepted" in rig.ephemeral[0]
    assert not task.done()

    await rig.signed("U_BOB", "tollgate_deny", "r1")
    with pytest.raises(ActionDenied) as info:
        await task
    assert info.value.decided_by == "U_BOB"


async def test_double_click_runs_action_once(rig: Rig) -> None:
    ran: list[int] = []

    @rig.tg.gated(risk="high")
    async def send_refund(amount: float, card_number: str) -> str:
        ran.append(1)
        return "refunded"

    task = asyncio.create_task(send_refund(5.0, "4111", tollgate_key="r1"))
    await _wait_for(lambda: rig.slack.posts)
    await rig.signed("U_ALICE", "tollgate_approve", "r1")
    await rig.signed("U_ALICE", "tollgate_approve", "r1")
    await rig.signed("U_BOB", "tollgate_approve", "r1")
    assert await task == "refunded"
    assert ran == [1]
