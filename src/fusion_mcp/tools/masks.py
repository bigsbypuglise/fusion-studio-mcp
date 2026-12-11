"""Mask tools: create masks, set their properties, attach them to tracks, MultiPoly shapes
and BitmapMasks from matte sequences.

Every write runs in one ``composition_edit_scope`` (one undo step). New tools are added
with no active tool (``add_tool_detached``) so Fusion does not wire them into the graph
on its own. Live behaviour these tools rely on is in FUSION_API_NOTES.md ("Confirmed
Fusion 21.2 Behavior (v0.2 Phase 2)").
"""

from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    composition_summary,
    current_time_for,
    flow_position_for,
    iter_link_items,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import add_tool_detached, composition_edit_scope
from fusion_mcp.tools import mask_shapes
from fusion_mcp.tools.editing import (
    _active_comp,
    _coerce_input_value,
    _find_input,
    _find_tool,
    _node_not_found,
    _tool_name,
    discover_fuid_values,
)
from fusion_mcp.tools.links import _tracked_intellitrack_tracker

MASK_TYPES = {
    "polygon": "PolylineMask",
    "bspline": "BSplineMask",
    "ellipse": "EllipseMask",
    "rectangle": "RectangleMask",
    "triangle": "TriangleMask",
    "multipoly": "MultiPoly",
    "bitmap": "BitmapMask",
    "wand": "WandMask",
    "ranges": "RangesMask",
}
MASK_REG_IDS = set(MASK_TYPES.values())
ROTATION_INPUT = {"PolylineMask": "ZRotation", "BSplineMask": "ZRotation"}

# Friendly property name -> Fusion input id. Exact input ids are accepted as well.
PROPERTY_INPUTS = {
    "center": "Center",
    "width": "Width",
    "height": "Height",
    "angle": "Angle",
    "size": "Size",
    "corner_radius": "CornerRadius",
    "soft_edge": "SoftEdge",
    "border_width": "BorderWidth",
    "invert": "Invert",
    "level": "Level",
    "solid": "Solid",
    "paint_mode": "PaintMode",
    "motion_blur": "MotionBlur",
    "quality": "Quality",
    "shutter_angle": "ShutterAngle",
    "center_bias": "CenterBias",
    "sample_spread": "SampleSpread",
    "output_size": "OutputSize",
    "use_frame_format": "UseFrameFormatSettings",
    "mask_width": "MaskWidth",
    "mask_height": "MaskHeight",
    "filter": "Filter",
    "clipping_mode": "ClippingMode",
    "channel": "Channel",
    "low": "Low",
    "high": "High",
    "fit": "FitInput",
    "x_rotation": "XRotation",
    "y_rotation": "YRotation",
    "z_rotation": "ZRotation",
}
PER_SHAPE_PROPERTIES = {"Center", "Size", "Angle", "SoftEdge", "BorderWidth", "Invert", "Level", "Solid", "PaintMode", "Filter"}


def _bad(operation: str, code: str, message: str, fix: str, cause: str = "The request is not valid for this mask.") -> dict[str, Any]:
    return failure(operation=operation, error_code=code, error_message=message, likely_cause=cause, suggested_fix=fix)


def _exact_input(tool: Any, input_id: str) -> tuple[str | None, Any, dict[str, Any]]:
    """Match the input id only: mask display names repeat (MaskWidth is labelled "Width")."""

    for key, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
        attrs = attrs_for(input_link)
        if str(attrs.get("INPS_ID") or key) == input_id:
            return input_id, input_link, attrs
    return None, None, {}


def _resolve_property(tool: Any, reg_id: str, name: str, shape_index: int | None) -> tuple[str | None, Any, dict[str, Any]]:
    input_id = PROPERTY_INPUTS.get(name, name)
    if input_id == "Angle" and reg_id in ROTATION_INPUT:
        input_id = ROTATION_INPUT[reg_id]
    if reg_id == "MultiPoly" and input_id in PER_SHAPE_PROPERTIES:
        found = _exact_input(tool, f"PolyMask{shape_index or 1}.{input_id}")
        if found[0]:
            return found
    return _exact_input(tool, input_id)


def _input_driven(input_link: Any) -> str | None:
    """'linked' / 'animated' / 'expression' when an input is driven by something else."""

    expression = safe_call(input_link, "GetExpression")
    if isinstance(expression, str) and expression:
        return "expression"
    connected = safe_call(input_link, "GetConnectedOutput")
    if connected is None:
        return None
    source = safe_call(connected, "GetTool")
    reg_id = attrs_for(source).get("TOOLS_RegID") if source else None
    return "animated" if reg_id in {"BezierSpline", "Path", "XYPath", "PolyPath"} else "linked"


