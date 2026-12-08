"""YAML policy engine: first-match-wins rules mapping an Action to an approval tier."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from tollgate.action import Action

Tier = Literal["auto_approve", "require_1", "require_2", "deny"]

_TIER_REQUIRED_APPROVALS: dict[Tier, int] = {
    "auto_approve": 0,
    "require_1": 1,
    "require_2": 2,
    "deny": 0,
}


class RuleCondition(BaseModel):
    """Matching predicates for a policy rule. Omitted fields match anything."""

    action_type: str | None = None
    min_amount: float | None = None
    max_amount: float | None = None
    new_vendor: bool | None = None


class Rule(BaseModel):
    """Single policy rule."""

    name: str
    when: RuleCondition = Field(default_factory=RuleCondition)
    tier: Tier
    approvers: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=3600, gt=0)


class PolicyConfig(BaseModel):
    """Validated Tollgate YAML policy configuration."""

    groups: dict[str, list[str]] = Field(default_factory=dict)
    known_vendors: list[str] = Field(default_factory=list)
    identity_map: dict[str, dict[str, str]] = Field(default_factory=dict)
    rules: list[Rule] = Field(default_factory=list)

    def flat_identity_map(self) -> dict[str, str]:
        """Flatten per-channel identity mappings into a single lookup dict."""
        merged: dict[str, str] = {}
        for channel_map in self.identity_map.values():
            merged.update(channel_map)
        return merged


class PolicyDecision(BaseModel):
    """Resolved tier, required approvals, and expanded approver allowlist."""

    rule_name: str
    tier: Tier
    required_approvals: int
    allowlist: list[str]
    timeout_seconds: int


def load_policy(path: str | Path) -> PolicyConfig:
    """Load and validate a Tollgate YAML policy file."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if raw is None:
        return PolicyConfig()
    return PolicyConfig.model_validate(raw)


def _expand_approvers(entries: list[str], groups: dict[str, list[str]]) -> list[str]:
    resolved: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        members = groups.get(entry[1:], []) if entry.startswith("@") else [entry]
        for member in members:
            if member not in seen:
                seen.add(member)
                resolved.append(member)
    return resolved


def _matches(rule: Rule, action: Action, known_vendors: set[str]) -> bool:
    cond = rule.when
    if cond.action_type is not None and action.action_type != cond.action_type:
        return False

    amount = action.payload.get("amount")
    if cond.min_amount is not None and (amount is None or float(amount) < cond.min_amount):
        return False
    if cond.max_amount is not None and (amount is None or float(amount) > cond.max_amount):
        return False

    if cond.new_vendor is not None:
        vendor = action.payload.get("vendor")
        is_new = vendor is None or vendor not in known_vendors
        if is_new != cond.new_vendor:
            return False

    return True


def tier_for(action: Action, policy: PolicyConfig) -> PolicyDecision:
    """Evaluate policy rules in order (first match wins, default deny)."""
    known = set(policy.known_vendors)
    for rule in policy.rules:
        if _matches(rule, action, known):
            return PolicyDecision(
                rule_name=rule.name,
                tier=rule.tier,
                required_approvals=_TIER_REQUIRED_APPROVALS[rule.tier],
                allowlist=_expand_approvers(rule.approvers, policy.groups),
                timeout_seconds=rule.timeout_seconds,
            )

    return PolicyDecision(
        rule_name="default_deny",
        tier="deny",
        required_approvals=0,
        allowlist=[],
        timeout_seconds=0,
    )
