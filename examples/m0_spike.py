"""M0 learning spike: minimal Temporal workflow that survives worker/server restarts.

Usage:
    # Terminal 1: Start local Temporal dev server with SQLite persistence
    #   temporal server start-dev --db-filename tollgate_m0.db
    # (Or run with --ephemeral to use Temporal's embedded local server in one process)

    uv run python examples/m0_spike.py --ephemeral
"""

import argparse
import asyncio
import uuid

from temporalio import workflow
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

TASK_QUEUE = "m0-spike-queue"


@workflow.defn
class SpikeApprovalWorkflow:
    def __init__(self) -> None:
        self._approved = False

    @workflow.signal
    def approve(self) -> None:
        self._approved = True

    @workflow.run
    async def run(self, description: str) -> str:
        await workflow.wait_condition(lambda: self._approved)
        return f"Approved: {description}"


async def run_ephemeral() -> None:
    async with (
        await WorkflowEnvironment.start_local() as env,
        Worker(
            env.client,
            task_queue=TASK_QUEUE,
            workflows=[SpikeApprovalWorkflow],
        ),
    ):
        wf_id = f"m0-spike-{uuid.uuid4().hex[:8]}"
        handle = await env.client.start_workflow(
            SpikeApprovalWorkflow.run,
            "Purchase Order $50,000",
            id=wf_id,
            task_queue=TASK_QUEUE,
        )
        print(f"Started workflow {wf_id}; waiting for approve signal...")
        await asyncio.sleep(0.5)
        await handle.signal(SpikeApprovalWorkflow.approve)
        result = await handle.result()
        print(f"Workflow completed: {result}")


async def run_persistent(address: str, mode: str, workflow_id: str | None) -> None:
    client = await Client.connect(address)
    if mode == "worker":
        print(f"Worker listening on {TASK_QUEUE} at {address}...")
        async with Worker(client, task_queue=TASK_QUEUE, workflows=[SpikeApprovalWorkflow]):
            await asyncio.Future()
    elif mode == "start":
        wf_id = workflow_id or f"m0-spike-{uuid.uuid4().hex[:8]}"
        handle = await client.start_workflow(
            SpikeApprovalWorkflow.run,
            "Purchase Order $50,000",
            id=wf_id,
            task_queue=TASK_QUEUE,
        )
        print(f"Started workflow: {handle.id}")
    elif mode == "approve":
        if not workflow_id:
            raise ValueError("--workflow-id is required for --mode approve")
        handle = client.get_workflow_handle(workflow_id)
        await handle.signal(SpikeApprovalWorkflow.approve)
        result = await handle.result()
        print(f"Workflow completed: {result}")


def main() -> None:
    parser = argparse.ArgumentParser(description="M0 Temporal crash-survival spike")
    parser.add_argument("--ephemeral", action="store_true", help="Use embedded local test server")
    parser.add_argument("--address", default="localhost:7233")
    parser.add_argument("--mode", choices=["worker", "start", "approve"], default="worker")
    parser.add_argument("--workflow-id", default=None)
    args = parser.parse_args()

    if args.ephemeral:
        asyncio.run(run_ephemeral())
    else:
        asyncio.run(run_persistent(args.address, args.mode, args.workflow_id))


if __name__ == "__main__":
    main()
