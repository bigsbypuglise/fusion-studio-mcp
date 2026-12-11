"""Magic Mask tools (v0.4 Phase 4).

Live behaviour these tools rely on (Fusion Studio 21.2; FUSION_API_NOTES.md,
"Confirmed Fusion 21.2 Behavior (v0.4 Phase 4)"):

- Strokes cannot be written with ``tool.Strokes[frame] = ...`` (it stores empty strokes).
  A Magic Mask pasted with ``comp.Paste`` whose ``Strokes`` input is linked to a
  BezierSpline keyed at the reference frame keeps them. Each key's value is
  ``{"__ctor": "MagicMaskStrokes", "PosStrokes": {1: {1: x, 2: y}, ...}, "NegStrokes": {...}}``
  with points in 0..1 image coordinates, origin bottom-left (like ``Center``).
- The image input must be connected after the paste.
- Tracking is a button press (``TrackForward`` etc.) run as a job; it fills the hidden
  ``ProcessedFramesLow`` / ``ProcessedFramesHigh`` inputs with the tracked range.
- ``SaveSettings`` carries a ``CachePath`` (a local disk-cache file); it is never returned.

Every write runs inside one ``composition_edit_scope``; a failed create is rolled back.
"""

from __future__ import annotations

import re

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, composition_summary, plain_value, safe_call
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.buttons import fusion_press_button
from fusion_mcp.tools.editing import _active_comp, _find_tool, _node_not_found, _tool_name
from fusion_mcp.tools.masks import _input_driven
from fusion_mcp.tools.settings import save_settings, to_fusion_table
from fusion_mcp.tools.trackers import (
    _bad,
    _comp_range,
    _confirm,
    _current_time,
    _delete_new,
    _input,
    _main_output,
    _number,
    _place,
    _set_inputs,
    _tool_names,
    _unique_name,
    _valid_new_name,
    _xy,
)

MAGIC_MASK = "MagicMask"
QUALITY = {"faster": "Faster", "better": "Better"}
DIRECTIONS = {
    "forward": "TrackForward",
    "reverse": "TrackReverse",
    "forward_then_reverse": "TrackBidirectional",
    "one_frame_fwd": "TrackForwardFromCurrentTime",
    "one_frame_back": "TrackReverseFromCurrentTime",
}
# Friendly matte-finesse key -> (input id, kind); kind "number" or "bool".
MATTE_FINESSE = {
    "refine_range": ("RefineRange", "number"),
    "blur": ("MatteBlur", "number"),
    "passes": ("Passes", "number"),
    "erode_dilate": ("ErodeDilate", "number"),
    "gamma": ("MatteGamma", "number"),
    "low": ("LowMatteThreshold", "number"),
    "high": ("High", "number"),
    "restore_fringe": ("RestoreFringe", "number"),
    "invert": ("InvertMatte", "bool"),
    "post_multiply": ("PostMultiplyImage", "bool"),
}
MAX_POINTS = 64


def _magic_mask(operation: str, comp: Any, node_name: str) -> tuple[Any, dict[str, Any] | None]:
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return None, _node_not_found(operation, node_name, comp)
    actual = attrs_for(tool).get("TOOLS_RegID")
    if actual != MAGIC_MASK:
        return None, _bad(operation, "WRONG_TOOL_TYPE", f"{node_name} is a {actual} tool, not a Magic Mask.", "Pass a Magic Mask node.")
    return tool, None


def _points(points: Any) -> tuple[dict[str, dict[int, Any]] | None, str | None]:
    """[{x, y, positive}] -> {"PosStrokes": {...}, "NegStrokes": {...}} (one stroke per point)."""

    if not isinstance(points, list) or not points:
        return None, "points must be a non-empty list like [{'x': 0.4, 'y': 0.5, 'positive': true}]."
    if len(points) > MAX_POINTS:
        return None, f"At most {MAX_POINTS} points."
    strokes: dict[str, dict[int, Any]] = {"PosStrokes": {}, "NegStrokes": {}}
    for index, point in enumerate(points):
        xy = _xy(point) if isinstance(point, (dict, list, tuple)) else None
        if xy is None:
            return None, f"points[{index}] needs numeric x and y (0..1 image coordinates)."
        if not all(0.0 <= value <= 1.0 for value in xy):
            return None, f"points[{index}] is outside the frame; x and y run 0..1 (origin bottom-left)."
        positive = point.get("positive", True) if isinstance(point, dict) else True
        if not isinstance(positive, bool):
            return None, f"points[{index}].positive must be true or false."
        bucket = strokes["PosStrokes" if positive else "NegStrokes"]
        bucket[len(bucket) + 1] = {1: xy[0], 2: xy[1]}
    if not strokes["PosStrokes"]:
        return None, "Give at least one positive point (positive: true) on the object to isolate."
    return strokes, None