def _plan_properties(
    operation: str, tool: Any, node_name: str, properties: dict[str, Any], shape_index: int | None
) -> tuple[list[tuple[str, Any, Any, Any]] | None, dict[str, Any] | None]:
    """Validate every property first: [(input_id, input_link, coerced, requested)] or an error."""

    reg_id = str(attrs_for(tool).get("TOOLS_RegID") or "")
    plan = []
    for name, requested in properties.items():
        input_id, input_link, input_attrs = _resolve_property(tool, reg_id, str(name), shape_index)
        if input_attrs.get("ambiguous_matches"):
            return None, _bad(operation, "AMBIGUOUS_INPUT", f"{name!r} matches several inputs: {input_attrs['ambiguous_matches']}.",
                              "Use the exact input id.")
        if not input_id or input_link is None:
            return None, _bad(operation, "UNKNOWN_PROPERTY", f"{node_name} ({reg_id}) has no property {name!r}.",
                              f"Use one of {sorted(PROPERTY_INPUTS)} or an exact input id from fusion_get_node.")
        driven = _input_driven(input_link)
        if driven:
            return None, _bad(operation, "INPUT_ANIMATED", f"{node_name}.{input_id} is {driven}; setting it would overwrite that.",
                              "Use fusion_set_keyframe for animated inputs, or disconnect it first.")
        coerced, reason = _coerce_input_value(input_attrs, requested)
        if reason:
            allowed = discover_fuid_values(input_attrs)
            return None, _bad(operation, "UNSUPPORTED_INPUT_VALUE", f"{name}: {reason}",
                              f"Use one of {allowed}." if allowed else "Match the input's data type.") | {"input_id": input_id}
        plan.append((input_id, input_link, coerced, requested))
    return plan, None


def _apply_plan(tool: Any, plan: list[tuple[str, Any, Any, Any]], at: Any) -> list[dict[str, Any]]:
    changes = []
    for input_id, _, coerced, requested in plan:
        before = plain_value(safe_call(tool, "GetInput", input_id, at))
        if safe_call(tool, "SetInput", input_id, coerced) is False:
            raise RuntimeError(f"SetInput({input_id}) returned False.")
        changes.append({"input": input_id, "before": before, "requested": plain_value(requested)})
    return changes


def _confirm_plan(tool: Any, changes: list[dict[str, Any]], at: Any) -> None:
    for change in changes:
        change["after"] = plain_value(safe_call(tool, "GetInput", change["input"], at))


def _mask_input(operation: str, comp: Any, node: str, input_name: str, replace: bool) -> tuple[Any, Any, str, dict[str, Any] | None]:
    """A Mask-type input on another node that a new mask can feed."""

    _, tool = _find_tool(comp, node)
    if not tool:
        return None, None, "", _node_not_found(operation, node, comp)
    input_id, input_link, input_attrs = _find_input(tool, input_name)
    if not input_id or input_link is None:
        return None, None, "", _bad(operation, "INPUT_NOT_FOUND", f"{node} has no input {input_name!r}.", "Use EffectMask, GarbageMatte or SolidMatte.")
    if input_attrs.get("INPS_DataType") != "Mask":
        return None, None, "", _bad(operation, "NOT_A_MASK_INPUT", f"{node}.{input_id} is a {input_attrs.get('INPS_DataType')} input.",
                                    "Attach masks to Mask inputs such as EffectMask.")
    occupied = safe_call(input_link, "GetConnectedOutput")
    if occupied is not None and not replace:
        source = _tool_name(safe_call(occupied, "GetTool"))
        return None, None, "", _bad(operation, "TARGET_INPUT_OCCUPIED", f"{node}.{input_id} is already fed by {source}.",
                                    "Pass replace=true, or chain the masks with combine_with.")
    return tool, input_link, input_id, None


# --------------------------------------------------------------------------- create


