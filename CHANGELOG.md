# Changelog

## 0.2.0

- `@gated(risk=...)` decorator and `Tollgate` client; `ActionDenied` and `ApprovalTimedOut` for agents to catch.
- YAML policy: `auto_approve`, `require_approval`, `always_deny`, glob matching, default rule, redaction, `allow_self_approve`.
- Slack approvals over HTTP with signature and freshness checks, approver allow-list and message updates.
- SQLite audit log and `tollgate audit export`.
- `tollgate dev` and `tollgate demo` commands.
- Security: `slack-server` binds to `127.0.0.1` by default, private keys are created with mode 0600, and agent arguments can no longer break out of the Slack code block.

## 0.1.0

- Durable Temporal approval workflow with Ed25519 single-use approval tokens, hash-chained audit log and crash-survival demo.
