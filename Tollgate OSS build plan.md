# Tollgate: OSS build plan

Nov 27, 2026 · @Michael Tunwashe

Tollgate is an open-source library that lets an AI agent *ask* to do something risky, and makes a human approval the only way it can actually happen, even if the agent is compromised or the server crashes mid-wait. "Tollgate" is a placeholder name; check it is free on GitHub and PyPI before you commit to it.

## What v0.1 must prove

One command runs this story, and it is the demo and the README GIF:

1. An agent requests a $50,000 purchase order. It has no ERP credentials, so it can only ask.
2. Nobody clicks yet. You `kill -9` the worker and the Temporal server.
3. You restart both. The request is still waiting.
4. A real approver clicks Approve. The ERP accepts exactly one PO.
5. The ERP refuses any attempt to create a PO without a valid, single-use approval token for that exact PO.

If step 5 works, you have something the existing approval tools mostly do not advertise: the check lives where the action happens, not inside the agent's good behaviour.

## Scope

v0.1 is small on purpose. A finished small project beats a half-built platform on a resume.

**In v0.1**

- **Action request:** a typed action (vendor, amount, currency, description, requester) with a SHA-256 fingerprint over its canonical JSON. Every approval is bound to that fingerprint.
- **Durable wait:** a Temporal workflow that waits for an approval signal, with a timeout. Expiry means nothing happens.
- **Rules:** a YAML file, first match wins, mapping an action to a tier: auto-approve, one approver, two approvers, or deny. Example: over $10,000 needs 2 approvers; a new vendor needs the finance group; amount over $1M is denied.
- **Approval token:** after enough approvals the gate mints a signed token (Ed25519) that is bound to one fingerprint, expires in minutes, and works once. A small verifier library is what the ERP calls.
- **Channels:** a console approver and Slack buttons over Socket Mode (no public URL needed). The approver's identity comes from Slack's authenticated payload, never from the button value.
- **Audit log:** an append-only, hash-chained record of every request, decision and token, so tampering is detectable.
- **Demo ERP:** a SQLite stand-in that refuses to create a PO without a valid token.

**Left out of v0.1, on purpose**

- A web dashboard, multi-tenant hosting, SSO, billing.
- Your own rules language. Use plain YAML conditions now; consider CEL or Cedar later.
- WhatsApp, SMS and email channels. These are the most promising differentiator for your market, so they are the v0.2 headline, but only after v0.1 ships.
- LLM-based risk scoring and anything that touches real money.

## Stack and repo layout

Python 3.11+ with the Temporal Python SDK. Python has the most mature Temporal SDK; TypeScript works too if you would rather build in it, and the design does not change.

| Piece | Choice | Why |
| --- | --- | --- |
| Durable workflow | `temporalio` | The crash-survival story and a resume keyword |
| Local server | `temporal server start-dev` with `--db-filename` | One binary, SQLite file, no Docker. Roughly 125 MB unpacked, which matters on your disk |
| Slack | `slack-bolt` in Socket Mode | No public URL or hosting needed |
| Signing | `cryptography` (Ed25519) | Small, standard, fast |
| Rules | PyYAML + pydantic | Validated config, readable errors |
| Tests | `pytest`, `pytest-asyncio` | Run against a real local Temporal server, not mocks |

```
tollgate/
  README.md  THREAT_MODEL.md  LICENSE (Apache-2.0)
  pyproject.toml
  src/tollgate/
    action.py        # Action model + canonical digest
    rules.py         # YAML rules -> tier
    workflow.py      # the durable gate (signal, timer, status query)
    activities.py    # side effects: notify, mint token
    token.py         # mint + verify, Ed25519, single-use
    audit.py         # hash-chained log
    channels/        # console.py, slack.py  (whatsapp.py later)
    client.py        # request_action(), approve(), status()
  examples/
    demo_erp.py      # SQLite ERP that demands a valid token
    crash_demo.py    # kill -9 worker + server, restart, approve
  tests/
```

Keep the workflow itself free of I/O: no clocks, no random, no network. Everything with a side effect goes in an activity. That one rule keeps replay deterministic, and it is the thing interviewers ask about.

## Milestones

The dates assume about 6 hours a week and your exams starting 18 Jan 2027, so M0 to M3 land before the break and M4 to M6 wait. Move them freely; the order matters more than the dates. Each milestone has a done-when check, so you always know whether you are finished.

