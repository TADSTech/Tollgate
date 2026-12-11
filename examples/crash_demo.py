"""One-command crash-survival demo for Tollgate v0.1.

Proves:
1. An AI agent requests a $50,000 purchase order (no ERP credentials).
2. Both the Temporal server and the Tollgate worker are forcefully killed mid-wait.
3. Both are restarted against the same SQLite Temporal DB; the request is still waiting.
4. Two human approvers approve; the gate mints a single-use Ed25519 token and the ERP creates 1 PO.
5. Direct ERP calls without a valid token are refused, and the hash-chained audit log verifies.

Usage:
    uv run python examples/crash_demo.py
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from temporalio.client import Client
from temporalio.worker import Worker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.demo_erp import DemoERP
from tollgate.action import Action, canonical_digest
from tollgate.activities import ExecuteActionInput, MintTokenInput, configure_runtime
from tollgate.audit import AuditLog, verify_chain
from tollgate.channels.console import ConsoleChannel
from tollgate.client import ALL_ACTIVITIES, ALL_WORKFLOWS, get_status, send_decision, start_gate
from tollgate.rules import load_policy, tier_for
from tollgate.token import TokenVerificationError, ensure_keypair_files, mint_token
from tollgate.workflow import GateStatus

TASK_QUEUE = "tollgate-crash-demo"


def _find_temporal_cli() -> str:
    on_path = shutil.which("temporal")
    if on_path:
        return on_path
    temp_dir = Path(tempfile.gettempdir())
    candidates = sorted(temp_dir.glob("temporal-sdk-python-*"), reverse=True)
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    raise RuntimeError(
        "Temporal CLI binary not found. Run `uv run pytest tests/test_workflow.py` once "
        "or install Temporal CLI on PATH."
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(host: str, port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(f"Temporal server did not listen on {host}:{port} within {timeout}s")


async def _run_worker(address: str, work_dir: Path) -> None:
    priv_key, pub_key = ensure_keypair_files(work_dir / "priv.pem", work_dir / "pub.pem")
    erp = DemoERP(work_dir / "demo_erp.db", pub_key)
    audit = AuditLog(work_dir / "audit.jsonl")
    console = ConsoleChannel()

    def _mint(inp: MintTokenInput) -> dict[str, str]:
        token, jti = mint_token(priv_key, digest=inp.digest, approvers=inp.approvers)
        return {"token": token, "jti": jti}

    async def _exec(inp: ExecuteActionInput) -> dict:
        action = Action.model_validate(inp.action)
        return erp.create_purchase_order(action, inp.token)

    configure_runtime(
        notifier=console.notify,
        token_minter=_mint,
        executor=_exec,
        audit_sink=audit.append,
    )

    client = await Client.connect(address)
    print(f"[worker pid={os.getpid()}] Connected to {address}, polling {TASK_QUEUE}", flush=True)
    async with Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=ALL_WORKFLOWS,
        activities=ALL_ACTIVITIES,
    ):
        await asyncio.Future()


def _start_temporal_server(cli_bin: str, db_file: Path, port: int) -> subprocess.Popen[bytes]:
    ui_port = _free_port()
    metrics_port = _free_port()
    cmd = [
        cli_bin,
        "server",
        "start-dev",
        "--ip",
        "127.0.0.1",
        "--port",
        str(port),
        "--ui-port",
        str(ui_port),
        "--metrics-port",
        str(metrics_port),
        "--db-filename",
        str(db_file),
        "--log-level",
        "error",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _wait_for_port("127.0.0.1", port)
    return proc


def _start_worker_proc(address: str, work_dir: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            __file__,
            "--worker",
            "--address",
            address,
            "--work-dir",
            str(work_dir),
        ],
    )


async def _run_demo() -> None:
    cli_bin = _find_temporal_cli()
    work_dir = Path(tempfile.mkdtemp(prefix="tollgate_crash_demo_"))
    db_file = work_dir / "temporal.db"
    port = _free_port()
    address = f"127.0.0.1:{port}"

    print(f"=== Tollgate Crash-Survival Demo (work_dir={work_dir}) ===")
    server_proc = _start_temporal_server(cli_bin, db_file, port)
    worker_proc = _start_worker_proc(address, work_dir)
    await asyncio.sleep(1.5)

    try:
        policy = load_policy(Path(__file__).resolve().parents[1] / "rules.example.yaml")
        action = Action(
            action_type="purchase_order",
            payload={
                "vendor": "Acme Corp",
                "amount": 50000.0,
                "currency": "USD",
                "description": "Production GPU cluster",
            },
            requester="procurement-agent",
            idempotency_key="demo-po-50000",
        )
        decision = tier_for(action, policy)
        digest = canonical_digest(action)

        # 1. Agent submits $50,000 PO
        client = await Client.connect(address)
        handle = await start_gate(
            client,
            action,
            tier=decision.tier,
            required_approvals=decision.required_approvals,
            allowlist=decision.allowlist,
            timeout_seconds=decision.timeout_seconds,
            identity_map=policy.flat_identity_map(),
            task_queue=TASK_QUEUE,
        )
        print(f"\n[1] Agent submitted $50,000 PO -> workflow {handle.id} (tier={decision.tier})")
        await asyncio.sleep(1.5)

        # 2. Kill both worker and Temporal server mid-wait
        print(
            f"\n[2] KILLING worker (pid={worker_proc.pid}) and Temporal server (pid={server_proc.pid}) mid-wait!"
        )
        worker_proc.kill()
        server_proc.kill()
        worker_proc.wait(timeout=5)
        server_proc.wait(timeout=5)
        await asyncio.sleep(0.5)

        # 3. Restart both against the same SQLite DB
        print("\n[3] Restarting Temporal server and worker from persisted SQLite state...")
        server_proc = _start_temporal_server(cli_bin, db_file, port)
        worker_proc = _start_worker_proc(address, work_dir)
        await asyncio.sleep(1.5)

        client = await Client.connect(address)
        st = await get_status(client, handle.id)
        print(
            f"    Recovered workflow state: {st.state} (approvals={st.approvals}/{st.required_approvals})"
        )
        assert st.state == "PENDING"

        # 4. Two human approvers approve
        print("\n[4] Approvers 'alice' and 'carol' approve...")
        await send_decision(client, handle.id, approver="alice", decision="approve", digest=digest)
        await send_decision(client, handle.id, approver="carol", decision="approve", digest=digest)

        final = await client.get_workflow_handle(handle.id, result_type=GateStatus).result()
        print(f"    Final workflow state: {final.state} | token_jti={final.token_id}")
        assert final.state == "EXECUTED"

        # 5. Verify ERP has exactly 1 PO and refuses unauthenticated calls
        _, pub_key = ensure_keypair_files(work_dir / "priv.pem", work_dir / "pub.pem")
        erp = DemoERP(work_dir / "demo_erp.db", pub_key)
        pos = erp.list_purchase_orders()
        assert len(pos) == 1
        print(
            f"\n[5] DemoERP purchase_orders count: {len(pos)} (id={pos[0]['id']}, amount=${pos[0]['amount']})"
        )

        try:
            erp.create_purchase_order(action, token=None)
            raise AssertionError("ERP should have rejected missing token!")
        except TokenVerificationError as exc:
            print(f"    Direct ERP call without token refused: {exc}")

        ok, count, err = verify_chain(work_dir / "audit.jsonl")
        assert ok, f"Audit verification failed: {err}"
        print(f"    Audit log hash-chain verified: {count} entries intact.")
        print("\n=== DEMO PASSED ===")
    finally:
        for proc in (worker_proc, server_proc):
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tollgate Crash-Survival Demo")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--address", default="127.0.0.1:7233", help=argparse.SUPPRESS)
    parser.add_argument("--work-dir", default=".", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        asyncio.run(_run_worker(args.address, Path(args.work_dir)))
    else:
        asyncio.run(_run_demo())


if __name__ == "__main__":
    main()
