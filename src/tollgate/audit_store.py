"""SQLite audit log for gated actions, with a JSON export that groups events by request."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from tollgate.gate_workflow import AuditEvent

DEFAULT_DB = ".tollgate/audit.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL,
    event TEXT NOT NULL,
    at TEXT NOT NULL,
    details TEXT NOT NULL,
    digest TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS audit_request ON audit (request_id);
"""

# Terminal events, most specific first. The first one found in a request is its outcome.
_OUTCOMES = ("EXECUTED", "EXECUTION_FAILED", "EXECUTION_UNREPORTED", "NEVER_CLAIMED")


class SqliteAudit:
    """Append-only audit sink. Retried activities cannot create duplicate rows."""

    def __init__(self, path: str | Path = DEFAULT_DB) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(_SCHEMA)

    def write(self, event: AuditEvent) -> None:
        details = json.dumps(event.details, sort_keys=True, default=str)
        digest = hashlib.sha256(
            f"{event.request_id}|{event.event}|{event.at}|{details}".encode()
        ).hexdigest()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "INSERT OR IGNORE INTO audit (request_id, event, at, details, digest) "
                "VALUES (?, ?, ?, ?, ?)",
                (event.request_id, event.event, event.at, details, digest),
            )
            db.commit()


def export_audit(path: str | Path = DEFAULT_DB, request_id: str | None = None) -> dict[str, Any]:
    """Return every request with its decision, approver, timestamps, outcome and events."""
    with closing(sqlite3.connect(path)) as db:
        query = "SELECT request_id, event, at, details FROM audit"
        params: tuple[str, ...] = ()
        if request_id:
            query += " WHERE request_id = ?"
            params = (request_id,)
        rows = db.execute(query + " ORDER BY id", params).fetchall()

    grouped: dict[str, list[dict[str, Any]]] = {}
    for rid, event, at, details in rows:
        grouped.setdefault(rid, []).append({"event": event, "at": at, **json.loads(details)})

    requests = [_summarize(rid, events) for rid, events in grouped.items()]
    return {"requests": requests}


def _summarize(request_id: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    by_name = {e["event"]: e for e in events}
    requested = by_name.get("REQUESTED", {})
    decided = by_name.get("DECIDED", {})
    outcome = decided.get("state", "PENDING")
    for name in _OUTCOMES:
        if name in by_name:
            outcome = name
            break
    return {
        "request_id": request_id,
        "action": requested.get("action"),
        "agent": requested.get("agent"),
        "risk": requested.get("risk"),
        "rule": requested.get("rule"),
        "args": requested.get("args"),
        "requested_at": requested.get("at"),
        "decision": decided.get("state"),
        "decided_by": decided.get("decided_by"),
        "decided_at": decided.get("at"),
        "reason": decided.get("reason"),
        "outcome": outcome,
        "events": events,
    }
