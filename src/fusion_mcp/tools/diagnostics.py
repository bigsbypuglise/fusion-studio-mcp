"""Read-only composition diagnostics and Fusion tool catalog helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    _target_failure,
    attrs_for,
    compact_attrs,
    composition_summary,
    connect_to_fusion,
    list_nodes,
    safe_call,
)
from fusion_mcp.tools.animation import _animation_state
from fusion_mcp.tools.connections import VALID_TOOL_CLASS_TYPES, _connection_edges, _tool_registry
from fusion_mcp.tools.editing import _active_comp, _find_input, _find_tool
from fusion_mcp.tools.render import _validate_comp_range, _validate_saver_output


def fusion_validate_comp() -> dict[str, Any]:
    operation = "fusion_validate_comp"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    issues: list[dict[str, Any]] = []
    range_issue = _validate_comp_range(composition_summary(comp))
    if range_issue:
        issues.append(range_issue)
    issues.extend(fusion_find_broken_connections().get("issues", []))
    issues.extend(fusion_find_missing_media().get("issues", []))
    issues.extend(_expression_issues(comp))
    issues.extend(_tool_id_issues(comp))

    names = [node.get("name") for node in list_nodes(comp)]
    duplicates = sorted({name for name in names if name and names.count(name) > 1})
    for name in duplicates:
        issues.append(
            {
                "severity": "error",
                "error_code": "DUPLICATE_NODE_NAME",
                "node_name": name,
                "message": f"Duplicate node name {name!r} detected.",
            }
        )

    return {
        "success": not any(issue.get("severity") == "error" for issue in issues),
        "operation": operation,
        "composition": composition_summary(comp),
        "issues": issues,
        "warnings": [issue for issue in issues if issue.get("severity") == "warning"],
        "errors": [issue for issue in issues if issue.get("severity") == "error"],
        "summary": f"Composition validation found {len(issues)} issue(s).",
    }


def fusion_find_broken_connections() -> dict[str, Any]:
    operation = "fusion_find_broken_connections"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    edges = _connection_edges(comp)
    connected_targets = {(edge["target_node"], edge["target_input"]) for edge in edges}
    issues: list[dict[str, Any]] = []
    for node in list_nodes(comp):
        tool_type = node.get("tool_type")
        for input_item in node.get("inputs", []):
            if input_item.get("data_type") != "Image":
                continue
            input_id = input_item.get("id")
            if _image_input_required(tool_type, input_id) and (node.get("name"), input_id) not in connected_targets:
                issues.append(
                    {
                        "severity": "error",
                        "error_code": "REQUIRED_IMAGE_INPUT_DISCONNECTED",
                        "node_name": node.get("name"),
                        "tool_type": tool_type,
                        "input_id": input_id,
                        "message": f"{node.get('name')}.{input_id} is disconnected.",
                    }
                )

    return {
        "success": not issues,
        "operation": operation,
        "composition": composition_summary(comp),
        "issues": issues,
        "connections": edges,
        "warnings": [],
        "errors": issues,
        "summary": f"Found {len(issues)} broken required image input(s).",
    }


def fusion_find_missing_media() -> dict[str, Any]:
    operation = "fusion_find_missing_media"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    issues: list[dict[str, Any]] = []
    for node in list_nodes(comp):
        tool_type = node.get("tool_type")
        if tool_type == "Saver":
            _, tool = _find_tool(comp, str(node.get("name")))
            if tool:
                issues.extend(_validate_saver_output(comp, str(node.get("name")), tool))
        if tool_type in {"Loader", "MediaIn"}:
            clip = _setting_value(node, "Clip")
            if not isinstance(clip, str) or not clip:
                issues.append(
                    {
                        "severity": "error",
                        "error_code": "MEDIA_PATH_MISSING",
                        "node_name": node.get("name"),
                        "message": "Media input path is empty.",
                    }
                )
            elif not Path(clip).expanduser().exists():
                issues.append(
                    {
                        "severity": "error",
                        "error_code": "MEDIA_FILE_MISSING",
                        "node_name": node.get("name"),
                        "path": clip,
                        "message": f"Media path does not exist: {clip}",
                    }
                )

    return {
        "success": not any(issue.get("severity") == "error" for issue in issues),
        "operation": operation,
        "composition": composition_summary(comp),
        "issues": issues,
        "warnings": [issue for issue in issues if issue.get("severity") == "warning"],
        "errors": [issue for issue in issues if issue.get("severity") == "error"],
        "summary": f"Found {len(issues)} media/output path issue(s).",
    }


def fusion_get_tool_catalog(search: str | None = None) -> dict[str, Any]:
    operation = "fusion_get_tool_catalog"
    try:
        fusion = connect_to_fusion()
    except Exception as exc:  # noqa: BLE001
        target_failure = _target_failure(operation, exc)
        if target_failure:
            return target_failure
        return failure(
            operation=operation,
            error_code="FUSION_NOT_RUNNING",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion scripting is unavailable.",
            suggested_fix="Open Fusion and verify the scripting library path.",
        )
    raw = safe_call(fusion, "GetRegList") if fusion else None
    if not isinstance(raw, dict):
        return failure(
            operation=operation,
            error_code="TOOL_CATALOG_UNAVAILABLE",
            error_message="Fusion did not return a registry list.",
            likely_cause="The Fusion scripting registry is unavailable.",
            suggested_fix="Retry after Fusion is fully launched.",
        )
    query = search.lower() if isinstance(search, str) and search else None
    tools: list[dict[str, Any]] = []
    for item in raw.values():
        attrs = attrs_for(item)
        haystack = " ".join(str(attrs.get(key, "")) for key in ("REGS_ID", "REGS_Name", "REGS_UIName")).lower()
        if query and query not in haystack:
            continue
        tools.append(
            {
                "id": attrs.get("REGS_ID"),
                "name": attrs.get("REGS_Name"),
                "ui_name": attrs.get("REGS_UIName"),
                "class_type": attrs.get("REGI_ClassType"),
                "creatable": attrs.get("REGI_ClassType") in VALID_TOOL_CLASS_TYPES,
                "attrs": compact_attrs(attrs, ("REG",)),
            }
        )
    tools.sort(key=lambda item: str(item.get("id") or item.get("name")))
    return {
        "success": True,
        "operation": operation,
        "search": search,
        "tools": tools,
        "warnings": [],
        "errors": [],
        "summary": f"Found {len(tools)} registry item(s).",
    }


def fusion_get_tool_schema(tool_id: str) -> dict[str, Any]:
    operation = "fusion_get_tool_schema"
    registry = _tool_registry(tool_id)
    if not registry:
        return failure(
            operation=operation,
            error_code="TOOL_ID_NOT_FOUND",
            error_message=f"No Fusion tool registration found for {tool_id!r}.",
            likely_cause="The tool id is misspelled or unavailable.",
            suggested_fix="Call fusion_get_tool_catalog_tool and use an exact id.",
        )

    comp, _error = _active_comp(operation)
    observed_schema = None
    if comp:
        for node in list_nodes(comp):
            if node.get("tool_type") == tool_id:
                observed_schema = {
                    "source": "active_composition_existing_node",
                    "node_name": node.get("name"),
                    "inputs": [
                        {
                            "id": item.get("id"),
                            "name": item.get("name"),
                            "data_type": item.get("data_type"),
                            "value": item.get("value"),
                            "connected": item.get("connected_output") is not None,
                            "attrs": item.get("attrs"),
                        }
                        for item in node.get("inputs", [])
                    ],
                    "outputs": node.get("outputs", []),
                }
                break
    return {
        "success": True,
        "operation": operation,
        "tool_id": tool_id,
        "registry": registry,
        "schema": observed_schema,
        "warnings": [] if observed_schema else ["No active-comp instance found; returned registry-only schema without creating a node."],
        "errors": [],
        "summary": f"Returned schema metadata for {tool_id}.",
    }


def _image_input_required(tool_type: str | None, input_id: str | None) -> bool:
    if tool_type in {"Transform", "Blur", "Saver"} and input_id == "Input":
        return True
    if tool_type in {"Merge"} and input_id in {"Foreground", "Background"}:
        return True
    return False


def _setting_value(node: dict[str, Any], input_id: str) -> Any:
    for item in node.get("inputs", []):
        if item.get("id") == input_id:
            return item.get("value")
    return None


def _expression_issues(comp: Any) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for node in list_nodes(comp):
        node_name = str(node.get("name"))
        _, tool = _find_tool(comp, node_name)
        if not tool:
            continue
        for input_item in node.get("inputs", []):
            input_id = input_item.get("id")
            if not input_id or input_item.get("data_type") == "Image":
                continue
            _resolved_id, input_link, input_attrs = _find_input(tool, str(input_id))
            if not input_link:
                continue
            state = _animation_state(input_link, input_attrs)
            if state["state_type"] == "expression":
                try:
                    value = input_link[composition_summary(comp).get("current_time") or 0]
                except Exception:  # noqa: BLE001
                    value = None
                if value is None:
                    issues.append(
                        {
                            "severity": "error",
                            "error_code": "EXPRESSION_EVALUATES_TO_NONE",
                            "node_name": node_name,
                            "input_id": input_id,
                            "expression": state.get("expression"),
                            "message": f"Expression on {node_name}.{input_id} evaluated to None.",
                        }
                    )
    return issues


def _tool_id_issues(comp: Any) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for node in list_nodes(comp):
        tool_type = node.get("tool_type")
        if tool_type and not _tool_registry(str(tool_type)):
            issues.append(
                {
                    "severity": "warning",
                    "error_code": "UNRESOLVED_TOOL_ID",
                    "node_name": node.get("name"),
                    "tool_type": tool_type,
                    "message": f"Tool id {tool_type!r} was not found in the current registry.",
                }
            )
    return issues
