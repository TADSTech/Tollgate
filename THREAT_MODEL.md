# Tollgate Threat Model

Tollgate is designed around one core invariant: **the approval check lives where the action executes, not inside the AI agent's prompt or good behavior.**

## Threats & Mitigations

| Threat | Mitigation | Verification |
| --- | --- | --- |
| **Requester approves their own request** | `ApprovalGateWorkflow.decide` ignores signals where canonical approver == `action.requester` | `test_self_approval_stranger_and_tampered_digest_ignored` |
| **Unauthorized user clicks Approve** | Allowlist checked inside deterministic workflow state | `test_self_approval_stranger_and_tampered_digest_ignored` |
| **Action payload modified after approval** | Approval signal carries SHA-256 `canonical_digest`; token is bound to `digest` | `test_canonical_digest_changes_on_payload_tamper`, `test_token_expired_wrong_action_and_tampered_rejected` |
| **Single approver votes twice for 2-approver rule** | Votes de-duplicated per canonical approver ID | `test_two_approvers_and_duplicate_vote_ignored` |
| **Double click or stale button** | Signals ignored once workflow leaves `PENDING`; Slack message buttons removed on close | `test_workflow.py` |
| **Approver never responds** | `workflow.wait_condition` timeout transitions to `EXPIRED`, never executes | `test_rejection_and_expiry_never_execute` |
| **Worker or Temporal server crashes mid-wait** | State persisted in Temporal history (`--db-filename` SQLite) | `examples/crash_demo.py` |
| **Crash after ERP commit before reporting** | `idempotency_key` unique constraint in ERP + safe retry | `test_erp_rejects_missing_expired_wrong_action_and_replayed_tokens` |
| **Stolen token replayed** | Single-use `jti` recorded atomically in `used_tokens` table on first sight | `test_token_valid_and_single_use_replay_rejected` |
| **Token used for a different action** | Ed25519 signature covers `digest`; ERP verifies `claims.digest == canonical_digest(action)` | `test_erp_rejects_missing_expired_wrong_action_and_replayed_tokens` |
| **Token used after expiry** | Short `exp` claim (default 5 min) verified before execution | `test_token_expired_wrong_action_and_tampered_rejected` |
| **Notification channel down** | Permanent notification failure transitions workflow to `FAILED` (fail-closed) | `test_auto_approve_and_deny_and_notification_fail_closed` |
| **Agent bypasses Tollgate** | Agent holds no ERP credentials; ERP rejects calls without a valid signed token | `test_erp_rejects_missing_expired_wrong_action_and_replayed_tokens` |
| **Workflow code update breaks in-flight requests** | `Replayer` determinism test against saved workflow history | `tests/test_replay.py` |

## Explicitly Not Covered in v0.1

- **Compromised Ed25519 private key or host:** v0.1 stores the dev signing key on disk/env; production deployments should use KMS/HSM.
- **Multi-tenant RBAC / SSO:** v0.1 uses a static YAML policy and identity map.
- **Channel spoofing outside Slack:** Console channel trusts local CLI access; Slack channel relies on Slack's signed Socket Mode payload (`body["user"]["id"]`).
