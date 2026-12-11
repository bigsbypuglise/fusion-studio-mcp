"""Tracker and Planar Tracker tools (v0.3 Phase 3).

Live behaviour these tools rely on (Fusion Studio 21.2; FUSION_API_NOTES.md,
"Confirmed Fusion 21.2 Behavior (v0.3 Phase 3)"):

- A Tracker made by ``comp.Paste`` of a settings table whose ``Trackers`` slots carry
  ``IsAI = False`` has classic pattern slots only, no IntelliTrack slot. It tracks the
  synthetic square to 0.01 px forwards and backwards, and linking an input to its
  outputs does not freeze Fusion (the freeze is tied to the IntelliTrack slot). The
  pasted Tracker's image input must be connected after the paste.
- ``AddPointTracker`` (not viewed) adds a pattern slot; ``LoadSettings`` cannot add one.
- ``LoadSettings`` rewrites an existing ``TrackedCenterN`` path exactly. A slot with no
  path yet needs a whole new Tracker pasted with the path (``fusion_tracker_create``).
- Planar Tracker: ``TrackerType = "Point"``; region ``Pattern.Polygon`` relative to
  ``Pattern.Center``. Track data is a ``<name>Track`` BezierSpline of Matrix keys whose
  ``ToRef`` is a 4x4 column-major matrix in normalised image coordinates (0..1, origin
  bottom-left) mapping a point at that frame to the reference frame.
- A Planar Tracker needs its input image to cover the frame and stay put (a stationary
  full-frame domain of definition): a texture moved by a Transform, or the
  CornerPositioner output on its own, tracked as near-zero motion.

Every write runs inside one ``composition_edit_scope``; failed creates are rolled back.
"""

from __future__ import annotations

import math
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    composition_summary,
    flow_view_for,
    iter_link_items,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import add_tool_detached, composition_edit_scope
from fusion_mcp.tools.animation import _set_comp_time
from fusion_mcp.tools.buttons import fusion_press_button
from fusion_mcp.tools.connections import _find_output
from fusion_mcp.tools.editing import _active_comp, _find_tool, _node_not_found, _tool_name
from fusion_mcp.tools.links import fusion_link_input
from fusion_mcp.tools.masks import _exact_input, _input_driven
from fusion_mcp.tools.settings import save_settings, to_fusion_table

TRACKER = "Tracker"
PLANAR = "Dimension.PlanarTracker"

OPERATIONS = {"none": 0, "match_move": 1, "corner_positioning": 2, "perspective_positioning": 3}
MERGE_MODES = {"bg_only": 0, "fg_only": 1, "fg_over_bg": 2, "bg_over_fg": 3}
ADAPTIVE_MODES = {"none": 0, "every_frame": 1, "best_match": 2}
MAPPING_TYPES = {"bilinear": 0, "perspective": 1}
REFERENCE_MODES = {"select_time": 0, "start": 1, "start_and_end": 2, "end": 3, "custom": 4}
CORNERS = {"top_left": "TopLeft", "top_right": "TopRight", "bottom_left": "BottomLeft", "bottom_right": "BottomRight"}

TRACK_DIRECTIONS = {"forward": "TrackForward", "reverse": "TrackReverse", "bidirectional": "TrackBidirectional"}
PLANAR_DIRECTIONS = {
    "to_end": "TrackToEnd",
    "to_start": "TrackToStart",
    "bidirectional": "TrackBidirectional",
    "next": "TrackToNext",
    "previous": "TrackToPrevious",
}
PLANAR_MODES = {"track": "Track", "steady": "Steady", "corner_pin": "CornerPin"}
MOTION_TYPES = {
    "translation": "Translation",
    "euclidean": "Euclidean",
    "similarity": "Similarity",
    "affine": "Affine",
    "perspective": "Perspective",
}

# Friendly output name -> Tracker output id; per-point outputs take the point number.
TRACKER_OUTPUTS = {
    "steady_position": "SteadyPosition",
    "unsteady_position": "UnsteadyPosition",
    "steady_angle": "SteadyAngle",
    "steady_size": "SteadySize",
    "steady_axis": "SteadyAxis",
    "position": "Position",
    "perspective_position": "PerspectivePosition",
}
PER_POINT_OUTPUTS = {"position", "perspective_position", "steady_position", "unsteady_position"}

# Tools that move or reshape the image's domain of definition (see module docstring).
DOD_MOVERS = {
    "Transform", "CornerPositioner", "PerspectivePositioner", "DVE", "Letterbox", "Resize", "Scale", "Crop",
    "Dimension.PlanarTransform",
}

MAX_SAMPLES = 5000
SLOT_KEYS = {
    "pattern_width": "PatternWidth",
    "pattern_height": "PatternHeight",
    "search_width": "SearchWidth",
    "search_height": "SearchHeight",
}


# --------------------------------------------------------------------------- helpers


def _bad(operation: str, code: str, message: str, fix: str, cause: str = "The request is not valid for this tracker.") -> dict[str, Any]:
    return failure(operation=operation, error_code=code, error_message=message, likely_cause=cause, suggested_fix=fix)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _xy(value: Any) -> tuple[float, float] | None:
    """{x, y} / [x, y] / {1: x, 2: y} -> (x, y)."""

    if isinstance(value, dict):
        x = value.get("x", value.get("X", value.get(1, value.get("1"))))
        y = value.get("y", value.get("Y", value.get(2, value.get("2"))))
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        x, y = value[0], value[1]
    else:
        return None
    x, y = _number(x), _number(y)
    return (x, y) if x is not None and y is not None else None


def _frame_size(comp: Any) -> tuple[int, int]:
    summary = composition_summary(comp)
    width, height = _number(summary.get("width")), _number(summary.get("height"))
    return (int(width) if width else 1920, int(height) if height else 1080)


def _comp_range(comp: Any) -> tuple[float, float]:
    attrs = attrs_for(comp)
    start = _number(attrs.get("COMPN_RenderStart"))
    end = _number(attrs.get("COMPN_RenderEnd"))
    return (start if start is not None else 0.0, end if end is not None else 0.0)


def _current_time(comp: Any, fallback: float) -> float:
    value = _number(attrs_for(comp).get("COMPN_CurrentTime"))
    return value if value is not None else fallback


def _typed_tool(operation: str, comp: Any, node_name: str, reg_id: str) -> tuple[Any, dict[str, Any] | None]:
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return None, _node_not_found(operation, node_name, comp)
    actual = attrs_for(tool).get("TOOLS_RegID")
    if actual != reg_id:
        kind = "Tracker" if reg_id == TRACKER else "Planar Tracker"
        return None, _bad(operation, "WRONG_TOOL_TYPE", f"{node_name} is a {actual} tool, not a {kind}.", f"Pass a {kind} node.")
    return tool, None


def _unique_name(comp: Any, base: str) -> str:
    index = 1
    while _find_tool(comp, f"{base}{index}")[1] is not None:
        index += 1
    return f"{base}{index}"


def _valid_new_name(comp: Any, name: Any) -> bool:
    return isinstance(name, str) and bool(name.strip()) and _find_tool(comp, name)[1] is None


def _place(comp: Any, tool: Any, x: float | None, y: float | None) -> None:
    if x is None or y is None:
        return
    flow = flow_view_for(comp)
    if flow is not None:
        safe_call(flow, "SetPos", tool, float(x), float(y))


def _main_output(tool: Any) -> Any:
    output_id, output_link, _ = _find_output(tool, "Output")
    return output_link if output_id else None


def _input(tool: Any, input_id: str) -> Any:
    return _exact_input(tool, input_id)[1]


def _tool_names(comp: Any) -> set[str]:
    tools = safe_call(comp, "GetToolList", False) or {}
    if not isinstance(tools, dict):
        return set()
    return {name for name in (_tool_name(tool) for tool in tools.values()) if name}


def _delete_new(comp: Any, before: set[str]) -> None:
    for name in _tool_names(comp) - before:
        _, tool = _find_tool(comp, name)
        if tool is not None:
            safe_call(tool, "Delete")


def _numbered_inputs(tool: Any, prefix: str) -> list[int]:
    numbers = []
    for key, input_link in iter_link_items(safe_call(tool, "GetInputList") or {}):
        input_id = str(attrs_for(input_link).get("INPS_ID") or key)
        suffix = input_id[len(prefix):]
        if input_id.startswith(prefix) and suffix.isdigit():
            numbers.append(int(suffix))
    return sorted(numbers)


def _slot_numbers(tool: Any) -> list[int]:
    """Pattern points 1..N, from the PatternCenterN inputs."""

    return _numbered_inputs(tool, "PatternCenter")


