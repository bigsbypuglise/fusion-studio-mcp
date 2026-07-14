"""Reusable graph schema export and dry-run validation tools."""

from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import composition_summary, list_nodes, plain_value
from fusion_mcp.tools.animation import _animation_state
from fusion_mcp.tools.batch import _validate_graph_request
from fusion_mcp.tools.connections import _connection_edges
from fusion_mcp.tools.editing import _active_comp, _find_input, _find_tool


GRAPH_SCHEMA_VERSION = "fusionmcp.graph.v1"


def fusion_validate_graph_request(
    nodes: list[dict[str, Any]],
    connections: list[dict[str, Any]],
    comp_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    operation = "fusion_validate_graph_request"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    validation = _validate_graph_request(operation, comp, nodes, connections, comp_settings)
    if validation:
        validation["validation_only"] = True
        return validation
    return {
        "success": True,
        "operation": operation,
        "validation_only": True,
        "schema_version": GRAPH_SCHEMA_VERSION,
        "composition": composition_summary(comp),
        "requested_state": {
            "nodes": plain_value(nodes),
            "connections": plain_value(connections),
            "comp_settings": plain_value(comp_settings),
        },
        "warnings": [],
        "errors": [],
        "summary": "Graph request passed dry-run validation.",
    }


def fusion_export_graph(node_names: list[str] | None = None) -> dict[str, Any]:
    operation = "fusion_export_graph"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if node_names is not None and (
        not isinstance(node_names, list) or not all(isinstance(name, str) for name in node_names)
    ):
        return failure(
            operation=operation,
            error_code="INVALID_NODE_NAMES",
            error_message="node_names must be omitted or a list of strings.",
            likely_cause="The requested export filter was malformed.",
            suggested_fix="Pass node_names like ['Background1', 'Saver1'] or omit it.",
        ) | {"requested_state": {"node_names": plain_value(node_names)}}

    selected = set(node_names or [])
    all_nodes = list_nodes(comp)
    if selected:
        existing = {str(node.get("name")) for node in all_nodes}
        missing = sorted(selected - existing)
        if missing:
            return failure(
                operation=operation,
                error_code="NODE_NOT_FOUND",
                error_message=f"Cannot export missing node(s): {', '.join(missing)}.",
                likely_cause="At least one requested node name does not exist.",
                suggested_fix="Call fusion_list_nodes and retry with exact node names.",
            ) | {"missing_nodes": missing}
        export_nodes = [node for node in all_nodes if node.get("name") in selected]
    else:
        export_nodes = all_nodes
        selected = {str(node.get("name")) for node in export_nodes}

    nodes = [_export_node(comp, node) for node in export_nodes]
    connections = [
        {
            "source": edge["source_node"],
            "source_output": edge["source_output"],
            "target": edge["target_node"],
            "target_input": edge["target_input"],
        }
        for edge in _connection_edges(comp)
        if edge["source_node"] in selected and edge["target_node"] in selected
    ]
    summary = composition_summary(comp)
    return {
        "success": True,
        "operation": operation,
        "schema_version": GRAPH_SCHEMA_VERSION,
        "composition": summary,
        "graph": {
            "schema_version": GRAPH_SCHEMA_VERSION,
            "comp_settings": {
                "start_frame": summary.get("global_start"),
                "end_frame": summary.get("global_end"),
            },
            "nodes": nodes,
            "connections": connections,
        },
        "warnings": [],
        "errors": [],
        "summary": f"Exported {len(nodes)} node(s) and {len(connections)} connection(s).",
    }


def _export_node(comp: Any, node: dict[str, Any]) -> dict[str, Any]:
    node_name = str(node.get("name"))
    position = node.get("flow_position") or {}
    settings: dict[str, Any] = {}
    for input_item in node.get("inputs", []):
        if input_item.get("data_type") not in {"Number", "Text", "FuID", "Point", "Clip", "Color"}:
            continue
        value = input_item.get("value")
        if value is not None:
            settings[str(input_item.get("id"))] = value

    keyframes: list[dict[str, Any]] = []
    _, tool = _find_tool(comp, node_name)
    if tool:
        for input_item in node.get("inputs", []):
            input_id = input_item.get("id")
            if not input_id or input_item.get("data_type") == "Image":
                continue
            _resolved_id, input_link, input_attrs = _find_input(tool, str(input_id))
            if not input_link:
                continue
            state = _animation_state(input_link, input_attrs)
            if state["state_type"] == "keyframed":
                for keyframe in state["keyframes"]:
                    keyframes.append(
                        {
                            "node_name": node_name,
                            "input_name": input_id,
                            "frame": keyframe.get("frame"),
                            "value": keyframe.get("value"),
                        }
                    )

    return {
        "id": node_name,
        "tool_id": node.get("tool_type"),
        "name": node_name,
        "x": position.get("x"),
        "y": position.get("y"),
        "settings": settings,
        "keyframes": keyframes,
        "inputs": [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "data_type": item.get("data_type"),
                "connected": item.get("connected_output") is not None,
            }
            for item in node.get("inputs", [])
        ],
        "outputs": [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "data_type": item.get("data_type"),
            }
            for item in node.get("outputs", [])
        ],
    }