def _finesse(values: Any) -> tuple[dict[str, Any] | None, str | None]:
    if values is None:
        return {}, None
    if not isinstance(values, dict):
        return None, "matte_finesse must be an object such as {'blur': 2, 'erode_dilate': -0.01}."
    result: dict[str, Any] = {}
    for key, value in values.items():
        spec = MATTE_FINESSE.get(key)
        if spec is None:
            return None, f"Unknown matte_finesse key {key!r}; use {sorted(MATTE_FINESSE)}."
        input_id, kind = spec
        if kind == "bool":
            if not isinstance(value, bool):
                return None, f"matte_finesse.{key} must be true or false."
            result[input_id] = 1.0 if value else 0.0
        else:
            number = _number(value)
            if number is None:
                return None, f"matte_finesse.{key} must be a number."
            result[input_id] = number
    return result, None


def _strokes_spline(tool: Any) -> Any:
    link = _input(tool, "Strokes")
    output = safe_call(link, "GetConnectedOutput") if link is not None else None
    return safe_call(output, "GetTool") if output is not None else None


def _stroke_keys(tool: Any) -> dict[float, dict[str, int]]:
    """Stroke counts per keyed frame, read from the Strokes spline's saved settings."""

    spline = _strokes_spline(tool)
    if spline is None:
        return {}
    saved = save_settings(spline) or {}
    entry = (saved.get("Tools") or {}).get(_tool_name(spline) or "", {})
    keys: dict[float, dict[str, int]] = {}
    for frame, key in (entry.get("KeyFrames") or {}).items():
        value = key.get("Value") if isinstance(key, dict) else None
        if not isinstance(value, dict):
            continue
        number = _number(frame) if not isinstance(frame, str) else _number(float(frame))
        if number is None:
            continue
        keys[number] = {
            "positive": len(value.get("PosStrokes") or {}),
            "negative": len(value.get("NegStrokes") or {}),
        }
    return keys


PROCESSED_LOW_NOTE = (
    "processed_range comes from Fusion's hidden ProcessedFrames inputs; Fusion does not save the low end "
    "when it is 0 or after a reverse step, so it reads 0. rendered_range (from the console) shows what this "
    "track rendered."
)


def _processed_range(tool: Any) -> list[float] | None:
    """Tracked frame range from the hidden ProcessedFrames inputs, or None before a track."""

    saved = save_settings(tool) or {}
    inputs = ((saved.get("Tools") or {}).get(_tool_name(tool) or "", {}) or {}).get("Inputs") or {}
    high = inputs.get("ProcessedFramesHigh")
    if not isinstance(high, dict) or "Value" not in high:
        return None
    low = inputs.get("ProcessedFramesLow")
    low_value = _number(low.get("Value", 0.0)) if isinstance(low, dict) else 0.0
    high_value = _number(high.get("Value"))
    if high_value is None:
        return None
    return [low_value if low_value is not None else 0.0, high_value]


