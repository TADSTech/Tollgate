"""Tollgate: human approval gate for AI agent actions, built on Temporal."""

from tollgate.sdk import (
    ActionDenied,
    ApprovalTimedOut,
    DuplicateExecution,
    Tollgate,
    TollgateError,
    configure,
    gated,
)

__version__ = "0.2.0"

__all__ = [
    "ActionDenied",
    "ApprovalTimedOut",
    "DuplicateExecution",
    "Tollgate",
    "TollgateError",
    "configure",
    "gated",
]
