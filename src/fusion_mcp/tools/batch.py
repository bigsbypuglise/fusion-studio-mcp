"""Batch and transactional graph-building tools for Fusion."""

from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    composition_summary,
    current_time_for,
    flow_position_for,
    flow_view_for,
    inspect_node,
    list_nodes,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.animation import _animatable_error, _animation_state, _set_comp_time, _valid_frame
from fusion_mcp.tools.connections import (
    SAVER_PLACEHOLDER_PATH,
    _apply_creation_setting,
    _connected_output_ref,
    _connection_edges,
    _find_output,
    _output_not_found,
    _path_exists,
    _validate_tool_id,
)
from fusion_mcp.tools.editing import (
    _active_comp,
    _ambiguous_input,
    _coerce_input_value,
    _find_input,
    _find_tool,
    _finite_number,
    _input_not_found,
    _node_not_found,
    _tool_name,
)


def fusion_create_graph(
    nodes: list[dict[str, Any]],
    connections: list[dict[str, Any]],
    comp_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    operation = "fusion_create_graph"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    validation_error = _validate_graph_request(operation, comp, nodes, connections, comp_settings)
    if validation_error:
        return validation_error

    previous = {"composition": composition_summary(comp), "node_count": len(list_nodes(comp))}
    node_map: dict[str, dict[str, Any]] = {}
    created_nodes: list[tuple[str, Any]] = []
    created_connections: list[tuple[str, Any]] = []
    node_results: list[dict[str, Any]] = []
    connection_results: list[dict[str, Any]] = []
    settings_results: list[dict[str, Any]] = []
    comp_result: dict[str, Any] | None = None
    rollback_results: list[dict[str, Any]] = []
    failed = False
    error_response: dict[str, Any] | None = None

    try:
        with composition_edit_scope(comp, "Create Fusion graph"):
            if comp_settings:
                comp_result = _apply_comp_settings(comp, comp_settings)
                if not comp_result["success"]:
                    failed = True
                    error_response = _batch_failure(operation, "COMP_SETTINGS_FAILED", comp_result)
                    raise RuntimeError(comp_result["error_message"])

            for spec in nodes:
                node_id = str(spec["id"])
                tool_id = str(spec.get("tool_id") or spec.get("tool_type"))
                x = float(spec.get("x", 0.0))
                y = float(spec.get("y", 0.0))
                node_settings = spec.get("settings") or {}
                saver_clip = node_settings.get("Clip") if tool_id == "Saver" else None
                defsettings = {"Clip": saver_clip or SAVER_PLACEHOLDER_PATH} if tool_id == "Saver" else None
                if defsettings:
                    tool = safe_call(comp, "AddTool", tool_id, defsettings, x, y)
                else:
                    tool = safe_call(comp, "AddTool", tool_id, x, y)
                if not tool:
                    failed = True
                    error_response = _batch_failure(
                        operation,
                        "CREATE_GRAPH_NODE_FAILED",
                        {"node_id": node_id, "tool_id": tool_id, "error_message": "AddTool returned no tool."},
                    )
                    raise RuntimeError("AddTool returned no tool.")
                name = spec.get("name")
                if name:
                    safe_call(tool, "SetAttrs", {"TOOLS_Name": name})
                confirmed_name = _tool_name(tool) or str(name or node_id)
                created_nodes.append((confirmed_name, tool))
                node_map[node_id] = {"name": confirmed_name, "tool": tool}
                flow = flow_view_for(comp)
                if flow:
                    safe_call(flow, "SetPos", tool, x, y)
                node_results.append(
                    {
                        "id": node_id,
                        "success": True,
                        "tool_id": tool_id,
                        "name": confirmed_name,
                        "position": flow_position_for(comp, tool),
                    }
                )

            for spec in nodes:
                tool = node_map[str(spec["id"])]["tool"]
                for input_name, value in (spec.get("settings") or {}).items():
                    if (
                        (spec.get("tool_id") or spec.get("tool_type")) == "Saver"
                        and input_name == "Clip"
                    ):
                        safe_call(tool, "SetInput", "Clip", value)
                        settings_results.append(
                            {
                                "node_id": str(spec["id"]),
                                "node_name": _tool_name(tool),
                                "input": input_name,
                                "success": True,
                                "requested_value": plain_value(value),
                                "confirmed_value": plain_value(safe_call(tool, "GetInput", "Clip")),
                                "applied_during_add_tool": True,
                            }
                        )
                        continue
                    item = _apply_creation_setting(tool, input_name, value)
                    item["node_id"] = str(spec["id"])
                    item["node_name"] = _tool_name(tool)
                    settings_results.append(item)
                    if not item.get("success"):
                        failed = True
                        error_response = _batch_failure(operation, "CREATE_GRAPH_SETTING_FAILED", item)
                        raise RuntimeError(item["error_message"])

            for conn in connections:
                item = _connect_graph_edge(comp, node_map, conn)
                connection_results.append(item)
                if not item.get("success"):
                    failed = True
                    error_response = _batch_failure(operation, "CREATE_GRAPH_CONNECTION_FAILED", item)
                    raise RuntimeError(item["error_message"])
                created_connections.append((item["target_node"], item["target_input_link"]))

            for spec in nodes:
                if (spec.get("tool_id") or spec.get("tool_type")) == "Saver":
                    clip = (spec.get("settings") or {}).get("Clip")
                    if clip:
                        safe_call(node_map[str(spec["id"])]["tool"], "SetInput", "Clip", clip)
    except Exception as exc:  # noqa: BLE001
        for target_name, input_link in reversed(created_connections):
            try:
                safe_call(input_link, "ConnectTo")
                rollback_results.append({"kind": "connection", "target_node": target_name, "success": True})
            except Exception as rollback_exc:  # noqa: BLE001
                rollback_results.append(
                    {
                        "kind": "connection",
                        "target_node": target_name,
                        "success": False,
                        "error_message": f"{type(rollback_exc).__name__}: {rollback_exc}",
                    }
                )
        for node_name, tool in reversed(created_nodes):
            try:
                safe_call(tool, "Delete")
                rollback_results.append({"kind": "node", "node_name": node_name, "success": True})
            except Exception as rollback_exc:  # noqa: BLE001
                rollback_results.append(
                    {
                        "kind": "node",
                        "node_name": node_name,
                        "success": False,
                        "error_message": f"{type(rollback_exc).__name__}: {rollback_exc}",
                    }
                )
        if not error_response:
            error_response = _batch_failure(
                operation,
                "CREATE_GRAPH_FAILED",
                {"error_message": f"{type(exc).__name__}: {exc}"},
            )
        error_response.update(
            {
                "success": False,
                "status": "rolled_back" if rollback_results else "partial_success",
                "previous_state": previous,
                "requested_state": {"nodes": plain_value(nodes), "connections": plain_value(connections), "comp_settings": plain_value(comp_settings)},
                "node_results": node_results,
                "setting_results": settings_results,
                "connection_results": _strip_link_refs(connection_results),
                "rollback_results": rollback_results,
            }
        )
        return error_response

    for spec in nodes:
        if (spec.get("tool_id") or spec.get("tool_type")) == "Saver":
            clip = (spec.get("settings") or {}).get("Clip")
            if clip and str(spec["id"]) in node_map:
                with composition_edit_scope(comp, "Finalize Saver Clip"):
                    safe_call(node_map[str(spec["id"])]["tool"], "SetInput", "Clip", clip)

    confirmed = {
        "composition": composition_summary(comp),
        "nodes": [
            inspect_node(comp, _find_tool(comp, item["name"])[0] or "", node_map[item["id"]]["tool"])
            for item in node_results
            if item.get("success")
        ],
        "connections": _connection_edges(comp),
    }
    return _batch_success(
        operation,
        comp,
        previous,
        {"nodes": plain_value(nodes), "connections": plain_value(connections), "comp_settings": plain_value(comp_settings)},
        confirmed,
        "success" if not failed else "partial_success",
        {
            "comp_settings_result": comp_result,
            "node_results": node_results,
            "setting_results": settings_results,
            "connection_results": _strip_link_refs(connection_results),
            "rollback_results": rollback_results,
            "summary": f"Created graph with {len(node_results)} node(s) and {len(connection_results)} connection(s).",
        },
    )


def fusion_batch_set_inputs(changes: list[dict[str, Any]]) -> dict[str, Any]:
    operation = "fusion_batch_set_inputs"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if not isinstance(changes, list) or not changes:
        return _invalid_batch(operation, "changes must be a non-empty list.")

    prepared: list[dict[str, Any]] = []
    for index, change in enumerate(changes):
        if not isinstance(change, dict):
            return _invalid_batch(operation, f"change {index} must be an object.")
        item = _prepare_input_change(operation, comp, change, index)
        if not item["success"]:
            return item
        prepared.append(item)

    previous = [item["previous_state"] for item in prepared]
    applied: list[dict[str, Any]] = []
    rollback_results: list[dict[str, Any]] = []
    try:
        with composition_edit_scope(comp, "Batch set Fusion inputs"):
            for item in prepared:
                safe_call(item["tool"], "SetInput", item["input_id"], item["coerced_value"])
                item["confirmed_state"] = safe_call(item["tool"], "GetInput", item["input_id"])
                item["success"] = True
                applied.append(item)
    except Exception as exc:  # noqa: BLE001
        for item in reversed(applied):
            try:
                safe_call(item["tool"], "SetInput", item["input_id"], item["previous_raw"])
                rollback_results.append({"index": item["index"], "success": True})
            except Exception as rollback_exc:  # noqa: BLE001
                rollback_results.append(
                    {
                        "index": item["index"],
                        "success": False,
                        "error_message": f"{type(rollback_exc).__name__}: {rollback_exc}",
                    }
                )
        return failure(
            operation=operation,
            error_code="BATCH_SET_INPUTS_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected at least one SetInput call.",
            suggested_fix="Inspect per-item results and retry valid changes.",
        ) | {
            "status": "rolled_back" if rollback_results else "partial_success",
            "previous_state": plain_value(previous),
            "requested_state": plain_value(changes),
            "item_results": _strip_runtime_refs(prepared),
            "rollback_results": rollback_results,
        }

    return _batch_success(
        operation,
        comp,
        previous,
        changes,
        [item["confirmed_state"] for item in prepared],
        "success",
        {
            "item_results": _strip_runtime_refs(prepared),
            "summary": f"Set {len(prepared)} input(s).",
        },
    )


def fusion_batch_set_keyframes(keyframes: list[dict[str, Any]]) -> dict[str, Any]:
    operation = "fusion_batch_set_keyframes"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if not isinstance(keyframes, list) or not keyframes:
        return _invalid_batch(operation, "keyframes must be a non-empty list.")

    prepared: list[dict[str, Any]] = []
    for index, item in enumerate(keyframes):
        prepared_item = _prepare_keyframe_change(operation, comp, item, index)
        if not prepared_item["success"]:
            return prepared_item
        prepared.append(prepared_item)

    try:
        with composition_edit_scope(comp, "Batch set Fusion keyframes"):
            for item in prepared:
                input_link = item["input_link"]
                if item["previous_state"]["state_type"] == "expression" and item["replace"]:
                    safe_call(input_link, "SetExpression", None)
                current_state = _animation_state(input_link, item["input_attrs"])
                if current_state["state_type"] == "static":
                    previous_time = current_time_for(comp)
                    _set_comp_time(comp, item["frame"])
                    try:
                        result = safe_call(
                            item["tool"],
                            "AddModifier",
                            item["input_id"],
                            item["modifier_name"],
                        )
                    finally:
                        if previous_time is not None and previous_time != item["frame"]:
                            _set_comp_time(comp, previous_time)
                    if result is False:
                        raise RuntimeError(f"AddModifier({item['modifier_name']!r}) returned false.")
                input_link[item["frame"]] = item["coerced_value"]
                item["confirmed_state"] = _animation_state(input_link, item["input_attrs"])
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="BATCH_SET_KEYFRAMES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected at least one keyframe write.",
            suggested_fix="Inspect per-item results and retry valid keyframes.",
        ) | {
            "status": "partial_success",
            "requested_state": plain_value(keyframes),
            "item_results": _strip_runtime_refs(prepared),
            "rollback_results": [],
        }

    return _batch_success(
        operation,
        comp,
        [item["previous_state"] for item in prepared],
        keyframes,
        [item["confirmed_state"] for item in prepared],
        "success",
        {
            "item_results": _strip_runtime_refs(prepared),
            "summary": f"Set {len(prepared)} keyframe(s).",
        },
    )


