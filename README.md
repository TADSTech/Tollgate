# Tollgate

[![CI](https://github.com/TADSTech/Tollgate/actions/workflows/ci.yml/badge.svg)](https://github.com/TADSTech/Tollgate/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

A human-approval gate for AI agent actions. Add one decorator to a risky function, list who can approve it in a YAML file, and the call waits for a person. It runs on [Temporal](https://temporal.io), so a pending request survives crashes and restarts.

![Slack approval request](docs/img/01-slack-request.png)

## Why

Agents now issue refunds, delete data and deploy code. If the agent is wrong, or has been tricked by a prompt injection, the action just runs. Tollgate puts the check in the code path that runs the action, not in the prompt, so the model cannot talk its way past it.

## Quickstart

```bash
git clone https://github.com/TADSTech/Tollgate.git
cd Tollgate
uv sync --extra dev
uv run tollgate demo
```

The demo starts a local Temporal server and runs a scripted agent. It reads a file (auto-approved), sends a refund (needs approval, a mock approver says yes), tries to delete data (denied) and calls an unlisted tool (falls back to the default rule). Use `--interactive` to answer at the terminal yourself, or `--slack` to approve in Slack ([setup](docs/SLACK_SETUP.md)).

## Use it in your agent

```python
from temporalio.client import Client
from tollgate import ActionDenied, Tollgate
from tollgate.policy import load_policy_file

client = await Client.connect("localhost:7233")
tg = Tollgate(client, load_policy_file("policy.yaml"), agent="support-bot")

@tg.gated(risk="high")
async def send_refund(order_id: str, amount: float, card_number: str) -> str:
    ...  # your real code; runs only after approval

try:
    await send_refund("A-1001", 49.0, "4242424242424242")
except ActionDenied as denied:
    print(f"not allowed: {denied}")   # also raised as ApprovalTimedOut when nobody answers
```

Run a worker (`uv run tollgate dev` does this for local work) and it handles the rest. Pass `tollgate_key="..."` on a call to make retries reuse one request; an approved request runs the function at most once.

## Policy

```yaml
default:
  rule: require_approval        # unknown actions need a person
  approvers: [alice]
  timeout_seconds: 120          # no answer in time means deny

rules:                          # first match wins; `match` is a name or glob
  - match: read_file
    rule: auto_approve
  - match: send_refund
    rule: require_approval
    approvers: [alice, bob]
    redact: [card_number]       # masked before it leaves the agent process
  - match: delete_*
    rule: require_approval
    approvers: [alice]
  - match: drop_database
    rule: always_deny
```

Invalid policies fail at load time with a readable message. Self-approval is off unless a rule sets `allow_self_approve: true`.

## How it works

```mermaid
sequenceDiagram
    participant A as Agent (@gated)
    participant T as Temporal workflow
    participant S as Slack / terminal
    participant H as Approver
    A->>T: start request (args redacted)
    T->>S: post request
    S->>H: Approve / Deny
    H->>S: click
    S->>T: signed decision
    T-->>A: approved / denied / timed out
    A->>A: run function once, or raise ActionDenied
```

- **Durable.** Waiting state lives in Temporal history, not in your process.
- **Fail closed.** Timeout, notification failure and unknown actions all end in deny or approval-required, never in a silent run.
- **Slack.** Requests are verified with Slack's signing secret and a five-minute freshness window. Only listed approvers count, and the message is updated with who decided and when.
- **Audit.** Every event goes to SQLite. `uv run tollgate audit export` prints it as JSON.

## Commands

| Command | What it does |
| --- | --- |
| `tollgate demo` | Scripted agent against a local Temporal server |
| `tollgate dev [--slack]` | Local Temporal server and worker with a terminal or Slack approver |
| `tollgate slack-server` | Web service that receives Slack button clicks (binds to `127.0.0.1` by default) |
| `tollgate audit export` | Dump the audit log as JSON |
| `tollgate status`, `tollgate decide` | Query or signal a request by workflow ID |

## Token mode (advanced)

Tollgate also ships an ERP-style mode where approval mints a short-lived, single-use Ed25519 token bound to the action's SHA-256 digest, and the downstream system verifies it with `tollgate.token`, which has no Temporal dependency. `examples/crash_demo.py` kills the Temporal server and worker mid-wait and shows the request surviving. See [THREAT_MODEL.md](THREAT_MODEL.md).

## Security

Read the [threat model](THREAT_MODEL.md) for what is and is not covered, and [SECURITY.md](SECURITY.md) to report a vulnerability. Short version: keep the Slack signing secret and bot token in the environment, run the handler behind TLS, and note that redaction masks by key name only.

## Development

```bash
uv sync --extra dev --extra slack
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[Apache-2.0](LICENSE). Demo-video audio credits are in [docs/CREDITS.md](docs/CREDITS.md).
