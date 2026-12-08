"""Demo SQLite ERP that refuses to create a PO without a valid single-use Ed25519 token."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from tollgate.action import Action, PurchaseOrder, canonical_digest
from tollgate.token import TokenVerificationError, verify_token


class DemoERP:
    """SQLite-backed ERP stand-in enforcing action-bound, single-use approval tokens."""

    def __init__(self, db_path: str | Path, public_key: Ed25519PublicKey) -> None:
        self.db_path = str(db_path)
        self.public_key = public_key
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS used_tokens (
                    jti TEXT PRIMARY KEY,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS purchase_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    vendor TEXT NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT NOT NULL,
                    description TEXT NOT NULL,
                    requester TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    token_jti TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_purchase_order(
        self,
        action: Action,
        token: str | None,
        *,
        now: int | None = None,
    ) -> dict[str, Any]:
        """Create a PO only if token is valid, bound to action digest, and not replayed."""
        if not token:
            raise TokenVerificationError("missing approval token")

        if action.action_type != "purchase_order":
            raise ValueError(f"unsupported action_type for ERP: {action.action_type}")

        po = PurchaseOrder.model_validate(action.payload)
        digest = canonical_digest(action)

        # Verify signature, expiry, and digest binding before touching the DB
        claims = verify_token(
            token,
            expected_digest=digest,
            public_key=self.public_key,
            used_store=None,
            now=now,
        )

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Idempotent retry: if this exact idempotency_key already committed, return it
            existing = conn.execute(
                "SELECT * FROM purchase_orders WHERE idempotency_key = ?",
                (action.idempotency_key,),
            ).fetchone()
            if existing is not None:
                return dict(existing)

            # Enforce single-use jti atomically
            try:
                conn.execute(
                    "INSERT INTO used_tokens (jti, expires_at) VALUES (?, ?)",
                    (claims.jti, claims.exp),
                )
            except sqlite3.IntegrityError as exc:
                raise TokenVerificationError("token already used (replay)") from exc

            created_at = datetime.now(UTC).isoformat()
            cursor = conn.execute(
                """
                INSERT INTO purchase_orders (
                    idempotency_key, vendor, amount, currency,
                    description, requester, approved_by, token_jti, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action.idempotency_key,
                    po.vendor,
                    po.amount,
                    po.currency,
                    po.description,
                    action.requester,
                    json.dumps(claims.approvers),
                    claims.jti,
                    created_at,
                ),
            )
            row = conn.execute(
                "SELECT * FROM purchase_orders WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
            return dict(row)

    def list_purchase_orders(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM purchase_orders ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]
