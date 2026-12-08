"""Redact sensitive argument values before they leave the agent process."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"


def redact_args(args: dict[str, Any], fields: Iterable[str]) -> dict[str, Any]:
    """Return a copy of `args` with the named fields masked, at any nesting depth.

    Field names match case-insensitively. Masking is by key, so a secret placed
    under another key is not detected; list the keys your actions use.
    """
    names = {f.lower() for f in fields}

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: (REDACTED if str(k).lower() in names else walk(v)) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [walk(v) for v in value]
        return value

    return walk(args)
