"""Mask shapes: read, write, animate and edit polygon, B-spline and MultiPoly points.

Routes (live-confirmed on Fusion Studio 21.2, render-verified; see FUSION_API_NOTES.md):

- Polygon (``PolylineMask``) and MultiPoly sub-shapes (``PolyMaskN.Polyline``):
  static shape = ``SetInput(id, {"Closed", "Points"})`` with no modifier on the
  input; keyed shape = a ``BezierSpline`` on the input and ``input[frame] = table``.
  ``input[frame]`` also reads the interpolated shape at any frame.
- B-spline (``BSplineMask``): ``SetInput`` returns True but renders nothing, and
  values read back as opaque objects. Writes go through ``LoadSettings`` with a
  ``BSplinePolyline`` table (static value, or the keys of the existing
  ``BezierSpline``); reads come from ``SaveSettings``.

Point coordinates in "shape" space are Fusion's own: X is a fraction of image
width and Y a fraction of image height, relative to the mask's ``Center`` and
scaled by its ``Size``. Handles (``lx, ly, rx, ry``) are offsets from their point.
"image" space is 0..1 with a bottom-left origin, like ``Center``; it is converted
with ``Center`` and ``Size`` at the frame in question and needs zero rotation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    composition_summary,
    current_time_for,
    iter_link_items,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.animation import _set_comp_time
from fusion_mcp.tools.editing import _active_comp, _find_input, _find_tool, _node_not_found, _tool_name
from fusion_mcp.tools.settings import save_settings

SHAPE_TOOL_KINDS = {"PolylineMask": "polygon", "BSplineMask": "bspline", "MultiPoly": "polygon"}
HANDLE_KEYS = ("lx", "ly", "rx", "ry")
_TABLE_META = {"Closed", "Order", "Type", "Knots", "__ctor", "__flags"}
EPSILON = 1e-9


# --------------------------------------------------------------------------- points


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    return float(value)


def normalize_points(points: Any, kind: str) -> tuple[list[dict[str, float]] | None, str | None]:
    """JSON points -> [{x, y, lx, ly, rx, ry}]. Accepts dicts (any key case) or [x, y] pairs."""

    if not isinstance(points, list):
        return None, "points must be a list of {x, y} objects or [x, y] pairs."
    result = []
    for index, raw in enumerate(points):
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            raw = {"x": raw[0], "y": raw[1]}
        if not isinstance(raw, dict):
            return None, f"point {index} must be an object or an [x, y] pair."
        lowered = {str(key).lower(): value for key, value in raw.items()}
        x, y = _number(lowered.get("x")), _number(lowered.get("y"))
        if x is None or y is None:
            return None, f"point {index} needs finite numeric x and y."
        point = {"x": x, "y": y}
        for key in HANDLE_KEYS:
            handle = lowered.get(key, 0.0)
            number = _number(handle)
            if number is None:
                return None, f"point {index} handle {key} must be a finite number."
            if kind == "bspline" and number != 0.0:
                return None, "B-spline points have no handles; pass only x and y."
            point[key] = number
        result.append(point)
    return result, None


def to_fusion_polyline(points: list[dict[str, float]], closed: bool, kind: str) -> dict[str, Any]:
    if kind == "bspline":
        return {
            "__ctor": "BSplinePolyline",
            "Closed": bool(closed),
            "Order": 4,
            "Type": "Tensioned",
            "Points": {i + 1: {"X": p["x"], "Y": p["y"]} for i, p in enumerate(points)},
        }
    return {
        "Closed": bool(closed),
        "Points": {
            i + 1: {"X": p["x"], "Y": p["y"], "LX": p["lx"], "LY": p["ly"], "RX": p["rx"], "RY": p["ry"]}
            for i, p in enumerate(points)
        },
    }


def _index(key: Any) -> int | None:
    try:
        number = float(key)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None


def from_fusion_polyline(value: Any) -> tuple[list[dict[str, float]], bool]:
    """Fusion polyline table (``GetInput`` dict, ``input[frame]`` or settings Value) -> points, closed."""

    if not isinstance(value, dict):
        return [], False
    table = value.get("Points") if isinstance(value.get("Points"), dict) else {
        key: item for key, item in value.items() if str(key) not in _TABLE_META
    }
    ordered = sorted((idx, item) for key, item in table.items() if (idx := _index(key)) is not None and isinstance(item, dict))
    points = []
    for _, item in ordered:
        point = {"x": float(item.get("X", 0.0)), "y": float(item.get("Y", 0.0))}
        for key in HANDLE_KEYS:
            point[key] = float(item.get(key.upper(), 0.0))
        points.append(point)
    return points, bool(value.get("Closed", False))


# --------------------------------------------------------------------------- target and state


@dataclass
class ShapeTarget:
    comp: Any
    tool: Any
    node_name: str
    reg_id: str
    kind: str  # "polygon" or "bspline"
    input_id: str
    input_link: Any
    prefix: str  # "" or "PolyMaskN."
    shape_index: int


def multipoly_indexes(tool: Any) -> list[int]:
    indexes = []
    for key, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
        input_id = str(attrs_for(input_link).get("INPS_ID") or key)
        if input_id.startswith("PolyMask") and input_id.endswith(".Polyline"):
            number = input_id[len("PolyMask") : -len(".Polyline")]
            if number.isdigit():
                indexes.append(int(number))
    return sorted(indexes)


def resolve_shape_target(
    operation: str, node_name: str, shape_index: int | None = None
) -> tuple[ShapeTarget | None, dict[str, Any] | None]:
    comp, error = _active_comp(operation)
    if error:
        return None, error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return None, _node_not_found(operation, node_name, comp)
    reg_id = str(attrs_for(tool).get("TOOLS_RegID") or "")
    kind = SHAPE_TOOL_KINDS.get(reg_id)
    if kind is None:
        return None, failure(
            operation=operation,
            error_code="NOT_A_SHAPE_MASK",
            error_message=f"{node_name} is a {reg_id or 'non-mask'} tool, which has no editable points.",
            likely_cause="Points exist only on Polygon, B-Spline and MultiPoly masks.",
            suggested_fix="Use fusion_set_mask_properties for Ellipse/Rectangle/Triangle masks.",
        )
    if reg_id == "MultiPoly":
        indexes = multipoly_indexes(tool)
        wanted = 1 if shape_index is None else shape_index
        if wanted not in indexes:
            return None, failure(
                operation=operation,
                error_code="SHAPE_INDEX_NOT_FOUND",
                error_message=f"{node_name} has no sub-shape {wanted}.",
                likely_cause="MultiPoly sub-shapes are numbered from 1.",
                suggested_fix="Pick one of the listed shape indexes, or add one with fusion_multipoly_add_shape.",
            ) | {"available_shape_indexes": indexes}
        prefix, input_id = f"PolyMask{wanted}.", f"PolyMask{wanted}.Polyline"
    else:
        if shape_index not in (None, 1):
            return None, failure(
                operation=operation,
                error_code="SHAPE_INDEX_NOT_FOUND",
                error_message=f"{node_name} has a single shape; shape_index must be omitted or 1.",
                likely_cause="shape_index only applies to MultiPoly masks.",
                suggested_fix="Omit shape_index.",
            )
        wanted, prefix, input_id = 1, "", "Polyline"
    found_id, input_link, _ = _find_input(tool, input_id)
    if not found_id or input_link is None:
        return None, failure(
            operation=operation,
            error_code="INPUT_NOT_FOUND",
            error_message=f"{node_name} has no {input_id} input.",
            likely_cause="Unexpected mask tool layout.",
            suggested_fix="Report the Fusion version; the tool may have changed.",
        )
    return ShapeTarget(comp, tool, _tool_name(tool) or node_name, reg_id, kind, input_id, input_link, prefix, wanted), None


def read_state(target: ShapeTarget) -> dict[str, Any]:
    """{kind: static|keyed|linked, empty, points, closed, keys{frame: (points, closed, linear)}, modifier}."""

    saved = save_settings(target.tool) or {"Tools": {}}
    tools = saved.get("Tools") or {}
    entry = ((tools.get(target.node_name) or {}).get("Inputs") or {}).get(target.input_id) or {}
    source_op = entry.get("SourceOp") if isinstance(entry, dict) else None
    if source_op:
        modifier = tools.get(source_op) or {}
        if modifier.get("__ctor") != "BezierSpline":
            return {"kind": "linked", "empty": False, "source_op": source_op, "source_type": modifier.get("__ctor")}
        keys: dict[float, tuple[list[dict[str, float]], bool, bool]] = {}
        for frame_key, key in (modifier.get("KeyFrames") or {}).items():
            frame = _number(_as_float(frame_key))
            if frame is None or not isinstance(key, dict):
                continue
            points, closed = from_fusion_polyline(key.get("Value"))
            linear = bool((key.get("Flags") or {}).get("Linear", False))
            keys[frame] = (points, closed, linear)
        non_empty = {frame: key for frame, key in keys.items() if key[0]}
        return {
            "kind": "keyed",
            "empty": not non_empty,
            "keys": keys,
            "modifier": source_op,
            "point_count": len(next(iter(non_empty.values()))[0]) if non_empty else 0,
        }
    points, closed = from_fusion_polyline(entry.get("Value") if isinstance(entry, dict) else None)
    if not points and target.kind == "polygon":
        live = safe_call(target.tool, "GetInput", target.input_id)
        points, closed = from_fusion_polyline(live)
    return {"kind": "static", "empty": not points, "points": points, "closed": closed, "point_count": len(points)}


def _as_float(key: Any) -> Any:
    try:
        return float(key)
    except (TypeError, ValueError):
        return None


def shape_at(target: ShapeTarget, state: dict[str, Any], frame: float) -> tuple[list[dict[str, float]], bool, str]:
    """Shape at a frame: exact key, Fusion's interpolation (polygon) or a linear estimate (B-spline)."""

    keys = {f: k for f, k in state["keys"].items() if k[0]}
    if not keys:
        return [], False, "empty"
    if frame in keys:
        return keys[frame][0], keys[frame][1], "key"
    if target.kind == "polygon":
        try:
            value = target.input_link[frame]
        except Exception:  # noqa: BLE001 - bridge item access
            value = None
        points, closed = from_fusion_polyline(value)
        if points:
            return points, closed, "interpolated"
    frames = sorted(keys)
    if frame <= frames[0]:
        return keys[frames[0]][0], keys[frames[0]][1], "held_first_key"
    if frame >= frames[-1]:
        return keys[frames[-1]][0], keys[frames[-1]][1], "held_last_key"
    before = max(f for f in frames if f < frame)
    after = min(f for f in frames if f > frame)
    a, b = keys[before], keys[after]
    if len(a[0]) != len(b[0]):
        return a[0], a[1], "held_previous_key_count_mismatch"
    t = (frame - before) / (after - before)
    blended = [{key: pa[key] + (pb[key] - pa[key]) * t for key in pa} for pa, pb in zip(a[0], b[0])]
    return blended, a[1], "estimated_linear"


