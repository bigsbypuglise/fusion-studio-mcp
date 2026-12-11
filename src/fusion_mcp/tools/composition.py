"""Fusion composition settings, frame, and save tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    composition_summary,
    current_time_for,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.editing import _active_comp, _finite_number


def _valid_frame(value: Any) -> float | None:
    number = _finite_number(value)
    if number is None:
        return None
    return float(number)


def fusion_get_comp_settings() -> dict[str, Any]:
    operation = "fusion_get_comp_settings"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    summary = composition_summary(comp)
    return {
        "success": True,
        "operation": operation,
        "composition": summary,
        "settings": {
            "global_start": summary.get("global_start"),
            "global_end": summary.get("global_end"),
            "render_start": summary.get("render_start"),
            "render_end": summary.get("render_end"),
            "current_time": summary.get("current_time"),
            "width": summary.get("width"),
            "height": summary.get("height"),
            "frame_rate": summary.get("frame_rate"),
            "path": summary.get("path"),
        },
        "warnings": [],
        "errors": [],
        "summary": "Read active composition settings.",
    }


def fusion_set_comp_range(start_frame: Any, end_frame: Any) -> dict[str, Any]:
    operation = "fusion_set_comp_range"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    start = _valid_frame(start_frame)
    end = _valid_frame(end_frame)
    if start is None or end is None or end < start:
        return failure(
            operation=operation,
            error_code="INVALID_COMP_RANGE",
            error_message="Composition range requires finite start/end frames with end >= start.",
            likely_cause="The requested frame range was non-numeric or reversed.",
            suggested_fix="Pass finite numeric start_frame and end_frame values.",
        ) | {"requested_state": {"start_frame": plain_value(start_frame), "end_frame": plain_value(end_frame)}}

    previous = composition_summary(comp)
    requested = {
        "global_start": start,
        "global_end": end,
        "render_start": start,
        "render_end": end,
    }
    try:
        with composition_edit_scope(comp, "Set composition range"):
            safe_call(
                comp,
                "SetAttrs",
                {
                    "COMPN_GlobalStart": start,
                    "COMPN_GlobalEnd": end,
                    "COMPN_RenderStart": start,
                    "COMPN_RenderEnd": end,
                },
            )
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_COMP_RANGE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the composition range update.",
            suggested_fix="Verify the comp is editable and retry.",
        ) | {"previous_state": previous, "requested_state": requested}

    return _stateful_success(
        operation,
        comp,
        previous,
        requested,
        composition_summary(comp),
        f"Set composition range to {start}-{end}.",
    )


def fusion_get_current_frame() -> dict[str, Any]:
    operation = "fusion_get_current_frame"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    frame = current_time_for(comp)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "current_frame": plain_value(frame),
        "warnings": [],
        "errors": [],
        "summary": f"Current frame is {plain_value(frame)}.",
    }


def fusion_set_current_frame(frame: Any) -> dict[str, Any]:
    operation = "fusion_set_current_frame"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    frame_value = _valid_frame(frame)
    if frame_value is None:
        return failure(
            operation=operation,
            error_code="INVALID_FRAME",
            error_message="frame must be a finite number.",
            likely_cause="The requested frame was non-numeric, boolean, NaN, or infinity.",
            suggested_fix="Pass a finite frame number.",
        ) | {"requested_state": {"frame": plain_value(frame)}}

    previous = current_time_for(comp)
    requested = {"frame": frame_value}
    try:
        with composition_edit_scope(comp, "Set current frame"):
            setattr(comp, "CurrentTime", frame_value)
            safe_call(comp, "SetAttrs", {"COMPN_CurrentTime": frame_value})
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_CURRENT_FRAME_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the current frame update.",
            suggested_fix="Verify the comp timeline is editable and retry.",
        ) | {"previous_state": previous, "requested_state": requested}

    confirmed = current_time_for(comp)
    return _stateful_success(
        operation,
        comp,
        previous,
        requested,
        {"frame": plain_value(confirmed)},
        f"Set current frame to {frame_value}.",
    )


def fusion_get_comp_path() -> dict[str, Any]:
    operation = "fusion_get_comp_path"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    attrs = attrs_for(comp)
    path = attrs.get("COMPS_FileName") or attrs.get("COMP_FileName")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "path": path,
        "warnings": [] if path else ["The active composition has not been saved to a path yet."],
        "errors": [],
        "summary": f"Composition path is {path!r}.",
    }


def fusion_save_comp(path: str | None = None) -> dict[str, Any]:
    operation = "fusion_save_comp"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    if path is not None and (not isinstance(path, str) or not path.strip()):
        return failure(
            operation=operation,
            error_code="INVALID_SAVE_PATH",
            error_message="path must be a non-empty string when provided.",
            likely_cause="The requested save path was empty or not a string.",
            suggested_fix="Pass an absolute .comp path, or omit path to save the current comp path.",
        ) | {"requested_state": {"path": plain_value(path)}}

    requested_path = str(Path(path).expanduser()) if path else None
    if requested_path and not Path(requested_path).parent.is_dir():
        # A save into a missing folder opens Fusion's "could not be saved" dialog, which
        # blocks every scripting call until a person clicks OK (live 21.2, even locked).
        return failure(
            operation=operation,
            error_code="SAVE_FOLDER_NOT_FOUND",
            error_message=f"The folder for {requested_path} does not exist.",
            likely_cause="The path points into a folder that is missing on this machine.",
            suggested_fix="Create the folder first or choose an existing one.",
        ) | {"requested_state": {"path": requested_path}}
    previous = composition_summary(comp)
    try:
        with composition_edit_scope(comp, "Save composition"):
            if requested_path:
                result = safe_call(comp, "Save", requested_path)
            else:
                result = safe_call(comp, "Save")
            if result is False:
                raise RuntimeError("Fusion returned false from comp.Save().")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SAVE_COMP_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the save path or the comp has no existing path.",
            suggested_fix="Use an absolute writable .comp path.",
        ) | {"previous_state": previous, "requested_state": {"path": requested_path}}

    confirmed = composition_summary(comp)
    return _stateful_success(
        operation,
        comp,
        previous,
        {"path": requested_path},
        confirmed,
        f"Saved composition to {confirmed.get('path') or requested_path!r}.",
    )


def _stateful_success(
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
