"""Small web service that receives Slack button clicks and signals the workflow."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs

from aiohttp import ClientSession, web
from temporalio.client import (
    Client,
    WorkflowUpdateFailedError,
    WorkflowUpdateRPCTimeoutOrCancelledError,
)
from temporalio.service import RPCError

from tollgate.gate_workflow import Decision, GateWorkflow, Outcome
from tollgate.slack.blocks import APPROVE_ID, DENY_ID, outcome_line, resolved_blocks
from tollgate.slack.security import SignatureError, verify_request

log = logging.getLogger("tollgate.slack")

OUTCOME_WAIT_SECONDS = 4.0

PostJson = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class HandlerSettings:
    signing_secret: str
    bot_token: str

    @classmethod
    def from_env(cls) -> HandlerSettings:
        return cls(
            signing_secret=os.environ.get("SLACK_SIGNING_SECRET", ""),
            bot_token=os.environ.get("SLACK_BOT_TOKEN", ""),
        )


async def connect_temporal() -> Client:
    """Connect using TEMPORAL_ADDRESS, TEMPORAL_NAMESPACE and optional TEMPORAL_API_KEY."""
    api_key = os.environ.get("TEMPORAL_API_KEY")
    return await Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        api_key=api_key or None,
        tls=bool(api_key) or os.environ.get("TEMPORAL_TLS", "").lower() in ("1", "true"),
    )


async def _post_json(url: str, body: dict[str, Any]) -> None:
    async with ClientSession() as session, session.post(url, json=body) as resp:
        await resp.read()


class SlackHandler:
    """Verifies Slack requests and turns button clicks into workflow signals."""

    def __init__(
        self,
        settings: HandlerSettings,
        temporal: Client,
        slack: Any,
        *,
        post_json: PostJson = _post_json,
        clock: Callable[[], float] | None = None,
        outcome_wait: float = OUTCOME_WAIT_SECONDS,
    ) -> None:
        self.settings = settings
        self.temporal = temporal
        self.slack = slack
        self._post_json = post_json
        self._clock = clock
        self._outcome_wait = outcome_wait
        self._tasks: set[asyncio.Task[None]] = set()

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/slack/interactions", self.interactions)
        app.router.add_get("/healthz", self.health)
        return app

    async def health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def interactions(self, request: web.Request) -> web.Response:
        body = await request.read()
        try:
            verify_request(
                self.settings.signing_secret,
                request.headers.get("X-Slack-Request-Timestamp"),
                request.headers.get("X-Slack-Signature"),
                body,
                now=self._clock() if self._clock else None,
            )
        except SignatureError as exc:
            log.warning("rejected Slack request: %s", exc)
            return web.Response(status=401, text="invalid signature")

        try:
            form = parse_qs(body.decode("utf-8"), strict_parsing=True)
            payload = json.loads(form["payload"][0])
            action = payload["actions"][0]
            request_id = json.loads(action["value"])["request_id"]
            user_id = payload["user"]["id"]
        except (ValueError, KeyError, IndexError, TypeError):
            return web.Response(status=400, text="malformed payload")

        decision = {APPROVE_ID: "approve", DENY_ID: "deny"}.get(action.get("action_id"))
        if decision is None:
            return web.Response(status=400, text="unknown action")

        # Slack wants an answer within 3 seconds, so acknowledge now and finish in the background.
        task = asyncio.create_task(self._process(payload, request_id, user_id, decision))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return web.Response(status=200)

    async def _process(
        self, payload: dict[str, Any], request_id: str, user_id: str, decision: str
    ) -> None:
        try:
            handle = self.temporal.get_workflow_handle(f"tollgate-{request_id}")
            try:
                await handle.signal(GateWorkflow.decide, Decision(user_id, decision))
                outcome = await asyncio.wait_for(
                    handle.execute_update(GateWorkflow.await_outcome), self._outcome_wait
                )
            except (TimeoutError, WorkflowUpdateRPCTimeoutOrCancelledError):
                await self._tell(
                    payload, "Your decision was not accepted. Are you a listed approver?"
                )
                return
            except (RPCError, WorkflowUpdateFailedError):
                await self._tell(payload, "This request is already closed.")
                return
            await self._update_message(payload, outcome)
            if outcome.decided_by != user_id:
                await self._tell(payload, f"Already decided: {outcome.state.lower()}.")
        except Exception:
            log.exception("failed to process Slack interaction")

    async def _update_message(self, payload: dict[str, Any], outcome: Outcome) -> None:
        message = payload.get("message", {})
        channel = payload.get("channel", {}).get("id") or payload.get("container", {}).get(
            "channel_id"
        )
        if not channel or "ts" not in message:
            return
        await self.slack.chat_update(
            channel=channel,
            ts=message["ts"],
            text=outcome_line(outcome),
            blocks=resolved_blocks(message.get("blocks", []), outcome),
        )

    async def _tell(self, payload: dict[str, Any], text: str) -> None:
        url = payload.get("response_url")
        if url:
            await self._post_json(
                url, {"response_type": "ephemeral", "replace_original": False, "text": text}
            )
