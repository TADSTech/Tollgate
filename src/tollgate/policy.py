"""policy.yaml: map agent actions (exact names or glob patterns) to approval rules."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Mode = Literal["auto_approve", "require_approval", "always_deny"]


class PolicyError(ValueError):
    """Raised when policy.yaml is missing, malformed, or invalid."""


class RuleSettings(BaseModel):
    """Settings shared by named rules and the default rule."""

    model_config = ConfigDict(extra="forbid")

    rule: Mode = "require_approval"
    approvers: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=300, gt=0)
    redact: list[str] = Field(default_factory=list)
    allow_self_approve: bool = False

    @model_validator(mode="after")
    def _approvers_required(self) -> RuleSettings:
        if self.rule == "require_approval" and not self.approvers:
            raise ValueError("rule 'require_approval' needs at least one entry in 'approvers'")
        return self


class PolicyRule(RuleSettings):
    """A rule that applies to actions matching `match` (exact name or glob)."""

    match: str = Field(min_length=1)


class ResolvedRule(BaseModel):
    """The rule that applies to one concrete action."""

    name: str
    settings: RuleSettings


class Policy(BaseModel):
    """Validated policy. Rules are checked in order, first match wins."""

    model_config = ConfigDict(extra="forbid")

    default: RuleSettings = Field(
        default_factory=lambda: RuleSettings(rule="require_approval", approvers=["approver"])
    )
    rules: list[PolicyRule] = Field(default_factory=list)

    def resolve(self, action: str) -> ResolvedRule:
        """Return the first matching rule, or the default rule for unknown actions."""
        for rule in self.rules:
            if fnmatchcase(action, rule.match):
                return ResolvedRule(name=rule.match, settings=rule)
        return ResolvedRule(name="default", settings=self.default)


def parse_policy(text: str, source: str = "policy") -> Policy:
    """Parse and validate policy YAML text with readable error messages."""
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PolicyError(f"{source}: invalid YAML: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise PolicyError(f"{source}: top level must be a mapping with 'default' and 'rules'")
    try:
        return Policy.model_validate(raw)
    except ValidationError as exc:
        lines = [
            f"  - {'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
            for err in exc.errors()
        ]
        raise PolicyError(f"{source}: invalid policy\n" + "\n".join(lines)) from exc


def load_policy_file(path: str | Path) -> Policy:
    """Load policy.yaml from disk."""
    p = Path(path)
    if not p.exists():
        raise PolicyError(f"policy file not found: {p}")
    return parse_policy(p.read_text(encoding="utf-8"), source=str(p))
