"""Terminal approver so Tollgate runs and tests without a Slack workspace."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable

from temporalio.client import Client

from tollgate.gate_workflow import Decision, GateRequest, GateWorkflow, Outcome

# A script maps a request to (decision, delay_seconds). Return None to stay silent.
Script = Callable[[GateRequest], tuple[str, float] | None]


class MockApprover:
    """Prints requests to the terminal and answers them.

    With `script`, answers automatically (used by the demo and tests). Without one,
    it asks on the terminal: `a` approves, `d` denies.
    """

    def __init__(
        self,
        client: Client,
        approver: str,
        *,
        script: Script | None = None,
        ask: Callable[[str], Awaitable[str]] | None = None,
    ) -> None:
        self.client = client
        self.approver = approver
        self._script = script
        self._ask = ask or self._stdin_ask
        self._tasks: set[asyncio.Task[None]] = set()

    @staticmethod
    async def _stdin_ask(prompt: str) -> str:
        return await asyncio.to_thread(input, prompt)

    async def notify(self, request: GateRequest) -> None:
        print(f"\n[approval needed] {request.action} (risk: {request.risk})", flush=True)
        print(f"  agent: {request.agent}   rule: {request.rule}", flush=True)
        print(f"  args : {json.dumps(request.args, default=str)}", flush=True)
        task = asyncio.create_task(self._answer(request))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def resolved(self, request: GateRequest, outcome: Outcome) -> None:
        return None

    async def _answer(self, request: GateRequest) -> None:
        if self._script is not None:
            choice = self._script(request)
            if choice is None:
                return
            decision, delay = choice
            await asyncio.sleep(delay)
        else:
            reply = (await self._ask(f"  [{self.approver}] approve? [a]pprove / [d]eny: ")).strip()
            decision = "approve" if reply.lower().startswith("a") else "deny"
        handle = self.client.get_workflow_handle(f"tollgate-{request.request_id}")
        await handle.signal(GateWorkflow.decide, Decision(self.approver, decision))