def fusion_batch_delete_nodes(node_names: list[str], confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_batch_delete_nodes"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if confirm is not True:
        return failure(
            operation=operation,
            error_code="DELETE_CONFIRMATION_REQUIRED",
            error_message="Batch deletion requires confirm=true.",
            likely_cause="The delete request did not explicitly confirm destructive node removal.",
            suggested_fix="Retry with confirm=true after verifying the explicit node list.",
        ) | {"requested_state": {"node_names": plain_value(node_names), "confirm": confirm}}
    if not isinstance(node_names, list) or not node_names or not all(isinstance(name, str) for name in node_names):
        return _invalid_batch(operation, "node_names must be a non-empty list of strings.")
    if len(set(node_names)) != len(node_names):
        return _invalid_batch(operation, "node_names must not contain duplicates.")

    prepared: list[dict[str, Any]] = []
    for name in node_names:
        internal_id, tool = _find_tool(comp, name)
        if not tool or internal_id is None:
            return _node_not_found(operation, name, comp)
        prepared.append({"node_name": name, "internal_id": internal_id, "tool": tool, "node": inspect_node(comp, internal_id, tool)})

    try:
        with composition_edit_scope(comp, "Batch delete Fusion nodes"):
            for item in prepared:
                result = safe_call(item["tool"], "Delete")
                if result is False:
                    raise RuntimeError(f"Fusion returned false deleting {item['node_name']}.")
                item["confirmed_state"] = {"node_exists": _find_tool(comp, item["node_name"])[1] is not None}
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="BATCH_DELETE_NODES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected at least one delete operation.",
            suggested_fix="Inspect the node list and retry.",
        ) | {
            "status": "partial_success",
            "requested_state": {"node_names": node_names, "confirm": confirm},
            "item_results": _strip_runtime_refs(prepared),
            "rollback_results": [],
        }

    return _batch_success(
        operation,
        comp,
        [item["node"] for item in prepared],
        {"node_names": node_names, "confirm": confirm},
        [item["confirmed_state"] for item in prepared],
        "success",
        {
            "item_results": _strip_runtime_refs(prepared),
            "summary": f"Deleted {len(prepared)} node(s).",
        },
    )


