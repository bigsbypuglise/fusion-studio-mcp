"""Read-only inspection tool functions."""

from __future__ import annotations

from typing import Any

from fusion_mcp.fusion_connection import inspect_current_composition


def fusion_get_status() -> dict[str, Any]:
    result = inspect_current_composition()
    if not result.get("success"):
        return result
    comp = result.get("composition", {})
    return {
        "success": True,
        "operation": "fusion_get_status",
        "fusion_connection_state": "connected",
        "composition": comp,
        "warnings": result.get("warnings", []),
        "errors": [],
        "summary": "Fusion is connected and an active composition is available.",
    }


def fusion_list_nodes() -> dict[str, Any]:
    result = inspect_current_composition()
    if not result.get("success"):
        result["operation"] = "fusion_list_nodes"
        return result
    return {
        "success": True,
        "operation": "fusion_list_nodes",
        "composition": result.get("composition"),
        "nodes": result.get("nodes", []),
        "warnings": result.get("warnings", []),
        "errors": [],
        "summary": f"Found {len(result.get('nodes', []))} node(s).",
    }