def fusion_create_mask(
    mask_type: str,
    name: str | None = None,
    points: list[Any] | None = None,
    closed: bool = True,
    frame: float | None = None,
    space: str = "shape",
    center: Any = None,
    width: float | None = None,
    height: float | None = None,
    angle: float | None = None,
    size: float | None = None,
    soft_edge: float | None = None,
    border_width: float | None = None,
    invert: bool | None = None,
    level: float | None = None,
    solid: bool | None = None,
    paint_mode: str | None = None,
    attach_to: str | None = None,
    attach_input: str = "EffectMask",
    combine_with: str | None = None,
    image_source: str | None = None,
    replace: bool = False,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a mask, set its shape and properties, and wire it, as one undo step.

    ``points`` (polygon / bspline / multipoly first shape / triangle corners) follow
    fusion_set_mask_shape; with ``frame`` the shape is keyed there, otherwise static.
    Triangle points are image-space corners. ``attach_to``: node whose ``attach_input``
    receives this mask. ``combine_with``: an existing mask that feeds this mask's
    EffectMask; this mask is applied onto it by ``paint_mode`` (Subtract = combine_with minus this). ``image_source``: node for the
    image input of bitmap / wand / ranges masks. On any failure the new mask is deleted.
    """

    operation = "fusion_create_mask"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    reg_id = MASK_TYPES.get(str(mask_type).lower())
    if reg_id is None:
        return _bad(operation, "INVALID_MASK_TYPE", f"Unknown mask_type {mask_type!r}.", f"Use one of {sorted(MASK_TYPES)}.")
    if name is not None and (not isinstance(name, str) or not name.strip() or _find_tool(comp, name)[1] is not None):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    if space not in ("shape", "image"):
        return _bad(operation, "INVALID_SPACE", f"space must be 'shape' or 'image', not {space!r}.", "Use 'shape' or 'image'.")
    shape_points = None
    kind = "bspline" if reg_id == "BSplineMask" else "polygon"
    if points is not None:
        if reg_id not in ("PolylineMask", "BSplineMask", "MultiPoly", "TriangleMask"):
            return _bad(operation, "POINTS_NOT_SUPPORTED", f"{mask_type} masks have no points.", "Use center/width/height instead.")
        shape_points, reason = mask_shapes.normalize_points(points, kind)
        if reason:
            return _bad(operation, "INVALID_POINTS", reason, "Pass points like [{'x': -0.1, 'y': -0.1}, ...].")
        assert shape_points is not None
        if reg_id == "TriangleMask" and len(shape_points) != 3:
            return _bad(operation, "INVALID_POINTS", "A triangle needs exactly 3 points.", "Pass 3 image-space corners.")
        if reg_id != "TriangleMask" and len(shape_points) < 2:
            return _bad(operation, "INVALID_POINTS", "A shape needs at least 2 points.", "Add more points.")
    at = None if frame is None else mask_shapes._frame(frame)
    if frame is not None and at is None:
        return _bad(operation, "INVALID_FRAME", "frame must be a finite number.", "Pass a frame number or omit it.")

    # Validate wiring targets before anything is created.
    attach_tool = attach_link = combine_tool = image_tool = None
    attach_id = ""
    if attach_to:
        attach_tool, attach_link, attach_id, error = _mask_input(operation, comp, attach_to, attach_input, replace)
        if error:
            return error
    if combine_with:
        _, combine_tool = _find_tool(comp, combine_with)
        if not combine_tool:
            return _node_not_found(operation, combine_with, comp)
        if attrs_for(combine_tool).get("TOOLS_RegID") not in MASK_REG_IDS:
            return _bad(operation, "NOT_A_MASK_NODE", f"{combine_with} is not a mask tool.", "combine_with takes a mask node.")
    if image_source:
        if reg_id not in ("BitmapMask", "WandMask", "RangesMask"):
            return _bad(operation, "IMAGE_SOURCE_NOT_SUPPORTED", f"{mask_type} masks take no image.", "image_source is for bitmap, wand and ranges masks.")
        _, image_tool = _find_tool(comp, image_source)
        if not image_tool:
            return _node_not_found(operation, image_source, comp)

    properties = {
        key: value
        for key, value in {
            "center": center, "width": width, "height": height, "angle": angle, "size": size,
            "soft_edge": soft_edge, "border_width": border_width, "invert": invert, "level": level,
            "solid": solid, "paint_mode": paint_mode,
        }.items()
        if value is not None
    }
    if shape_points is not None and reg_id == "TriangleMask":
        properties.update({f"Point{i + 1}": [p["x"], p["y"]] for i, p in enumerate(shape_points)})

    tool = None
    created: list[str] = []
    changes: list[dict[str, Any]] = []
    shape_summary: dict[str, Any] | None = None
    try:
        with composition_edit_scope(comp, f"Create {reg_id}"):
            tool = add_tool_detached(comp, reg_id, x, y)
            if not tool:
                raise RuntimeError(f"Fusion returned no tool for AddTool({reg_id!r}).")
            if name:
                safe_call(tool, "SetAttrs", {"TOOLS_Name": name})
            node_name = _tool_name(tool) or reg_id
            created.append(node_name)
            plan, plan_error = _plan_properties(operation, tool, node_name, properties, 1)
            if plan_error:
                raise _PlanError(plan_error)
            assert plan is not None
            changes = _apply_plan(tool, plan, current_time_for(comp))
            if reg_id in ("PolylineMask", "BSplineMask", "MultiPoly"):
                target = _target_for(comp, tool, node_name, reg_id)
                if shape_points is None or at is None:
                    # Fusion adds an animated (BezierSpline) polyline; a static shape is the default here.
                    mask_shapes._disconnect(target)
                if shape_points is not None:
                    converted = _to_shape(target, shape_points, space, at)
                    if at is None:
                        mask_shapes.write_static(target, converted, closed)
                    else:
                        mask_shapes.write_keys(target, {at: (converted, closed)}, clear_existing=True)
                    shape_summary = mask_shapes._state_summary(mask_shapes.read_state(target))
            if combine_tool is not None:
                if safe_call(tool.EffectMask, "ConnectTo", combine_tool.Mask) is False:
                    raise RuntimeError(f"Could not connect {combine_with}.Mask to the new mask's EffectMask.")
            if image_tool is not None:
                image_input = _first_image_input(tool)
                if image_input is None or safe_call(image_input, "ConnectTo", image_tool.Output) is False:
                    raise RuntimeError(f"Could not connect {image_source}.Output to the new mask's image input.")
            if attach_link is not None:
                if safe_call(attach_link, "GetConnectedOutput") is not None:
                    safe_call(attach_link, "ConnectTo")
                if safe_call(attach_link, "ConnectTo", tool.Mask) is False or safe_call(attach_link, "GetConnectedOutput") is None:
                    raise RuntimeError(f"Fusion refused {node_name}.Mask -> {attach_to}.{attach_id}.")
    except _PlanError as exc:
        _rollback(comp, tool)
        return exc.response | {"rolled_back": True}
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        _rollback(comp, tool)
        return failure(
            operation=operation,
            error_code="CREATE_MASK_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected part of the mask setup.",
            suggested_fix="Check the inputs; the new mask was deleted so the comp is unchanged.",
        ) | {"rolled_back": True}

    assert tool is not None
    node_name = _tool_name(tool) or reg_id
    _confirm_plan(tool, changes, current_time_for(comp))
    warnings = []
    if reg_id == "EllipseMask" and ("height" in properties):
        warnings.append("Ellipse Height is width-relative (aspect-corrected); Rectangle Height is height-relative.")
    if reg_id in ("BitmapMask", "WandMask", "RangesMask") and image_tool is None:
        warnings.append("This mask needs an image on its image input before it renders anything.")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "mask_type": str(mask_type).lower(),
        "tool_type": reg_id,
        "property_changes": changes,
        "shape": shape_summary,
        "attached_to": f"{attach_to}.{attach_id}" if attach_to else None,
        "combined_with": combine_with,
        "image_source": image_source,
        "warnings": warnings,
        "errors": [],
        "summary": f"Created {reg_id} {node_name}" + (f" -> {attach_to}.{attach_id}" if attach_to else "") + ".",
    }


class _PlanError(Exception):
    def __init__(self, response: dict[str, Any]) -> None:
        super().__init__(response.get("error_message"))
        self.response = response


def _rollback(comp: Any, tool: Any) -> None:
    if tool is None:
        return
    try:
        with composition_edit_scope(comp, "Undo failed mask creation"):
            safe_call(tool, "Delete")
    except Exception:  # noqa: BLE001
        pass


def _target_for(comp: Any, tool: Any, node_name: str, reg_id: str) -> mask_shapes.ShapeTarget:
    input_id = "PolyMask1.Polyline" if reg_id == "MultiPoly" else "Polyline"
    _, input_link, _ = _find_input(tool, input_id)
    if input_link is None:
        raise RuntimeError(f"{node_name} has no {input_id} input.")
    kind = "bspline" if reg_id == "BSplineMask" else "polygon"
    prefix = "PolyMask1." if reg_id == "MultiPoly" else ""
    return mask_shapes.ShapeTarget(comp, tool, node_name, reg_id, kind, input_id, input_link, prefix, 1)


def _to_shape(target: mask_shapes.ShapeTarget, points: list[dict[str, float]], space: str, at: float | None) -> list[dict[str, float]]:
    if space != "image":
        return points
    basis, reason = mask_shapes.space_basis(target, at if at is not None else 0.0)
    if reason:
        raise RuntimeError(reason)
    assert basis is not None
    return mask_shapes.to_shape_space(points, basis)


def _first_image_input(tool: Any) -> Any:
    for _, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
        if attrs_for(input_link).get("INPS_DataType") == "Image":
            return input_link
    return None


# --------------------------------------------------------------------------- properties


def fusion_set_mask_properties(
    node_name: str,
    properties: dict[str, Any],
    shape_index: int | None = None,
) -> dict[str, Any]:
    """Set mask properties (soft_edge, border_width, invert, level, solid, paint_mode,
    motion_blur, quality, shutter_angle, output_size, mask_width/height, center, width,
    height, angle, size, ...) in one undo step. All are validated before any is set;
    animated or linked inputs are refused. ``shape_index`` targets a MultiPoly sub-shape."""

    operation = "fusion_set_mask_properties"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    reg_id = str(attrs_for(tool).get("TOOLS_RegID") or "")
    if reg_id not in MASK_REG_IDS:
        return _bad(operation, "NOT_A_MASK_NODE", f"{node_name} is a {reg_id} tool, not a mask.", "Use fusion_set_node_input for other tools.")
    if not isinstance(properties, dict) or not properties:
        return _bad(operation, "INVALID_PROPERTIES", "properties must be a non-empty object.", "Pass e.g. {'soft_edge': 0.01, 'invert': true}.")
    if shape_index is not None and reg_id != "MultiPoly":
        return _bad(operation, "SHAPE_INDEX_NOT_FOUND", "shape_index only applies to MultiPoly masks.", "Omit shape_index.")
    plan, error = _plan_properties(operation, tool, node_name, properties, shape_index)
    if error:
        return error
    assert plan is not None
    at = current_time_for(comp)
    try:
        with composition_edit_scope(comp, f"Set mask properties on {node_name}"):
            changes = _apply_plan(tool, plan, at)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_MASK_PROPERTIES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected one of the values.",
            suggested_fix="Check the values against fusion_get_node; the edit is one undo step.",
        )
    _confirm_plan(tool, changes, at)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": _tool_name(tool),
        "tool_type": reg_id,
        "changes": changes,
        "warnings": [],
        "errors": [],
        "summary": f"Set {len(changes)} propert{'y' if len(changes) == 1 else 'ies'} on {node_name}.",
    }


# --------------------------------------------------------------------------- attach to track


def _point_of(value: Any) -> tuple[float, float] | None:
    return mask_shapes._point_value(value)


def fusion_attach_mask_to_track(
    mask_node: str,
    tracker_node: str,
    tracker_output: str = "UnsteadyPosition",
    keep_offset: bool = True,
    follow_angle: bool = False,
    follow_size: bool = False,
    replace: bool = False,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Make a mask follow a track.

    Tracker: the mask's Center is driven by ``tracker_output`` (UnsteadyPosition
    follows the tracked motion; SteadyPosition is its inverse, for stabilised plates).
    Both equal (0.5, 0.5) at the reference frame, so with ``keep_offset`` a mask whose
    Center is elsewhere gets an expression that keeps its offset. follow_angle /
    follow_size add the matching angle / size outputs (size: polygon and B-spline only).

    Planar Tracker: a PlanarTransform is inserted after the mask, driven by the
    tracker's Track spline, and everything the mask fed is re-routed through it.
    """

    operation = "fusion_attach_mask_to_track"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, mask = _find_tool(comp, mask_node)
    if not mask:
        return _node_not_found(operation, mask_node, comp)
    _, tracker = _find_tool(comp, tracker_node)
    if not tracker:
        return _node_not_found(operation, tracker_node, comp)
    mask_type = str(attrs_for(mask).get("TOOLS_RegID") or "")
    if mask_type not in MASK_REG_IDS:
        return _bad(operation, "NOT_A_MASK_NODE", f"{mask_node} is a {mask_type} tool, not a mask.", "Pass a mask node.")
    tracker_type = str(attrs_for(tracker).get("TOOLS_RegID") or "")
    if tracker_type == "Dimension.PlanarTracker":
        return _attach_planar(operation, comp, mask, mask_node, tracker, tracker_node, replace)
    if tracker_type != "Tracker":
        return _bad(operation, "UNSUPPORTED_TRACK_SOURCE", f"{tracker_node} is a {tracker_type}.", "Use a Tracker or a Planar Tracker.")
    if not allow_risky and _tracked_intellitrack_tracker(tracker):
        return _bad(
            operation,
            "TRACKER_LINK_FREEZE_RISK",
            f"{tracker_node} has track data and an IntelliTrack slot; linking to it froze Fusion in live tests.",
            "Make the link by hand in Fusion, or save the comp and pass allow_risky=true.",
            cause="Fusion Studio 21.2 hung when an input was linked to a scripted-tracked Tracker with its IntelliTrack slot.",
        )

    at = current_time_for(comp)
    steady = tracker_output.startswith("Steady")
    relative = tracker_output in ("UnsteadyPosition", "SteadyPosition")
    links: list[tuple[str, str, Any]] = []  # (mask input, tracker output, offset)
    center_id, center_link, _ = _find_input(mask, "Center")
    if not center_id:
        return _bad(operation, "NO_CENTER_INPUT", f"{mask_node} has no Center input.", "Attach a mask with a Center (not Triangle/MultiPoly).")
    center = _point_of(safe_call(mask, "GetInput", "Center", at)) or (0.5, 0.5)
    offset = (center[0] - 0.5, center[1] - 0.5)
    if keep_offset and not relative and max(abs(offset[0]), abs(offset[1])) > mask_shapes.EPSILON:
        return _bad(operation, "OFFSET_UNSUPPORTED_FOR_OUTPUT",
                    f"keep_offset needs a relative output (UnsteadyPosition / SteadyPosition), not {tracker_output}.",
                    "Use UnsteadyPosition, or pass keep_offset=false to snap Center to the output.")
    links.append(("Center", tracker_output, offset if keep_offset else (0.0, 0.0)))
    if follow_angle:
        angle_id = ROTATION_INPUT.get(mask_type, "Angle")
        angle_value = safe_call(mask, "GetInput", angle_id, at)
        links.append((angle_id, "SteadyAngle" if steady else "UnsteadyAngle", float(angle_value or 0.0) if keep_offset else 0.0))
    if follow_size:
        if mask_type not in ROTATION_INPUT:
            return _bad(operation, "NO_SIZE_INPUT", f"{mask_node} ({mask_type}) has no Size input.", "follow_size works for polygon and B-spline masks.")
        size_value = safe_call(mask, "GetInput", "Size", at)
        links.append(("Size", "SteadySize" if steady else "UnsteadySize", float(size_value or 1.0) if keep_offset else 1.0))

    planned = []
    for input_id, output_id, extra in links:
        input_found, input_link, _ = _find_input(mask, input_id)
        output_link = next(
            (o for _, o in iter_link_items(safe_call(tracker, "GetOutputList") or {}) if attrs_for(o).get("OUTS_ID") == output_id),
            None,
        )
        if not input_found or input_link is None:
            return _bad(operation, "INPUT_NOT_FOUND", f"{mask_node} has no {input_id} input.", "Check the mask type.")
        if output_link is None:
            return _bad(operation, "OUTPUT_NOT_FOUND", f"{tracker_node} has no {output_id} output.",
                        "Use UnsteadyPosition, SteadyPosition or a PositionN output.")
        driven = _input_driven(input_link)
        if driven and not replace:
            return _bad(operation, "TARGET_INPUT_OCCUPIED", f"{mask_node}.{input_id} is already {driven}.",
                        "Pass replace=true to replace it.") | {"input": input_id}
        planned.append((input_id, input_link, output_id, output_link, extra))

    applied = []
    try:
        with composition_edit_scope(comp, f"Attach {mask_node} to {tracker_node}"):
            for input_id, input_link, output_id, output_link, extra in planned:
                safe_call(input_link, "SetExpression", None)
                if safe_call(input_link, "GetConnectedOutput") is not None:
                    safe_call(input_link, "ConnectTo")
                expression = _follow_expression(tracker_node, input_id, output_id, extra)
                if expression:
                    safe_call(input_link, "SetExpression", expression)
                    if not safe_call(input_link, "GetExpression"):
                        raise RuntimeError(f"Fusion did not keep the expression on {input_id}.")
                    applied.append({"input": input_id, "route": "expression", "expression": expression})
                else:
                    if safe_call(input_link, "ConnectTo", output_link) is False or safe_call(input_link, "GetConnectedOutput") is None:
                        raise RuntimeError(f"Fusion refused {tracker_node}.{output_id} -> {mask_node}.{input_id}.")
                    applied.append({"input": input_id, "route": "link", "source": f"{tracker_node}.{output_id}"})
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="ATTACH_TO_TRACK_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the link or expression.",
            suggested_fix="Undo once in Fusion to restore the mask, then try keep_offset=false.",
        )
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "mask_node": _tool_name(mask),
        "tracker_node": _tool_name(tracker),
        "mode": "tracker",
        "applied": applied,
        "warnings": [] if relative else [f"{tracker_output} is an absolute position: Center now sits on the tracked point."],
        "errors": [],
        "summary": f"{mask_node} follows {tracker_node} ({', '.join(item['input'] for item in applied)}).",
    }