def _intellitrack_slots(tool: Any) -> list[int]:
    return _numbered_inputs(tool, "IntelliTrack")


def _slot_settings(point: Any, index: int, default_frame: float) -> tuple[dict[str, Any] | None, str | None]:
    """Validate one point request -> normalised slot description."""

    if not isinstance(point, dict):
        return None, f"points[{index}] must be an object like {{'x': 0.3, 'y': 0.4}}."
    center = _xy(point)
    if center is None:
        return None, f"points[{index}] needs numeric x and y (0..1 image coordinates)."
    slot: dict[str, Any] = {"x": center[0], "y": center[1]}
    for key in SLOT_KEYS:
        if point.get(key) is not None:
            size = _number(point[key])
            if size is None or not 0 < size <= 1:
                return None, f"points[{index}].{key} must be in (0, 1]."
            slot[key] = size
    frame = _number(point.get("pattern_frame", default_frame))
    if frame is None:
        return None, f"points[{index}].pattern_frame must be a number."
    slot["pattern_frame"] = frame
    slot["name"] = str(point.get("name") or f"Pattern {index + 1}")
    if point.get("path") is not None:
        samples, reason = _path_samples(point["path"])
        if reason:
            return None, f"points[{index}].path: {reason}"
        slot["path"] = samples
    return slot, None


def _path_samples(samples: Any) -> tuple[list[tuple[float, float, float]] | None, str | None]:
    if not isinstance(samples, list) or len(samples) < 2:
        return None, "pass at least 2 samples like {'frame': 0, 'x': 0.3, 'y': 0.4}."
    if len(samples) > MAX_SAMPLES:
        return None, f"at most {MAX_SAMPLES} samples."
    parsed = []
    for sample in samples:
        frame = _number(sample.get("frame")) if isinstance(sample, dict) else None
        point = _xy(sample) if isinstance(sample, dict) else None
        if frame is None or point is None:
            return None, "every sample needs numeric frame, x and y."
        parsed.append((frame, point[0], point[1]))
    parsed.sort()
    if len({frame for frame, _, _ in parsed}) != len(parsed):
        return None, "frames must be unique."
    return parsed, None