def fusion_magic_mask_create(
    source_node: str | None = None,
    points: list[dict[str, Any]] | None = None,
    name: str | None = None,
    quality: str = "better",
    reference_frame: float | None = None,
    matte_finesse: dict[str, Any] | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a Magic Mask on ``source_node`` with stroke points at the reference frame.

    ``points`` are [{x, y, positive}] in 0..1 image coordinates (origin bottom-left); each
    point becomes one stroke, positive on the object or negative to exclude. Track it with
    fusion_magic_mask_track afterwards."""

    operation = "fusion_magic_mask_create"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    if quality not in QUALITY:
        return _bad(operation, "INVALID_QUALITY", f"Unknown quality {quality!r}.", f"Use one of {sorted(QUALITY)}.")
    strokes, reason = _points(points)
    if reason:
        return _bad(operation, "INVALID_POINTS", reason, "Pass points=[{'x': 0.4, 'y': 0.5, 'positive': true}].")
    finesse, reason = _finesse(matte_finesse)
    if reason:
        return _bad(operation, "INVALID_MATTE_FINESSE", reason, f"Use keys from {sorted(MATTE_FINESSE)}.")
    assert strokes is not None and finesse is not None
    ref = _number(reference_frame) if reference_frame is not None else _comp_range(comp)[0]
    if ref is None:
        return _bad(operation, "INVALID_FRAME", "reference_frame must be a number.", "Pass a frame number.")
    source_output = None
    if source_node:
        _, source = _find_tool(comp, source_node)
        if not source:
            return _node_not_found(operation, source_node, comp)
        source_output = _main_output(source)
        if source_output is None:
            return _bad(operation, "OUTPUT_NOT_FOUND", f"{source_node} has no image Output.", "Pass an image node.")

    node_name = name or _unique_name(comp, "MagicMask")
    spline_name = f"{node_name}Strokes"
    inputs: dict[str, Any] = {
        "Mode": {"__ctor": "Input", "Value": {"__ctor": "FuID", 1: QUALITY[quality]}},
        "ReferenceTime": {"__ctor": "Input", "Value": ref},
        "UseLegacyMagicMask": {"__ctor": "Input", "Value": 0},
        "Strokes": {"__ctor": "Input", "SourceOp": spline_name, "Source": "Value"},
    }
    for input_id, value in finesse.items():
        inputs[input_id] = {"__ctor": "Input", "Value": value}
    value = {"__ctor": "MagicMaskStrokes", **{kind: items for kind, items in strokes.items() if items}}
    table = to_fusion_table({
        "Tools": {
            node_name: {"__ctor": MAGIC_MASK, "Inputs": inputs},
            spline_name: {
                "__ctor": "BezierSpline",
                "KeyFrames": {ref: {1: 0, "Flags": {"Linear": True, "LockedY": True}, "Value": value}},
            },
        }
    })

    before = _tool_names(comp)
    tool = None
    try:
        with composition_edit_scope(comp, f"Create Magic Mask {node_name}"):
            active = getattr(comp, "ActiveTool", None)
            safe_call(comp, "SetActiveTool", None)  # Paste wires into the active tool otherwise
            try:
                if safe_call(comp, "Paste", table) is False:
                    raise RuntimeError("Fusion returned false from comp.Paste(magic mask settings).")
            finally:
                if active is not None:
                    safe_call(comp, "SetActiveTool", active)
            created = [
                item for item in (safe_call(comp, "GetToolList", False) or {}).values()
                if _tool_name(item) not in before and attrs_for(item).get("TOOLS_RegID") == MAGIC_MASK
            ]
            if not created:
                raise RuntimeError("The pasted Magic Mask did not appear.")
            tool = created[0]
            if source_output is not None and safe_call(_input(tool, "Input"), "ConnectTo", source_output) is False:
                raise RuntimeError(f"Could not connect {source_node} to the Magic Mask's Input.")
            _place(comp, tool, x, y)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        _delete_new(comp, before)
        return failure(
            operation=operation,
            error_code="CREATE_MAGIC_MASK_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the Magic Mask settings table.",
            suggested_fix="Check the points and matte_finesse values; nothing was left in the comp.",
        ) | {"rolled_back": True}

    assert tool is not None
    final_name = _tool_name(tool) or node_name
    keys = _stroke_keys(tool)
    wanted = {"positive": len(strokes["PosStrokes"]), "negative": len(strokes["NegStrokes"])}
    errors = [] if keys.get(ref) == wanted else [f"Asked for strokes {wanted} at frame {ref:g}; Fusion stored {keys or 'none'}."]
    warnings = [] if source_output is not None else ["No source_node: connect an image to the Magic Mask's Input before tracking."]
    return {
        "success": not errors,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": final_name,
        "tool_type": MAGIC_MASK,
        "source_node": source_node,
        "quality": quality,
        "reference_frame": ref,
        "strokes": keys,
        "matte_finesse": {key: plain_value(safe_call(tool, "GetInput", spec[0])) for key, spec in MATTE_FINESSE.items()},
        "warnings": warnings,
        "errors": errors,
        "summary": f"Created {final_name} with {wanted['positive']} positive and {wanted['negative']} negative point(s).",
    }


def fusion_magic_mask_track(
    node_name: str,
    direction: str = "forward",
    start_frame: float | None = None,
    confirm: bool = False,
    wait: bool = True,
    timeout_s: float = 300.0,
) -> dict[str, Any]:
    """Track a Magic Mask as a job: forward / reverse / forward_then_reverse from the
    reference frame, or one_frame_fwd / one_frame_back from the current frame.
    Tracking replaces the tracked matte, so confirm=true."""

    operation = "fusion_magic_mask_track"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _magic_mask(operation, comp, node_name)
    if error:
        return error
    button = DIRECTIONS.get(direction)
    if button is None:
        return _bad(operation, "INVALID_DIRECTION", f"Unknown direction {direction!r}.", f"Use one of {sorted(DIRECTIONS)}.")
    image = _input(tool, "Input")
    if image is None or safe_call(image, "GetConnectedOutput") is None:
        return _bad(operation, "NO_INPUT_IMAGE", f"{node_name} has no image on Input.", "Connect footage first.",
                    "A Magic Mask with no image has nothing to track.")
    if not any(counts["positive"] for counts in _stroke_keys(tool).values()):
        return _bad(operation, "NO_STROKES", f"{node_name} has no positive strokes.",
                    "Create it with fusion_magic_mask_create(points=[...]).",
                    "Magic Mask needs at least one positive stroke to know what to isolate.")
    ref = _number(safe_call(tool, "GetInput", "ReferenceTime"))
    ref = ref if ref is not None else _comp_range(comp)[0]
    default = ref if not direction.startswith("one_frame") else _current_time(comp, ref)
    at = default if start_frame is None else _number(start_frame)
    if at is None:
        return _bad(operation, "INVALID_FRAME", "start_frame must be a number.", "Pass a frame number or omit it.")
    response = dict(fusion_press_button(node_name, button, at_time=at, confirm=confirm, wait=wait, timeout_s=timeout_s))
    response.update({"operation": operation, "node_name": node_name, "direction": direction, "start_frame": at})
    job = response.get("job") or {}
    rendered = _rendered_range(job.get("console") or [])
    if rendered is not None:
        response["rendered_range"] = rendered
    if job.get("state") == "finished":
        response["processed_range"] = _processed_range(tool)
        response.setdefault("warnings", []).append(PROCESSED_LOW_NOTE)
    return response


def _rendered_range(console: list[Any]) -> list[float] | None:
    """Frames the track rendered, from Fusion's 'Render started ... (Range: a to b)' line."""

    for line in console:
        match = re.search(r"Range:\s*(-?[\d.]+)\s*to\s*(-?[\d.]+)", str(line))
        if match:
            return [float(match.group(1)), float(match.group(2))]
    return None


def fusion_magic_mask_status(node_name: str) -> dict[str, Any]:
    """Read a Magic Mask's quality, reference frame, strokes per keyed frame, matte
    finesse values and the frame range tracked so far."""

    operation = "fusion_magic_mask_status"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _magic_mask(operation, comp, node_name)
    if error:
        return error
    image = _input(tool, "Input")
    source = safe_call(image, "GetConnectedOutput") if image is not None else None
    keys = _stroke_keys(tool)
    processed = _processed_range(tool)
    mode = plain_value(safe_call(tool, "GetInput", "Mode"))
    quality = next((key for key, value in QUALITY.items() if value == mode), mode)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "tool_type": MAGIC_MASK,
        "source_node": _tool_name(safe_call(source, "GetTool")) if source is not None else None,
        "quality": quality,
        "reference_frame": plain_value(safe_call(tool, "GetInput", "ReferenceTime")),
        "legacy_mode": bool(safe_call(tool, "GetInput", "UseLegacyMagicMask")),
        "strokes": keys,
        "tracked": processed is not None,
        "processed_range": processed,
        "matte_finesse": {key: plain_value(safe_call(tool, "GetInput", spec[0])) for key, spec in MATTE_FINESSE.items()},
        "warnings": [] if source is not None else ["No image is connected to Input."],
        "errors": [],
        "summary": (
            f"{node_name}: {sum(c['positive'] for c in keys.values())} positive / "
            f"{sum(c['negative'] for c in keys.values())} negative stroke(s); "
            + (f"tracked frames {processed[0]:g}-{processed[1]:g}." if processed else "not tracked yet.")
        ),
    }


