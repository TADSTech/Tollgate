# Contributing

Bug reports, fixes and docs are welcome.

## Setup

```bash
uv sync --extra dev --extra slack
uv run pytest
uv run ruff check src tests examples
uv run ruff format src tests examples
```

Tests run against Temporal's real local test server, which is downloaded on first run.

## Pull requests

- Keep each PR to one change, with a test when behaviour changes.
- Run lint, format and tests before pushing. CI runs the same.
- Security-sensitive changes (signature checks, tokens, policy matching, redaction) need a test that fails without the change.
- Do not commit secrets, `.env`, key files or databases.

By contributing you agree your work is licensed under Apache-2.0.
