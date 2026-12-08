"""Table-driven tests for the YAML rules engine."""

from pathlib import Path

import pytest

from tollgate.action import Action
from tollgate.rules import load_policy, tier_for


@pytest.fixture
def example_policy():
    return load_policy(Path(__file__).resolve().parents[1] / "rules.example.yaml")


@pytest.mark.parametrize(
    (
        "action_type",
        "vendor",
        "amount",
        "expected_rule",
        "expected_tier",
        "expected_req",
        "expected_allow",
    ),
    [
        ("purchase_order", "Acme Corp", 50.0, "small_auto_approve", "auto_approve", 0, []),
        (
            "purchase_order",
            "Acme Corp",
            500.0,
            "standard_one_approver",
            "require_1",
            1,
            ["alice", "bob"],
        ),
        (
            "purchase_order",
            "Unknown LLC",
            50.0,
            "new_vendor_finance_review",
            "require_1",
            1,
            ["alice", "bob"],
        ),
        (
            "purchase_order",
            "Acme Corp",
            50000.0,
            "high_value_two_approvers",
            "require_2",
            2,
            ["alice", "bob", "carol"],
        ),
        ("purchase_order", "Acme Corp", 1500000.0, "deny_over_1m", "deny", 0, []),
        ("wire_transfer", "Acme Corp", 100.0, "default_deny", "deny", 0, []),
    ],
)
def test_tier_for_table(
    example_policy,
    action_type: str,
    vendor: str,
    amount: float,
    expected_rule: str,
    expected_tier: str,
    expected_req: int,
    expected_allow: list[str],
) -> None:
    action = Action(
        action_type=action_type,
        payload={"vendor": vendor, "amount": amount, "currency": "USD", "description": "Test"},
        requester="agent-1",
        idempotency_key="k-1",
    )
    decision = tier_for(action, example_policy)
    assert decision.rule_name == expected_rule
    assert decision.tier == expected_tier
    assert decision.required_approvals == expected_req
    assert decision.allowlist == expected_allow
