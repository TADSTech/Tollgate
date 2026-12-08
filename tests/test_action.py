"""Tests for Action schema and canonical SHA-256 digest."""

import pytest
from pydantic import ValidationError

from tollgate.action import Action, canonical_digest, validate_action_payload


def test_canonical_digest_is_deterministic_across_key_order() -> None:
    a1 = Action(
        action_type="purchase_order",
        payload={"vendor": "Acme", "amount": 50000, "currency": "USD", "description": "Servers"},
        requester="agent-1",
        idempotency_key="po-123",
        created_at="2026-11-27T00:00:00+00:00",
    )
    a2 = Action(
        action_type="purchase_order",
        payload={"description": "Servers", "currency": "USD", "amount": 50000, "vendor": "Acme"},
        requester="agent-1",
        idempotency_key="po-123",
        created_at="2026-11-27T01:00:00+00:00",
    )
    assert canonical_digest(a1) == canonical_digest(a2)


def test_canonical_digest_changes_on_payload_tamper() -> None:
    a1 = Action(
        action_type="purchase_order",
        payload={"vendor": "Acme", "amount": 50000, "currency": "USD", "description": "Servers"},
        requester="agent-1",
        idempotency_key="po-123",
    )
    a2 = a1.model_copy(
        update={
            "payload": {
                "vendor": "Acme",
                "amount": 50001,
                "currency": "USD",
                "description": "Servers",
            }
        }
    )
    assert canonical_digest(a1) != canonical_digest(a2)


def test_validate_purchase_order_payload() -> None:
    valid = Action(
        action_type="purchase_order",
        payload={"vendor": "Acme", "amount": 100, "currency": "USD", "description": "Pens"},
        requester="agent-1",
        idempotency_key="po-1",
    )
    validate_action_payload(valid)

    invalid = Action(
        action_type="purchase_order",
        payload={"vendor": "Acme", "amount": -5, "currency": "USD", "description": "Pens"},
        requester="agent-1",
        idempotency_key="po-2",
    )
    with pytest.raises(ValidationError):
        validate_action_payload(invalid)