def _follow_expression(tracker: str, input_id: str, output_id: str, extra: Any) -> str | None:
    """None when a plain link is exact; otherwise an expression keeping the mask's offset."""

    if input_id == "Center":
        dx, dy = extra
        if max(abs(dx), abs(dy)) <= mask_shapes.EPSILON:
            return None
        return f"Point({tracker}.{output_id}.X + {dx!r}, {tracker}.{output_id}.Y + {dy!r})"
    if input_id == "Size":
        return None if abs(extra - 1.0) <= mask_shapes.EPSILON else f"{tracker}.{output_id} * {extra!r}"
    return None if abs(extra) <= mask_shapes.EPSILON else f"{tracker}.{output_id} + {extra!r}"


def _attach_planar(operation: str, comp: Any, mask: Any, mask_node: str, tracker: Any, tracker_node: str, replace: bool) -> dict[str, Any]:
    track_input = _find_input(tracker, "Track")[1]
    track_source = safe_call(track_input, "GetConnectedOutput") if track_input is not None else None
    if track_source is None:
        return _bad(operation, "NO_PLANAR_TRACK", f"{tracker_node} has no Track spline to follow.", "Track the Planar Tracker first.")
    mask_output = _find_output_by_id(mask, "Mask")
    if mask_output is None:
        return _bad(operation, "NOT_A_MASK_NODE", f"{mask_node} has no Mask output.", "Pass a mask node.")
    consumers = list((safe_call(mask_output, "GetConnectedInputs") or {}).values())
    existing = [c for c in consumers if attrs_for(safe_call(c, "GetTool")).get("TOOLS_RegID") == "Dimension.PlanarTransform"]
    if existing and not replace:
        return _bad(operation, "ALREADY_ATTACHED", f"{mask_node} already feeds a PlanarTransform.", "Pass replace=true to add another one.")

    pt = None
    rerouted = []
    try:
        with composition_edit_scope(comp, f"Attach {mask_node} to {tracker_node}"):
            pos = flow_position_for(comp, mask) or {}
            px = float(pos["x"]) + 1 if isinstance(pos.get("x"), (int, float)) else None
            py = float(pos["y"]) if isinstance(pos.get("y"), (int, float)) else None
            pt = add_tool_detached(comp, "Dimension.PlanarTransform", px, py)
            if not pt:
                raise RuntimeError("Fusion returned no PlanarTransform.")
            wanted = f"{mask_node}_PlanarTransform"
            if _find_tool(comp, wanted)[1] is None:
                safe_call(pt, "SetAttrs", {"TOOLS_Name": wanted})
            if safe_call(pt.Input, "ConnectTo", mask_output) is False:
                raise RuntimeError("Could not connect the mask to the PlanarTransform.")
            if safe_call(pt.Track, "ConnectTo", track_source) is False or safe_call(pt.Track, "GetConnectedOutput") is None:
                raise RuntimeError("Could not link the PlanarTransform to the tracker's Track spline.")
            for consumer in consumers:
                if safe_call(consumer, "ConnectTo", pt.Output) is False:
                    raise RuntimeError("Could not re-route a consumer of the mask.")
                rerouted.append(f"{_tool_name(safe_call(consumer, 'GetTool'))}.{attrs_for(consumer).get('INPS_ID')}")
    except Exception as exc:  # noqa: BLE001
        if pt is not None:
            for consumer in consumers:
                safe_call(consumer, "ConnectTo", mask_output)
            _rollback(comp, pt)
        return failure(
            operation=operation,
            error_code="ATTACH_TO_TRACK_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected part of the PlanarTransform setup.",
            suggested_fix="Check the Planar Tracker has tracked; the PlanarTransform was removed.",
        ) | {"rolled_back": True}
    warnings = [] if consumers else ["The mask fed nothing; connect the PlanarTransform's Output where the mask should go."]
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "mask_node": mask_node,
        "tracker_node": tracker_node,
        "mode": "planar",
        "planar_transform": _tool_name(pt),
        "track_source": _tool_name(safe_call(track_source, "GetTool")),
        "rerouted_inputs": rerouted,
        "warnings": warnings + ["The PlanarTransform shares the tracker's Track spline: re-tracking updates it."],
        "errors": [],
        "summary": f"Inserted {_tool_name(pt)} after {mask_node}, driven by {tracker_node}.",
    }


