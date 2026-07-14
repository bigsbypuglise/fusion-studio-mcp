"""Controlled Fusion node creation, connection, and deletion tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    compact_attrs,
    composition_summary,
    connect_to_fusion,
    inspect_node,
    iter_link_items,
    list_nodes,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.editing import (
    _active_comp,
    _ambiguous_input,
    _coerce_input_value,
    _edit_success,
    _find_input,
    _find_tool,
    _finite_number,
    _input_not_found,
    _node_not_found,
    _tool_name,
)


VALID_TOOL_CLASS_TYPES = {3.0, 11.0, 19.0}
SAVER_PLACEHOLDER_PATH = "/tmp/fusionmcp_saver_placeholder.exr"


def _tool_registry(tool_id: str) -> dict[str, Any] | None:
    fusion = connect_to_fusion()
    if not fusion:
        return None
    raw_registry = safe_call(fusion, "GetRegList")
    if not isinstance(raw_registry, dict):
        return None
    for registry_item in raw_registry.values():
        attrs = attrs_for(registry_item)
        if tool_id in {attrs.get("REGS_ID"), attrs.get("REGS_Name"), attrs.get("REGS_UIName")}:
            return attrs
    return None


def _validate_tool_id(operation: str, tool_id: str) -> dict[str, Any] | None:
    if not isinstance(tool_id, str) or not tool_id.strip():
        return failure(
            operation=operation,
            error_code="INVALID_TOOL_ID",
            error_message="tool_id must be a non-empty string.",
            likely_cause="The requested tool id was empty or not a string.",
            suggested_fix="Use a Fusion registry id such as Background, Transform, Blur, or Saver.",
        ) | {"requested_state": {"tool_id": plain_value(tool_id)}}

    registry = _tool_registry(tool_id)
    if not registry:
        return failure(
            operation=operation,
            error_code="TOOL_ID_NOT_FOUND",
            error_message=f"No Fusion tool registration found for {tool_id!r}.",
            likely_cause="The requested tool id is misspelled or unavailable in standalone Fusion.",
            suggested_fix="Use a valid Fusion tool id from the local registry.",
        ) | {"requested_state": {"tool_id": tool_id}}

    class_type = registry.get("REGI_ClassType")
    if class_type not in VALID_TOOL_CLASS_TYPES:
        return failure(
            operation=operation,
            error_code="TOOL_ID_NOT_CREATABLE",
            error_message=f"Fusion registration {tool_id!r} is not a creatable flow tool.",
            likely_cause="The id belongs to a view, modifier, media format, Resolve-only node, or utility.",
            suggested_fix="Use a node tool id that Fusion can add to the flow.",
        ) | {"tool_registry": compact_attrs(registry, ("REG",))}

    return None


def _outputs_for(tool: Any) -> dict[str, Any]:
    raw_outputs = safe_call(tool, "GetOutputList")
    return raw_outputs if isinstance(raw_outputs, dict) else {}


def _find_output(tool: Any, output_name: str) -> tuple[str | None, Any | None, dict[str, Any]]:
    matches: list[tuple[str, Any, dict[str, Any]]] = []
    for key, output_link in iter_link_items(_outputs_for(tool)):
        attrs = attrs_for(output_link)
        output_id = str(attrs.get("OUTS_ID") or key)
        display_name = str(attrs.get("OUTS_Name") or "")
        if output_name in {key, output_id, display_name}:
            matches.append((output_id, output_link, attrs))

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return None, None, {"ambiguous_matches": [match[0] for match in matches]}
    return None, None, {}


def _output_not_found(operation: str, node_name: str, output_name: str, tool: Any) -> dict[str, Any]:
    available = []
    for key, output_link in iter_link_items(_outputs_for(tool)):
        attrs = attrs_for(output_link)
        available.append(
            {
                "key": key,
                "id": attrs.get("OUTS_ID") or key,
                "name": attrs.get("OUTS_Name") or attrs.get("OUTS_ID") or key,
                "data_type": attrs.get("OUTS_DataType"),
            }
        )
    return failure(
        operation=operation,
        error_code="OUTPUT_NOT_FOUND",
        error_message=f"No output named {output_name!r} exists on node {node_name!r}.",
        likely_cause="The output name/id is misspelled or belongs to another tool type.",
        suggested_fix="Call fusion_get_node and use an exact output id, key, or display name.",
    ) | {"available_outputs": available}


def _ambiguous_output(
    operation: str, node_name: str, output_name: str, details: dict[str, Any]
) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="AMBIGUOUS_OUTPUT",
        error_message=f"Output name {output_name!r} on node {node_name!r} matched more than one output.",
        likely_cause="A display label is shared by multiple sockets.",
        suggested_fix="Use the exact output id from fusion_get_node.",
    ) | details


def _socket_ref(node_name: str, socket_id: str, attrs: dict[str, Any], *, direction: str) -> dict[str, Any]:
    return {
        "node": node_name,
        "socket": socket_id,
        "direction": direction,
        "name": attrs.get("OUTS_Name") or attrs.get("INPS_Name") or socket_id,
        "data_type": attrs.get("OUTS_DataType") or attrs.get("INPS_DataType"),
    }


def _connected_output_ref(input_link: Any) -> dict[str, Any] | None:
    connected_output = safe_call(input_link, "GetConnectedOutput")
    if not connected_output:
        return None
    output_attrs = attrs_for(connected_output)
    source_tool = safe_call(connected_output, "GetTool")
    return {
        "node": _tool_name(source_tool) if source_tool else None,
        "output": output_attrs.get("OUTS_ID") or output_attrs.get("OUTS_Name"),
        "data_type": output_attrs.get("OUTS_DataType"),
    }


def _connection_edges(comp: Any) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    for node in list_nodes(comp):
        target_name = str(node.get("name"))
        for input_item in node.get("inputs", []):
            connected = input_item.get("connected_output")
            source_tool = (connected or {}).get("tool") or {}
            source_name = source_tool.get("name")
            if not source_name:
                continue
            source_output = connected.get("id") or connected.get("name")
            data_type = connected.get("data_type") or input_item.get("data_type")
            edges.append(
                {
                    "source_node": source_name,
                    "source_output": source_output,
                    "target_node": target_name,
                    "target_input": input_item.get("id"),
                    "data_type": data_type,
                    "connection_kind": "image" if data_type == "Image" else "non_image",
                }
            )
    return edges


def _path_exists(edges: list[dict[str, Any]], start: str, target: str) -> bool:
    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        if edge.get("connection_kind") != "image":
            continue
        adjacency.setdefault(str(edge["source_node"]), set()).add(str(edge["target_node"]))

    visited: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        stack.extend(adjacency.get(current, set()) - visited)
    return False


def _node_connection_state(comp: Any, node_name: str) -> dict[str, Any]:
    edges = _connection_edges(comp)
    return {
        "incoming": [edge for edge in edges if edge["target_node"] == node_name],
        "outgoing": [edge for edge in edges if edge["source_node"] == node_name],
    }


def _created_node_name(tool: Any, fallback: str | None = None) -> str | None:
    return _tool_name(tool) or fallback


def fusion_create_node(
    tool_id: str,
    name: str | None = None,
    x: float | None = None,
    y: float | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    operation = "fusion_create_node"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    tool_error = _validate_tool_id(operation, tool_id)
    if tool_error:
        return tool_error

    if name is not None:
        if not isinstance(name, str) or not name.strip():
            return failure(
                operation=operation,
                error_code="INVALID_NODE_NAME",
                error_message="Node name must be a non-empty string when provided.",
                likely_cause="The requested name is empty or not a string.",
                suggested_fix="Omit name or provide a valid Fusion node name string.",
            ) | {"requested_state": {"tool_id": tool_id, "name": plain_value(name)}}
        if _find_tool(comp, name)[1]:
            return failure(
                operation=operation,
                error_code="NODE_NAME_EXISTS",
                error_message=f"A node already uses name {name!r}.",
                likely_cause="Fusion node names must be unique inside a composition.",
                suggested_fix="Choose a unique name or omit the name argument.",
            ) | {"requested_state": {"tool_id": tool_id, "name": name}}

    x_value = 0.0 if x is None else _finite_number(x)
    y_value = 0.0 if y is None else _finite_number(y)
    if x_value is None or y_value is None:
        return failure(
            operation=operation,
            error_code="INVALID_POSITION",
            error_message="Node creation position requires finite numeric x and y values.",
            likely_cause="The requested position included a non-number, boolean, NaN, or infinity.",
            suggested_fix="Provide finite x and y numbers or omit x/y.",
        ) | {"requested_state": {"tool_id": tool_id, "x": plain_value(x), "y": plain_value(y)}}

    if settings is not None and not isinstance(settings, dict):
        return failure(
            operation=operation,
            error_code="INVALID_SETTINGS",
            error_message="settings must be an object mapping input names to values.",
            likely_cause="The requested settings value was not a dict/object.",
            suggested_fix="Pass settings like {'Blend': 0.5, 'Center': {'x': 0.5, 'y': 0.5}}.",
        ) | {"requested_state": {"tool_id": tool_id, "settings": plain_value(settings)}}

    previous = {"node_count": len(list_nodes(comp))}
    requested = {
        "tool_id": tool_id,
        "name": name,
        "x": float(x_value),
        "y": float(y_value),
        "settings": plain_value(settings or {}),
    }
    saver_clip = (settings or {}).get("Clip") if tool_id == "Saver" else None
    defsettings = {"Clip": saver_clip or SAVER_PLACEHOLDER_PATH} if tool_id == "Saver" else None
    setting_results: list[dict[str, Any]] = []
    try:
        with composition_edit_scope(comp, f"Create {tool_id}"):
            if defsettings:
                tool = safe_call(comp, "AddTool", tool_id, defsettings, float(x_value), float(y_value))
            else:
                tool = safe_call(comp, "AddTool", tool_id, float(x_value), float(y_value))
            if not tool:
                raise RuntimeError(f"Fusion returned no tool for AddTool({tool_id!r})")
            if name:
                safe_call(tool, "SetAttrs", {"TOOLS_Name": name})
            for input_name, setting_value in (settings or {}).items():
                if tool_id == "Saver" and input_name == "Clip" and setting_value == defsettings["Clip"]:
                    safe_call(tool, "SetInput", "Clip", setting_value)
                    setting_results.append(
                        {
                            "input": input_name,
                            "success": True,
                            "requested_value": plain_value(setting_value),
                            "confirmed_value": plain_value(safe_call(tool, "GetInput", input_name)),
                            "applied_during_add_tool": True,
                        }
                    )
                    continue
                setting_results.append(_apply_creation_setting(tool, input_name, setting_value))
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="CREATE_NODE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected or could not complete AddTool.",
            suggested_fix="Verify the tool can be added manually in standalone Fusion.",
        ) | {"previous_state": previous, "requested_state": requested}

    if tool_id == "Saver" and saver_clip:
        with composition_edit_scope(comp, "Finalize Saver Clip"):
            safe_call(tool, "SetInput", "Clip", saver_clip)

    confirmed_name = _created_node_name(tool, name)
    setting_failures = [item for item in setting_results if not item.get("success")]
    confirmed = {
        "node": inspect_node(comp, _find_tool(comp, confirmed_name or "")[0] or "", tool),
        "node_count": len(list_nodes(comp)),
        "settings": setting_results,
    }
    warnings = []
    if tool_id == "Saver" and not saver_clip:
        warnings.append(f"Saver was created with placeholder Clip {SAVER_PLACEHOLDER_PATH!r}.")
    response = _edit_success(
        operation=operation,
        comp=comp,
        previous_value=previous,
        requested_value=requested,
        confirmed_value=confirmed,
        summary=f"Created {tool_id} node {confirmed_name}.",
        extra={"node_name": confirmed_name, "warnings": warnings},
    )
    response["previous_state"] = response.pop("previous_value")
    response["requested_state"] = response.pop("requested_value")
    response["confirmed_state"] = response.pop("confirmed_value")
    if setting_failures:
        response["success"] = False
        response["error_code"] = "CREATE_NODE_PARTIAL_SETTINGS_FAILED"
        response["error_message"] = "Node was created, but one or more settings failed."
        response["partial_changes"] = setting_results
        response["summary"] = f"Created {tool_id} node {confirmed_name}, with setting failures."
    return response


def _apply_creation_setting(tool: Any, input_name: str, value: Any) -> dict[str, Any]:
    input_id, _input_link, input_attrs = _find_input(tool, input_name)
    if input_attrs.get("ambiguous_matches"):
        return {
            "input": input_name,
            "success": False,
            "error_code": "AMBIGUOUS_INPUT",
            "error_message": f"Input {input_name!r} matched more than one input.",
            "requested_value": plain_value(value),
        }
    if not input_id:
        return {
            "input": input_name,
            "success": False,
            "error_code": "INPUT_NOT_FOUND",
            "error_message": f"No input named {input_name!r} exists on the created node.",
            "requested_value": plain_value(value),
        }

    coerced, reason = _coerce_input_value(input_attrs, value)
    if reason:
        return {
            "input": input_id,
            "success": False,
            "error_code": "UNSUPPORTED_INPUT_VALUE",
            "error_message": reason,
            "requested_value": plain_value(value),
            "input_data_type": input_attrs.get("INPS_DataType"),
        }

    previous = safe_call(tool, "GetInput", input_id)
    safe_call(tool, "SetInput", input_id, coerced)
    confirmed = safe_call(tool, "GetInput", input_id)
    return {
        "input": input_id,
        "success": True,
        "previous_value": plain_value(previous),
        "requested_value": plain_value(value),
        "confirmed_value": plain_value(confirmed),
    }


def fusion_get_connections(node_name: str | None = None) -> dict[str, Any]:
    operation = "fusion_get_connections"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if node_name is not None and not _find_tool(comp, node_name)[1]:
        return _node_not_found(operation, node_name, comp)

    edges = _connection_edges(comp)
    if node_name is not None:
        edges = [
            edge
            for edge in edges
            if edge.get("source_node") == node_name or edge.get("target_node") == node_name
        ]
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "connections": edges,
        "warnings": [],
        "errors": [],
        "summary": f"Found {len(edges)} connection(s).",
    }


def fusion_connect_nodes(
    source_node: str,
    source_output: str,
    target_node: str,
    target_input: str,
    replace: bool = False,
) -> dict[str, Any]:
    operation = "fusion_connect_nodes"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if source_node == target_node:
        return failure(
            operation=operation,
            error_code="SELF_CONNECTION_REJECTED",
            error_message="A node cannot be connected to itself.",
            likely_cause="The source and target node names are identical.",
            suggested_fix="Choose different source and target nodes.",
        ) | {
            "requested_state": {
                "source_node": source_node,
                "source_output": source_output,
                "target_node": target_node,
                "target_input": target_input,
                "replace": replace,
            }
        }

    _, source_tool = _find_tool(comp, source_node)
    if not source_tool:
        return _node_not_found(operation, source_node, comp)
    _, target_tool = _find_tool(comp, target_node)
    if not target_tool:
        return _node_not_found(operation, target_node, comp)

    output_id, output_link, output_attrs = _find_output(source_tool, source_output)
    if output_attrs.get("ambiguous_matches"):
        return _ambiguous_output(operation, source_node, source_output, output_attrs)
    if not output_id or not output_link:
        return _output_not_found(operation, source_node, source_output, source_tool)

    input_id, input_link, input_attrs = _find_input(target_tool, target_input)
    if input_attrs.get("ambiguous_matches"):
        return _ambiguous_input(operation, target_node, target_input, input_attrs)
    if not input_id or not input_link:
        return _input_not_found(operation, target_node, target_input, target_tool)

    source_type = output_attrs.get("OUTS_DataType")
    target_type = input_attrs.get("INPS_DataType")
    if source_type != target_type:
        return failure(
            operation=operation,
            error_code="INCOMPATIBLE_SOCKET_TYPES",
            error_message=f"Cannot connect {source_type!r} output to {target_type!r} input.",
            likely_cause="The source output and target input data types do not match.",
            suggested_fix="Use sockets with matching data types.",
        ) | {
            "source_socket": _socket_ref(source_node, output_id, output_attrs, direction="output"),
            "target_socket": _socket_ref(target_node, input_id, input_attrs, direction="input"),
        }

    if source_type != "Image":
        return failure(
            operation=operation,
            error_code="NON_IMAGE_CONNECTION_UNSUPPORTED",
            error_message="This tool currently edits Image flow connections only.",
            likely_cause="The requested sockets are modifier, expression, mask, or scalar links.",
            suggested_fix="Use an Image output and Image input for node graph connections.",
        ) | {
            "source_socket": _socket_ref(source_node, output_id, output_attrs, direction="output"),
            "target_socket": _socket_ref(target_node, input_id, input_attrs, direction="input"),
        }

    previous_connected = _connected_output_ref(input_link)
    if previous_connected and not replace:
        return failure(
            operation=operation,
            error_code="TARGET_INPUT_OCCUPIED",
            error_message=f"{target_node}.{input_id} already has a connection.",
            likely_cause="The target input is occupied and replace was false.",
            suggested_fix="Pass replace=true to replace the existing connection.",
        ) | {"previous_state": previous_connected}

    requested = {
        "source_node": source_node,
        "source_output": output_id,
        "target_node": target_node,
        "target_input": input_id,
        "replace": replace,
    }
    edges = _connection_edges(comp)
    if _path_exists(edges, target_node, source_node):
        return failure(
            operation=operation,
            error_code="CYCLE_REJECTED",
            error_message="Connecting these nodes would create an obvious cycle.",
            likely_cause="The target already reaches the source through existing image connections.",
            suggested_fix="Disconnect the downstream path first or choose another target.",
        ) | {"requested_state": requested}

    try:
        with composition_edit_scope(comp, f"Connect {source_node} to {target_node}"):
            if previous_connected and replace:
                safe_call(input_link, "ConnectTo")
            result = safe_call(input_link, "ConnectTo", output_link)
            if result is False:
                raise RuntimeError("Fusion returned false from input.ConnectTo(output).")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="CONNECT_NODES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the connection operation.",
            suggested_fix="Verify both sockets can be connected manually in Fusion.",
        ) | {"previous_state": previous_connected, "requested_state": requested}

    confirmed = _connected_output_ref(input_link)
    return _stateful_success(
        operation=operation,
        comp=comp,
        previous_state=previous_connected,
        requested_state=requested,
        confirmed_state=confirmed,
        summary=f"Connected {source_node}.{output_id} to {target_node}.{input_id}.",
    )


def fusion_disconnect_input(node_name: str, input_name: str) -> dict[str, Any]:
    operation = "fusion_disconnect_input"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)

    input_id, input_link, input_attrs = _find_input(tool, input_name)
    if input_attrs.get("ambiguous_matches"):
        return _ambiguous_input(operation, node_name, input_name, input_attrs)
    if not input_id or not input_link:
        return _input_not_found(operation, node_name, input_name, tool)

    previous = _connected_output_ref(input_link)
    if not previous:
        return failure(
            operation=operation,
            error_code="INPUT_NOT_CONNECTED",
            error_message=f"{node_name}.{input_id} is not connected.",
            likely_cause="The requested input has no connection to remove.",
            suggested_fix="Call fusion_get_connections to inspect current links.",
        ) | {"previous_state": previous}

    requested = {"node_name": node_name, "input_id": input_id}
    try:
        with composition_edit_scope(comp, f"Disconnect {node_name}.{input_id}"):
            result = safe_call(input_link, "ConnectTo")
            if result is False:
                raise RuntimeError("Fusion returned false from input.ConnectTo().")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="DISCONNECT_INPUT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the disconnect operation.",
            suggested_fix="Verify the input can be disconnected manually in Fusion.",
        ) | {"previous_state": previous, "requested_state": requested}

    confirmed = _connected_output_ref(input_link)
    return _stateful_success(
        operation=operation,
        comp=comp,
        previous_state=previous,
        requested_state=requested,
        confirmed_state=confirmed,
        summary=f"Disconnected {node_name}.{input_id}.",
    )


def fusion_delete_node(node_name: str, confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_delete_node"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if not isinstance(node_name, str):
        return failure(
            operation=operation,
            error_code="INVALID_NODE_NAME",
            error_message="node_name must be one node-name string.",
            likely_cause="Deletion only supports a single node per call.",
            suggested_fix="Pass exactly one node name and confirm=true.",
        ) | {"requested_state": {"node_name": plain_value(node_name), "confirm": confirm}}

    internal_id, tool = _find_tool(comp, node_name)
    if not tool or internal_id is None:
        return _node_not_found(operation, node_name, comp)

    if confirm is not True:
        return failure(
            operation=operation,
            error_code="DELETE_CONFIRMATION_REQUIRED",
            error_message="Deletion requires confirm=true.",
            likely_cause="The delete request did not explicitly confirm destructive node removal.",
            suggested_fix="Retry with confirm=true for this single node.",
        ) | {"requested_state": {"node_name": node_name, "confirm": confirm}}

    previous = {
        "node": inspect_node(comp, internal_id, tool),
        "connections": _node_connection_state(comp, node_name),
        "node_count": len(list_nodes(comp)),
    }
    requested = {"node_name": node_name, "confirm": confirm}
    try:
        with composition_edit_scope(comp, f"Delete {node_name}"):
            result = safe_call(tool, "Delete")
            if result is False:
                raise RuntimeError("Fusion returned false from tool.Delete().")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="DELETE_NODE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the delete operation.",
            suggested_fix="Verify the node can be deleted manually in Fusion.",
        ) | {"previous_state": previous, "requested_state": requested}

    confirmed = {
        "node_exists": _find_tool(comp, node_name)[1] is not None,
        "node_count": len(list_nodes(comp)),
    }
    success = confirmed["node_exists"] is False
    response = _stateful_success(
        operation=operation,
        comp=comp,
        previous_state=previous,
        requested_state=requested,
        confirmed_state=confirmed,
        summary=f"Deleted {node_name}." if success else f"Requested delete for {node_name}.",
    )
    response["success"] = success
    if not success:
        response["errors"] = ["Fusion did not report an error, but the node still exists."]
    return response


def _stateful_success(
    *,
    operation: str,
    comp: Any,
    previous_state: Any,
    requested_state: Any,
    confirmed_state: Any,
    summary: str,
) -> dict[str, Any]:
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "previous_state": plain_value(previous_state),
        "requested_state": plain_value(requested_state),
        "confirmed_state": plain_value(confirmed_state),
        "warnings": [],
        "errors": [],
        "summary": summary,
    }


def saver_placeholder_path() -> Path:
    return Path(SAVER_PLACEHOLDER_PATH)