# --------------------------------------------------------------------------- spaces


def _point_value(value: Any) -> tuple[float, float] | None:
    if isinstance(value, dict):
        x, y = _number(value.get(1, value.get("1"))), _number(value.get(2, value.get("2")))
        if x is not None and y is not None:
            return x, y
    return None


def space_basis(target: ShapeTarget, frame: float) -> tuple[dict[str, float] | None, str | None]:
    """Center and Size used to convert between shape and image space at a frame."""

    tool, prefix = target.tool, target.prefix
    center = _point_value(safe_call(tool, "GetInput", f"{prefix}Center", frame)) or (0.5, 0.5)
    size = _number(safe_call(tool, "GetInput", f"{prefix}Size", frame))
    size = 1.0 if size is None else size
    rotations = [f"{prefix}Angle"] if prefix else ["ZRotation", "XRotation", "YRotation"]
    for input_id in rotations:
        value = _number(safe_call(tool, "GetInput", input_id, frame))
        if value not in (None, 0.0):
            return None, f"{input_id} is {value}; image-space points need an unrotated shape."
    if abs(size) < EPSILON:
        return None, "Size is 0; image-space points cannot be converted."
    return {"cx": center[0], "cy": center[1], "size": size}, None


def to_image_space(points: list[dict[str, float]], basis: dict[str, float]) -> list[dict[str, float]]:
    s = basis["size"]
    return [
        {"x": basis["cx"] + p["x"] * s, "y": basis["cy"] + p["y"] * s, **{k: p[k] * s for k in HANDLE_KEYS}}
        for p in points
    ]