def _find_output_by_id(tool: Any, output_id: str) -> Any:
    for _, output in iter_link_items(safe_call(tool, "GetOutputList") or {}):
        if attrs_for(output).get("OUTS_ID") == output_id:
            return output
    return None


# --------------------------------------------------------------------------- MultiPoly


def fusion_multipoly_add_shape(
    node_name: str,
    points: list[Any],
    closed: bool = True,
    frame: float | None = None,
    paint_mode: str | None = None,
    space: str = "shape",
) -> dict[str, Any]:
    """Add a sub-shape to a MultiPoly (its AddPolygon button) and set its points.

    The MultiPoly's first sub-shape is reused while it is still empty. ``paint_mode``
    says how this sub-shape combines with the ones before it (Merge, Subtract, ...).
    """

    operation = "fusion_multipoly_add_shape"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    if attrs_for(tool).get("TOOLS_RegID") != "MultiPoly":
        return _bad(operation, "NOT_A_MULTIPOLY", f"{node_name} is not a MultiPoly.", "Create one with fusion_create_mask(mask_type='multipoly').")
    normalized, reason = mask_shapes.normalize_points(points, "polygon")
    if reason or not normalized or len(normalized) < 2:
        return _bad(operation, "INVALID_POINTS", reason or "A shape needs at least 2 points.", "Pass points like [{'x': -0.1, 'y': -0.1}, ...].")
    at = None if frame is None else mask_shapes._frame(frame)
    if frame is not None and at is None:
        return _bad(operation, "INVALID_FRAME", "frame must be a finite number.", "Pass a frame number or omit it.")
    name = _tool_name(tool) or node_name
    before = mask_shapes.multipoly_indexes(tool)
    reuse = None
    if before == [1]:
        first = _target_for(comp, tool, name, "MultiPoly")
        if mask_shapes.read_state(first)["empty"]:
            reuse = 1
    try:
        with composition_edit_scope(comp, f"Add shape to {name}"):
            if reuse is None:
                if safe_call(tool, "SetInput", "AddPolygon", 1, current_time_for(comp)) is False:
                    raise RuntimeError("AddPolygon was refused.")
                new = sorted(set(mask_shapes.multipoly_indexes(tool)) - set(before))
                if not new:
                    raise RuntimeError("AddPolygon did not add a sub-shape.")
                index = new[0]
            else:
                index = reuse
            target = mask_shapes.ShapeTarget(
                comp, tool, name, "MultiPoly", "polygon", f"PolyMask{index}.Polyline",
                _find_input(tool, f"PolyMask{index}.Polyline")[1], f"PolyMask{index}.", index,
            )
            converted = _to_shape(target, normalized, space, at)
            if at is None:
                mask_shapes.write_static(target, converted, closed)
            else:
                mask_shapes.write_keys(target, {at: (converted, closed)}, clear_existing=True)
            if paint_mode is not None:
                plan, plan_error = _plan_properties(operation, tool, name, {"paint_mode": paint_mode}, index)
                if plan_error:
                    raise _PlanError(plan_error)
                assert plan is not None
                _apply_plan(tool, plan, current_time_for(comp))
    except _PlanError as exc:
        return exc.response | {"note": "Undo once in Fusion to remove the added sub-shape."}
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="MULTIPOLY_ADD_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the sub-shape.",
            suggested_fix="Undo once in Fusion to remove any partial sub-shape.",
        )
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": name,
        "shape_index": index,
        "reused_empty_first_shape": reuse is not None,
        "shape": mask_shapes._state_summary(mask_shapes.read_state(target)),
        "warnings": [],
        "errors": [],
        "summary": f"{name}: sub-shape {index} set with {len(normalized)} points.",
    }


