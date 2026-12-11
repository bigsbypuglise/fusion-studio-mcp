"""Non-image connections: masks into mask inputs, and Point/Number output links.

``fusion_connect_nodes`` stays Image-only. These tools cover the two other link
kinds confirmed in Phase 0 (render-verified on Fusion Studio 21.2):

- Mask output -> Mask input (``EffectMask``, ``GarbageMatte``, ``SolidMatte``,
  ``Garbage.Matte``/``Solid.Matte`` on Magic Mask, or another mask's
  ``EffectMask`` for mask chains with a ``PaintMode``).
- Point/Number output -> Point/Number input, e.g. ``Transform.Center`` from
  ``Tracker.SteadyPosition`` (the Inspector's "Connect To" menu).
"""

from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, iter_link_items, plain_value, safe_call
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.connections import (
    _ambiguous_output,
    _connected_output_ref,
    _find_output,
    _output_not_found,
    _socket_ref,
    _stateful_success,
)
from fusion_mcp.tools.editing import (
    _active_comp,
    _ambiguous_input,
    _find_input,
    _find_tool,
    _input_not_found,
    _node_not_found,
    discover_fuid_values,
)

LINKABLE_VALUE_TYPES = {"Point", "Number"}
NATIVE_ANIMATION_MODIFIERS = {"BezierSpline", "Path", "PolyPath", "XYPath"}


def _all_edges(comp: Any) -> dict[str, set[str]]:
    """Adjacency over every connection kind (image, mask, value links).

    Reads only connections, never input values: evaluating every input of a
    tracked Tracker (as ``list_nodes`` does) hung Fusion Studio 21.2.
    """

    adjacency: dict[str, set[str]] = {}
    tools = safe_call(comp, "GetToolList", False) or {}
    for tool in tools.values() if isinstance(tools, dict) else []:
        target = _tool_name_of(tool)
        for _, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
            connected = safe_call(input_link, "GetConnectedOutput")
            source_tool = safe_call(connected, "GetTool") if connected else None
            if source_tool and target:
                source = _tool_name_of(source_tool)
                if source:
                    adjacency.setdefault(source, set()).add(target)
    return adjacency


def _tool_name_of(tool: Any) -> str | None:
    name = attrs_for(tool).get("TOOLS_Name")
    return str(name) if name else None


def _reaches(adjacency: dict[str, set[str]], start: str, target: str) -> bool:
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, set()) - seen)
    return False


def _occupant_kind(input_link: Any) -> str | None:
    connected = safe_call(input_link, "GetConnectedOutput")
    if not connected:
        return None
    source_tool = safe_call(connected, "GetTool")
    reg_id = attrs_for(source_tool).get("TOOLS_RegID") if source_tool else None
    if reg_id in NATIVE_ANIMATION_MODIFIERS:
        return "animation"
    return "link"