def to_shape_space(points: list[dict[str, float]], basis: dict[str, float]) -> list[dict[str, float]]:
    s = basis["size"]
    return [
        {"x": (p["x"] - basis["cx"]) / s, "y": (p["y"] - basis["cy"]) / s, **{k: p[k] / s for k in HANDLE_KEYS}}
        for p in points
    ]


def _rounded(points: list[dict[str, float]], kind: str) -> list[dict[str, float]]:
    keys = ("x", "y") if kind == "bspline" else ("x", "y", *HANDLE_KEYS)
    return [{key: round(p[key], 12) for key in keys} for p in points]


# --------------------------------------------------------------------------- writes (no undo scope)


def _disconnect(target: ShapeTarget) -> None:
    if safe_call(target.input_link, "GetConnectedOutput") is not None:
        safe_call(target.input_link, "ConnectTo")


def write_static(target: ShapeTarget, points: list[dict[str, float]], closed: bool) -> None:
    """Make the shape static and set it. Caller holds the undo scope and has checked replace."""

    _disconnect(target)
    if target.kind == "bspline":
        saved = save_settings(target.tool)
        if saved is None:
            raise RuntimeError("SaveSettings failed on the B-spline mask.")
        inputs = saved["Tools"][target.node_name].setdefault("Inputs", {})
        inputs[target.input_id] = {"__ctor": "Input", "Value": to_fusion_polyline(points, closed, "bspline")}
        if safe_call(target.tool, "LoadSettings", saved) is False:
            raise RuntimeError("LoadSettings rejected the B-spline shape.")
        return
    if safe_call(target.tool, "SetInput", target.input_id, to_fusion_polyline(points, closed, "polygon")) is False:
        raise RuntimeError(f"SetInput({target.input_id}) returned False.")


def _ensure_modifier(target: ShapeTarget, first_frame: float) -> None:
    """Add the BezierSpline that animates the shape; Fusion seeds a key at the current time."""

    if safe_call(target.input_link, "GetConnectedOutput") is not None:
        return
    previous = current_time_for(target.comp)
    _set_comp_time(target.comp, first_frame)
    try:
        result = safe_call(target.tool, "AddModifier", target.input_id, "BezierSpline")
    finally:
        if previous is not None and previous != first_frame:
            _set_comp_time(target.comp, previous)
    if result is False or safe_call(target.input_link, "GetConnectedOutput") is None:
        raise RuntimeError("AddModifier(BezierSpline) did not animate the shape.")