# --------------------------------------------------------------------------- matte sequences


def fusion_mask_from_matte_sequence(
    path: str | None = None,
    source_node: str | None = None,
    channel: str = "Alpha",
    name: str | None = None,
    invert: bool = False,
    attach_to: str | None = None,
    attach_input: str = "EffectMask",
    replace: bool = False,
) -> dict[str, Any]:
    """Turn a matte (a Loader'd image / sequence, or any image node) into a BitmapMask.

    Give ``path`` (first frame of an image sequence, or a movie) to add a Loader, or
    ``source_node`` for an image already in the comp. ``channel``: Alpha, Luminance,
    Red, Green, Blue, ... This is also the route for external segmentation (SAM etc.).
    """

    operation = "fusion_mask_from_matte_sequence"
    if bool(path) == bool(source_node):
        return _bad(operation, "INVALID_SOURCE", "Pass exactly one of path or source_node.", "Give a matte file path or an image node name.")
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    loader_name = None
    if path:
        from fusion_mcp.tools.comps import fusion_add_loader

        loaded = fusion_add_loader(path, name=f"{name}_Loader" if name else None)
        if not loaded.get("success"):
            return loaded
        loader_name = loaded["node_name"]
        source_node = loader_name
    assert source_node is not None
    created = fusion_create_mask(
        "bitmap",
        name=name,
        image_source=source_node,
        invert=invert if invert else None,
        attach_to=attach_to,
        attach_input=attach_input,
        replace=replace,
    )
    if not created.get("success"):
        if loader_name:
            _, loader = _find_tool(comp, loader_name)
            _rollback(comp, loader)
        return created | {"loader_removed": bool(loader_name)}
    channel_set = fusion_set_mask_properties(created["node_name"], {"channel": channel})
    if not channel_set.get("success"):
        return channel_set | {"created_nodes": [n for n in (loader_name, created["node_name"]) if n],
                              "note": "The BitmapMask was created but its channel was not set."}
    return created | {
        "operation": operation,
        "loader_node": loader_name,
        "source_node": source_node,
        "channel": channel,
        "summary": f"BitmapMask {created['node_name']} reads the {channel} of {source_node}"
        + (f" -> {attach_to}." if attach_to else "."),
    }
