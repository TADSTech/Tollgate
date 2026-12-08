"""SQLite audit store and JSON export."""

from __future__ import annotations

import json
from pathlib import Path

from tollgate.audit_store import SqliteAudit, export_audit
from tollgate.cli import main
from tollgate.gate_workflow import AuditEvent


def _ev(rid: str, name: str, at: str, **details: object) -> AuditEvent:
    return AuditEvent(request_id=rid, event=name, at=at, details=dict(details))


def _populate(db: Path) -> None:
    audit = SqliteAudit(db)
    audit.write(_ev("r1", "REQUESTED", "t1", action="send_refund", agent="a", risk="high", args={}))
    audit.write(_ev("r1", "DECIDED", "t2", state="APPROVED", decided_by="alice", reason=None))
    audit.write(_ev("r1", "EXECUTED", "t3"))
    audit.write(_ev("r2", "REQUESTED", "t4", action="delete_dir", agent="a", risk="high", args={}))
    audit.write(_ev("r2", "DECIDED", "t5", state="DENIED", decided_by="bob", reason="denied"))


def test_export_summarizes_each_request(tmp_path: Path) -> None:
    db = tmp_path / "audit.db"
    _populate(db)
    reqs = {r["request_id"]: r for r in export_audit(db)["requests"]}
    assert reqs["r1"]["decided_by"] == "alice"
    assert reqs["r1"]["outcome"] == "EXECUTED"
    assert reqs["r1"]["requested_at"] == "t1" and reqs["r1"]["decided_at"] == "t2"
    assert reqs["r2"]["decision"] == "DENIED"
    assert reqs["r2"]["outcome"] == "DENIED"
    assert [e["event"] for e in reqs["r1"]["events"]] == ["REQUESTED", "DECIDED", "EXECUTED"]


def test_retried_write_does_not_duplicate(tmp_path: Path) -> None:
    db = tmp_path / "audit.db"
    audit = SqliteAudit(db)
    event = _ev("r1", "REQUESTED", "t1", action="x")
    audit.write(event)
    audit.write(event)
    assert len(export_audit(db)["requests"][0]["events"]) == 1


def test_export_filter_and_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    db = tmp_path / "audit.db"
    _populate(db)
    assert len(export_audit(db, "r2")["requests"]) == 1

    out = tmp_path / "out.json"
    monkeypatch.setattr(
        "sys.argv", ["tollgate", "audit", "export", "--db", str(db), "--out", str(out)]
    )
    try:
        main()
    except SystemExit as exc:
        assert exc.code == 0
    assert len(json.loads(out.read_text())["requests"]) == 2