def write_keys(
    target: ShapeTarget,
    keys: dict[float, tuple[list[dict[str, float]], bool]],
    clear_existing: bool,
) -> None:
    """Write shape keys (frame -> points, closed). Caller holds the undo scope and has checked rules."""

    if clear_existing:
        _disconnect(target)
    first = min(keys)
    _ensure_modifier(target, first)
    if target.kind == "polygon":
        for frame in sorted(keys):
            points, closed = keys[frame]
            target.input_link[frame] = to_fusion_polyline(points, closed, "polygon")
        if clear_existing:
            _drop_keys_except(target, set(keys))
        return

    saved = save_settings(target.tool)
    if saved is None:
        raise RuntimeError("SaveSettings failed on the B-spline mask.")
    entry = saved["Tools"][target.node_name]["Inputs"][target.input_id]
    modifier = saved["Tools"][entry["SourceOp"]]
    existing = {} if clear_existing else {
        float(frame): dict(key) for frame, key in (modifier.get("KeyFrames") or {}).items() if _as_float(frame) is not None
    }
    for frame, (points, closed) in keys.items():
        existing[float(frame)] = {"Flags": {"Linear": True, "LockedY": True}, "Value": to_fusion_polyline(points, closed, "bspline")}
    # Shape keys are indexed 0..n-1 in time order; Fusion blends neighbouring shapes by that
    # index. Drop old handles so Fusion recomputes them for the new indexes.
    renumbered = {}
    for ordinal, frame in enumerate(sorted(existing)):
        key = {k: v for k, v in existing[frame].items() if k not in ("RH", "LH", 1, "1")}
        key[1] = float(ordinal)
        renumbered[frame] = key
    modifier["KeyFrames"] = renumbered
    if safe_call(target.tool, "LoadSettings", saved) is False:
        raise RuntimeError("LoadSettings rejected the B-spline keys.")


def _drop_keys_except(target: ShapeTarget, frames: set[float]) -> None:
    """Remove the seed key AddModifier left at a frame we did not ask for (polygon only)."""

    connected = safe_call(target.input_link, "GetConnectedOutput")
    modifier = safe_call(connected, "GetTool") if connected else None
    state = read_state(target)
    for frame in list(state.get("keys", {})):
        if frame not in frames and modifier is not None:
            safe_call(modifier, "DeleteKeyFrames", frame)


# --------------------------------------------------------------------------- shared validation


def _invalid(operation: str, code: str, message: str, fix: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code=code,
        error_message=message,
        likely_cause="The request does not match the mask's current shape or the shape rules.",
        suggested_fix=fix,
    )


def _check_space(operation: str, space: str) -> dict[str, Any] | None:
    if space not in ("shape", "image"):
        return _invalid(operation, "INVALID_SPACE", f"space must be 'shape' or 'image', not {space!r}.", "Use 'shape' (Fusion's own) or 'image' (0..1).")
    return None


def _points_in(
    operation: str, target: ShapeTarget, points: Any, space: str, frame: float
) -> tuple[list[dict[str, float]] | None, dict[str, Any] | None]:
    normalized, reason = normalize_points(points, target.kind)
    if reason:
        return None, _invalid(operation, "INVALID_POINTS", reason, "Pass points like [{'x': -0.1, 'y': -0.1}, ...].")
    assert normalized is not None
    if len(normalized) < 2:
        return None, _invalid(operation, "INVALID_POINTS", "A shape needs at least 2 points (3 for a closed fill).", "Add more points.")
    if space == "image":
        basis, reason = space_basis(target, frame)
        if reason:
            return None, _invalid(operation, "IMAGE_SPACE_UNSUPPORTED", reason, "Use space='shape', or zero the rotation first.")
        assert basis is not None
        normalized = to_shape_space(normalized, basis)
    return normalized, None


def _frame(value: Any) -> float | None:
    number = _number(value)
    return None if number is None else float(number)


def _shape_response(operation: str, target: ShapeTarget, summary: str, **extra: Any) -> dict[str, Any]:
    state = read_state(target)
    body = {
        "success": True,
        "operation": operation,
        "composition": composition_summary(target.comp),
        "node_name": target.node_name,
        "tool_type": target.reg_id,
        "shape_index": target.shape_index,
        "shape_input": target.input_id,
        "confirmed_state": _state_summary(state),
        "warnings": [],
        "errors": [],
        "summary": summary,
    }
    body.update(extra)
    return body


