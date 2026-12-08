# PLAN

Target: GenHacks, track "AI, Agentic Systems, Cybersecurity, and Dev Tools". Hard deadline 26 Dec 2026 5pm EST (11pm Lagos). Target submit 23 Dec.
Rules: commit per step, no secrets, cut rather than half-build. HUMAN steps are marked. See STATUS.md for the audit.

## Phase 0: audit
- [x] Read repo, run tests, write STATUS.md
- [x] Gap list (below)
- [x] `git init`, baseline commit

## Phase 1: core without Slack
- [x] `@gated(risk=...)` decorator (async functions only; module-level and `Tollgate.gated`)
- [x] Workflow: request -> wait -> decision; `Denied` / `TimedOut` exceptions the agent can catch
- [x] Timeout defaults to deny
- [x] Idempotency: workflow id from idempotency key; duplicate signal ignored; action runs once
- [x] Terminal mock approver, and `tollgate dev` (local Temporal + worker)
- [x] Tests: approve, deny, timeout, duplicate signal, unknown action -> default policy

## Phase 2: policy and audit
- [x] New `policy.py` (auto_approve / require_approval / always_deny, glob patterns, approvers, timeout, redact, allow_self_approve, default) with clear errors
- [x] Redaction (args, done in the caller before they reach the workflow; Slack text, logs, audit)
- [x] SQLite audit + `tollgate audit export` (JSON); keep hash chain if cheap
- [x] Tests: policy matching, validation errors, redaction

## Phase 3: Slack
- [x] docs/SLACK_SETUP.md (click-by-click) and `slack-app-manifest.yaml`
- [x] HTTP handler: signature verify, stale timestamp reject, approver allow-list, message update with who/when
- [x] Tests for signature, replay, allow-list, double click
- [ ] HUMAN: create app from manifest, install, fill `.env`

## Phase 4: demo agent
- [x] Scripted agent: read file (auto), refund (approval), delete dir (denied), unlisted tool (default)
- [x] `tollgate demo` against mock approver (Slack mode written, needs HUMAN setup to verify)
- [x] Readable terminal lines: requested / waiting / approved / denied / ran

## Phase 5: deploy
- [ ] docs/DEPLOY.md, Deployxa deploy (HUMAN: account and login). Cap at half a day, else fall back and note it.

## Phase 6: polish and submission pack
- [ ] README: pitch, mermaid diagram, 5-minute quickstart, policy example, security notes, "Built with" (list AI tools), license (Apache-2.0 already in repo)
- [ ] ruff format + lint, CI green, remove dead code and stray files (decide on `book/`, build plan note)
- [ ] docs/DEVPOST.md, docs/DEMO_SCRIPT.md, docs/img/ screenshots (HUMAN: screenshots, recording)
- [ ] Secrets scan incl. history; README quickstart followed in a clean directory

## Cut order if short
1. Escalation  2. Deployxa  3. Audit export polish  4. LLM-driven agent
