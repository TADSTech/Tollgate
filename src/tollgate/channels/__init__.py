"""Approval notification and interaction channels."""

from tollgate.channels.base import ApprovalChannel
from tollgate.channels.console import ConsoleChannel

__all__ = ["ApprovalChannel", "ConsoleChannel"]