def _state_summary(state: dict[str, Any]) -> dict[str, Any]:
    if state["kind"] == "keyed":
        return {
            "kind": "keyed",
            "empty": state["empty"],
            "keyframes": sorted(f for f, k in state["keys"].items() if k[0]),
            "point_count": state["point_count"],
        }
    if state["kind"] == "static":
        return {"kind": "static", "empty": state["empty"], "point_count": state["point_count"]}
    return {"kind": "linked", "source_op": state.get("source_op"), "source_type": state.get("source_type")}


def _replace_needed(operation: str, message: str, state: dict[str, Any]) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="SHAPE_REPLACE_REQUIRED",
        error_message=message,
        likely_cause="The write would discard an existing shape, key or link.",
        suggested_fix="Pass replace=true if discarding it is intended.",
    ) | {"previous_state": _state_summary(state)}


def _write_failed(operation: str, exc: Exception, state: dict[str, Any]) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="MASK_SHAPE_WRITE_FAILED",
        error_message=f"{type(exc).__name__}: {exc}",
        likely_cause="Fusion rejected the shape write.",
        suggested_fix="Check the mask in Fusion; the edit was undone as one step if anything changed.",
    ) | {"previous_state": _state_summary(state)}


def _out_points(target: ShapeTarget, points: list[dict[str, float]], space: str, frame: float) -> tuple[list[dict[str, float]], str | None]:
    if space == "image":
        basis, reason = space_basis(target, frame)
        if reason:
            return _rounded(points, target.kind), reason
        assert basis is not None
        points = to_image_space(points, basis)
    return _rounded(points, target.kind), None


# --------------------------------------------------------------------------- tools


def fusion_get_mask_shape(
    node_name: str,
    frame: float | None = None,
    shape_index: int | None = None,
    space: str = "shape",
    include_keys: bool = False,
) -> dict[str, Any]:
    operation = "fusion_get_mask_shape"
    error = _check_space(operation, space)
    if error:
        return error
    target, error = resolve_shape_target(operation, node_name, shape_index)
    if error:
        parametric = _parametric_shape(operation, node_name) if error.get("error_code") == "NOT_A_SHAPE_MASK" else None
        return parametric or error
    assert target is not None
    at = _frame(frame) if frame is not None else _frame(current_time_for(target.comp)) or 0.0
    if at is None:
        return _invalid(operation, "INVALID_FRAME", "frame must be a finite number.", "Pass a frame number.")
    state = read_state(target)
    warnings: list[str] = []
    response: dict[str, Any] = {
        "success": True,
        "operation": operation,
        "node_name": target.node_name,
        "tool_type": target.reg_id,
        "shape_kind": target.kind,
        "shape_index": target.shape_index,
        "space": space,
        "state": _state_summary(state),
        "warnings": warnings,
        "errors": [],
    }
    if state["kind"] == "linked":
        response["summary"] = f"{target.node_name}'s shape is linked to {state.get('source_op')}; no points to read."
        return response
    if state["kind"] == "static":
        points, closed, how = state["points"], state["closed"], "static"
    else:
        points, closed, how = shape_at(target, state, at)
    out, reason = _out_points(target, points, space, at)
    if reason:
        warnings.append(f"Returned shape-space points: {reason}")
        response["space"] = "shape"
    response.update({"frame": at, "closed": closed, "point_count": len(out), "points": out, "evaluation": how})
    if how == "estimated_linear":
        warnings.append("B-spline values between keys are a linear estimate: Fusion does not return B-spline shapes to scripts.")
    if include_keys and state["kind"] == "keyed":
        response["keys"] = [
            {"frame": f, "closed": k[1], "points": _out_points(target, k[0], space, f)[0]}
            for f, k in sorted(state["keys"].items())
            if k[0]
        ]
    response["summary"] = f"Read {len(out)} point(s) of {target.node_name} at frame {at:g} ({how})."
    return response


def _parametric_shape(operation: str, node_name: str) -> dict[str, Any] | None:
    """Ellipse / Rectangle / Triangle: report their parameters instead of points."""

    comp, error = _active_comp(operation)
    if error or comp is None:
        return None
    _, tool = _find_tool(comp, node_name)
    reg_id = attrs_for(tool).get("TOOLS_RegID") if tool else None
    fields = {
        "EllipseMask": ("Center", "Width", "Height", "Angle"),
        "RectangleMask": ("Center", "Width", "Height", "Angle", "CornerRadius"),
        "TriangleMask": ("Point1", "Point2", "Point3"),
    }.get(str(reg_id))
    if not fields:
        return None
    at = current_time_for(comp)
    values = {field: plain_value(safe_call(tool, "GetInput", field, at)) for field in fields}
    return {
        "success": True,
        "operation": operation,
        "node_name": _tool_name(tool),
        "tool_type": reg_id,
        "shape_kind": "parametric",
        "parameters": values,
        "notes": "Ellipse Height is width-relative (aspect-corrected); Rectangle Height is height-relative.",
        "warnings": [],
        "errors": [],
        "summary": f"{node_name} is a parametric {reg_id}; returned its parameters.",
    }