def _path_tables(samples: list[tuple[float, float, float]]) -> tuple[dict[str, Any], dict[float, Any]]:
    """PolyPath PolyLine (centre-relative points) + displacement keys (0..1 along the path)."""

    points = {
        index + 1: {"Linear": True, "LockY": True, "X": x - 0.5, "Y": y - 0.5, "LX": 0.0, "LY": 0.0, "RX": 0.0, "RY": 0.0}
        for index, (_, x, y) in enumerate(samples)
    }
    lengths = [0.0]
    for (_, x0, y0), (_, x1, y1) in zip(samples, samples[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    total = lengths[-1]
    keys = {
        float(frame): {
            1: (lengths[index] / total) if total > 0 else index / (len(samples) - 1),
            "Flags": {"Linear": True, "LockedY": True},
        }
        for index, (frame, _, _) in enumerate(samples)
    }
    return {"__ctor": "Polyline", "Points": points}, keys


def _path_error(tool: Any, slot: int, samples: list[tuple[float, float, float]]) -> float | None:
    worst = 0.0
    for frame, x, y in samples:
        value = _xy(safe_call(tool, "GetInput", f"TrackedCenter{slot}", frame))
        if value is None:
            return None
        worst = max(worst, abs(value[0] - x), abs(value[1] - y))
    return worst


def _get(tool: Any, input_id: str, at: float | None) -> Any:
    return safe_call(tool, "GetInput", input_id) if at is None else safe_call(tool, "GetInput", input_id, at)


def _set_inputs(tool: Any, values: dict[str, Any], at: float | None = None) -> list[dict[str, Any]]:
    changes = []
    for input_id, value in values.items():
        before = plain_value(_get(tool, input_id, at))
        result = safe_call(tool, "SetInput", input_id, value) if at is None else safe_call(tool, "SetInput", input_id, value, at)
        if result is False:
            raise RuntimeError(f"Fusion refused {input_id} = {value!r}.")
        changes.append({"input": input_id, "before": before, "requested": plain_value(value)})
    return changes


def _confirm(tool: Any, changes: list[dict[str, Any]], at: float | None = None) -> None:
    for change in changes:
        change["after"] = plain_value(_get(tool, change["input"], at))


def _connect_image(
    operation: str, comp: Any, tool: Any, input_id: str, source_node: str, replace: bool
) -> tuple[Any, Any, dict[str, Any] | None]:
    """Validate an image link: (input_link, source output) or an error."""

    _, source = _find_tool(comp, source_node)
    if not source:
        return None, None, _node_not_found(operation, source_node, comp)
    output = _main_output(source)
    if output is None:
        return None, None, _bad(operation, "OUTPUT_NOT_FOUND", f"{source_node} has no image Output.", "Pass an image node.")
    input_link = _input(tool, input_id)
    if input_link is None:
        return None, None, _bad(operation, "INPUT_NOT_FOUND", f"{_tool_name(tool)} has no {input_id} input.", "Check the tool type.")
    occupied = safe_call(input_link, "GetConnectedOutput")
    if occupied is not None and not replace:
        current = _tool_name(safe_call(occupied, "GetTool"))
        if current != source_node:
            return None, None, _bad(
                operation, "TARGET_INPUT_OCCUPIED", f"{_tool_name(tool)}.{input_id} is already fed by {current}.",
                "Pass replace=true to reconnect it.",
            )
    return input_link, output, None


def _reconnect(input_link: Any, output: Any, what: str) -> None:
    if safe_call(input_link, "GetConnectedOutput") is not None:
        safe_call(input_link, "ConnectTo")
    if safe_call(input_link, "ConnectTo", output) is False:
        raise RuntimeError(f"Could not connect {what}.")


def _dod_warning(comp: Any, source_node: str | None) -> list[str]:
    if not source_node:
        return []
    _, source = _find_tool(comp, source_node)
    reg_id = attrs_for(source).get("TOOLS_RegID") if source else None
    if reg_id in DOD_MOVERS:
        return [
            f"{source_node} is a {reg_id}: if it moves or shrinks the image area, the Planar Tracker tracks "
            "that area instead of the texture (live 21.2). Merge it over a full-frame Background first."
        ]
    return []


def _start_for(start_frame: Any, default: float) -> float | None:
    return default if start_frame is None else _number(start_frame)


# --------------------------------------------------------------------------- Tracker


def fusion_tracker_create(
    points: list[dict[str, Any]],
    source_node: str | None = None,
    name: str | None = None,
    operation_mode: str = "none",
    adaptive_mode: str | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a Tracker with classic pattern points (no IntelliTrack), one per entry.

    ``points``: [{x, y, pattern_width?, pattern_height?, search_width?, search_height?,
    name?, pattern_frame?, path?}], 0..1 image coordinates. ``pattern_frame`` (default:
    render start) is the frame the pattern is taken from; use the end frame to track in
    reverse. ``path``: [{frame, x, y}, ...] imports an existing track (for example an
    external tracker's result) into that point.
    """

    operation = "fusion_tracker_create"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if not isinstance(points, list) or not points:
        return _bad(operation, "INVALID_POINTS", "points must be a non-empty list.", "Pass [{'x': 0.3, 'y': 0.4}].")
    if len(points) > 64:
        return _bad(operation, "INVALID_POINTS", "At most 64 points per Tracker.", "Split the points over several Trackers.")
    if operation_mode not in OPERATIONS:
        return _bad(operation, "INVALID_OPERATION", f"Unknown operation_mode {operation_mode!r}.", f"Use one of {sorted(OPERATIONS)}.")
    if adaptive_mode is not None and adaptive_mode not in ADAPTIVE_MODES:
        return _bad(operation, "INVALID_ADAPTIVE_MODE", f"Unknown adaptive_mode {adaptive_mode!r}.", f"Use one of {sorted(ADAPTIVE_MODES)}.")
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    source_output = None
    if source_node:
        _, source = _find_tool(comp, source_node)
        if not source:
            return _node_not_found(operation, source_node, comp)
        source_output = _main_output(source)
        if source_output is None:
            return _bad(operation, "OUTPUT_NOT_FOUND", f"{source_node} has no image Output.", "Pass an image node.")
    start, _ = _comp_range(comp)
    slots = []
    for index, point in enumerate(points):
        slot, reason = _slot_settings(point, index, start)
        if reason:
            return _bad(operation, "INVALID_POINTS", reason, "Pass points like [{'x': 0.3, 'y': 0.4}].")
        slots.append(slot)

    node_name = name or _unique_name(comp, "Tracker")
    inputs: dict[str, Any] = {"Operation": {"__ctor": "Input", "Value": float(OPERATIONS[operation_mode])}}
    if adaptive_mode is not None:
        inputs["AdaptiveMode"] = {"__ctor": "Input", "Value": float(ADAPTIVE_MODES[adaptive_mode])}
    tools: dict[str, Any] = {}
    trackers: dict[int, Any] = {}
    for number, slot in enumerate(slots, 1):
        trackers[number] = {
            "IsAI": False, "ID": number - 1, "PatternTime": slot["pattern_frame"], "PatternX": slot["x"], "PatternY": slot["y"],
        }
        inputs[f"Name{number}"] = {"__ctor": "Input", "Value": slot["name"]}
        inputs[f"PatternCenter{number}"] = {"__ctor": "Input", "Value": {1: slot["x"], 2: slot["y"]}}
        for key, input_id in SLOT_KEYS.items():
            if key in slot:
                inputs[f"{input_id}{number}"] = {"__ctor": "Input", "Value": slot[key]}
        if "path" in slot:
            path_name, disp_name = f"{node_name}Point{number}Path", f"{node_name}Point{number}PathDisplacement"
            polyline, keys = _path_tables(slot["path"])
            inputs[f"TrackedCenter{number}"] = {"__ctor": "Input", "SourceOp": path_name, "Source": "Position"}
            tools[path_name] = {
                "__ctor": "PolyPath",
                "DrawMode": "ModifyOnly",
                "Inputs": {
                    "Displacement": {"__ctor": "Input", "SourceOp": disp_name, "Source": "Value"},
                    "PolyLine": {"__ctor": "Input", "Value": polyline},
                },
            }
            tools[disp_name] = {"__ctor": "BezierSpline", "KeyFrames": keys}
    tools[node_name] = {"__ctor": TRACKER, "Trackers": trackers, "Inputs": inputs}
    table = to_fusion_table({"Tools": tools})

    before = _tool_names(comp)
    tracker = None
    try:
        with composition_edit_scope(comp, f"Create Tracker {node_name}"):
            active = getattr(comp, "ActiveTool", None)
            safe_call(comp, "SetActiveTool", None)  # Paste wires into the active tool otherwise
            try:
                if safe_call(comp, "Paste", table) is False:
                    raise RuntimeError("Fusion returned false from comp.Paste(tracker settings).")
            finally:
                if active is not None:
                    safe_call(comp, "SetActiveTool", active)
            created = [
                tool for tool in (safe_call(comp, "GetToolList", False) or {}).values()
                if _tool_name(tool) not in before and attrs_for(tool).get("TOOLS_RegID") == TRACKER
            ]
            if not created:
                raise RuntimeError("The pasted Tracker did not appear.")
            tracker = created[0]
            if source_output is not None and safe_call(_input(tracker, "Input"), "ConnectTo", source_output) is False:
                raise RuntimeError(f"Could not connect {source_node} to the Tracker's Input.")
            _place(comp, tracker, x, y)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        _delete_new(comp, before)
        return failure(
            operation=operation,
            error_code="CREATE_TRACKER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the Tracker settings table.",
            suggested_fix="Check the point values; nothing was left in the comp.",
        ) | {"rolled_back": True}

    assert tracker is not None
    final_name = _tool_name(tracker) or node_name
    built = _slot_numbers(tracker)
    warnings, errors = [], []
    if len(built) != len(slots):
        errors.append(f"Asked for {len(slots)} pattern points; Fusion built {len(built)}.")
    if _intellitrack_slots(tracker):
        errors.append("Fusion added an IntelliTrack slot; scripted tracking of it is refused.")
    path_errors: dict[int, float | None] = {}
    for number, slot in enumerate(slots, 1):
        if "path" in slot:
            worst = _path_error(tracker, number, slot["path"])
            path_errors[number] = worst
            if worst is None or worst > 1e-6:
                errors.append(f"Point {number}'s imported path reads back wrong (max error {worst}).")
    if source_output is None:
        warnings.append("No source_node: connect an image to the Tracker's Input before tracking.")
    return {
        "success": not errors,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": final_name,
        "tool_type": TRACKER,
        "source_node": source_node,
        "operation_mode": operation_mode,
        "points": [
            {
                "point": number, "name": slot["name"], "pattern_center": [slot["x"], slot["y"]],
                "pattern_frame": slot["pattern_frame"], "imported_path": "path" in slot,
                "path_max_error": path_errors.get(number),
            }
            for number, slot in enumerate(slots, 1)
        ],
        "intellitrack_slots": _intellitrack_slots(tracker),
        "warnings": warnings,
        "errors": errors,
        "summary": f"Created {final_name} with {len(built)} pattern point(s)" + (f" on {source_node}" if source_node else "") + ".",
    }


def fusion_tracker_add_point(
    node_name: str,
    x: float,
    y: float,
    pattern_width: float | None = None,
    pattern_height: float | None = None,
    search_width: float | None = None,
    search_height: float | None = None,
    name: str | None = None,
    pattern_frame: float | None = None,
) -> dict[str, Any]:
    """Add a classic pattern point to a Tracker (AddPointTracker) and place its pattern."""

    operation = "fusion_tracker_add_point"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, TRACKER)
    if error:
        return error
    start, _ = _comp_range(comp)
    request = {
        "x": x, "y": y, "pattern_width": pattern_width, "pattern_height": pattern_height, "search_width": search_width,
        "search_height": search_height, "name": name, "pattern_frame": pattern_frame,
    }
    slot, reason = _slot_settings({key: value for key, value in request.items() if value is not None}, 0, start)
    if reason:
        return _bad(operation, "INVALID_POINT", reason.replace("points[0]", "the point"), "Pass x and y in 0..1.")
    assert slot is not None
    before = set(_slot_numbers(tool))
    at = slot["pattern_frame"]
    previous_time = _current_time(comp, at)
    try:
        with composition_edit_scope(comp, f"Add point to {node_name}"):
            # The pattern is grabbed at the comp's current frame, whatever time SetInput gets (live 21.2).
            _set_comp_time(comp, at)
            # Pressed without viewing the Tracker: viewed, the new slot never tracked (live 21.2).
            if safe_call(tool, "SetInput", "AddPointTracker", 1, at) is False:
                raise RuntimeError("Fusion refused AddPointTracker.")
            added = sorted(set(_slot_numbers(tool)) - before)
            if not added:
                raise RuntimeError("AddPointTracker added no pattern point.")
            number = added[-1]
            values: dict[str, Any] = {f"PatternCenter{number}": {1: slot["x"], 2: slot["y"]}}
            for key, input_id in SLOT_KEYS.items():
                if key in slot:
                    values[f"{input_id}{number}"] = slot[key]
            changes = _set_inputs(tool, values, at)
            if name:
                safe_call(tool, "SetInput", f"Name{number}", name)
    except Exception as exc:  # noqa: BLE001
        _set_comp_time(comp, previous_time)
        return failure(
            operation=operation,
            error_code="ADD_POINT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the new pattern point.",
            suggested_fix="Check the Tracker in Fusion; undo removes a half-made point.",
        )
    _set_comp_time(comp, previous_time)
    _confirm(tool, changes, at)
    warnings = []
    pattern_time = _number(((save_settings(tool) or {}).get("Tools", {}).get(_tool_name(tool)) or {})
                           .get("Trackers", {}).get(number, {}).get("PatternTime"))
    if pattern_time is not None and pattern_time != at:
        warnings.append(f"Fusion recorded the pattern at frame {pattern_time:g}, not {at:g}.")
    intelli = [
        slot_id for slot_id in _intellitrack_slots(tool)
        if safe_call(tool, "GetInput", f"Enabled{slot_id}") not in (0, 0.0, False)
    ]
    if intelli:
        warnings.append(
            f"IntelliTrack slot(s) {intelli} are enabled: fusion_tracker_run refuses them. "
            "Disable them (Enabled<N> = 0) or build the Tracker with fusion_tracker_create."
        )
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "point": number,
        "pattern_frame": at,
        "changes": changes,
        "warnings": warnings,
        "errors": [],
        "summary": f"Added point {number} to {node_name} at ({slot['x']:.4g}, {slot['y']:.4g}).",
    }


def fusion_tracker_run(
    node_name: str,
    direction: str = "forward",
    start_frame: float | None = None,
    confirm: bool = False,
    wait: bool = True,
    timeout_s: float = 120.0,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Track a Tracker's points forward / reverse / bidirectional as a job.

    start_frame defaults to the render start (forward), render end (reverse) or the
    current frame (bidirectional). Tracking replaces existing track data: confirm=true.
    """

    operation = "fusion_tracker_run"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, TRACKER)
    if error:
        return error
    button = TRACK_DIRECTIONS.get(direction)
    if button is None:
        return _bad(operation, "INVALID_DIRECTION", f"Unknown direction {direction!r}.", f"Use one of {sorted(TRACK_DIRECTIONS)}.")
    image = _input(tool, "Input")
    if image is None or safe_call(image, "GetConnectedOutput") is None:
        return _bad(operation, "NO_INPUT_IMAGE", f"{node_name} has no image on its Input.", "Connect footage to the Tracker first.",
                    "A Tracker with no image has nothing to track.")
    start, end = _comp_range(comp)
    default = start if direction == "forward" else end if direction == "reverse" else _current_time(comp, start)
    at = _start_for(start_frame, default)
    if at is None:
        return _bad(operation, "INVALID_FRAME", "start_frame must be a number.", "Pass a frame number or omit it.")
    response = fusion_press_button(node_name, button, at_time=at, confirm=confirm, wait=wait, timeout_s=timeout_s, allow_risky=allow_risky)
    return dict(response) | {"operation": operation, "node_name": node_name, "direction": direction, "start_frame": at}


def _tracker_path_source(tool: Any, slot: int) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """(saved settings, PolyPath name, displacement spline name) behind TrackedCenter<slot>."""

    saved = save_settings(tool)
    if saved is None:
        return None, None, None
    entry = (saved["Tools"].get(_tool_name(tool)) or {}).get("Inputs") or {}
    link = entry.get(f"TrackedCenter{slot}")
    path_name = link.get("SourceOp") if isinstance(link, dict) else None
    path_entry = saved["Tools"].get(path_name) if path_name else None
    if not isinstance(path_entry, dict) or path_entry.get("__ctor") != "PolyPath":
        return saved, None, None
    displacement = (path_entry.get("Inputs") or {}).get("Displacement") or {}
    disp_name = displacement.get("SourceOp") if isinstance(displacement, dict) else None
    return saved, path_name, disp_name if disp_name in saved["Tools"] else None


def _key_frames(table: Any) -> list[float]:
    frames = []
    for key in (table.get("KeyFrames") or {}) if isinstance(table, dict) else {}:
        try:
            frames.append(float(key))
        except (TypeError, ValueError):
            continue
    return sorted(frames)


def fusion_tracker_get_path(
    node_name: str,
    point: int = 1,
    start_frame: float | None = None,
    end_frame: float | None = None,
    step: float = 1.0,
) -> dict[str, Any]:
    """Read a Tracker point's tracked path: per-frame 0..1 and pixel positions.
    The frame range defaults to the path's keyed range."""

    operation = "fusion_tracker_get_path"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, TRACKER)
    if error:
        return error
    if point not in _slot_numbers(tool):
        return _bad(operation, "POINT_NOT_FOUND", f"{node_name} has no point {point}.", f"Use one of {_slot_numbers(tool)}.")
    step_value = _number(step)
    if step_value is None or step_value <= 0:
        return _bad(operation, "INVALID_STEP", "step must be a positive number.", "Pass step=1.")
    saved, path_name, disp_name = _tracker_path_source(tool, point)
    if path_name is None or saved is None:
        return _bad(operation, "NO_TRACK_PATH", f"Point {point} of {node_name} has no tracked path.",
                    "Run fusion_tracker_run first, or import a path with fusion_tracker_create.", "The point has not been tracked.")
    keys = _key_frames(saved["Tools"].get(disp_name)) if disp_name else []
    render = _comp_range(comp)
    first = _number(start_frame) if start_frame is not None else (keys[0] if keys else render[0])
    last = _number(end_frame) if end_frame is not None else (keys[-1] if keys else render[1])
    if first is None or last is None or last < first:
        return _bad(operation, "INVALID_FRAME", "start_frame/end_frame must be numbers with start <= end.", "Fix the frame range.")
    count = int(math.floor((last - first) / step_value + 1e-9)) + 1
    if count > MAX_SAMPLES:
        return _bad(operation, "TOO_MANY_SAMPLES", f"{count} samples requested; the limit is {MAX_SAMPLES}.",
                    "Use a larger step or a shorter range.")
    width, height = _frame_size(comp)
    samples = []
    for index in range(count):
        frame = first + index * step_value
        value = _xy(safe_call(tool, "GetInput", f"TrackedCenter{point}", frame))
        if value is None:
            continue
        samples.append({"frame": frame, "x": value[0], "y": value[1], "x_px": value[0] * width, "y_px": value[1] * height})
    return {
        "success": True,
        "operation": operation,
        "node_name": node_name,
        "point": point,
        "path_modifier": path_name,
        "keyed_frames": [keys[0], keys[-1]] if keys else None,
        "frame_size": [width, height],
        "coordinates": "x, y are 0..1 image coordinates, origin bottom-left; x_px, y_px are pixels.",
        "samples": samples,
        "warnings": [] if len(samples) == count else [f"{count - len(samples)} frame(s) could not be read."],
        "errors": [],
        "summary": f"Read {len(samples)} sample(s) of {node_name} point {point}.",
    }


def fusion_tracker_set_path(
    node_name: str,
    point: int,
    samples: list[dict[str, Any]],
    replace: bool = False,
) -> dict[str, Any]:
    """Overwrite a tracked point's path with [{frame, x, y}, ...] (0..1 image coordinates).

    Works on a point that already has a path (tracked or imported): Fusion 21.2 can only
    rewrite an existing path modifier. For a point with no path, create a Tracker with the
    path via fusion_tracker_create(points=[{..., 'path': [...]}])."""

    operation = "fusion_tracker_set_path"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, TRACKER)
    if error:
        return error
    if point not in _slot_numbers(tool):
        return _bad(operation, "POINT_NOT_FOUND", f"{node_name} has no point {point}.", f"Use one of {_slot_numbers(tool)}.")
    parsed, reason = _path_samples(samples)
    if reason:
        return _bad(operation, "INVALID_SAMPLES", reason, "Pass [{'frame': 0, 'x': 0.3, 'y': 0.4}, ...].")
    assert parsed is not None
    saved, path_name, disp_name = _tracker_path_source(tool, point)
    if saved is None or path_name is None or disp_name is None:
        return _bad(
            operation, "NO_PATH_MODIFIER", f"Point {point} of {node_name} has no path to rewrite.",
            "Track the point once, or create a Tracker with the path: fusion_tracker_create(points=[{..., 'path': [...]}]).",
            "Fusion 21.2 cannot add a path modifier from a script; it can only rewrite one.",
        )
    if not replace:
        return _bad(operation, "TRACK_PATH_EXISTS", f"Point {point} of {node_name} already has a path ({path_name}).",
                    "Pass replace=true to overwrite it.", "Writing the path replaces the existing track data.")
    polyline, keys = _path_tables(parsed)
    saved["Tools"][path_name].setdefault("Inputs", {})["PolyLine"] = {"__ctor": "Input", "Value": polyline}
    saved["Tools"][disp_name]["KeyFrames"] = keys
    try:
        with composition_edit_scope(comp, f"Set path of {node_name} point {point}"):
            if safe_call(tool, "LoadSettings", saved) is False:
                raise RuntimeError("Fusion returned false from LoadSettings.")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_PATH_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the path table.",
            suggested_fix="Undo in Fusion if the tracker looks wrong.",
        )
    worst = _path_error(tool, point, parsed)
    ok = worst is not None and worst <= 1e-6
    return {
        "success": ok,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "point": point,
        "frames": [parsed[0][0], parsed[-1][0]],
        "sample_count": len(parsed),
        "max_readback_error": worst,
        "warnings": ["Fusion re-creates the path modifiers under new names; the path is kept."],
        "errors": [] if ok else [f"The path reads back with error {worst}."],
        "summary": f"Wrote {len(parsed)} samples to {node_name} point {point}.",
    }


