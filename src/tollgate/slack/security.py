"""Verify that an incoming HTTP request really comes from Slack."""

from __future__ import annotations

import hashlib
import hmac
import time

MAX_AGE_SECONDS = 300


class SignatureError(Exception):
    """The request signature is missing, stale, or does not match."""


def compute_signature(signing_secret: str, timestamp: str, body: bytes) -> str:
    base = b"v0:" + timestamp.encode() + b":" + body
    digest = hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return f"v0={digest}"


def verify_request(
    signing_secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    *,
    now: float | None = None,
    max_age: int = MAX_AGE_SECONDS,
) -> None:
    """Raise SignatureError unless the signature is valid and the timestamp is fresh.

    The freshness check stops an attacker replaying a captured valid request later.
    """
    if not signing_secret:
        raise SignatureError("signing secret is not configured")
    if not timestamp or not signature:
        raise SignatureError("missing Slack signature headers")
    try:
        sent_at = int(timestamp)
    except ValueError as exc:
        raise SignatureError("invalid timestamp") from exc
    current = time.time() if now is None else now
    if abs(current - sent_at) > max_age:
        raise SignatureError("stale timestamp")
    expected = compute_signature(signing_secret, timestamp, body)
    if not hmac.compare_digest(expected, signature):
        raise SignatureError("signature mismatch")
