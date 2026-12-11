"""Guarded Fusion node editing tool functions."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    _target_failure,
    attrs_for,
    composition_summary,
    connect_to_fusion,
    current_time_for,
    find_fusion_library_path,
    flow_position_for,
    flow_view_for,
    get_current_comp,
    import_fusionscript,
    input_value_for,
    inspect_node,
    iter_link_items,
    list_nodes,
    plain_value,
    runtime_info,
    runtime_response,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope


def _connection_failure(operation: str, exc: Exception | None = None) -> dict[str, Any]:
    if exc:
        return failure(
            operation=operation,
            error_code="FUSION_SCRIPT_IMPORT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion's scripting module failed to load in this Python runtime.",
            suggested_fix="Set FUSION_SCRIPT_LIB or PYTHONPATH to Fusion.app/Contents/Libraries.",
        ) | {"runtime": {"library_path": find_fusion_library_path()}}

    return failure(
        operation=operation,
        error_code="FUSION_NOT_RUNNING",
        error_message="Could not connect to a running standalone Fusion instance.",
        likely_cause="Fusion Studio is closed, not fully launched, or scripting is unavailable.",
        suggested_fix="Open standalone Fusion Studio with a disposable composition, then retry.",
    ) | {"runtime": runtime_response(runtime_info())}


def _active_comp(operation: str) -> tuple[Any | None, dict[str, Any] | None]:
    try:
        import_fusionscript()
        fusion = connect_to_fusion()
    except ModuleNotFoundError as exc:
        return None, failure(
            operation=operation,
            error_code="FUSION_SCRIPT_MODULE_NOT_FOUND",
            error_message=str(exc),
            likely_cause="Python cannot find Fusion's fusionscript module.",
            suggested_fix="Set FUSION_SCRIPT_LIB or PYTHONPATH to Fusion.app/Contents/Libraries.",
        )
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise non-standard errors
        return None, _target_failure(operation, exc) or _connection_failure(operation, exc)

    if not fusion:
        return None, _connection_failure(operation)

    comp = get_current_comp(fusion)
    if not comp:
        return None, failure(
            operation=operation,
            error_code="NO_ACTIVE_COMPOSITION",
            error_message="Connected to Fusion, but no active composition was returned.",
            likely_cause="No composition is open or active.",
            suggested_fix="Create or open a disposable composition in standalone Fusion Studio.",
        ) | {"runtime": runtime_response(runtime_info())}

    return comp, None


def _tool_name(tool: Any) -> str | None:
    return attrs_for(tool).get("TOOLS_Name")


def _find_tool(comp: Any, node_name: str) -> tuple[str | None, Any | None]:
    raw_tools = safe_call(comp, "GetToolList", False)
    if not isinstance(raw_tools, dict):
        return None, None

    for key, tool in raw_tools.items():
        if str(key) == node_name or _tool_name(tool) == node_name:
            return str(key), tool
    return None, None


def _node_not_found(operation: str, node_name: str, comp: Any) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="NODE_NOT_FOUND",
        error_message=f"No node named or keyed {node_name!r} exists in the active composition.",
        likely_cause="The node name is misspelled, the comp is empty, or a different comp is active.",
        suggested_fix="Call fusion_list_nodes and use an exact node name or internal_id.",
    ) | {"composition": composition_summary(comp)}


def _inputs_for(tool: Any) -> dict[str, Any]:
    raw_inputs = safe_call(tool, "GetInputList")
    return raw_inputs if isinstance(raw_inputs, dict) else {}


def _find_input(tool: Any, input_name: str) -> tuple[str | None, Any | None, dict[str, Any]]:
    matches: list[tuple[str, Any, dict[str, Any]]] = []
    for key, input_link in iter_link_items(_inputs_for(tool)):
        attrs = attrs_for(input_link)
        input_id = str(attrs.get("INPS_ID") or key)
        display_name = str(attrs.get("INPS_Name") or "")
        if input_name in {key, input_id, display_name}:
            matches.append((input_id, input_link, attrs))

    if len(matches) == 1:
        return matches[0]
    # A display label can repeat another socket's id (mask tools show "MaskWidth" as
    # "Width"); an exact id match wins over label matches.
    exact = [match for match in matches if match[0] == input_name]
    if len(exact) == 1:
        return exact[0]
    if len(matches) > 1:
        return None, None, {"ambiguous_matches": [match[0] for match in matches]}
    return None, None, {}


def _input_not_found(operation: str, node_name: str, input_name: str, tool: Any) -> dict[str, Any]:
    available = []
    for key, input_link in iter_link_items(_inputs_for(tool)):
        attrs = attrs_for(input_link)
        available.append(
            {
                "key": key,
                "id": attrs.get("INPS_ID") or key,
                "name": attrs.get("INPS_Name") or attrs.get("INPS_ID") or key,
                "data_type": attrs.get("INPS_DataType"),
            }
        )

    return failure(
        operation=operation,
        error_code="INPUT_NOT_FOUND",
        error_message=f"No input named {input_name!r} exists on node {node_name!r}.",
        likely_cause="The input name/id is misspelled or belongs to another tool type.",
        suggested_fix="Call fusion_get_node and use an exact input id, key, or display name.",
    ) | {"available_inputs": available}


def _ambiguous_input(operation: str, node_name: str, input_name: str, details: dict[str, Any]) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="AMBIGUOUS_INPUT",
        error_message=f"Input name {input_name!r} on node {node_name!r} matched more than one input.",
        likely_cause="A display label is shared by multiple controls.",
        suggested_fix="Use the exact input id from fusion_get_node.",
    ) | details


def _finite_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return value


def _coerce_bool(value: Any) -> int | None:
    if isinstance(value, bool):
        return 1 if value else 0
    if value in (0, 1):
        return int(value)
    return None


def _numeric_pair(value: Any) -> dict[int, float] | None:
    if isinstance(value, dict):
        if {"x", "y"}.issubset(value.keys()):
            x = _finite_number(value.get("x"))
            y = _finite_number(value.get("y"))
        elif {1, 2}.issubset(value.keys()):
            x = _finite_number(value.get(1))
            y = _finite_number(value.get(2))
        else:
            return None
        if x is not None and y is not None:
            return {1: float(x), 2: float(y)}
        return None

    if isinstance(value, (list, tuple)) and len(value) == 2:
        x = _finite_number(value[0])
        y = _finite_number(value[1])
        if x is not None and y is not None:
            return {1: float(x), 2: float(y)}
    return None


def _numeric_color(value: Any) -> dict[int, float] | None:
    channels: Iterable[Any]
    if isinstance(value, dict):
        keys = ["r", "g", "b", "a"] if "a" in value else ["r", "g", "b"]
        if not all(key in value for key in keys[:3]):
            return None
        channels = [value[key] for key in keys]
    elif isinstance(value, (list, tuple)) and len(value) in {3, 4}:
        channels = value
    else:
        return None

    result: dict[int, float] = {}
    for index, channel in enumerate(channels, start=1):
        number = _finite_number(channel)
        if number is None:
            return None
        result[index] = float(number)
    return result


def _coerce_input_value(input_attrs: dict[str, Any], requested: Any) -> tuple[Any | None, str | None]:
    data_type = input_attrs.get("INPS_DataType")
    if data_type == "Image":
        return None, "Image inputs are connections, not scalar values."
    if data_type in {"Number", None}:
        bool_value = _coerce_bool(requested)
        if bool_value is not None:
            return bool_value, None
        number = _finite_number(requested)
        if number is not None:
            return number, None
        return None, f"{data_type or 'Unknown'} input requires a finite number or boolean."
    if data_type == "Clip":
        if isinstance(requested, str) and requested.strip():
            return requested, None
        return None, "Clip input requires a non-empty string path."
    if data_type == "Point":
        point = _numeric_pair(requested)
        if point is not None:
            return point, None
        return None, "Point input requires [x, y] or {'x': x, 'y': y}."
    if data_type == "Color":
        color = _numeric_color(requested)
        if color is not None:
            return color, None
        return None, "Color input requires [r, g, b], [r, g, b, a], or matching dict keys."
    if data_type in {"Text", "FuID"}:
        if isinstance(requested, str):
            if data_type == "FuID":
                allowed_values = discover_fuid_values(input_attrs)
                if allowed_values and requested not in allowed_values:
                    allowed = ", ".join(allowed_values)
                    return None, f"FuID input requires one of: {allowed}."
            return requested, None
        return None, f"{data_type} input requires a string."

    return None, f"Unsupported input data type {data_type!r}."


def discover_fuid_values(input_attrs: dict[str, Any]) -> list[str]:
    """Return per-input FuID choices when Fusion exposes them in attrs."""

    values: list[str] = []
    for key, attr_value in input_attrs.items():
        if not key.endswith("_ID") or not isinstance(attr_value, dict):
            continue
        for value in attr_value.values():
            if isinstance(value, str):
                values.append(value)
    return sorted(set(values))


def _edit_success(
    *,
    operation: str,
    comp: Any,
    previous_value: Any,
    requested_value: Any,
    confirmed_value: Any,
    summary: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    response = {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "previous_value": plain_value(previous_value),
        "requested_value": plain_value(requested_value),
        "confirmed_value": plain_value(confirmed_value),
        "warnings": [],
        "errors": [],
        "summary": summary,
    }
    if extra:
        response.update(extra)
    return response


def fusion_get_node_input(node_name: str, input_name: str) -> dict[str, Any]:
    operation = "fusion_get_node_input"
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

    data_type = input_attrs.get("INPS_DataType")
    value = None if data_type == "Image" else input_value_for(tool, input_id, current_time_for(comp))
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": _tool_name(tool),
        "input": {
            "id": input_id,
            "name": input_attrs.get("INPS_Name") or input_id,
            "data_type": data_type,
            "value": value,
            "connected": safe_call(input_link, "GetConnectedOutput") is not None,
            "attrs": input_attrs,
        },
        "warnings": [],
        "errors": [],
        "summary": f"Read {node_name}.{input_id}.",
    }


def fusion_set_node_input(node_name: str, input_name: str, value: Any) -> dict[str, Any]:
    operation = "fusion_set_node_input"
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

    coerced, reason = _coerce_input_value(input_attrs, value)
    if reason:
        return failure(
            operation=operation,
            error_code="UNSUPPORTED_INPUT_VALUE",
            error_message=reason,
            likely_cause="The requested value does not match the Fusion input's data type.",
            suggested_fix="Use a scalar, boolean, string, point, or color value that matches the input type.",
        ) | {
            "node_name": _tool_name(tool),
            "input_id": input_id,
            "input_data_type": input_attrs.get("INPS_DataType"),
            "requested_value": plain_value(value),
        }

    previous = input_value_for(tool, input_id, current_time_for(comp))
    try:
        with composition_edit_scope(comp, f"Set {node_name}.{input_id}"):
            safe_call(tool, "SetInput", input_id, coerced)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        return failure(
            operation=operation,
            error_code="SET_INPUT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the SetInput call.",
            suggested_fix="Verify the node/input can be edited manually in Fusion and retry.",
        ) | {"previous_value": previous, "requested_value": plain_value(value)}

    confirmed = input_value_for(tool, input_id, current_time_for(comp))
    return _edit_success(
        operation=operation,
        comp=comp,
        previous_value=previous,
        requested_value=value,
        confirmed_value=confirmed,
        summary=f"Set {node_name}.{input_id}.",
        extra={"node_name": _tool_name(tool), "input_id": input_id},
    )


def fusion_set_node_name(node_name: str, new_name: str) -> dict[str, Any]:
    operation = "fusion_set_node_name"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if not isinstance(new_name, str) or not new_name.strip():
        return failure(
            operation=operation,
            error_code="INVALID_NODE_NAME",
            error_message="New node name must be a non-empty string.",
            likely_cause="The requested name is empty or not a string.",
            suggested_fix="Provide a valid Fusion node name string.",
        ) | {"requested_value": plain_value(new_name)}

    internal_id, tool = _find_tool(comp, node_name)
    if not tool or internal_id is None:
        return _node_not_found(operation, node_name, comp)

    existing_id, _ = _find_tool(comp, new_name)
    if existing_id and existing_id != internal_id:
        return failure(
            operation=operation,
            error_code="NODE_NAME_EXISTS",
            error_message=f"A different node already uses name {new_name!r}.",
            likely_cause="Fusion node names must be unique inside a composition.",
            suggested_fix="Choose a unique new node name.",
        ) | {"requested_value": new_name}

    previous = _tool_name(tool)
    try:
        with composition_edit_scope(comp, f"Rename {previous}"):
            safe_call(tool, "SetAttrs", {"TOOLS_Name": new_name})
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_NODE_NAME_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the node rename.",
            suggested_fix="Verify the node is editable and the requested name is valid.",
        ) | {"previous_value": previous, "requested_value": new_name}

    confirmed = _tool_name(tool)
    return _edit_success(
        operation=operation,
        comp=comp,
        previous_value=previous,
        requested_value=new_name,
        confirmed_value=confirmed,
        summary=f"Renamed {previous} to {confirmed}.",
        extra={"node_name": confirmed, "internal_id": internal_id},
    )


def fusion_set_node_position(node_name: str, x: float, y: float) -> dict[str, Any]:
    operation = "fusion_set_node_position"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    x_value = _finite_number(x)
    y_value = _finite_number(y)
    if x_value is None or y_value is None:
        return failure(
            operation=operation,
            error_code="INVALID_POSITION",
            error_message="FlowView position requires finite numeric x and y values.",
            likely_cause="The requested position included a non-number, boolean, NaN, or infinity.",
            suggested_fix="Provide finite x and y numbers.",
        ) | {"requested_value": {"x": plain_value(x), "y": plain_value(y)}}

    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)

    flow = flow_view_for(comp)
    if not flow:
        return failure(
            operation=operation,
            error_code="FLOW_VIEW_UNAVAILABLE",
            error_message="The active composition does not expose a FlowView object.",
            likely_cause="Fusion has no active frame/view for the composition.",
            suggested_fix="Activate the composition's Flow view and retry.",
        )

    previous = flow_position_for(comp, tool)
    requested = {"x": float(x_value), "y": float(y_value)}
    try:
        with composition_edit_scope(comp, f"Move {node_name}"):
            safe_call(flow, "SetPos", tool, requested["x"], requested["y"])
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_NODE_POSITION_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the FlowView SetPos call.",
            suggested_fix="Verify the Flow view is available and retry.",
        ) | {"previous_value": previous, "requested_value": requested}

    confirmed = flow_position_for(comp, tool)
    return _edit_success(
        operation=operation,
        comp=comp,
        previous_value=previous,
        requested_value=requested,
        confirmed_value=confirmed,
        summary=f"Moved {node_name} to ({requested['x']}, {requested['y']}).",
        extra={"node_name": _tool_name(tool)},
    )


def fusion_select_nodes(node_names: list[str]) -> dict[str, Any]:
    operation = "fusion_select_nodes"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if not isinstance(node_names, list) or not all(isinstance(name, str) for name in node_names):
        return failure(
            operation=operation,
            error_code="INVALID_NODE_NAMES",
            error_message="node_names must be a list of node-name strings.",
            likely_cause="The requested selection was not a string list.",
            suggested_fix="Pass node_names like ['Background1', 'Transform1'].",
        ) | {"requested_value": plain_value(node_names)}

    raw_tools = safe_call(comp, "GetToolList", False)
    if not isinstance(raw_tools, dict):
        raw_tools = {}
    requested_tools: list[Any] = []
    missing: list[str] = []
    for name in node_names:
        _, tool = _find_tool(comp, name)
        if tool:
            requested_tools.append(tool)
        else:
            missing.append(name)
    if missing:
        return failure(
            operation=operation,
            error_code="NODE_NOT_FOUND",
            error_message=f"Cannot select missing node(s): {', '.join(missing)}.",
            likely_cause="At least one requested node name is misspelled or belongs to another comp.",
            suggested_fix="Call fusion_list_nodes and retry with exact node names.",
        ) | {"missing_nodes": missing, "requested_value": node_names}

    previous = [node["name"] for node in list_nodes(comp, selected_only=True)]
    flow = flow_view_for(comp)
    try:
        with composition_edit_scope(comp, "Select Fusion nodes"):
            if flow:
                for _, tool in raw_tools.items():
                    safe_call(flow, "Select", tool, False)
                for tool in requested_tools:
                    safe_call(flow, "Select", tool, True)
            elif requested_tools:
                safe_call(comp, "SetActiveTool", requested_tools[-1])
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SELECT_NODES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the selection operation.",
            suggested_fix="Verify the Flow view is active and retry.",
        ) | {"previous_value": previous, "requested_value": node_names}

    confirmed = [node["name"] for node in list_nodes(comp, selected_only=True)]
    return _edit_success(
        operation=operation,
        comp=comp,
        previous_value=previous,
        requested_value=node_names,
        confirmed_value=confirmed,
        summary=f"Selected {len(confirmed)} node(s).",
        extra={"selected_nodes": confirmed},
    )


def inspect_edited_node(comp: Any, node_name: str) -> dict[str, Any] | None:
    internal_id, tool = _find_tool(comp, node_name)
    if not internal_id or not tool:
        return None
    return inspect_node(comp, internal_id, tool)