def _validate_graph_request(
    operation: str,
    comp: Any,
    nodes: Any,
    connections: Any,
    comp_settings: Any,
) -> dict[str, Any] | None:
    if not isinstance(nodes, list) or not nodes:
        return _invalid_batch(operation, "nodes must be a non-empty list.")
    if not isinstance(connections, list):
        return _invalid_batch(operation, "connections must be a list.")
    if comp_settings is not None and not isinstance(comp_settings, dict):
        return _invalid_batch(operation, "comp_settings must be an object when provided.")

    ids: set[str] = set()
    names: list[str] = []
    for index, spec in enumerate(nodes):
        if not isinstance(spec, dict):
            return _invalid_batch(operation, f"node {index} must be an object.")
        node_id = spec.get("id")
        tool_id = spec.get("tool_id") or spec.get("tool_type")
        if not isinstance(node_id, str) or not node_id:
            return _invalid_batch(operation, f"node {index} requires a non-empty string id.")
        if node_id in ids:
            return _invalid_batch(operation, f"duplicate graph node id {node_id!r}.")
        ids.add(node_id)
        tool_error = _validate_tool_id(operation, tool_id)
        if tool_error:
            return tool_error
        name = spec.get("name")
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                return _invalid_batch(operation, f"node {node_id!r} has an invalid name.")
            names.append(name)
            if _find_tool(comp, name)[1]:
                return _invalid_batch(operation, f"node name {name!r} already exists.")
        if _finite_number(spec.get("x", 0.0)) is None or _finite_number(spec.get("y", 0.0)) is None:
            return _invalid_batch(operation, f"node {node_id!r} has invalid x/y position.")
        if spec.get("settings") is not None and not isinstance(spec.get("settings"), dict):
            return _invalid_batch(operation, f"node {node_id!r} settings must be an object.")
    if len(set(names)) != len(names):
        return _invalid_batch(operation, "duplicate requested node names are not allowed.")

    graph_edges: list[dict[str, str]] = []
    for index, conn in enumerate(connections):
        if not isinstance(conn, dict):
            return _invalid_batch(operation, f"connection {index} must be an object.")
        source = conn.get("source") or conn.get("source_node")
        target = conn.get("target") or conn.get("target_node")
        if source not in ids or target not in ids:
            return _invalid_batch(operation, f"connection {index} references a missing graph node id.")
        if source == target:
            return _invalid_batch(operation, f"connection {index} is a self-connection.")
        graph_edges.append({"source_node": str(source), "target_node": str(target), "connection_kind": "image"})
        if _path_exists(graph_edges, str(target), str(source)):
            return failure(
                operation=operation,
                error_code="CYCLE_REJECTED",
                error_message="Requested graph connections contain an obvious cycle.",
                likely_cause="At least one target reaches its own upstream source.",
                suggested_fix="Remove the cyclic connection from the graph request.",
            ) | {"requested_state": {"connection_index": index}}
    return None