def _resolve_sockets(
    operation: str,
    comp: Any,
    source_node: str,
    source_output: str,
    target_node: str,
    target_input: str,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    if source_node == target_node:
        return failure(
            operation=operation,
            error_code="SELF_CONNECTION_REJECTED",
            error_message="A node cannot be linked to itself.",
            likely_cause="The source and target node names are identical.",
            suggested_fix="Choose different source and target nodes.",
        ), {}
    _, source_tool = _find_tool(comp, source_node)
    if not source_tool:
        return _node_not_found(operation, source_node, comp), {}
    _, target_tool = _find_tool(comp, target_node)
    if not target_tool:
        return _node_not_found(operation, target_node, comp), {}
    output_id, output_link, output_attrs = _find_output(source_tool, source_output)
    if output_attrs.get("ambiguous_matches"):
        return _ambiguous_output(operation, source_node, source_output, output_attrs), {}
    if not output_id or not output_link:
        return _output_not_found(operation, source_node, source_output, source_tool), {}
    input_id, input_link, input_attrs = _find_input(target_tool, target_input)
    if input_attrs.get("ambiguous_matches"):
        return _ambiguous_input(operation, target_node, target_input, input_attrs), {}
    if not input_id or not input_link:
        return _input_not_found(operation, target_node, target_input, target_tool), {}
    return None, {
        "source_tool": source_tool,
        "target_tool": target_tool,
        "output_id": output_id,
        "output_link": output_link,
        "output_attrs": output_attrs,
        "input_id": input_id,
        "input_link": input_link,
        "input_attrs": input_attrs,
    }


def _connect(
    operation: str,
    comp: Any,
    sockets: dict[str, Any],
    source_node: str,
    target_node: str,
    replace: bool,
    extra_writes: list[tuple[Any, str, Any]] | None = None,
) -> dict[str, Any]:
    input_link, output_link = sockets["input_link"], sockets["output_link"]
    input_id, output_id = sockets["input_id"], sockets["output_id"]
    requested = {
        "source_node": source_node,
        "source_output": output_id,
        "target_node": target_node,
        "target_input": input_id,
        "replace": replace,
    }
    previous = _connected_output_ref(input_link)
    occupant = _occupant_kind(input_link)
    if previous and not replace:
        code = "TARGET_INPUT_ANIMATED" if occupant == "animation" else "TARGET_INPUT_OCCUPIED"
        return failure(
            operation=operation,
            error_code=code,
            error_message=f"{target_node}.{input_id} is already driven by {previous}.",
            likely_cause="The target input has keyframes or another link, and replace was false.",
            suggested_fix="Pass replace=true to replace it (keyframes on that input are discarded).",
        ) | {"previous_state": previous, "requested_state": requested}

    if _reaches(_all_edges(comp), target_node, source_node):
        return failure(
            operation=operation,
            error_code="CYCLE_REJECTED",
            error_message="This link would create a cycle.",
            likely_cause=f"{target_node} already feeds {source_node} through existing connections.",
            suggested_fix="Choose a source that is not downstream of the target.",
        ) | {"requested_state": requested}

    try:
        with composition_edit_scope(comp, f"Link {source_node}.{output_id} to {target_node}.{input_id}"):
            if previous:
                safe_call(input_link, "ConnectTo")
            result = safe_call(input_link, "ConnectTo", output_link)
            if result is False:
                raise RuntimeError("Fusion returned false from input.ConnectTo(output).")
            for tool, key, value in extra_writes or []:
                safe_call(tool, "SetInput", key, value)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        return failure(
            operation=operation,
            error_code="LINK_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the connection.",
            suggested_fix="Check the link can be made by hand in Fusion (Inspector right-click > Connect To).",
        ) | {"previous_state": previous, "requested_state": requested}

    confirmed = _connected_output_ref(input_link)
    response = _stateful_success(
        operation=operation,
        comp=comp,
        previous_state=previous,
        requested_state=requested,
        confirmed_state=confirmed,
        summary=f"Linked {source_node}.{output_id} to {target_node}.{input_id}.",
    )
    if not confirmed or confirmed.get("node") != source_node:
        response["success"] = False
        response["errors"] = ["Fusion did not report an error, but the input is not connected to the source."]
    if previous and occupant == "animation":
        response["warnings"].append(f"Replaced keyframe animation on {target_node}.{input_id}.")
    return response


def fusion_connect_mask(
    mask_node: str,
    target_node: str,
    target_input: str = "EffectMask",
    paint_mode: str | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Connect a mask tool's Mask output into a Mask-type input of another tool.

    For a mask chain (target is a mask), ``paint_mode`` is set on the *target*:
    it decides how the target combines with ``mask_node``. E.g. target Ellipse,
    paint_mode "Subtract": result = mask_node minus the ellipse.
    """

    operation = "fusion_connect_mask"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    error, sockets = _resolve_sockets(operation, comp, mask_node, "Mask", target_node, target_input)
    if error and error.get("error_code") == "OUTPUT_NOT_FOUND":
        return failure(
            operation=operation,
            error_code="NOT_A_MASK_NODE",
            error_message=f"{mask_node} has no Mask output.",
            likely_cause="mask_node is not a mask tool.",
            suggested_fix="Use a mask tool (Polygon, BSpline, Ellipse, Rectangle, Magic Mask's matte via fusion_connect_nodes).",
        ) | {"available_outputs": error.get("available_outputs", [])}
    if error:
        return error
    out_type = sockets["output_attrs"].get("OUTS_DataType")
    in_type = sockets["input_attrs"].get("INPS_DataType")
    if out_type != "Mask" or in_type != "Mask":
        return failure(
            operation=operation,
            error_code="NOT_A_MASK_CONNECTION",
            error_message=f"Expected Mask output -> Mask input, got {out_type!r} -> {in_type!r}.",
            likely_cause="The source is not a mask tool, or the target input is not a mask input.",
            suggested_fix="Use a mask tool (Polygon, BSpline, Ellipse, Rectangle, ...) and an input such as EffectMask.",
        ) | {
            "source_socket": _socket_ref(mask_node, sockets["output_id"], sockets["output_attrs"], direction="output"),
            "target_socket": _socket_ref(target_node, sockets["input_id"], sockets["input_attrs"], direction="input"),
        }

    extra: list[tuple[Any, str, Any]] = []
    if paint_mode is not None:
        # PaintMode belongs to the receiving mask: it says how that mask combines with
        # the mask arriving on its EffectMask (live-confirmed: Ellipse with PaintMode
        # "Subtract" and EffectMask = Rectangle renders Rectangle minus Ellipse).
        _, paint_link, paint_attrs = _find_input(sockets["target_tool"], "PaintMode")
        allowed = discover_fuid_values(paint_attrs) if paint_link else []
        if not paint_link or (allowed and paint_mode not in allowed):
            return failure(
                operation=operation,
                error_code="INVALID_PAINT_MODE",
                error_message=f"paint_mode {paint_mode!r} cannot be set on {target_node}.",
                likely_cause="paint_mode only applies when the target is a mask; or the value is misspelled.",
                suggested_fix=f"Use one of {allowed}." if allowed else "Omit paint_mode when the target is not a mask.",
            ) | {"allowed_values": allowed}
        extra.append((sockets["target_tool"], "PaintMode", paint_mode))

    return _connect(operation, comp, sockets, mask_node, target_node, replace, extra)


def _tracked_intellitrack_tracker(tool: Any) -> bool:
    """A Tracker that has track data and still carries an IntelliTrack slot."""

    if attrs_for(tool).get("TOOLS_RegID") != "Tracker":
        return False
    has_intellitrack = has_track = False
    for key, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
        input_id = str(attrs_for(input_link).get("INPS_ID") or key)
        if input_id.startswith("IntelliTrack") and input_id[len("IntelliTrack"):].isdigit():
            has_intellitrack = True
        if input_id.startswith("TrackedCenter") and safe_call(input_link, "GetConnectedOutput"):
            has_track = True
    return has_intellitrack and has_track


def fusion_link_input(
    target_node: str,
    target_input: str,
    source_node: str,
    source_output: str,
    replace: bool = False,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Drive a Point/Number input from another tool's Point/Number output."""

    operation = "fusion_link_input"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    error, sockets = _resolve_sockets(operation, comp, source_node, source_output, target_node, target_input)
    if error:
        return error
    out_type = sockets["output_attrs"].get("OUTS_DataType")
    in_type = sockets["input_attrs"].get("INPS_DataType")
    refs = {
        "source_socket": _socket_ref(source_node, sockets["output_id"], sockets["output_attrs"], direction="output"),
        "target_socket": _socket_ref(target_node, sockets["input_id"], sockets["input_attrs"], direction="input"),
    }
    if out_type in {"Image", "Mask"} or in_type in {"Image", "Mask"}:
        tool_hint = "fusion_connect_nodes" if "Image" in {out_type, in_type} else "fusion_connect_mask"
        return failure(
            operation=operation,
            error_code="USE_OTHER_CONNECTION_TOOL",
            error_message=f"{out_type} -> {in_type} is not a value link.",
            likely_cause="Image and Mask connections have their own tools.",
            suggested_fix=f"Use {tool_hint}.",
        ) | refs
    if out_type != in_type or out_type not in LINKABLE_VALUE_TYPES:
        return failure(
            operation=operation,
            error_code="INCOMPATIBLE_SOCKET_TYPES",
            error_message=f"Cannot link a {out_type!r} output to a {in_type!r} input.",
            likely_cause="Only Point->Point and Number->Number links are supported.",
            suggested_fix="Pick an output whose data type matches the input (see fusion_get_node).",
        ) | refs | {"requested_state": plain_value({"replace": replace})}
    if not allow_risky and _tracked_intellitrack_tracker(sockets["source_tool"]):
        return failure(
            operation=operation,
            error_code="TRACKER_LINK_FREEZE_RISK",
            error_message=f"{source_node} has track data and an IntelliTrack slot; linking to it froze Fusion in live tests.",
            likely_cause=(
                "Fusion Studio 21.2 hung when an input was linked to a scripted-tracked Tracker that "
                "still has its default IntelliTrack slot (even disabled). Not yet understood; Phase 3 investigates."
            ),
            suggested_fix="Make the link by hand in Fusion, or save the comp and pass allow_risky=true.",
        ) | refs
    return _connect(operation, comp, sockets, source_node, target_node, replace)
