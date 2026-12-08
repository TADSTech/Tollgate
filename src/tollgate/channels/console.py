"""Console approval channel for local/CLI workflows."""

from __future__ import annotations

import json

from tollgate.activities import NotifyInput


class ConsoleChannel:
    """Prints approval requests and CLI decision commands to stdout."""

    async def notify(self, inp: NotifyInput) -> None:
        print("\n" + "=" * 60)
        print("TOLLGATE APPROVAL REQUIRED")
        print(f"  Workflow ID : {inp.workflow_id}")
        print(f"  Requester   : {inp.action.get('requester')}")
        print(f"  Action Type : {inp.action.get('action_type')}")
        print(f"  Payload     : {json.dumps(inp.action.get('payload'))}")
        print(f"  Digest      : {inp.digest}")
        print(f"  Required    : {inp.required_approvals} from {inp.allowlist}")
        print("  Approve cmd :")
        approver = inp.allowlist[0] if inp.allowlist else "alice"
        print(
            f"    uv run tollgate decide --workflow-id {inp.workflow_id} "
            f"--approver {approver} --decision approve --digest {inp.digest}"
        )
        print("=" * 60 + "\n", flush=True)