def _connect_graph_edge(comp: Any, node_map: dict[str, dict[str, Any]], conn: dict[str, Any]) -> dict[str, Any]:
    source_id = str(conn.get("source") or conn.get("source_node"))
    target_id = str(conn.get("target") or conn.get("target_node"))
    source_name = node_map[source_id]["name"]
    target_name = node_map[target_id]["name"]
    source_tool = node_map[source_id]["tool"]
    target_tool = node_map[target_id]["tool"]
    source_output = str(conn.get("source_output", "Output"))
    target_input = str(conn.get("target_input", "Input"))

    output_id, output_link, output_attrs = _find_output(source_tool, source_output)
    if not output_id or not output_link:
        return _output_not_found("fusion_create_graph", source_name, source_output, source_tool)
    input_id, input_link, input_attrs = _find_input(target_tool, target_input)
    if input_attrs.get("ambiguous_matches"):
        return _ambiguous_input("fusion_create_graph", target_name, target_input, input_attrs)
    if not input_id or not input_link:
        return _input_not_found("fusion_create_graph", target_name, target_input, target_tool)
    if output_attrs.get("OUTS_DataType") != input_attrs.get("INPS_DataType"):
        return _batch_failure(
            "fusion_create_graph",
            "INCOMPATIBLE_SOCKET_TYPES",
            {
                "error_message": f"Cannot connect {output_attrs.get('OUTS_DataType')!r} output to {input_attrs.get('INPS_DataType')!r} input.",
                "source_node": source_name,
                "target_node": target_name,
            },
        )
    if output_attrs.get("OUTS_DataType") != "Image":
        return _batch_failure(
            "fusion_create_graph",
            "NON_IMAGE_CONNECTION_UNSUPPORTED",
            {"error_message": "Graph creation supports Image flow connections only."},
        )
    if _connected_output_ref(input_link):
        return _batch_failure(
            "fusion_create_graph",
            "TARGET_INPUT_OCCUPIED",
            {"error_message": f"{target_name}.{input_id} already has a connection."},
        )
    if _path_exists(_connection_edges(comp), target_name, source_name):
        return _batch_failure(
            "fusion_create_graph",
            "CYCLE_REJECTED",
            {"error_message": "Connecting this edge would create an obvious cycle."},
        )
    result = safe_call(input_link, "ConnectTo", output_link)
    if result is False:
        return _batch_failure(
            "fusion_create_graph",
            "CONNECT_NODES_FAILED",
            {"error_message": "Fusion returned false from input.ConnectTo(output)."},
        )
    return {
        "success": True,
        "source_node": source_name,
        "source_output": output_id,
        "target_node": target_name,
        "target_input": input_id,
        "confirmed_state": _connected_output_ref(input_link),
        "target_input_link": input_link,
    }


