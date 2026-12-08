"""Action models and canonical SHA-256 digest computation."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class PurchaseOrder(BaseModel):
    """Typed payload for purchase_order actions."""

    vendor: str = Field(min_length=1)
    amount: float = Field(gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    description: str = Field(min_length=1)


class Action(BaseModel):
    """Generic action envelope submitted to Tollgate for approval."""

    action_type: str = Field(min_length=1)
    payload: dict[str, Any]
    requester: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


def validate_action_payload(action: Action) -> None:
    """Validate known action payloads against their typed Pydantic schemas."""
    if action.action_type == "purchase_order":
        PurchaseOrder.model_validate(action.payload)


def canonical_json(data: Any) -> str:
    """Serialize data deterministically for hashing and signing."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def canonical_digest(action: Action) -> str:
    """Compute SHA-256 hex digest over the immutable fields of an Action."""
    canonical_payload = {
        "action_type": action.action_type,
        "idempotency_key": action.idempotency_key,
        "payload": action.payload,
        "requester": action.requester,
    }
    return hashlib.sha256(canonical_json(canonical_payload).encode("utf-8")).hexdigest()