def _operation_values(
    operation: str,
    tool: Any,
    node_name: str,
    mode: str,
    merge: str | None,
    corners: dict[str, int] | None,
    mapping_type: str | None,
    position: bool | None,
    rotation: bool | None,
    scaling: bool | None,
    reference: str | None,
    reference_frame: float | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if mode not in OPERATIONS:
        return None, _bad(operation, "INVALID_OPERATION", f"Unknown operation {mode!r}.", f"Use one of {sorted(OPERATIONS)}.")
    values: dict[str, Any] = {"Operation": OPERATIONS[mode]}
    if merge is not None:
        if merge not in MERGE_MODES:
            return None, _bad(operation, "INVALID_MERGE", f"Unknown merge {merge!r}.", f"Use one of {sorted(MERGE_MODES)}.")
        values["Merge"] = MERGE_MODES[merge]
    if mapping_type is not None:
        if mapping_type not in MAPPING_TYPES:
            return None, _bad(operation, "INVALID_MAPPING", f"Unknown mapping_type {mapping_type!r}.", f"Use one of {sorted(MAPPING_TYPES)}.")
        values["MappingType"] = MAPPING_TYPES[mapping_type]
    slots = _slot_numbers(tool)
    if mode in ("corner_positioning", "perspective_positioning"):
        if len(slots) < 4:
            return None, _bad(operation, "NOT_ENOUGH_POINTS", f"{mode} needs 4 points; {node_name} has {len(slots)}.",
                              "Add points with fusion_tracker_add_point.")
        chosen = corners or {"top_left": slots[0], "top_right": slots[1], "bottom_left": slots[2], "bottom_right": slots[3]}
        for corner, input_id in CORNERS.items():
            slot = chosen.get(corner)
            if slot not in slots:
                return None, _bad(operation, "INVALID_CORNERS", f"corners.{corner} must be one of the points {slots}.",
                                  "Pass corners like {'top_left': 1, 'top_right': 2, 'bottom_left': 3, 'bottom_right': 4}.")
            values[input_id] = slots.index(slot)  # the corner menus list the points in order
    elif corners:
        return None, _bad(operation, "CORNERS_NOT_USED", f"corners only apply to corner or perspective positioning, not {mode}.",
                          "Omit corners.")
    for flag, input_id in ((position, "Position"), (rotation, "Rotation"), (scaling, "Scaling")):
        if flag is not None:
            values[input_id] = 1 if flag else 0
    if (rotation or scaling) and len(slots) < 2:
        return None, _bad(operation, "NOT_ENOUGH_POINTS", "Rotation and scaling need at least 2 points.", "Add a second point.")
    if reference is not None:
        if reference not in REFERENCE_MODES:
            return None, _bad(operation, "INVALID_REFERENCE", f"Unknown reference {reference!r}.", f"Use one of {sorted(REFERENCE_MODES)}.")
        values["Reference"] = REFERENCE_MODES[reference]
    if reference_frame is not None:
        if _number(reference_frame) is None:
            return None, _bad(operation, "INVALID_FRAME", "reference_frame must be a number.", "Pass a frame number.")
        values["Reference"] = REFERENCE_MODES["custom"]
        values["CustomTime"] = float(reference_frame)
    return values, None


def _park_playhead(comp: Any, tool: Any) -> float | None:
    """Move the playhead to the Match Move reference frame.

    Live 21.2: after a scripted playhead move, a match-moving Tracker renders the frame
    under the playhead unprocessed (preview and Saver renders alike) until the Tracker is
    viewed there; every other frame is right. On the reference frame the stabilised image
    is the input image, so parking the playhead there makes every frame render right.
    """

    start, end = _comp_range(comp)
    reference = plain_value(safe_call(tool, "GetInput", "Reference"))
    by_mode = {REFERENCE_MODES["start"]: start, REFERENCE_MODES["start_and_end"]: start, REFERENCE_MODES["end"]: end}
    frame = by_mode.get(reference)
    if reference == REFERENCE_MODES["custom"]:
        frame = _number(plain_value(safe_call(tool, "GetInput", "CustomTime")))
    if frame is None:
        return None  # select_time: Fusion's own choice, left alone
    try:
        comp.CurrentTime = float(frame)
    except Exception:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        safe_call(comp, "SetAttrs", {"COMPN_CurrentTime": float(frame)})
    return float(frame)


def _apply_operation(
    operation: str, node_name: str, options: dict[str, Any], foreground_node: str | None, replace: bool
) -> dict[str, Any]:
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, TRACKER)
    if error:
        return error
    values, error = _operation_values(operation, tool, node_name, **options)
    if error:
        return error
    assert values is not None
    fg_link = fg_output = None
    if foreground_node:
        fg_link, fg_output, error = _connect_image(operation, comp, tool, "Foreground", foreground_node, replace)
        if error:
            return error
    driven = [input_id for input_id in values if _input(tool, input_id) is not None and _input_driven(_input(tool, input_id))]
    if driven:
        return _bad(operation, "INPUT_ANIMATED", f"These inputs are animated or linked: {driven}.",
                    "Remove the animation first; this tool sets static values.")
    mode = options["mode"]
    try:
        with composition_edit_scope(comp, f"Set {node_name} to {mode}"):
            changes = _set_inputs(tool, values)
            if fg_link is not None:
                _reconnect(fg_link, fg_output, f"{foreground_node} to Foreground")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_OPERATION_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected one of the values.",
            suggested_fix="Undo in Fusion; the edit is one undo step.",
        )
    _confirm(tool, changes)
    warnings = []
    if mode in ("corner_positioning", "perspective_positioning"):
        foreground = _input(tool, "Foreground")
        if foreground is None or safe_call(foreground, "GetConnectedOutput") is None:
            warnings.append("Nothing is on the Foreground input: corner/perspective positioning has nothing to place.")
    playhead = _park_playhead(comp, tool) if mode == "match_move" else None
    if playhead is not None:
        warnings.append(f"The playhead was moved to the reference frame {playhead:g}; see playhead_frame.")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "mode": mode,
        "foreground_node": foreground_node,
        "playhead_frame": playhead,
        "changes": changes,
        "warnings": warnings,
        "errors": [],
        "summary": f"{node_name} set to {mode}.",
    }


