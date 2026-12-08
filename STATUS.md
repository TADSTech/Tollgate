# STATUS (Phase 0 audit)

Stack: Python 3.13 (requires >=3.11), `uv`, `temporalio`, `pydantic`, `pyyaml`, `cryptography`, optional `slack-bolt`. Tests: pytest + pytest-asyncio against the real Temporal test server (auto-downloaded to `%TEMP%`, no separate install). Lint: ruff.

Machine: no `make`, no `docker`, no `temporal` CLI on PATH. Plan: expose `dev`, `demo`, `test` as `tollgate` CLI subcommands (works on Windows and Linux), plus a thin Makefile for Linux/macOS. Start the dev server through `temporalio.testing.WorkflowEnvironment.start_local`, which reuses the already-downloaded binary.

Verdict: build on the existing code. It is not a rewrite candidate; it is a narrower, ERP-shaped version of the same idea.

## Results

- `uv run pytest -q`: 19 passed (20s).
- `uv run ruff check src tests examples`: clean.
- Not a git repository (no history). Action: `git init`, commit the baseline, then commit per step.

## What exists and works

| Piece | File | State |
| --- | --- | --- |
| Durable approval workflow (signal, query, timeout, self-approval block, allow-list, digest check, vote de-dup) | `workflow.py` | Working, tested |
| Action envelope + canonical SHA-256 digest | `action.py` | Working. Has a PurchaseOrder-specific schema |
| Policy (first match wins) | `rules.py` | Working but PO-shaped (`min_amount`, `new_vendor`). Default is **deny**, brief wants default **require_approval** |
| Ed25519 single-use approval tokens + standalone verifier | `token.py` | Working, tested. Extra beyond brief |
| Hash-chained `audit.jsonl` + `audit verify` | `audit.py`, `cli.py` | Working. No sqlite, no JSON export |
| Console channel | `channels/console.py` | Working |
| Slack buttons over Socket Mode | `channels/slack.py` | Written, untested against Slack. No signature check (Socket Mode needs none), no allow-list message update with who/when, Reject not Deny |
| Crash-survival demo, ERP demo | `examples/` | Working |

## Gaps against the target spec

- No `@gated(risk=...)` decorator or agent-facing API; only low-level `start_gate`/`send_decision`.
- Workflow does not block a caller on a decision and raise a typed error on deny; it runs a token + execute activity instead.
- Policy: wrong vocabulary (tiers vs auto_approve/require_approval/always_deny), no glob patterns for action names, no redaction fields, no `allow_self_approve`, no validation messages beyond pydantic.
- No redaction anywhere. Slack message prints the raw payload.
- Audit: no sqlite, no `audit export` JSON.
- Slack: no HTTP handler, no request-signature verification or stale-timestamp rejection, no app manifest, no setup doc.
- No escalation (planned cut candidate).
- No demo agent, no `dev`/`demo`/`test` commands, no mock-approver mode wired as a runnable.
- README describes v0.1 ERP story, not the brief. No "Built with", no diagram, no DEVPOST/DEMO_SCRIPT/DEPLOY docs.
- CI exists (ruff + pytest on 3.12).
- `.gitignore` ignores `book/`; `Tollgate OSS build plan.md` and `book/` are working notes, decide at hygiene time whether to ship them.

## Risks

- The workflow currently owns token minting and execution. The `@gated` model needs the action to run in the caller (agent) process after approval. Plan: keep the workflow as the decision engine and make execution a caller-side step guarded by the workflow result. Keep tokens as an optional extra; do not break existing tests.
- Idempotency: workflow ID derived from the idempotency key gives dedupe on retry; Slack double-click is already ignored once state leaves PENDING.
