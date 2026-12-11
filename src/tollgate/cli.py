"""CLI entrypoint for Tollgate decisions, status queries, and audit verification."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from temporalio.client import Client

from tollgate.audit import verify_chain
from tollgate.client import get_status, send_decision


def _load_dotenv(path: str = ".env") -> None:
    """Load KEY=VALUE lines from .env without overriding real environment variables."""
    from pathlib import Path

    file = Path(path)
    if not file.exists():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip(chr(34)).strip(chr(39)))


async def _run_slack_server(host: str, port: int) -> None:
    from aiohttp import web
    from slack_sdk.web.async_client import AsyncWebClient

    from tollgate.slack.server import HandlerSettings, SlackHandler, connect_temporal

    settings = HandlerSettings.from_env()
    if not settings.signing_secret or not settings.bot_token:
        sys.exit("SLACK_SIGNING_SECRET and SLACK_BOT_TOKEN must be set (see docs/SLACK_SETUP.md)")
    handler = SlackHandler(
        settings, await connect_temporal(), AsyncWebClient(token=settings.bot_token)
    )
    runner = web.AppRunner(handler.app())
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    print(f"Slack handler listening on {host}:{port} (POST /slack/interactions)", flush=True)
    await asyncio.Event().wait()


async def _run_dev(
    approver_name: str, port: int, db: str, audit_db: str, use_slack: bool = False
) -> None:
    from pathlib import Path

    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from tollgate import runtime
    from tollgate.audit_store import SqliteAudit
    from tollgate.gate_workflow import (
        GateWorkflow,
        audit_activity,
        notify_activity,
        resolved_activity,
    )
    from tollgate.mock_approver import MockApprover
    from tollgate.sdk import DEFAULT_TASK_QUEUE

    Path(db).parent.mkdir(parents=True, exist_ok=True)
    async with await WorkflowEnvironment.start_local(
        port=port, dev_server_database_filename=db
    ) as env:
        if use_slack:
            from slack_sdk.web.async_client import AsyncWebClient

            from tollgate.slack.notifier import SlackNotifier

            notifier = SlackNotifier(
                AsyncWebClient(token=os.environ["SLACK_BOT_TOKEN"]), os.environ["SLACK_CHANNEL_ID"]
            )
        else:
            notifier = MockApprover(env.client, approver_name)
        runtime.configure(notifier=notifier, audit=SqliteAudit(audit_db))
        print(f"Temporal dev server on localhost:{port}. Terminal approver: {approver_name}")
        async with Worker(
            env.client,
            task_queue=DEFAULT_TASK_QUEUE,
            workflows=[GateWorkflow],
            activities=[notify_activity, resolved_activity, audit_activity],
        ):
            await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(prog="tollgate", description="Tollgate CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    # tollgate decide
    p_decide = sub.add_parser("decide", help="Send an approve/reject signal")
    p_decide.add_argument("--address", default=os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    p_decide.add_argument("--workflow-id", required=True)
    p_decide.add_argument("--approver", required=True)
    p_decide.add_argument("--decision", choices=["approve", "reject"], required=True)
    p_decide.add_argument("--digest", required=True)

    # tollgate status
    p_status = sub.add_parser("status", help="Query gate workflow status")
    p_status.add_argument("--address", default=os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    p_status.add_argument("--workflow-id", required=True)

    # tollgate audit verify
    p_audit = sub.add_parser("audit", help="Audit log commands")
    audit_sub = p_audit.add_subparsers(dest="audit_cmd", required=True)
    p_verify = audit_sub.add_parser("verify", help="Verify hash-chained audit.jsonl")
    p_verify.add_argument("--path", default="audit.jsonl")

    p_export = audit_sub.add_parser("export", help="Export the sqlite audit log as JSON")
    p_export.add_argument("--db", default=".tollgate/audit.db")
    p_export.add_argument("--request-id")
    p_export.add_argument("--out", help="Write to a file instead of stdout")

    # tollgate dev
    p_dev = sub.add_parser(
        "dev", help="Run a local Temporal dev server and worker with a terminal approver"
    )
    p_dev.add_argument("--approver", default="alice", help="Name the terminal approver signs as")
    p_dev.add_argument("--port", type=int, default=7233)
    p_dev.add_argument("--db", default=".tollgate/temporal.db")
    p_dev.add_argument("--audit-db", default=".tollgate/audit.db")
    p_dev.add_argument("--slack", action="store_true", help="Post to Slack instead of the terminal")

    # tollgate demo
    p_demo = sub.add_parser("demo", help="Run the scripted demo agent")
    p_demo.add_argument("--policy", default="policy.yaml")
    p_demo.add_argument("--slack", action="store_true", help="Approve in Slack")
    p_demo.add_argument("--interactive", action="store_true", help="Approve at the terminal")
    p_demo.add_argument("--audit-db", default=".tollgate/audit.db")
    p_demo.add_argument(
        "--address", help="Use a running `tollgate dev` server (host:port) instead of starting one"
    )

    # tollgate slack-server
    p_srv = sub.add_parser("slack-server", help="Run the Slack interaction web service")
    p_srv.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interface to bind. Use 0.0.0.0 only behind a TLS-terminating proxy or tunnel",
    )
    p_srv.add_argument("--port", type=int, default=int(os.getenv("PORT", "8080")))

    args = parser.parse_args()

    _load_dotenv()
    if args.command == "dev":
        asyncio.run(_run_dev(args.approver, args.port, args.db, args.audit_db, args.slack))
        return
    if args.command == "demo":
        from tollgate.demo import run_demo

        asyncio.run(
            run_demo(
                args.policy,
                slack=args.slack,
                interactive=args.interactive,
                audit_db=args.audit_db,
                address=args.address,
            )
        )
        return
    if args.command == "slack-server":
        asyncio.run(_run_slack_server(args.host, args.port))
        return

    if args.command == "audit" and args.audit_cmd == "export":
        from pathlib import Path

        from tollgate.audit_store import export_audit

        if not Path(args.db).exists():
            print(f"FAILED: audit db not found: {args.db}", file=sys.stderr)
            sys.exit(1)
        text = json.dumps(export_audit(args.db, args.request_id), indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        sys.exit(0)

    if args.command == "audit" and args.audit_cmd == "verify":
        ok, count, err = verify_chain(args.path)
        if ok:
            print(f"OK: verified {count} audit entries in {args.path}")
            sys.exit(0)
        print(f"FAILED: {err}", file=sys.stderr)
        sys.exit(1)

    if args.command == "decide":

        async def _decide() -> None:
            client = await Client.connect(args.address)
            await send_decision(
                client,
                args.workflow_id,
                approver=args.approver,
                decision=args.decision,
                digest=args.digest,
            )
            print(f"Sent {args.decision} from {args.approver} to {args.workflow_id}")

        asyncio.run(_decide())

    elif args.command == "status":

        async def _status() -> None:
            client = await Client.connect(args.address)
            st = await get_status(client, args.workflow_id)
            print(json.dumps(st.__dict__, indent=2))

        asyncio.run(_status())
