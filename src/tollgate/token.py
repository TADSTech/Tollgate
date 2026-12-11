"""Standalone Ed25519 approval token minting and verification (zero Temporal dependency)."""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


class TokenVerificationError(Exception):
    """Raised when an approval token is missing, malformed, invalid, expired, or replayed."""


@dataclass(frozen=True)
class TokenClaims:
    """Verified claims inside an Ed25519 approval token."""

    jti: str
    digest: str
    iat: int
    exp: int
    approvers: list[str]


class UsedTokenStore(Protocol):
    """Single-use token tracking store."""

    def record_if_unused(self, jti: str, expires_at: int) -> bool:
        """Atomically record jti if unseen. Return True if unused, False if replayed."""
        ...


class InMemoryTokenStore:
    """Thread-unsafe in-memory UsedTokenStore for unit tests."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def record_if_unused(self, jti: str, expires_at: int) -> bool:
        if jti in self._seen:
            return False
        self._seen.add(jti)
        return True


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def generate_keypair() -> tuple[bytes, bytes]:
    """Generate a new Ed25519 (private_pem, public_pem) pair."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv_pem, pub_pem


def load_private_key(pem_bytes: bytes) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem_bytes, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("Expected Ed25519PrivateKey")
    return key


def load_public_key(pem_bytes: bytes) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem_bytes)
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError("Expected Ed25519PublicKey")
    return key


def ensure_keypair_files(
    private_path: str | Path,
    public_path: str | Path,
) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Load Ed25519 keypair from disk, generating both PEM files if missing."""
    priv_file = Path(private_path)
    pub_file = Path(public_path)
    if priv_file.exists() and pub_file.exists():
        return (
            load_private_key(priv_file.read_bytes()),
            load_public_key(pub_file.read_bytes()),
        )
    priv_pem, pub_pem = generate_keypair()
    # Create the private key owner-only from the start, so it is never briefly world-readable.
    fd = os.open(priv_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(priv_pem)
    pub_file.write_bytes(pub_pem)
    return load_private_key(priv_pem), load_public_key(pub_pem)


def mint_token(
    private_key: Ed25519PrivateKey,
    *,
    digest: str,
    approvers: list[str],
    ttl_seconds: int = 300,
    now: int | None = None,
) -> tuple[str, str]:
    """Mint a short-lived, action-bound, single-use Ed25519 token.

    Returns (token_string, jti).
    """
    issued_at = int(time.time()) if now is None else now
    jti = uuid.uuid4().hex
    claims = {
        "jti": jti,
        "digest": digest,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "approvers": list(approvers),
    }
    payload_bytes = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload_b64 = _b64u_encode(payload_bytes)
    sig = private_key.sign(payload_b64.encode("ascii"))
    return f"{payload_b64}.{_b64u_encode(sig)}", jti


def verify_token(
    token: str,
    *,
    expected_digest: str,
    public_key: Ed25519PublicKey,
    used_store: UsedTokenStore | None = None,
    now: int | None = None,
) -> TokenClaims:
    """Verify signature, expiry, action digest binding, and single-use jti."""
    if not token or "." not in token:
        raise TokenVerificationError("malformed token")

    parts = token.split(".")
    if len(parts) != 2:
        raise TokenVerificationError("malformed token")
    payload_b64, sig_b64 = parts

    try:
        sig = _b64u_decode(sig_b64)
        public_key.verify(sig, payload_b64.encode("ascii"))
        raw_claims = json.loads(_b64u_decode(payload_b64).decode("utf-8"))
        claims = TokenClaims(
            jti=str(raw_claims["jti"]),
            digest=str(raw_claims["digest"]),
            iat=int(raw_claims["iat"]),
            exp=int(raw_claims["exp"]),
            approvers=list(raw_claims["approvers"]),
        )
    except (InvalidSignature, ValueError, KeyError, TypeError) as exc:
        raise TokenVerificationError(f"invalid token signature or payload: {exc}") from exc

    current_time = int(time.time()) if now is None else now
    if claims.exp < current_time:
        raise TokenVerificationError("token expired")

    if claims.digest != expected_digest:
        raise TokenVerificationError("token digest does not match action")

    if used_store is not None and not used_store.record_if_unused(claims.jti, claims.exp):
        raise TokenVerificationError("token already used (replay)")

    return claims