def fusion_tracker_set_operation(
    node_name: str,
    operation_mode: str,
    foreground_node: str | None = None,
    merge: str | None = None,
    corners: dict[str, int] | None = None,
    mapping_type: str | None = None,
    position: bool | None = None,
    rotation: bool | None = None,
    scaling: bool | None = None,
    reference: str | None = None,
    reference_frame: float | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Set what a Tracker does with its tracks: none / match_move / corner_positioning /
    perspective_positioning. ``foreground_node`` goes on the Foreground input; ``corners``
    maps top_left/top_right/bottom_left/bottom_right to point numbers (default 1..4)."""

    options = {
        "mode": operation_mode, "merge": merge, "corners": corners, "mapping_type": mapping_type, "position": position,
        "rotation": rotation, "scaling": scaling, "reference": reference, "reference_frame": reference_frame,
    }
    return _apply_operation("fusion_tracker_set_operation", node_name, options, foreground_node, replace)


def fusion_tracker_stabilize_setup(
    node_name: str,
    position: bool = True,
    rotation: bool = False,
    scaling: bool = False,
    reference: str = "start",
    reference_frame: float | None = None,
) -> dict[str, Any]:
    """Make the Tracker's Output the stabilised Input: Match Move with Merge "BG only".
    Rotation and scaling need two or more tracked points."""

    options = {
        "mode": "match_move", "merge": "bg_only", "corners": None, "mapping_type": None, "position": position,
        "rotation": rotation, "scaling": scaling, "reference": reference, "reference_frame": reference_frame,
    }
    return _apply_operation("fusion_tracker_stabilize_setup", node_name, options, None, False)


def fusion_tracker_link_output(
    tracker_node: str,
    target_node: str,
    target_input: str,
    output: str = "steady_position",
    point: int | None = None,
    replace: bool = False,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Drive target_node.target_input from a Tracker output: steady_position,
    unsteady_position, steady_angle, steady_size, steady_axis, position or
    perspective_position (per point with ``point``), or an exact output id."""

    operation = "fusion_tracker_link_output"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, tracker_node, TRACKER)
    if error:
        return error
    output_id = TRACKER_OUTPUTS.get(output, output)
    if point is not None:
        if output not in PER_POINT_OUTPUTS:
            return _bad(operation, "POINT_NOT_SUPPORTED", f"{output!r} has no per-point output.",
                        f"Use point with one of {sorted(PER_POINT_OUTPUTS)}.")
        if point not in _slot_numbers(tool):
            return _bad(operation, "POINT_NOT_FOUND", f"{tracker_node} has no point {point}.", f"Use one of {_slot_numbers(tool)}.")
        output_id = f"{output_id}{point}"
    elif output in ("position", "perspective_position"):
        return _bad(operation, "POINT_REQUIRED", f"{output!r} is per point.", "Pass point=<number>.")
    response = fusion_link_input(target_node, target_input, tracker_node, output_id, replace=replace, allow_risky=allow_risky)
    return dict(response) | {"operation": operation, "tracker_output": output_id}


# --------------------------------------------------------------------------- Planar Tracker


