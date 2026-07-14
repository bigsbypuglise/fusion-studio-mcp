"""Read-only inspection tool functions."""

from __future__ import annotations

from typing import Any

from fusion_mcp.fusion_connection import inspect_current_composition
from fusion_mcp.errors import failure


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


def fusion_get_node(node_name: str) -> dict[str, Any]:
    result = inspect_current_composition()
    if not result.get("success"):
        result["operation"] = "fusion_get_node"
        return result

    for node in result.get("nodes", []):
        if node.get("name") == node_name or node.get("internal_id") == node_name:
            return {
                "success": True,
                "operation": "fusion_get_node",
                "composition": result.get("composition"),
                "node": node,
                "warnings": result.get("warnings", []),
                "errors": [],
                "summary": f"Found node {node.get('name')}.",
            }

    return failure(
        operation="fusion_get_node",
        error_code="NODE_NOT_FOUND",
        error_message=f"No node named or keyed {node_name!r} exists in the active composition.",
        likely_cause="The node name is misspelled, the comp is empty, or a different comp is active.",
        suggested_fix="Call fusion_list_nodes and use an exact node name or internal_id.",
    ) | {"composition": result.get("composition")}


def fusion_get_selected_nodes() -> dict[str, Any]:
    result = inspect_current_composition()
    if not result.get("success"):
        result["operation"] = "fusion_get_selected_nodes"
        return result

    selected_nodes = result.get("selected_nodes", [])
    return {
        "success": True,
        "operation": "fusion_get_selected_nodes",
        "composition": result.get("composition"),
        "selected_nodes": selected_nodes,
        "warnings": result.get("warnings", []),
        "errors": [],
        "summary": f"Found {len(selected_nodes)} selected node(s).",
    }


def fusion_summarize_comp() -> dict[str, Any]:
    result = inspect_current_composition()
    if not result.get("success"):
        result["operation"] = "fusion_summarize_comp"
        return result

    return {
        "success": True,
        "operation": "fusion_summarize_comp",
        "composition": result.get("composition"),
        "agent_summary": result.get("agent_summary"),
        "warnings": result.get("warnings", []),
        "errors": [],
        "summary": result.get("agent_summary", {}).get("plain_english"),
    }
