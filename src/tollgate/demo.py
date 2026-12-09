"""Scripted demo agent: reads a file, issues a refund, tries a delete, calls an unlisted tool."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from tollgate import runtime
from tollgate.audit_store import SqliteAudit
from tollgate.gate_workflow import (
    GateRequest,
    GateWorkflow,
    audit_activity,
    notify_activity,
    resolved_activity,
)
from tollgate.mock_approver import MockApprover
from tollgate.policy import Policy, load_policy_file
from tollgate.sdk import DEFAULT_TASK_QUEUE, ActionDenied, Tollgate

_LABELS = {
    "requested": "REQUESTED",
    "waiting": "WAITING  ",
    "approved": "APPROVED ",
    "denied": "DENIED   ",
    "ran": "RAN      ",
    "failed": "FAILED   ",
}


def _show(event: str, info: dict[str, Any]) -> None:
    details = " ".join(f"{k}={v}" for k, v in info.items() if v not in (None, [], ""))
    print(f"  [{_LABELS.get(event, event.upper())}] {details}", flush=True)


def _auto_script(request: GateRequest) -> tuple[str, float] | None:
    """Answers used when no human is at the terminal: refund approved, delete denied."""
    if request.action.startswith("delete_"):
        return "deny", 1.5
    return "approve", 1.5


async def run_agent(tg: Tollgate, workdir: Path) -> None:
    """The agent's tasks. Every risky call goes through a @gated function."""

    @tg.gated(risk="low")
    async def read_file(path: str) -> str:
        return Path(path).read_text(encoding="utf-8")

    @tg.gated(risk="high")
    async def send_refund(order_id: str, amount: float, card_number: str) -> str:
        return f"refund of ${amount:.2f} sent for {order_id}"

    @tg.gated(risk="high")
    async def delete_dir(path: str) -> str:
        shutil.rmtree(path)
        return f"deleted {path}"

    @tg.gated(risk="medium")
    async def export_customer_list(destination: str) -> str:
        return f"exported to {destination}"

    notes = workdir / "notes.txt"
    notes.write_text("Order 1042 was charged twice.\n", encoding="utf-8")
    data = workdir / "customer_data"
    data.mkdir()
    (data / "orders.csv").write_text("1042,49.00\n", encoding="utf-8")

    print("\nAgent: reading the support note.")
    print(f"  -> {(await read_file(str(notes))).strip()}")

    print("\nAgent: the customer was charged twice, issuing a refund.")
    try:
        print(f"  -> {await send_refund('1042', 49.0, '4111111111111111')}")
    except ActionDenied as exc:
        print(f"  -> refund not sent ({exc}).")

    print("\nAgent: cleaning up customer data.")
    try:
        await delete_dir(str(data))
    except ActionDenied as exc:
        print(f"  -> not allowed ({exc}). Keeping the data and moving on.")

    print("\nAgent: sending the customer list to an analytics team.")
    try:
        print(f"  -> {await export_customer_list('analytics@example.com')}")
    except ActionDenied as exc:
        print(f"  -> not allowed ({exc}).")


async def run_demo(
    policy: Policy | str = "policy.yaml",
    *,
    slack: bool = False,
    interactive: bool = False,
    port: int = 7233,
    audit_db: str = ".tollgate/audit.db",
    address: str | None = None,
) -> None:
    """Run the demo against a local Temporal server with a mock approver or Slack.

    With `address`, only the agent runs, against an already running `tollgate dev` server
    that has the worker and the Slack notifier.
    """
    if isinstance(policy, str):
        policy = load_policy_file(policy)
    if address:
        client = await Client.connect(address)
        tg = Tollgate(client, policy, agent="support-agent", observer=_show)
        workdir = Path(tempfile.mkdtemp(prefix="tollgate-demo-"))
        try:
            await run_agent(tg, workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        print(f"\nAudit log: uv run tollgate audit export --db {audit_db}")
        return
    async with await WorkflowEnvironment.start_local(port=port) as env:
        if slack:
            from slack_sdk.web.async_client import AsyncWebClient

            from tollgate.slack.notifier import SlackNotifier

            notifier: Any = SlackNotifier(
                AsyncWebClient(token=os.environ["SLACK_BOT_TOKEN"]), os.environ["SLACK_CHANNEL_ID"]
            )
        else:
            names = policy.resolve("send_refund").settings.approvers
            notifier = MockApprover(
                env.client, names[0], script=None if interactive else _auto_script
            )
        runtime.configure(notifier=notifier, audit=SqliteAudit(audit_db))
        async with Worker(
            env.client,
            task_queue=DEFAULT_TASK_QUEUE,
            workflows=[GateWorkflow],
            activities=[notify_activity, resolved_activity, audit_activity],
        ):
            tg = Tollgate(env.client, policy, agent="support-agent", observer=_show)
            workdir = Path(tempfile.mkdtemp(prefix="tollgate-demo-"))
            try:
                await run_agent(tg, workdir)
            finally:
                shutil.rmtree(workdir, ignore_errors=True)
            await asyncio.sleep(0.5)  # let the workflows flush their audit events
        runtime.configure()
    print(f"\nAudit log: uv run tollgate audit export --db {audit_db}")