def _polygon(points: Any, center: tuple[float, float]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(points, list) or len(points) < 3:
        return None, "a region needs at least 3 points like {'x': 0.3, 'y': 0.3} (0..1 image coordinates)."
    parsed = []
    for point in points:
        value = _xy(point)
        if value is None:
            return None, "every region point needs numeric x and y."
        parsed.append(value)
    return {
        "Closed": True,
        "Points": {
            index + 1: {"X": x - center[0], "Y": y - center[1], "LX": 0.0, "LY": 0.0, "RX": 0.0, "RY": 0.0}
            for index, (x, y) in enumerate(parsed)
        },
    }, None


def _reference_time(tool: Any, comp: Any) -> float:
    value = _number(safe_call(tool, "GetInput", "ReferenceTime"))
    return value if value is not None else _comp_range(comp)[0]


def _region_points(tool: Any, at: float) -> int:
    polygon = safe_call(tool, "GetInput", "Pattern.Polygon", at)
    if not isinstance(polygon, dict):
        return 0
    points = polygon.get("Points", polygon)
    if not isinstance(points, dict):
        return 0
    return len([key for key in points if key not in ("Closed", "Points")])


def _write_region(tool: Any, points: list[Any], at: float) -> tuple[int, str | None]:
    center = _xy(safe_call(tool, "GetInput", "Pattern.Center", at)) or (0.5, 0.5)
    polygon, reason = _polygon(points, center)
    if reason:
        return 0, reason
    if safe_call(tool, "SetInput", "Pattern.Polygon", polygon, at) is False:
        return 0, "Fusion refused the region polygon."
    return _region_points(tool, at), None


def fusion_planar_tracker_create(
    source_node: str | None = None,
    region: list[dict[str, float]] | None = None,
    name: str | None = None,
    motion_type: str = "perspective",
    reference_frame: float | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a Planar Tracker (TrackerType Point: Hybrid opened a dialog from scripts) on
    ``source_node``, with an optional ``region`` polygon in 0..1 image coordinates."""

    operation = "fusion_planar_tracker_create"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    if motion_type not in MOTION_TYPES:
        return _bad(operation, "INVALID_MOTION_TYPE", f"Unknown motion_type {motion_type!r}.", f"Use one of {sorted(MOTION_TYPES)}.")
    if region is not None:
        _, reason = _polygon(region, (0.5, 0.5))
        if reason:
            return _bad(operation, "INVALID_REGION", reason, "Pass region=[{'x': 0.3, 'y': 0.3}, ...].")
    source_output = None
    if source_node:
        _, source = _find_tool(comp, source_node)
        if not source:
            return _node_not_found(operation, source_node, comp)
        source_output = _main_output(source)
        if source_output is None:
            return _bad(operation, "OUTPUT_NOT_FOUND", f"{source_node} has no image Output.", "Pass an image node.")
    ref = _number(reference_frame) if reference_frame is not None else _comp_range(comp)[0]
    if ref is None:
        return _bad(operation, "INVALID_FRAME", "reference_frame must be a number.", "Pass a frame number.")

    tool = None
    region_points = 0
    try:
        with composition_edit_scope(comp, "Create Planar Tracker"):
            tool = add_tool_detached(comp, PLANAR, x, y)
            if not tool:
                raise RuntimeError("Fusion returned no Planar Tracker.")
            if name:
                safe_call(tool, "SetAttrs", {"TOOLS_Name": name})
            if source_output is not None and safe_call(_input(tool, "Background"), "ConnectTo", source_output) is False:
                raise RuntimeError(f"Could not connect {source_node} to the Background input.")
            _set_inputs(tool, {"TrackerType": "Point", "MotionType": MOTION_TYPES[motion_type], "ReferenceTime": ref})
            if region is not None:
                region_points, reason = _write_region(tool, region, ref)
                if reason:
                    raise RuntimeError(reason)
    except Exception as exc:  # noqa: BLE001
        if tool is not None:
            safe_call(tool, "Delete")
        return failure(
            operation=operation,
            error_code="CREATE_PLANAR_TRACKER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected part of the setup.",
            suggested_fix="Check the inputs; the new tool was removed.",
        ) | {"rolled_back": True}
    assert tool is not None
    node_name = _tool_name(tool) or PLANAR
    warnings = _dod_warning(comp, source_node)
    if source_output is None:
        warnings.append("No source_node: connect footage to the Background input before tracking.")
    if region is None:
        warnings.append("No region yet: set one with fusion_planar_tracker_set_region before tracking.")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "tool_type": PLANAR,
        "source_node": source_node,
        "tracker_type": "Point",
        "motion_type": motion_type,
        "reference_frame": ref,
        "region_points": region_points,
        "warnings": warnings,
        "errors": [],
        "summary": f"Created {node_name}" + (f" on {source_node}" if source_node else "") + ".",
    }


def fusion_planar_tracker_set_region(
    node_name: str,
    points: list[dict[str, float]],
    frame: float | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Set the Planar Tracker's region polygon (0..1 image coordinates) at the reference
    frame (or ``frame``). Refuses an animated region unless replace=true."""

    operation = "fusion_planar_tracker_set_region"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, PLANAR)
    if error:
        return error
    at = _number(frame) if frame is not None else _reference_time(tool, comp)
    if at is None:
        return _bad(operation, "INVALID_FRAME", "frame must be a number.", "Pass a frame number or omit it.")
    polygon_link = _input(tool, "Pattern.Polygon")
    if polygon_link is None:
        return _bad(operation, "INPUT_NOT_FOUND", f"{node_name} has no Pattern.Polygon input.", "Check the Fusion version.")
    driven = _input_driven(polygon_link)
    if driven and not replace:
        return _bad(operation, "INPUT_ANIMATED", f"{node_name}'s region is {driven}.", "Pass replace=true to set it at this frame.")
    _, reason = _polygon(points, (0.5, 0.5))
    if reason:
        return _bad(operation, "INVALID_REGION", reason, "Pass points=[{'x': 0.3, 'y': 0.3}, ...].")
    before = _region_points(tool, at)
    try:
        with composition_edit_scope(comp, f"Set region of {node_name}"):
            count, reason = _write_region(tool, points, at)
            if reason:
                raise RuntimeError(reason)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_REGION_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the polygon.",
            suggested_fix="Pass 3 or more points in 0..1 image coordinates.",
        )
    warnings = []
    if at != _reference_time(tool, comp):
        warnings.append("The region was set away from the reference frame; tracking uses the reference frame's region.")
    ok = count == len(points)
    return {
        "success": ok,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "frame": at,
        "points_before": before,
        "points_after": count,
        "warnings": warnings,
        "errors": [] if ok else [f"Asked for {len(points)} points; Fusion reports {count}."],
        "summary": f"Set a {count}-point region on {node_name} at frame {at:g}.",
    }


def fusion_planar_tracker_run(
    node_name: str,
    direction: str = "to_end",
    start_frame: float | None = None,
    confirm: bool = False,
    wait: bool = True,
    timeout_s: float = 120.0,
    allow_risky: bool = False,
) -> dict[str, Any]:
    """Track a Planar Tracker as a job: to_end / to_start / bidirectional / next / previous.
    Starts at the reference frame by default. Needs an image, a region and Operation
    "Track"; tracking replaces existing track data, so confirm=true."""

    operation = "fusion_planar_tracker_run"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, PLANAR)
    if error:
        return error
    button = PLANAR_DIRECTIONS.get(direction)
    if button is None:
        return _bad(operation, "INVALID_DIRECTION", f"Unknown direction {direction!r}.", f"Use one of {sorted(PLANAR_DIRECTIONS)}.")
    background = _input(tool, "Background")
    if background is None or safe_call(background, "GetConnectedOutput") is None:
        return _bad(operation, "NO_INPUT_IMAGE", f"{node_name} has no image on Background.", "Connect footage first.",
                    "A Planar Tracker with no image has nothing to track.")
    if str(safe_call(tool, "GetInput", "Operation")) != "Track":
        return _bad(operation, "NOT_IN_TRACK_MODE", f"{node_name} is not in Track mode.",
                    "Call fusion_planar_tracker_set_mode with mode='track' first.",
                    "Tracking in another mode opens a 'Track failed' dialog on 21.2.")
    ref = _reference_time(tool, comp)
    if _region_points(tool, ref) < 3:
        return _bad(operation, "NO_TRACK_REGION", f"{node_name} has no region at its reference frame {ref:g}.",
                    "Set one with fusion_planar_tracker_set_region.",
                    "Tracking with no region opened a modal 'Track failed: invalid pattern polygon' dialog on 21.2.")
    default = ref if direction in ("to_end", "to_start", "bidirectional") else _current_time(comp, ref)
    at = _start_for(start_frame, default)
    if at is None:
        return _bad(operation, "INVALID_FRAME", "start_frame must be a number.", "Pass a frame number or omit it.")
    response = fusion_press_button(node_name, button, at_time=at, confirm=confirm, wait=wait, timeout_s=timeout_s, allow_risky=allow_risky)
    return dict(response) | {"operation": operation, "node_name": node_name, "direction": direction, "start_frame": at}


