"""Append-only, hash-chained JSONL audit log with tamper verification."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tollgate.action import canonical_json

GENESIS_HASH = "0" * 64


def _compute_entry_hash(record_without_hash: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(record_without_hash).encode("utf-8")).hexdigest()


class AuditLog:
    """Append-only hash-chained JSONL audit log."""

    def __init__(self, path: str | Path = "audit.jsonl") -> None:
        self.path = Path(path)

    def _last_state(self) -> tuple[int, str]:
        if not self.path.exists():
            return 0, GENESIS_HASH
        lines = [ln for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return 0, GENESIS_HASH
        last = json.loads(lines[-1])
        return int(last["seq"]), str(last["entry_hash"])

    def append(self, event: dict[str, Any]) -> dict[str, Any]:
        """Append a new event chained to the previous entry's hash."""
        last_seq, prev_hash = self._last_state()
        record = {
            "seq": last_seq + 1,
            "timestamp": datetime.now(UTC).isoformat(),
            "prev_hash": prev_hash,
            "event": event,
        }
        entry_hash = _compute_entry_hash(record)
        full_record = {**record, "entry_hash": entry_hash}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(canonical_json(full_record) + "\n")
            f.flush()
        return full_record


def verify_chain(path: str | Path) -> tuple[bool, int, str | None]:
    """Re-walk the entire audit log and verify every hash link.

    Returns (is_valid, entry_count, error_message).
    """
    log_path = Path(path)
    if not log_path.exists():
        return False, 0, f"audit log not found: {log_path}"

    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    expected_prev = GENESIS_HASH
    for idx, line in enumerate(lines, start=1):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            return False, idx - 1, f"line {idx}: invalid JSON ({exc})"

        if record.get("seq") != idx:
            return False, idx - 1, f"line {idx}: expected seq {idx}, got {record.get('seq')}"
        if record.get("prev_hash") != expected_prev:
            return False, idx - 1, f"line {idx}: prev_hash mismatch"

        claimed_hash = record.get("entry_hash")
        without_hash = {k: v for k, v in record.items() if k != "entry_hash"}
        actual_hash = _compute_entry_hash(without_hash)
        if claimed_hash != actual_hash:
            return False, idx - 1, f"line {idx}: entry_hash mismatch (tampered)"

        expected_prev = actual_hash

    return True, len(lines), None