def fusion_set_mask_shape(
    node_name: str,
    points: list[Any],
    closed: bool = True,
    frame: float | None = None,
    replace: bool = False,
    shape_index: int | None = None,
    space: str = "shape",
) -> dict[str, Any]:
    operation = "fusion_set_mask_shape"
    error = _check_space(operation, space)
    if error:
        return error
    target, error = resolve_shape_target(operation, node_name, shape_index)
    if error:
        return error
    assert target is not None
    at = _frame(frame) if frame is not None else None
    if frame is not None and at is None:
        return _invalid(operation, "INVALID_FRAME", "frame must be a finite number.", "Pass a frame number or omit it.")
    convert_at = at if at is not None else (_frame(current_time_for(target.comp)) or 0.0)
    normalized, error = _points_in(operation, target, points, space, convert_at)
    if error:
        return error
    assert normalized is not None
    state = read_state(target)

    if state["kind"] == "linked" and not replace:
        return _replace_needed(operation, f"The shape is linked to {state.get('source_op')}.", state)
    if at is None:
        if state["kind"] == "keyed" and not state["empty"] and not replace:
            return _replace_needed(
                operation, "The shape is animated; writing a static shape would delete its keys. Pass frame to key it.", state
            )
        if state["kind"] == "static" and not state["empty"] and not replace:
            return _replace_needed(operation, "The mask already has a shape.", state)
    else:
        if state["kind"] == "static" and not state["empty"] and not replace:
            return _replace_needed(operation, "The mask has a static shape; keying it discards that shape.", state)
        if state["kind"] == "keyed" and not state["empty"]:
            others = {f: k for f, k in state["keys"].items() if k[0] and f != at}
            if at in state["keys"] and state["keys"][at][0] and not replace:
                return failure(
                    operation=operation,
                    error_code="KEYFRAME_EXISTS",
                    error_message=f"A shape key already exists at frame {at:g}.",
                    likely_cause="Replacing a key is not implicit.",
                    suggested_fix="Pass replace=true to overwrite it.",
                ) | {"previous_state": _state_summary(state)}
            counts = {len(k[0]) for k in others.values()}
            if counts and counts != {len(normalized)}:
                return _point_count_mismatch(operation, len(normalized), sorted(counts), state)

    fresh = state["empty"] or state["kind"] != "keyed"
    try:
        with composition_edit_scope(target.comp, f"Set shape of {target.node_name}"):
            if at is None:
                write_static(target, normalized, closed)
            else:
                write_keys(target, {at: (normalized, closed)}, clear_existing=fresh)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        return _write_failed(operation, exc, state)
    where = "static" if at is None else f"key at frame {at:g}"
    response = _shape_response(
        operation,
        target,
        f"Set {len(normalized)}-point {where} shape on {target.node_name}.",
        previous_state=_state_summary(state),
    )
    _verify_written(response, target, {at: normalized} if at is not None else {None: normalized})
    return response


def _point_count_mismatch(operation: str, requested: int, existing: list[int], state: dict[str, Any]) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="POINT_COUNT_MISMATCH",
        error_message=f"The new shape has {requested} points; the other keys have {existing}.",
        likely_cause="Fusion interpolates shapes point by point, so every key needs the same number of points.",
        suggested_fix="Match the point count, use fusion_edit_mask_points insert/delete (applies to all keys), "
        "or fusion_animate_mask with clear_existing=true and replace=true.",
    ) | {"previous_state": _state_summary(state)}


def _verify_written(response: dict[str, Any], target: ShapeTarget, expected: dict[float | None, list[dict[str, float]]]) -> None:
    """Read the shape back and report the largest coordinate error (point error must be < 1e-6)."""

    state = read_state(target)
    worst = 0.0
    for frame, points in expected.items():
        if frame is None:
            got = state.get("points", []) if state["kind"] == "static" else []
        else:
            got = state.get("keys", {}).get(frame, ([], False, False))[0]
        if len(got) != len(points):
            response["success"] = False
            response["errors"].append(f"Read-back at {frame if frame is not None else 'static'} has {len(got)} points, expected {len(points)}.")
            continue
        keys = ("x", "y") if target.kind == "bspline" else ("x", "y", *HANDLE_KEYS)
        for want, have in zip(points, got):
            worst = max(worst, *(abs(want[k] - have[k]) for k in keys))
    response["max_point_error"] = worst
    if worst >= 1e-6:
        response["success"] = False
        response["errors"].append(f"Read-back differs from the request by {worst:g}.")