def _prepare_input_change(operation: str, comp: Any, change: dict[str, Any], index: int) -> dict[str, Any]:
    node_name = change.get("node_name")
    input_name = change.get("input_name")
    if not isinstance(node_name, str) or not isinstance(input_name, str) or "value" not in change:
        return _invalid_batch(operation, f"change {index} requires node_name, input_name, and value.")
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    input_id, _input_link, input_attrs = _find_input(tool, input_name)
    if not input_id:
        return _input_not_found(operation, node_name, input_name, tool)
    coerced, reason = _coerce_input_value(input_attrs, change["value"])
    if reason:
        return failure(
            operation=operation,
            error_code="UNSUPPORTED_INPUT_VALUE",
            error_message=reason,
            likely_cause="At least one batch value does not match its target input.",
            suggested_fix="Use supported scalar, boolean, string, point, or discovered FuID values.",
        ) | {"index": index, "requested_state": plain_value(change)}
    previous = safe_call(tool, "GetInput", input_id)
    return {
        "success": True,
        "index": index,
        "node_name": node_name,
        "input_id": input_id,
        "tool": tool,
        "coerced_value": coerced,
        "previous_raw": previous,
        "previous_state": {"node_name": node_name, "input_id": input_id, "value": plain_value(previous)},
        "requested_state": plain_value(change),
    }


