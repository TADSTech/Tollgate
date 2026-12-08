# Tollgate

An open-source, crash-proof human-approval gate for AI agent actions on Temporal, with action-bound, single-use Ed25519 approval tokens.

> **Core invariant:** The approval check lives where the action executes, not inside the AI agent's prompt or good behavior.

## What v0.1 Proves

Run the one-command crash-survival demo:

```powershell
uv sync --extra dev
uv run python examples/crash_demo.py
```

1. An AI agent requests a **$50,000 purchase order** (it holds no ERP credentials).
2. Both the **Temporal server** and the **Tollgate worker** are forcefully killed mid-wait.
3. Both restart from the persisted SQLite Temporal database; the request is still `PENDING`.
4. Two human approvers (`alice` and `carol`) approve; Tollgate mints a short-lived, single-use Ed25519 token bound to the action's SHA-256 digest and executes the PO.
5. Direct ERP calls without a valid token are refused, and the hash-chained `audit.jsonl` verifies cleanly.

## Features in v0.1

- **Action-bound SHA-256 digest:** Canonical JSON digest over `(action_type, payload, requester, idempotency_key)`.
- **Durable Temporal workflow:** Survives worker and server crashes, enforces self-approval blocks, allowlists, vote de-duplication, digest matching, and timeouts.
- **YAML policy engine:** First-match-wins rules with static `groups`, `known_vendors`, channel `identity_map`, and default `deny`.
- **Standalone Ed25519 verifier:** `tollgate.token` has zero `temporalio` dependency so downstream services/ERPs can verify signatures, expiry, digest binding, and single-use `jti` replay protection directly.
- **Channels:** Console approver (`ConsoleChannel`) and Slack Socket Mode (`SlackChannel` via `uv sync --extra slack`).
- **Hash-chained audit log:** Append-only `audit.jsonl` with `uv run tollgate audit verify`.

## Development & Tests

```powershell
uv run ruff check src tests examples
uv run pytest -v
```

See [THREAT_MODEL.md](THREAT_MODEL.md) for the security checklist and explicit v0.1 boundaries.