def fusion_magic_mask_set_finesse(node_name: str, matte_finesse: dict[str, Any], replace: bool = False) -> dict[str, Any]:
    """Set Magic Mask matte-finesse values (blur, erode_dilate, gamma, ...). An animated
    or linked input is refused unless replace=true."""

    operation = "fusion_magic_mask_set_finesse"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _magic_mask(operation, comp, node_name)
    if error:
        return error
    values, reason = _finesse(matte_finesse)
    if reason or not values:
        return _bad(operation, "INVALID_MATTE_FINESSE", reason or "matte_finesse is empty.", f"Use keys from {sorted(MATTE_FINESSE)}.")
    assert values is not None
    driven = {input_id: how for input_id in values if (how := _input_driven(_input(tool, input_id)))}
    if driven and not replace:
        return _bad(operation, "INPUT_ANIMATED", f"Input(s) {driven} are animated or linked.", "Pass replace=true to overwrite them.")
    try:
        with composition_edit_scope(comp, f"Set matte finesse on {node_name}"):
            changes = _set_inputs(tool, values)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_FINESSE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion refused a value.",
            suggested_fix="Check the value ranges.",
        )
    _confirm(tool, changes)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "changes": changes,
        "warnings": ["Changed matte finesse applies to frames already tracked; no re-track is needed."],
        "errors": [],
        "summary": f"Set {len(changes)} matte-finesse value(s) on {node_name}.",
    }