def _track_spline(tool: Any) -> Any:
    track_input = _input(tool, "Track")
    return safe_call(track_input, "GetConnectedOutput") if track_input is not None else None


def _track_keys(tool: Any) -> tuple[str | None, dict[float, Any]]:
    """(spline name, {frame: key table}) for the Planar Tracker's Track spline."""

    saved = save_settings(tool)
    if saved is None:
        return None, {}
    link = ((saved["Tools"].get(_tool_name(tool)) or {}).get("Inputs") or {}).get("Track")
    spline_name = link.get("SourceOp") if isinstance(link, dict) else None
    spline = saved["Tools"].get(spline_name) if spline_name else None
    if not isinstance(spline, dict):
        return spline_name, {}
    keys = {}
    for key, value in (spline.get("KeyFrames") or {}).items():
        try:
            frame = float(key)
        except (TypeError, ValueError):
            continue
        # A fresh tracker's spline holds one placeholder key (identity, IsBogus = True; live 21.2).
        if isinstance(value, dict) and not (value.get("Value") or {}).get("IsBogus"):
            keys[frame] = value
    return spline_name, keys


def fusion_planar_tracker_set_mode(
    node_name: str,
    mode: str,
    steady_frame: float | None = None,
    invert_steady: bool | None = None,
    corner_pin_image: str | None = None,
    corner_pin_corners: dict[str, Any] | None = None,
    corner_pin_mapping: str | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Set a Planar Tracker's Operation: track; steady (warps the plate so the plane holds
    still as at steady_frame); corner_pin (pins corner_pin_image onto the plane; corners in
    0..1 image coordinates at the reference frame). Stabilize is not offered: it needs
    Compute Stabilization, which is not verified from scripts."""

    operation = "fusion_planar_tracker_set_mode"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, PLANAR)
    if error:
        return error
    if mode == "stabilize":
        return _bad(operation, "MODE_NOT_SUPPORTED",
                    "Stabilize mode needs Compute Stabilization, which is not verified from scripts on 21.2.",
                    "Use mode='steady', or a Tracker with fusion_tracker_stabilize_setup.")
    if mode not in PLANAR_MODES:
        return _bad(operation, "INVALID_MODE", f"Unknown mode {mode!r}.", f"Use one of {sorted(PLANAR_MODES)}.")
    ref = _reference_time(tool, comp)
    values: dict[str, Any] = {"Operation": PLANAR_MODES[mode]}
    keyed: dict[str, Any] = {}
    pin_link = pin_output = None
    if mode == "steady":
        if steady_frame is not None:
            if _number(steady_frame) is None:
                return _bad(operation, "INVALID_FRAME", "steady_frame must be a number.", "Pass a frame number.")
            values["SteadyTime"] = float(steady_frame)
        if invert_steady is not None:
            values["InvertSteadyTransform"] = 1 if invert_steady else 0
    elif steady_frame is not None or invert_steady is not None:
        return _bad(operation, "OPTION_NOT_USED", "steady_frame and invert_steady only apply to mode='steady'.", "Omit them.")
    if mode == "corner_pin":
        if corner_pin_image:
            pin_link, pin_output, error = _connect_image(operation, comp, tool, "CornerPin1.Image", corner_pin_image, replace)
            if error:
                return error
        if corner_pin_mapping is not None:
            if corner_pin_mapping not in MAPPING_TYPES:
                return _bad(operation, "INVALID_MAPPING", f"Unknown corner_pin_mapping {corner_pin_mapping!r}.",
                            f"Use one of {sorted(MAPPING_TYPES)}.")
            values["CornerPin1.MappingType"] = MAPPING_TYPES[corner_pin_mapping]
        for corner, value in (corner_pin_corners or {}).items():
            point = _xy(value)
            if corner not in CORNERS or point is None:
                return _bad(operation, "INVALID_CORNERS", f"Bad corner {corner!r}: {value!r}.",
                            "Pass {'top_left': [x, y], 'top_right': ..., 'bottom_left': ..., 'bottom_right': ...}.")
            keyed[f"CornerPin1.{CORNERS[corner]}"] = {1: point[0], 2: point[1]}
        values["CornerPin1.Enable"] = 1
    elif corner_pin_image or corner_pin_corners or corner_pin_mapping:
        return _bad(operation, "OPTION_NOT_USED", "corner_pin_* options only apply to mode='corner_pin'.", "Omit them.")
    try:
        with composition_edit_scope(comp, f"Set {node_name} to {mode}"):
            changes = _set_inputs(tool, values)
            keyed_changes = _set_inputs(tool, keyed, ref)
            if pin_link is not None:
                _reconnect(pin_link, pin_output, f"{corner_pin_image} to CornerPin1.Image")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_MODE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected one of the values.",
            suggested_fix="Undo in Fusion; the edit is one undo step.",
        )
    _confirm(tool, changes)
    _confirm(tool, keyed_changes, ref)
    warnings = []
    if mode != "track" and not _track_keys(tool)[1]:
        warnings.append(f"{node_name} has no track data yet: {mode} has nothing to apply.")
    if mode == "corner_pin" and pin_link is None:
        image = _input(tool, "CornerPin1.Image")
        if image is None or safe_call(image, "GetConnectedOutput") is None:
            warnings.append("No image on CornerPin1.Image: pass corner_pin_image.")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "mode": mode,
        "reference_frame": ref,
        "changes": changes + keyed_changes,
        "warnings": warnings,
        "errors": [],
        "summary": f"{node_name} set to {mode}.",
    }


def fusion_planar_tracker_create_planar_transform(
    tracker_node: str,
    input_node: str | None = None,
    name: str | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Add a PlanarTransform driven by the Planar Tracker's track: it moves an image drawn
    at the reference frame with the tracked plane. It shares the tracker's Track spline, so
    re-tracking updates it. (The CreatePlanarTransform button does nothing from scripts.)"""

    operation = "fusion_planar_tracker_create_planar_transform"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tracker, error = _typed_tool(operation, comp, tracker_node, PLANAR)
    if error:
        return error
    track_source = _track_spline(tracker)
    if track_source is None or not _track_keys(tracker)[1]:
        return _bad(operation, "NO_PLANAR_TRACK", f"{tracker_node} has no track data.", "Run fusion_planar_tracker_run first.")
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    input_output = None
    if input_node:
        _, source = _find_tool(comp, input_node)
        if not source:
            return _node_not_found(operation, input_node, comp)
        input_output = _main_output(source)
        if input_output is None:
            return _bad(operation, "OUTPUT_NOT_FOUND", f"{input_node} has no image Output.", "Pass an image node.")
    pt = None
    try:
        with composition_edit_scope(comp, f"PlanarTransform from {tracker_node}"):
            pt = add_tool_detached(comp, "Dimension.PlanarTransform", x, y)
            if not pt:
                raise RuntimeError("Fusion returned no PlanarTransform.")
            if name:
                safe_call(pt, "SetAttrs", {"TOOLS_Name": name})
            if input_output is not None and safe_call(_input(pt, "Input"), "ConnectTo", input_output) is False:
                raise RuntimeError(f"Could not connect {input_node} to the PlanarTransform.")
            pt_track = _input(pt, "Track")
            if safe_call(pt_track, "ConnectTo", track_source) is False or safe_call(pt_track, "GetConnectedOutput") is None:
                raise RuntimeError("Could not link the PlanarTransform to the tracker's Track spline.")
    except Exception as exc:  # noqa: BLE001
        if pt is not None:
            safe_call(pt, "Delete")
        return failure(
            operation=operation,
            error_code="CREATE_PLANAR_TRANSFORM_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected part of the setup.",
            suggested_fix="Check the Planar Tracker has tracked; the new tool was removed.",
        ) | {"rolled_back": True}
    assert pt is not None
    node_name = _tool_name(pt)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "tracker_node": tracker_node,
        "input_node": input_node,
        "track_source": _tool_name(safe_call(track_source, "GetTool")),
        "warnings": ["The PlanarTransform shares the tracker's Track spline: re-tracking updates it."]
        + ([] if input_node else ["No input_node: connect the image to move to its Input."]),
        "errors": [],
        "summary": f"Created {node_name} driven by {tracker_node}.",
    }


def _to_3x3(to_ref: Any) -> list[list[float]] | None:
    """Fusion's column-major 4x4 ToRef -> row-major 3x3 homography on (x, y, w)."""

    try:
        m = [float(to_ref[i]) for i in range(16)]
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    return [[m[0], m[4], m[12]], [m[1], m[5], m[13]], [m[3], m[7], m[15]]]