def fusion_animate_mask(
    node_name: str,
    keys: list[dict[str, Any]],
    closed: bool = True,
    replace: bool = False,
    clear_existing: bool = False,
    shape_index: int | None = None,
    space: str = "shape",
) -> dict[str, Any]:
    """Write several shape keys in one undo step. Every key needs the same point count."""

    operation = "fusion_animate_mask"
    error = _check_space(operation, space)
    if error:
        return error
    target, error = resolve_shape_target(operation, node_name, shape_index)
    if error:
        return error
    assert target is not None
    if not isinstance(keys, list) or not keys:
        return _invalid(operation, "INVALID_KEYS", "keys must be a non-empty list of {frame, points}.", "Pass keys=[{'frame': 0, 'points': [...]}, ...].")
    parsed: dict[float, tuple[list[dict[str, float]], bool]] = {}
    for index, key in enumerate(keys):
        if not isinstance(key, dict):
            return _invalid(operation, "INVALID_KEYS", f"key {index} must be an object.", "Pass {'frame': f, 'points': [...]}.")
        frame = _frame(key.get("frame"))
        if frame is None:
            return _invalid(operation, "INVALID_KEYS", f"key {index} needs a finite frame.", "Add 'frame' to every key.")
        if frame in parsed:
            return _invalid(operation, "INVALID_KEYS", f"frame {frame:g} appears twice.", "Give each key its own frame.")
        points, error = _points_in(operation, target, key.get("points"), space, frame)
        if error:
            return error | {"key_index": index}
        assert points is not None
        parsed[frame] = (points, bool(key.get("closed", closed)))
    counts = {len(points) for points, _ in parsed.values()}
    if len(counts) != 1:
        return _invalid(
            operation,
            "POINT_COUNT_MISMATCH",
            f"The keys have different point counts: {sorted(counts)}.",
            "Fusion interpolates point by point; give every key the same number of points.",
        )

    state = read_state(target)
    if clear_existing and not replace and not state["empty"]:
        return _replace_needed(operation, "clear_existing deletes the current shape and keys.", state)
    if state["kind"] == "linked" and not replace:
        return _replace_needed(operation, f"The shape is linked to {state.get('source_op')}.", state)
    if state["kind"] == "static" and not state["empty"] and not replace:
        return _replace_needed(operation, "The mask has a static shape; animating it discards that shape.", state)
    fresh = clear_existing or state["empty"] or state["kind"] != "keyed"
    if not fresh:
        existing = {f for f, k in state["keys"].items() if k[0]}
        overlap = sorted(existing & set(parsed))
        if overlap and not replace:
            return failure(
                operation=operation,
                error_code="KEYFRAME_EXISTS",
                error_message=f"Shape keys already exist at frames {overlap}.",
                likely_cause="Replacing keys is not implicit.",
                suggested_fix="Pass replace=true to overwrite them.",
            ) | {"previous_state": _state_summary(state)}
        remaining = {len(state["keys"][f][0]) for f in existing - set(parsed)}
        if remaining and remaining != counts:
            return _point_count_mismatch(operation, next(iter(counts)), sorted(remaining), state)

    try:
        with composition_edit_scope(target.comp, f"Animate shape of {target.node_name}"):
            write_keys(target, parsed, clear_existing=fresh)
    except Exception as exc:  # noqa: BLE001
        return _write_failed(operation, exc, state)
    response = _shape_response(
        operation,
        target,
        f"Wrote {len(parsed)} shape key(s) on {target.node_name}.",
        previous_state=_state_summary(state),
        interpolation="linear between keys (Fusion's default for shape keys)",
    )
    _verify_written(response, target, {frame: points for frame, (points, _) in parsed.items()})
    return response


def _apply_ops(
    points: list[dict[str, float]], ops: list[dict[str, Any]], kind: str, closed: bool
) -> tuple[list[dict[str, float]] | None, list[tuple[str, int]], str | None]:
    """Apply edit ops in order. Returns new points, structural changes [(insert|delete, index)], error."""

    result = [dict(p) for p in points]
    structural: list[tuple[str, int]] = []
    for number, op in enumerate(ops):
        if not isinstance(op, dict):
            return None, [], f"op {number} must be an object."
        name = op.get("op")
        index = op.get("index")
        if not isinstance(index, int) or isinstance(index, bool):
            return None, [], f"op {number} needs an integer index (0-based)."
        limit = len(result) + (1 if name == "insert" else 0)
        if not 0 <= index < limit:
            return None, [], f"op {number}: index {index} is out of range (shape has {len(result)} points)."
        if name == "move":
            point = result[index]
            if "x" in op or "y" in op:
                x, y = _number(op.get("x", point["x"])), _number(op.get("y", point["y"]))
                if x is None or y is None:
                    return None, [], f"op {number}: x and y must be finite numbers."
                point["x"], point["y"] = x, y
            dx, dy = _number(op.get("dx", 0.0)), _number(op.get("dy", 0.0))
            if dx is None or dy is None:
                return None, [], f"op {number}: dx and dy must be finite numbers."
            point["x"] += dx
            point["y"] += dy
        elif name == "insert":
            normalized, reason = normalize_points([{k: v for k, v in op.items() if k not in ("op", "index")}], kind)
            if reason:
                return None, [], f"op {number}: {reason}"
            assert normalized is not None
            result.insert(index, normalized[0])
            structural.append(("insert", index))
        elif name == "delete":
            if len(result) <= 2:
                return None, [], f"op {number}: a shape keeps at least 2 points."
            del result[index]
            structural.append(("delete", index))
        elif name == "set_handles":
            if kind == "bspline":
                return None, [], "B-spline points have no handles."
            for key in HANDLE_KEYS:
                if key in op:
                    value = _number(op[key])
                    if value is None:
                        return None, [], f"op {number}: {key} must be a finite number."
                    result[index][key] = value
        else:
            return None, [], f"op {number}: unknown op {name!r}; use move, insert, delete or set_handles."
    return result, structural, None


