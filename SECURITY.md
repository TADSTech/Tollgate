# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private reporting: **Security > Report a vulnerability** on this repository. Include what you found, how to reproduce it, and the version or commit.

You can expect an acknowledgement within a few days. Fixes are released as soon as they are ready and credited in the [changelog](CHANGELOG.md) unless you prefer otherwise.

## Supported versions

Only the latest release on `main` receives fixes.

## Scope notes

The design goals and known gaps are in [THREAT_MODEL.md](THREAT_MODEL.md). Reports about gaps listed there as out of scope are still welcome as hardening suggestions.

## Operating safely

- Keep `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET` and `TEMPORAL_API_KEY` in the environment or a secret manager. `.env` is gitignored; never commit it.
- Run `tollgate slack-server` behind a TLS-terminating proxy or tunnel. It binds to `127.0.0.1` unless you pass `--host`.
- If a token or signing secret ever lands in a commit, rotate it. Removing it from history is not enough.
- Redaction masks arguments by key name. List every key that can hold a secret.
