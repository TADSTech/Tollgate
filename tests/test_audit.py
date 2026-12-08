"""Tests for hash-chained audit log and tamper detection."""

import json
from pathlib import Path

from tollgate.audit import AuditLog, verify_chain


def test_audit_chain_detects_tampering(tmp_path: Path) -> None:
    log_file = tmp_path / "audit.jsonl"
    audit = AuditLog(log_file)
    audit.append({"event_type": "REQUEST_RECEIVED", "digest": "d1"})
    audit.append({"event_type": "TOKEN_MINTED", "jti": "j1"})
    audit.append({"event_type": "ACTION_EXECUTED", "po_id": 1})

    ok, count, err = verify_chain(log_file)
    assert ok is True
    assert count == 3
    assert err is None

    # Tamper with line 2
    lines = log_file.read_text(encoding="utf-8").splitlines()
    row2 = json.loads(lines[1])
    row2["event"]["jti"] = "tampered-jti"
    lines[1] = json.dumps(row2)
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok, _, err = verify_chain(log_file)
    assert ok is False
    assert err is not None
    assert "line 2" in err