def _from_3x3(h: list[list[float]]) -> dict[int, float]:
    scale = h[2][2]
    a = [[value / scale for value in row] for row in h]
    flat = [a[0][0], a[1][0], 0.0, a[2][0], a[0][1], a[1][1], 0.0, a[2][1], 0.0, 0.0, 1.0, 0.0, a[0][2], a[1][2], 0.0, a[2][2]]
    return dict(enumerate(flat))


def _inverse_3x3(h: list[list[float]]) -> list[list[float]] | None:
    (a, b, c), (d, e, f), (g, i, j) = h
    det = a * (e * j - f * i) - b * (d * j - f * g) + c * (d * i - e * g)
    if abs(det) < 1e-15:
        return None
    inverse = [
        [(e * j - f * i) / det, (c * i - b * j) / det, (b * f - c * e) / det],
        [(f * g - d * j) / det, (a * j - c * g) / det, (c * d - a * f) / det],
        [(d * i - e * g) / det, (b * g - a * i) / det, (a * e - b * d) / det],
    ]
    scale = inverse[2][2]
    return [[value / scale for value in row] for row in inverse] if abs(scale) > 1e-15 else inverse


def _matrix(value: Any) -> list[list[float]] | None:
    if not isinstance(value, list) or len(value) != 3 or any(not isinstance(row, list) or len(row) != 3 for row in value):
        return None
    try:
        rows = [[float(cell) for cell in row] for row in value]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(cell) for row in rows for cell in row) or abs(rows[2][2]) < 1e-12:
        return None
    return rows


MATRIX_CONVENTION = (
    "3x3 row-major homographies on normalised image coordinates (x, y in 0..1, origin bottom-left, "
    "w = 1). to_reference maps a point at that frame to the reference frame; from_reference is its inverse."
)


def fusion_planar_tracker_get_track_data(
    node_name: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
) -> dict[str, Any]:
    """Read a Planar Tracker's per-frame track as 3x3 homographies (see ``convention``)."""

    operation = "fusion_planar_tracker_get_track_data"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, PLANAR)
    if error:
        return error
    spline_name, keys = _track_keys(tool)
    if not keys:
        return _bad(operation, "NO_PLANAR_TRACK", f"{node_name} has no track data.", "Run fusion_planar_tracker_run first.")
    first = _number(start_frame) if start_frame is not None else min(keys)
    last = _number(end_frame) if end_frame is not None else max(keys)
    if first is None or last is None:
        return _bad(operation, "INVALID_FRAME", "start_frame/end_frame must be numbers.", "Fix the frame range.")
    frames = []
    reference = None
    for frame in sorted(keys):
        if not first <= frame <= last:
            continue
        value = keys[frame].get("Value") or {}
        to_ref = _to_3x3(value.get("ToRef") or {})
        if to_ref is None:
            continue
        reference = value.get("RefTime", reference)
        frames.append({"frame": frame, "to_reference": to_ref, "from_reference": _inverse_3x3(to_ref)})
    return {
        "success": True,
        "operation": operation,
        "node_name": node_name,
        "track_spline": spline_name,
        "reference_frame": plain_value(reference),
        "convention": MATRIX_CONVENTION,
        "frames": frames,
        "warnings": [],
        "errors": [],
        "summary": f"Read {len(frames)} tracked frame(s) of {node_name}.",
    }


def _parse_track_frames(frames: Any) -> tuple[dict[float, list[list[float]]] | None, str | None]:
    if not isinstance(frames, list) or not frames or len(frames) > MAX_SAMPLES:
        return None, f"frames must be a list of 1..{MAX_SAMPLES} entries."
    parsed: dict[float, list[list[float]]] = {}
    for entry in frames:
        frame = _number(entry.get("frame")) if isinstance(entry, dict) else None
        if frame is None:
            return None, "every entry needs a numeric frame."
        matrix = _matrix(entry.get("to_reference"))
        if matrix is None and entry.get("from_reference") is not None:
            inverse = _matrix(entry.get("from_reference"))
            matrix = _inverse_3x3(inverse) if inverse is not None else None
        if matrix is None:
            return None, f"frame {frame:g}: pass a 3x3 to_reference or from_reference with a non-zero bottom-right value."
        if frame in parsed:
            return None, f"frame {frame:g} appears twice."
        parsed[frame] = matrix
    return parsed, None


def fusion_planar_tracker_set_track_data(
    node_name: str,
    frames: list[dict[str, Any]],
    reference_frame: float | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Write a Planar Tracker's track from [{frame, to_reference | from_reference}, ...] 3x3
    homographies (same convention as fusion_planar_tracker_get_track_data). Replaces all
    existing track data, so a tracker that has some needs replace=true."""

    operation = "fusion_planar_tracker_set_track_data"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed_tool(operation, comp, node_name, PLANAR)
    if error:
        return error
    parsed, reason = _parse_track_frames(frames)
    if reason:
        return _bad(operation, "INVALID_FRAMES", reason, "Pass [{'frame': 0, 'to_reference': [[1,0,0],[0,1,0],[0,0,1]]}].")
    assert parsed is not None
    spline_name, existing = _track_keys(tool)
    if existing and not replace:
        return _bad(operation, "TRACK_DATA_EXISTS", f"{node_name} already has {len(existing)} tracked frame(s).",
                    "Pass replace=true to overwrite them.", "Writing replaces all track data.")
    ref = _number(reference_frame) if reference_frame is not None else _reference_time(tool, comp)
    if ref is None:
        return _bad(operation, "INVALID_FRAME", "reference_frame must be a number.", "Pass a frame number.")
    width, height = _frame_size(comp)
    keys = {
        frame: {
            1: frame,
            "Flags": {"Linear": True, "LockedY": True},
            "Value": {
                "__ctor": "Matrix", "RefTime": ref, "RefSize": {1: width, 2: height}, "RefAspect": {1: 1.0, 2: 1.0},
                "ToRef": _from_3x3(matrix),
            },
        }
        for frame, matrix in sorted(parsed.items())
    }
    route = "load_settings"
    try:
        with composition_edit_scope(comp, f"Set track data of {node_name}"):
            saved = save_settings(tool)
            spline = saved["Tools"].get(spline_name) if saved and spline_name else None
            if isinstance(spline, dict):
                spline["KeyFrames"] = keys
                if safe_call(tool, "LoadSettings", saved) is False:
                    raise RuntimeError("Fusion returned false from LoadSettings.")
            if len(_track_keys(tool)[1]) != len(keys):
                # No spline, or LoadSettings did not take: paste a new spline and link Track to it.
                route = "paste"
                new_name = _unique_name(comp, f"{_tool_name(tool)}TrackData")
                table = {"Tools": {new_name: {
                    "__ctor": "BezierSpline", "KeyFrames": keys, "PlanarTrackWidth": width, "PlanarTrackHeight": height,
                    "PlanarTrackPixelAspectX": 1.0, "PlanarTrackPixelAspectY": 1.0, "NameSet": True,
                }}}
                active = getattr(comp, "ActiveTool", None)
                safe_call(comp, "SetActiveTool", None)
                try:
                    if safe_call(comp, "Paste", table) is False:
                        raise RuntimeError("Fusion refused the pasted track spline.")
                finally:
                    if active is not None:
                        safe_call(comp, "SetActiveTool", active)
                _, new_spline = _find_tool(comp, new_name)
                spline_value = _find_output(new_spline, "Value")[1] if new_spline is not None else None
                track_input = _input(tool, "Track")
                if spline_value is None or track_input is None or safe_call(track_input, "ConnectTo", spline_value) is False:
                    raise RuntimeError("Could not link Track to the pasted spline.")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_TRACK_DATA_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the track table.",
            suggested_fix="Undo in Fusion if the tracker looks wrong.",
        )
    _, written = _track_keys(tool)
    worst = 0.0
    for frame, matrix in parsed.items():
        got = _to_3x3(((written.get(frame) or {}).get("Value") or {}).get("ToRef") or {})
        if got is None:
            worst = math.inf
            break
        want = [[value / matrix[2][2] for value in row] for row in matrix]
        worst = max(worst, max(abs(got[r][c] - want[r][c]) for r in range(3) for c in range(3)))
    ok = worst <= 1e-9
    return {
        "success": ok,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "frames_written": len(parsed),
        "reference_frame": ref,
        "route": route,
        "max_readback_error": worst if math.isfinite(worst) else None,
        "warnings": [],
        "errors": [] if ok else ["The written track does not read back as requested."],
        "summary": f"Wrote {len(parsed)} tracked frame(s) to {node_name}.",
    }