def _apply_structure(points: list[dict[str, float]], structural: list[tuple[str, int]], closed: bool) -> list[dict[str, float]]:
    """Mirror inserts/deletes on another key: an inserted point sits midway between its neighbours."""

    result = [dict(p) for p in points]
    for change, index in structural:
        if change == "delete":
            del result[index]
            continue
        if not result:
            result.insert(index, {"x": 0.0, "y": 0.0, "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0})
            continue
        before = result[index - 1] if index > 0 else (result[-1] if closed else result[0])
        after = result[index] if index < len(result) else (result[0] if closed else result[-1])
        result.insert(index, {"x": (before["x"] + after["x"]) / 2, "y": (before["y"] + after["y"]) / 2,
                              "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0})
    return result


def fusion_edit_mask_points(
    node_name: str,
    ops: list[dict[str, Any]],
    frame: float | None = None,
    shape_index: int | None = None,
    space: str = "shape",
) -> dict[str, Any]:
    """Edit points: move / insert / delete / set_handles, 0-based indexes, applied in order.

    Static shapes are edited in place. On an animated shape ``frame`` is required:
    the shape at that frame (key or interpolated) is edited and written as a key;
    insert and delete are applied to every key so the point count stays constant.
    """

    operation = "fusion_edit_mask_points"
    error = _check_space(operation, space)
    if error:
        return error
    target, error = resolve_shape_target(operation, node_name, shape_index)
    if error:
        return error
    assert target is not None
    if not isinstance(ops, list) or not ops:
        return _invalid(operation, "INVALID_OPS", "ops must be a non-empty list.", "Pass ops=[{'op': 'move', 'index': 0, 'dx': 0.01}].")
    at = _frame(frame) if frame is not None else None
    if frame is not None and at is None:
        return _invalid(operation, "INVALID_FRAME", "frame must be a finite number.", "Pass a frame number.")
    state = read_state(target)
    if state["kind"] == "linked":
        return _replace_needed(operation, f"The shape is linked to {state.get('source_op')}; it has no own points.", state)
    animated = state["kind"] == "keyed" and not state["empty"]
    if animated and at is None:
        return _invalid(operation, "FRAME_REQUIRED", "The shape is animated; say which frame to edit.", "Pass frame.")
    convert_at = at if at is not None else (_frame(current_time_for(target.comp)) or 0.0)
    if animated:
        assert at is not None
        base, closed, how = shape_at(target, state, at)
    else:
        base, closed, how = state.get("points", []), state.get("closed", True), "static"
    if not base and not any(op.get("op") == "insert" for op in ops if isinstance(op, dict)):
        return _invalid(operation, "SHAPE_EMPTY", "The shape has no points to edit.", "Set a shape first with fusion_set_mask_shape.")
    basis = None
    if space == "image":
        basis, reason = space_basis(target, convert_at)
        if reason:
            return _invalid(operation, "IMAGE_SPACE_UNSUPPORTED", reason, "Use space='shape', or zero the rotation first.")
        assert basis is not None
        base = to_image_space(base, basis)
    edited, structural, reason = _apply_ops(base, ops, target.kind, closed)
    if reason:
        return _invalid(operation, "INVALID_OPS", reason, "Fix the op and retry; nothing was changed.")
    assert edited is not None
    if basis is not None:
        edited = to_shape_space(edited, basis)

    writes: dict[float, tuple[list[dict[str, float]], bool]] = {}
    try:
        with composition_edit_scope(target.comp, f"Edit points of {target.node_name}"):
            if not animated:
                write_static(target, edited, closed if base else True)
            else:
                assert at is not None
                writes[at] = (edited, closed)
                if structural:
                    for key_frame, (points, key_closed, _) in state["keys"].items():
                        if points and key_frame != at:
                            writes[key_frame] = (_apply_structure(points, structural, key_closed), key_closed)
                write_keys(target, writes, clear_existing=False)
    except Exception as exc:  # noqa: BLE001
        return _write_failed(operation, exc, state)
    response = _shape_response(
        operation,
        target,
        f"Applied {len(ops)} op(s) to {target.node_name}" + (f" at frame {at:g}." if animated else "."),
        previous_state=_state_summary(state),
        edited_from=how,
        applied_to_all_keys=bool(animated and structural),
    )
    _verify_written(response, target, {f: p for f, (p, _) in writes.items()} if animated else {None: edited})
    if animated and structural:
        response["warnings"].append("Inserted points on other keys sit midway between their neighbours; adjust them per key if needed.")
    return response