def _prepare_keyframe_change(operation: str, comp: Any, item: Any, index: int) -> dict[str, Any]:
    if not isinstance(item, dict):
        return _invalid_batch(operation, f"keyframe {index} must be an object.")
    node_name = item.get("node_name")
    input_name = item.get("input_name")
    if not isinstance(node_name, str) or not isinstance(input_name, str) or "frame" not in item or "value" not in item:
        return _invalid_batch(operation, f"keyframe {index} requires node_name, input_name, frame, and value.")
    frame = _valid_frame(item["frame"])
    if frame is None:
        return failure(
            operation=operation,
            error_code="INVALID_FRAME",
            error_message="frame must be a finite number.",
            likely_cause="At least one requested keyframe frame was invalid.",
            suggested_fix="Pass finite numeric frames.",
        ) | {"index": index, "requested_state": plain_value(item)}
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    input_id, input_link, input_attrs = _find_input(tool, input_name)
    if not input_id or not input_link:
        return _input_not_found(operation, node_name, input_name, tool)
    animatable = _animatable_error(operation, input_id, input_attrs)
    if animatable:
        animatable["index"] = index
        return animatable
    coerced, reason = _coerce_input_value(input_attrs, item["value"])
    if reason:
        return failure(
            operation=operation,
            error_code="UNSUPPORTED_INPUT_VALUE",
            error_message=reason,
            likely_cause="At least one keyframe value does not match its target input.",
            suggested_fix="Use a supported scalar, boolean, or point keyframe value.",
        ) | {"index": index, "requested_state": plain_value(item)}
    previous = _animation_state(input_link, input_attrs)
    replace = item.get("replace", False) is True
    if previous["state_type"] in {"expression", "modifier"} and not replace:
        return _occupied_batch(operation, index, previous, previous["state_type"])
    if previous["state_type"] == "modifier" and replace:
        return _occupied_batch(operation, index, previous, "unsupported modifier")
    if previous["state_type"] == "keyframed" and not replace:
        return _occupied_batch(operation, index, previous, "keyframed")
    return {
        "success": True,
        "index": index,
        "node_name": node_name,
        "input_id": input_id,
        "tool": tool,
        "input_link": input_link,
        "input_attrs": input_attrs,
        "frame": frame,
        "coerced_value": coerced,
        "replace": replace,
        "modifier_name": "Path" if input_attrs.get("INPS_DataType") == "Point" else "BezierSpline",
        "previous_state": previous,
        "requested_state": plain_value(item),
    }