1. **M0, learning spike (by 30 Nov).** One file of about 30 lines: a Temporal workflow that waits for a signal called `approve`, then returns. Run it, kill it mid-wait, restart, send the signal, watch it finish. *Done when* you can explain in two sentences why it resumed.
2. **M1, the core gate (by 6 Dec).** Action model with canonical-JSON digest. Workflow with a `decide` signal, a timeout and a `status` query. Decisions are validated inside the workflow: approver on the allowlist, not the requester, digest matches, no duplicate votes. *Done when* approve executes once, and reject and expiry never execute.
3. **M2, rules (by 13 Dec).** The YAML rules file and a function `tier_for(action)`. First match wins, default is deny. *Done when* a table-driven test covers every rule, including the "no rule matched" case.
4. **M3, the approval token (by 20 Dec).** Mint on approval, verify in the ERP: signed, bound to the digest, expires, single use (store the token id the first time it is seen). *Done when* the demo ERP rejects a missing, expired, replayed and wrong-action token.
5. **M4, Slack (after the break).** Block Kit message with Approve and Reject buttons, Socket Mode listener, message updated when the request closes. The approver is `body["user"]["id"]` from Slack's signed payload. *Done when* a real click in a test workspace approves a request.
6. **M5, audit log (after the break).** Append-only, each entry hashes the previous one; a `verify` command re-walks the chain. *Done when* editing one old line makes `verify` fail.
7. **M6, release v0.1.0.** The crash demo recorded as a GIF in the README, the threat model written, CI green, a tag pushed. *Done when* a stranger can clone, run one command and see the demo.

If you only finish M0 to M3, you still have a coherent project: a crash-proof gate with a token the ERP enforces. Slack is a front end, not the idea.

## Security checklist and tests

Every row is one thing that can go wrong and the test that proves it cannot. Write the test first. This table is also the skeleton of `THREAT_MODEL.md`, and it is the part that makes the project read as security work rather than a Slack bot.

| What goes wrong | How the design stops it | Test |
| --- | --- | --- |
| The requester approves their own request | Workflow ignores decisions from the requester | self-approval is ignored |
| A non-approver clicks Approve | Allowlist checked inside the workflow | stranger is ignored |
| The request is changed after approval | Approval carries the digest; mismatch is ignored | tampered digest is ignored |
| One person approves twice to reach two approvals | Votes de-duplicated per approver | same person twice counts once |
| Double click or a stale button | Duplicate ignored; message rewritten without buttons on close | duplicate decision is ignored |
| Nobody ever answers | Timeout ends in "expired", never execution | expiry never executes |
| The server dies mid-wait | State lives in Temporal's persisted history | worker replaced mid-wait still finishes |
| The ERP write succeeds but the worker dies before reporting | Idempotency key on the ERP write, retried safely | crash after commit creates one PO |
| A stolen token is reused | Single use: token id stored on first sight | replayed token is rejected |
| A token is used for a different action | Token bound to the digest | wrong-action token is rejected |
| A token is used much later | Short expiry | expired token is rejected |
| Slack is misconfigured or down for good | Permanent errors fail closed: nothing executes | bad token leads to "notification failed", no PO |
| The agent bypasses the gate | Agent holds no ERP credentials; only a valid token works | direct ERP call without token is refused |
| Workflow code changes break running requests | Replay test against a saved history | history replays deterministically |
| Secrets end up in the repo | `.env.example` only, a secret scan in CI | CI secret scan passes |

## Release checklist and resume bullets

- [ ] Apache-2.0 `LICENSE`, and a README whose first screen is the crash-demo GIF plus the one-sentence pitch
- [ ] `THREAT_MODEL.md` built from the security table above, with an honest "not covered" section
- [ ] GitHub Actions: lint, `pytest` against a local Temporal server, and a secret scan
- [ ] A one-command demo (`make demo`) that a stranger can run in under five minutes
- [ ] `CONTRIBUTING.md` and three issues labelled `good first issue` (for example the WhatsApp channel)
- [ ] Tag `v0.1.0`, then one LinkedIn post and one X thread: the crash demo clip first, the design lesson second
- [ ] In parallel, talk to 5 people who approve payments or access (ops, finance, a small business owner) and ask how they do it today. Write down what they say before building v0.2

**Resume bullets, to adapt once they are true.** Put real numbers in only after you have them; do not claim a count you have not measured.

- Built Tollgate, an open-source human-approval gate for AI agent actions on Temporal, where pending approvals survive worker and server crashes (verified by `kill -9` tests).
- Designed action-bound, single-use, short-lived signed approval tokens (Ed25519) so an agent without ERP credentials cannot act without a human sign-off.
- Wrote a threat model and a test suite covering self-approval, tampering, replay and double execution; added hash-chained audit logs and replay-determinism tests in CI.

One honest note for interviews: approval gates are a crowded category, so describe Tollgate as a reference implementation of a specific design (verifiable, action-bound approvals), not as a competitor to the commercial products.
