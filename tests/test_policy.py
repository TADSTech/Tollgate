"""Policy matching, validation and redaction tests."""

from __future__ import annotations

import pytest

from tollgate.policy import PolicyError, parse_policy
from tollgate.redact import REDACTED, redact_args

YAML = """
default:
  rule: require_approval
  approvers: [carol]
rules:
  - match: read_file
    rule: auto_approve
  - match: delete_*
    rule: require_approval
    approvers: [alice]
    timeout_seconds: 60
  - match: "*"
    rule: always_deny
"""


def test_exact_match_wins() -> None:
    assert parse_policy(YAML).resolve("read_file").settings.rule == "auto_approve"


def test_glob_match_and_first_match_wins() -> None:
    resolved = parse_policy(YAML).resolve("delete_dir")
    assert resolved.name == "delete_*"
    assert resolved.settings.timeout_seconds == 60
    # "*" would also match, but it comes later.
    assert resolved.settings.rule == "require_approval"


def test_unknown_action_gets_default_when_no_catch_all() -> None:
    policy = parse_policy(YAML.replace('- match: "*"\n    rule: always_deny\n', ""))
    resolved = policy.resolve("something_new")
    assert resolved.name == "default"
    assert resolved.settings.rule == "require_approval"
    assert resolved.settings.approvers == ["carol"]


def test_empty_policy_defaults_to_require_approval() -> None:
    resolved = parse_policy("").resolve("anything")
    assert resolved.settings.rule == "require_approval"
    assert resolved.settings.approvers


def test_require_approval_without_approvers_is_rejected() -> None:
    with pytest.raises(PolicyError, match="approvers"):
        parse_policy("rules:\n  - match: x\n    rule: require_approval\n")


def test_unknown_rule_and_typo_keys_give_clear_errors() -> None:
    with pytest.raises(PolicyError, match="rules.0.rule"):
        parse_policy("rules:\n  - match: x\n    rule: maybe\n")
    with pytest.raises(PolicyError, match="timeout_secs"):
        parse_policy("rules:\n  - match: x\n    rule: auto_approve\n    timeout_secs: 5\n")


def test_bad_yaml_and_wrong_shape() -> None:
    with pytest.raises(PolicyError, match="invalid YAML"):
        parse_policy("rules: [unclosed")
    with pytest.raises(PolicyError, match="mapping"):
        parse_policy("- just\n- a list\n")


def test_redact_masks_nested_and_case_insensitive() -> None:
    args = {"amount": 5, "Card_Number": "4111", "meta": {"token": "abc", "items": [{"token": "z"}]}}
    out = redact_args(args, ["card_number", "token"])
    assert out["Card_Number"] == REDACTED
    assert out["meta"]["token"] == REDACTED
    assert out["meta"]["items"][0]["token"] == REDACTED
    assert out["amount"] == 5
    assert args["Card_Number"] == "4111"  # input is not mutated