def _apply_comp_settings(comp: Any, comp_settings: dict[str, Any]) -> dict[str, Any]:
    start = comp_settings.get("start_frame", comp_settings.get("global_start"))
    end = comp_settings.get("end_frame", comp_settings.get("global_end"))
    if start is None and end is None:
        return {"success": True, "requested_state": plain_value(comp_settings), "confirmed_state": composition_summary(comp)}
    start_value = _finite_number(start)
    end_value = _finite_number(end)
    if start_value is None or end_value is None or float(end_value) < float(start_value):
        return {
            "success": False,
            "error_code": "INVALID_COMP_RANGE",
            "error_message": "comp_settings range requires finite start/end with end >= start.",
        }
    safe_call(
        comp,
        "SetAttrs",
        {
            "COMPN_GlobalStart": float(start_value),
            "COMPN_GlobalEnd": float(end_value),
            "COMPN_RenderStart": float(start_value),
            "COMPN_RenderEnd": float(end_value),
        },
    )
    return {"success": True, "requested_state": plain_value(comp_settings), "confirmed_state": composition_summary(comp)}


def _invalid_batch(operation: str, message: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="INVALID_BATCH_REQUEST",
        error_message=message,
        likely_cause="The batch request did not match the expected schema.",
        suggested_fix="Use the documented graph or batch schema.",
    )


def _occupied_batch(operation: str, index: int, previous: dict[str, Any], state_type: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="ANIMATION_STATE_OCCUPIED",
        error_message=f"Item {index} already has {state_type} state.",
        likely_cause="The tool will not silently replace existing animation, expressions, or modifiers.",
        suggested_fix="Clear the existing state first, or pass replace=true for supported replacement.",
    ) | {"index": index, "previous_state": plain_value(previous)}


def _batch_failure(operation: str, error_code: str, detail: dict[str, Any]) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code=error_code,
        error_message=detail.get("error_message", error_code),
        likely_cause="A validated batch step failed while applying changes.",
        suggested_fix="Inspect per-item results and retry with corrected values.",
    ) | plain_value(detail)


def _batch_success(
    operation: str,
    comp: Any,
    previous_state: Any,
    requested_state: Any,
    confirmed_state: Any,
    status: str,
    extra: dict[str, Any],
) -> dict[str, Any]:
    response = {
        "success": status == "success",
        "operation": operation,
        "status": status,
        "composition": composition_summary(comp),
        "previous_state": plain_value(previous_state),
        "requested_state": plain_value(requested_state),
        "confirmed_state": plain_value(confirmed_state),
        "warnings": [],
        "errors": [],
    }
    response.update(extra)
    return response


def _strip_runtime_refs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: plain_value(value) for key, value in item.items() if key not in {"tool", "input_link", "input_attrs"}}
        for item in items
    ]


def _strip_link_refs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: plain_value(value) for key, value in item.items() if key != "target_input_link"} for item in items]
