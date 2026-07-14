"""Structured error helpers for Fusion MCP responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class FusionMcpError(Exception):
    error_code: str
    error_message: str
    likely_cause: str
    suggested_fix: str
    partial_changes: list[Any] | None = None

    def to_response(self, operation: str) -> dict[str, Any]:
        return {
            "success": False,
            "operation": operation,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "likely_cause": self.likely_cause,
            "suggested_fix": self.suggested_fix,
            "partial_changes": self.partial_changes or [],
        }


def failure(
    *,
    operation: str,
    error_code: str,
    error_message: str,
    likely_cause: str,
    suggested_fix: str,
    partial_changes: list[Any] | None = None,
) -> dict[str, Any]:
    return FusionMcpError(
        error_code=error_code,
        error_message=error_message,
        likely_cause=likely_cause,
        suggested_fix=suggested_fix,
        partial_changes=partial_changes,
    ).to_response(operation)

