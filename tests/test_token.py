"""Tests for standalone Ed25519 approval tokens."""

import pytest

from tollgate.token import (
    InMemoryTokenStore,
    TokenVerificationError,
    generate_keypair,
    load_private_key,
    load_public_key,
    mint_token,
    verify_token,
)


def test_token_valid_and_single_use_replay_rejected() -> None:
    priv_pem, pub_pem = generate_keypair()
    priv = load_private_key(priv_pem)
    pub = load_public_key(pub_pem)
    store = InMemoryTokenStore()

    token, jti = mint_token(priv, digest="abc123", approvers=["alice"], ttl_seconds=60, now=1000)
    claims = verify_token(
        token, expected_digest="abc123", public_key=pub, used_store=store, now=1010
    )
    assert claims.jti == jti
    assert claims.approvers == ["alice"]

    with pytest.raises(TokenVerificationError, match="replay"):
        verify_token(token, expected_digest="abc123", public_key=pub, used_store=store, now=1015)


def test_token_expired_wrong_action_and_tampered_rejected() -> None:
    priv_pem, pub_pem = generate_keypair()
    priv = load_private_key(priv_pem)
    pub = load_public_key(pub_pem)

    token, _ = mint_token(priv, digest="abc123", approvers=["alice"], ttl_seconds=60, now=1000)

    with pytest.raises(TokenVerificationError, match="expired"):
        verify_token(token, expected_digest="abc123", public_key=pub, now=1061)

    with pytest.raises(TokenVerificationError, match="digest"):
        verify_token(token, expected_digest="different", public_key=pub, now=1010)

    tampered = token[:-4] + "AAAA"
    with pytest.raises(TokenVerificationError, match="invalid"):
        verify_token(tampered, expected_digest="abc123", public_key=pub, now=1010)
