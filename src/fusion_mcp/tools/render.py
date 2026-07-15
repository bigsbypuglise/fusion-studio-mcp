"""Saver settings and guarded render controls."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, composition_summary, plain_value, safe_call
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.editing import (
    _active_comp,
    _coerce_input_value,
    _find_input,
    _find_tool,
    _finite_number,
    _input_not_found,
    _node_not_found,
    _tool_name,
)


SUPPORTED_RENDER_EXTENSIONS = {".exr", ".png", ".tif", ".tiff", ".jpg", ".jpeg"}


def fusion_get_saver_settings(node_name: str) -> dict[str, Any]:
    operation = "fusion_get_saver_settings"
    comp, tool, error = _saver_context(operation, node_name)
    if error:
        return error
    assert comp is not None and tool is not None

    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": _tool_name(tool),
        "settings": _saver_settings(tool),
        "warnings": [],
        "errors": [],
        "summary": f"Read Saver settings for {_tool_name(tool)}.",
    }


def fusion_set_saver_settings(node_name: str, settings: dict[str, Any]) -> dict[str, Any]:
    operation = "fusion_set_saver_settings"
    comp, tool, error = _saver_context(operation, node_name)
    if error:
        return error
    assert comp is not None and tool is not None
    if not isinstance(settings, dict) or not settings:
        return failure(
            operation=operation,
            error_code="INVALID_SAVER_SETTINGS",
            error_message="settings must be a non-empty object.",
            likely_cause="The requested Saver settings were empty or not an object.",
            suggested_fix="Pass settings like {'Clip': '/tmp/out.exr'}.",
        ) | {"requested_state": plain_value(settings)}

    prepared: list[dict[str, Any]] = []
    for input_name, value in settings.items():
        input_id, _input_link, input_attrs = _find_input(tool, input_name)
        if not input_id:
            return _input_not_found(operation, node_name, input_name, tool)
        if input_id == "Clip":
            if not isinstance(value, str) or not value.strip():
                return _invalid_clip(operation, value)
            coerced = value
        else:
            coerced, reason = _coerce_input_value(input_attrs, value)
            if reason:
                return failure(
                    operation=operation,
                    error_code="UNSUPPORTED_INPUT_VALUE",
                    error_message=reason,
                    likely_cause="A requested Saver setting does not match the target input type.",
                    suggested_fix="Use exact input IDs and supported scalar/string/FuID values.",
                ) | {"input_id": input_id, "requested_value": plain_value(value)}
        prepared.append(
            {
                "input_id": input_id,
                "requested_value": plain_value(value),
                "coerced_value": coerced,
                "previous_value": plain_value(safe_call(tool, "GetInput", input_id)),
            }
        )

    previous = _saver_settings(tool)
    try:
        with composition_edit_scope(comp, f"Set Saver settings {node_name}"):
            for item in prepared:
                safe_call(tool, "SetInput", item["input_id"], item["coerced_value"])
                item["confirmed_value"] = plain_value(safe_call(tool, "GetInput", item["input_id"]))
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_SAVER_SETTINGS_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected one or more Saver SetInput calls.",
            suggested_fix="Verify the Saver settings manually and retry.",
        ) | {"previous_state": previous, "requested_state": plain_value(settings)}

    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "previous_state": previous,
        "requested_state": plain_value(settings),
        "confirmed_state": _saver_settings(tool),
        "item_results": [{k: v for k, v in item.items() if k != "coerced_value"} for item in prepared],
        "warnings": [],
        "errors": [],
        "summary": f"Updated Saver settings for {_tool_name(tool)}.",
    }


def fusion_validate_render(saver_node: str | None = None, allow_overwrite: bool = False) -> dict[str, Any]:
    operation = "fusion_validate_render"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None

    saver_items = _target_savers(comp, saver_node)
    if isinstance(saver_items, dict):
        return saver_items
    issues: list[dict[str, Any]] = []
    warnings: list[str] = []
    for name, tool in saver_items:
        issues.extend(_validate_saver_output(comp, name, tool, allow_overwrite=allow_overwrite))
        if not _saver_has_connected_image(comp, name):
            issues.append(
                {
                    "severity": "error",
                    "error_code": "SAVER_INPUT_DISCONNECTED",
                    "node_name": name,
                    "message": f"Saver {name!r} has no connected image input.",
                }
            )

    comp_issue = _validate_comp_range(composition_summary(comp))
    if comp_issue:
        issues.append(comp_issue)
    return {
        "success": not any(issue["severity"] == "error" for issue in issues),
        "operation": operation,
        "composition": composition_summary(comp),
        "saver_node": saver_node,
        "issues": issues,
        "warnings": warnings,
        "errors": [issue for issue in issues if issue["severity"] == "error"],
        "summary": f"Render validation found {len(issues)} issue(s).",
    }


def fusion_render(
    start_frame: Any = None,
    end_frame: Any = None,
    saver_node: str | None = None,
    confirm: bool = False,
    allow_overwrite: bool = False,
) -> dict[str, Any]:
    operation = "fusion_render"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if confirm is not True:
        return failure(
            operation=operation,
            error_code="RENDER_CONFIRMATION_REQUIRED",
            error_message="Starting a render requires confirm=true.",
            likely_cause="Render execution can create files and consume compute.",
            suggested_fix="Validate first, then retry with confirm=true.",
        )

    frame_error, start, end = _requested_range(operation, comp, start_frame, end_frame)
    if frame_error:
        return frame_error
    validation: dict[str, Any] | None = None
    if saver_node is None:
        validation = fusion_validate_render(saver_node, allow_overwrite=allow_overwrite)
        if not validation.get("success"):
            return failure(
                operation=operation,
                error_code="RENDER_VALIDATION_FAILED",
                error_message="Render validation failed; render was not started.",
                likely_cause="The comp, Saver, output path, or frame range is invalid.",
                suggested_fix="Fix validation errors and retry.",
            ) | {"validation": validation}

    previous = {"render_start": start, "render_end": end, "saver_node": saver_node}
    requested = {
        "start_frame": start,
        "end_frame": end,
        "saver_node": saver_node,
        "confirm": confirm,
        "allow_overwrite": allow_overwrite,
        "validation": "skipped_for_saver_target" if saver_node else plain_value(validation),
    }
    try:
        if saver_node:
            _internal_id, target_tool = _find_tool(comp, saver_node)
            if not target_tool:
                raise RuntimeError(f"Saver {saver_node!r} was not found.")
            if safe_call(target_tool, "GetAttrs", "TOOLS_RegID") != "Saver":
                raise RuntimeError(f"Node {saver_node!r} is not a Saver.")
            existing_outputs = _existing_outputs_for_tool(target_tool)
            if existing_outputs and not allow_overwrite:
                return failure(
                    operation=operation,
                    error_code="OUTPUT_ALREADY_EXISTS",
                    error_message="Saver output files already exist and allow_overwrite is false.",
                    likely_cause="Rendering would overwrite an existing sequence or file.",
                    suggested_fix="Choose a fresh output folder or retry with allow_overwrite=true.",
                ) | {
                    "previous_state": previous,
                    "requested_state": requested,
                    "existing_outputs": existing_outputs,
                }
            transaction = _canonical_saver_render_transaction(comp, target_tool, start, end)
            result = transaction["render_result"]
            generated = transaction["generated_outputs"]
            wait_state = transaction["wait_state"]
        else:
            transaction = None
            result = _call_render(comp, start, end)
            if result is False:
                raise RuntimeError("Fusion returned false from Render.")
            wait_state = _wait_for_render(comp)
        if not wait_state["completed"]:
            raise TimeoutError("Timed out waiting for Fusion render to finish.")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="RENDER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected or failed the synchronous render call.",
            suggested_fix="Verify the comp renders manually in Fusion.",
        ) | {"previous_state": previous, "requested_state": requested}

    if saver_node:
        assert transaction is not None
    else:
        generated = _wait_for_outputs(comp, saver_node)
        transaction = None
    if not generated:
        return failure(
            operation=operation,
            error_code="RENDER_OUTPUT_MISSING",
            error_message="Fusion reported render completion but no expected output files were found.",
            likely_cause="The Saver Clip may be readable as text while its internal Clip object has an empty frame span, or Fusion skipped Saver file output.",
            suggested_fix="Inspect the Saver Clip state in the saved .comp; avoid rewriting Clip immediately before render.",
        ) | {
            "previous_state": previous,
            "requested_state": requested,
            "confirmed_state": {
                "wait_state": wait_state,
                "transaction": plain_value(transaction),
            },
        }
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "previous_state": previous,
        "requested_state": requested,
        "confirmed_state": {
            "wait_state": wait_state,
            "transaction": plain_value(transaction),
            "generated_outputs": generated,
        },
        "warnings": [],
        "errors": [],
        "summary": f"Rendered frames {start}-{end}.",
    }


def fusion_get_render_status() -> dict[str, Any]:
    operation = "fusion_get_render_status"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    attrs = attrs_for(comp)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "rendering": bool(attrs.get("COMPB_Rendering")),
        "last_frame_rendered": attrs.get("COMPN_LastFrameRendered"),
        "last_frame_time": attrs.get("COMPN_LastFrameTime"),
        "average_frame_time": attrs.get("COMPN_AverageFrameTime"),
        "time_remaining": attrs.get("COMPN_TimeRemaining"),
        "warnings": ["Fusion render status is attr-based; fusion_render waits for COMPB_Rendering to clear."],
        "errors": [],
        "summary": "Read Fusion render status attrs.",
    }


def fusion_abort_render(confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_abort_render"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if confirm is not True:
        return failure(
            operation=operation,
            error_code="ABORT_CONFIRMATION_REQUIRED",
            error_message="Aborting a render requires confirm=true.",
            likely_cause="Abort requests are destructive to an in-progress render.",
            suggested_fix="Retry with confirm=true if a render is active.",
        )
    previous = fusion_get_render_status()
    try:
        result = safe_call(comp, "AbortRender")
        if result is False:
            raise RuntimeError("Fusion returned false from AbortRender.")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="ABORT_RENDER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion did not expose or accept AbortRender in this context.",
            suggested_fix="If rendering is active, abort manually in Fusion.",
        ) | {"previous_state": previous}
    return {
        "success": True,
        "operation": operation,
        "previous_state": previous,
        "confirmed_state": fusion_get_render_status(),
        "warnings": [],
        "errors": [],
        "summary": "Abort render requested.",
    }


def _saver_context(operation: str, node_name: str) -> tuple[Any | None, Any | None, dict[str, Any] | None]:
    comp, error = _active_comp(operation)
    if error:
        return None, None, error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return comp, None, _node_not_found(operation, node_name, comp)
    if safe_call(tool, "GetAttrs", "TOOLS_RegID") != "Saver":
        return comp, None, failure(
            operation=operation,
            error_code="NODE_NOT_SAVER",
            error_message=f"Node {node_name!r} is not a Saver.",
            likely_cause="The requested node is another tool type.",
            suggested_fix="Pass the exact name of a Saver node.",
        ) | {"node_name": node_name}
    return comp, tool, None


def _saver_settings(tool: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {"tool_type": safe_call(tool, "GetAttrs", "TOOLS_RegID")}
    for input_id in ("Clip", "CreateDir", "SaveAlpha", "OutputFormat", "Depth"):
        value = safe_call(tool, "GetInput", input_id)
        if value is not None:
            settings[input_id] = plain_value(value)
    if "Clip" not in settings:
        settings["Clip"] = plain_value(safe_call(tool, "GetInput", "Clip"))
    return settings


def _target_savers(comp: Any, saver_node: str | None) -> list[tuple[str, Any]] | dict[str, Any]:
    if saver_node:
        _, tool = _find_tool(comp, saver_node)
        if not tool:
            return _node_not_found("fusion_validate_render", saver_node, comp)
        if safe_call(tool, "GetAttrs", "TOOLS_RegID") != "Saver":
            return failure(
                operation="fusion_validate_render",
                error_code="NODE_NOT_SAVER",
                error_message=f"Node {saver_node!r} is not a Saver.",
                likely_cause="The requested render target is not a Saver.",
                suggested_fix="Pass a Saver node name or omit saver_node.",
            )
        return [(saver_node, tool)]
    savers = []
    for node in safe_call(comp, "GetToolList", False, "Saver").values():
        savers.append((_tool_name(node), node))
    if not savers:
        return failure(
            operation="fusion_validate_render",
            error_code="SAVER_NOT_FOUND",
            error_message="No Saver nodes were found in the active composition.",
            likely_cause="Standalone Fusion renders file outputs through Saver nodes.",
            suggested_fix="Create and connect a Saver node before rendering.",
        )
    return savers


def _validate_saver_output(comp: Any, name: str, tool: Any, *, allow_overwrite: bool = False) -> list[dict[str, Any]]:
    del comp
    clip = safe_call(tool, "GetInput", "Clip")
    issues: list[dict[str, Any]] = []
    if not isinstance(clip, str) or not clip.strip():
        issues.append({"severity": "error", "error_code": "INVALID_SAVER_CLIP", "node_name": name, "message": "Saver Clip is empty or not a string."})
        return issues
    path = Path(clip).expanduser()
    if not path.is_absolute():
        issues.append({"severity": "error", "error_code": "INVALID_SAVER_CLIP", "node_name": name, "path": str(path), "message": "Saver Clip must be an absolute path."})
    if not path.parent.exists():
        issues.append({"severity": "error", "error_code": "OUTPUT_DIRECTORY_MISSING", "node_name": name, "path": str(path.parent), "message": "Saver output directory does not exist."})
    if path.suffix.lower() not in SUPPORTED_RENDER_EXTENSIONS:
        issues.append({"severity": "error", "error_code": "UNSUPPORTED_RENDER_FORMAT", "node_name": name, "extension": path.suffix, "message": "Saver Clip extension is not in the supported render allowlist."})
    existing_outputs = _existing_outputs_for_clip(path)
    if existing_outputs and not allow_overwrite:
        issues.append(
            {
                "severity": "error",
                "error_code": "OUTPUT_ALREADY_EXISTS",
                "node_name": name,
                "path": str(path),
                "existing_outputs": existing_outputs,
                "message": "Saver output files already exist and allow_overwrite is false.",
            }
        )
    return issues


def _saver_has_connected_image(comp: Any, saver_name: str) -> bool:
    _internal_id, tool = _find_tool(comp, saver_name)
    if not tool:
        return False
    _input_id, input_link, _input_attrs = _find_input(tool, "Input")
    return bool(input_link and safe_call(input_link, "GetConnectedOutput"))


def _validate_comp_range(summary: dict[str, Any]) -> dict[str, Any] | None:
    start = summary.get("render_start") if summary.get("render_start") is not None else summary.get("global_start")
    end = summary.get("render_end") if summary.get("render_end") is not None else summary.get("global_end")
    if _finite_number(start) is None or _finite_number(end) is None or float(end) < float(start):
        return {"severity": "error", "error_code": "INVALID_COMP_RANGE", "message": "Composition render range is invalid.", "start": plain_value(start), "end": plain_value(end)}
    return None


def _requested_range(operation: str, comp: Any, start_frame: Any, end_frame: Any) -> tuple[dict[str, Any] | None, float, float]:
    summary = composition_summary(comp)
    start = summary.get("render_start") if start_frame is None else start_frame
    end = summary.get("render_end") if end_frame is None else end_frame
    start_number = _finite_number(start)
    end_number = _finite_number(end)
    if start_number is None or end_number is None or float(end_number) < float(start_number):
        return failure(
            operation=operation,
            error_code="INVALID_RENDER_RANGE",
            error_message="Render range requires finite start/end frames with end >= start.",
            likely_cause="The requested render range was missing, non-numeric, or reversed.",
            suggested_fix="Pass valid start_frame and end_frame values.",
        ) | {"requested_state": {"start_frame": plain_value(start_frame), "end_frame": plain_value(end_frame)}}, 0.0, 0.0
    return None, float(start_number), float(end_number)


def _existing_outputs_for_targets(comp: Any, saver_node: str | None) -> list[str]:
    targets = _target_savers(comp, saver_node)
    if isinstance(targets, dict):
        return []
    existing: list[str] = []
    for _name, tool in targets:
        clip = safe_call(tool, "GetInput", "Clip")
        if not isinstance(clip, str) or not clip:
            continue
        existing.extend(_existing_outputs_for_clip(Path(clip).expanduser()))
    return sorted(set(existing))


def _existing_outputs_for_tool(tool: Any) -> list[str]:
    clip = safe_call(tool, "GetInput", "Clip")
    if not isinstance(clip, str) or not clip:
        return []
    return _existing_outputs_for_clip(Path(clip).expanduser())


def _existing_outputs_for_clip(path: Path) -> list[str]:
    existing: list[str] = []
    if path.exists():
        existing.append(str(path))
    if path.suffix and path.parent.exists():
        existing.extend(str(item) for item in path.parent.glob(f"{path.stem}*{path.suffix}") if item.exists())
    return sorted(set(existing))


def _wait_for_outputs(comp: Any, saver_node: str | None, timeout_seconds: float = 3.0) -> list[str]:
    started = time.monotonic()
    while time.monotonic() - started <= timeout_seconds:
        existing = _existing_outputs_for_targets(comp, saver_node)
        if existing:
            return existing
        time.sleep(0.1)
    return []


def _wait_for_outputs_for_clip(clip: str, timeout_seconds: float = 3.0) -> list[str]:
    path = Path(clip).expanduser()
    started = time.monotonic()
    while time.monotonic() - started <= timeout_seconds:
        existing = []
        if path.exists():
            existing.append(str(path))
        if path.suffix:
            existing.extend(str(item) for item in path.parent.glob(f"{path.stem}*{path.suffix}") if item.exists())
        if existing:
            return sorted(set(existing))
        time.sleep(0.1)
    return []


def _canonical_saver_render_transaction(comp: Any, saver_tool: Any, start: float, end: float) -> dict[str, Any]:
    clip = safe_call(saver_tool, "GetInput", "Clip")
    render_args = {
        "Start": _render_frame_arg(start),
        "End": _render_frame_arg(end),
        "Wait": True,
        "Tool": saver_tool,
        "HiQ": True,
        "MotionBlur": True,
        "Proxy": False,
        "Force": True,
    }
    trace = {
        "comp_locked_before": plain_value(safe_call(comp, "GetAttrs", "COMPB_Locked")),
        "saver_name": plain_value(safe_call(saver_tool, "GetAttrs", "TOOLS_Name")),
        "saver_reg_id": plain_value(safe_call(saver_tool, "GetAttrs", "TOOLS_RegID")),
        "saver_object": repr(saver_tool),
        "clip": plain_value(clip),
        "render_args": {key: (repr(value) if key == "Tool" else plain_value(value)) for key, value in render_args.items()},
    }
    result = safe_call(comp, "Render", render_args)
    generated = _wait_for_outputs_for_clip(clip) if isinstance(clip, str) and clip else []
    trace["comp_locked_after"] = plain_value(safe_call(comp, "GetAttrs", "COMPB_Locked"))
    trace["generated_outputs"] = generated
    return {
        "render_result": plain_value(result),
        "wait_state": {"completed": result is not False, "mode": "render_wait_argument"},
        "generated_outputs": generated,
        "trace": trace,
    }


def _render_frame_arg(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _call_render(comp: Any, start: float, end: float, target_tool: Any | None = None) -> Any:
    options = {"Start": start, "End": end, "HiQ": True, "MotionBlur": True, "Proxy": False, "Force": True, "Wait": True}
    if target_tool is not None:
        options["Tool"] = target_tool
    result = safe_call(comp, "Render", options)
    if result is not None:
        return result
    result = safe_call(comp, "Render", start, end)
    if result is not None:
        return result
    return safe_call(comp, "Render")


def _clip_for_saver(comp: Any, saver_node: str | None) -> str | None:
    if not saver_node:
        return None
    _internal_id, target_tool = _find_tool(comp, saver_node)
    if not target_tool:
        return None
    clip = safe_call(target_tool, "GetInput", "Clip")
    return clip if isinstance(clip, str) and clip else None


def _saver_render_state(comp: Any, saver_node: str | None) -> dict[str, Any]:
    targets = _target_savers(comp, saver_node)
    if isinstance(targets, dict):
        return {"available": False, "error": targets}
    savers = []
    for name, tool in targets:
        _input_id, input_link, _input_attrs = _find_input(tool, "Input")
        connected_output = safe_call(input_link, "GetConnectedOutput") if input_link else None
        savers.append(
            {
                "node_name": name,
                "clip": plain_value(safe_call(tool, "GetInput", "Clip")),
                "pass_through": bool(safe_call(tool, "GetAttrs", "TOOLB_PassThrough")),
                "disabled": bool(safe_call(tool, "GetAttrs", "TOOLB_Locked")),
                "input_connected": bool(connected_output),
            }
        )
    return {"available": True, "savers": savers}


def _wait_for_render(comp: Any, timeout_seconds: float = 120.0, poll_seconds: float = 0.25) -> dict[str, Any]:
    started = time.monotonic()
    samples = 0
    last_attrs: dict[str, Any] = {}
    saw_rendering = False
    while time.monotonic() - started <= timeout_seconds:
        attrs = attrs_for(comp)
        last_attrs = attrs
        samples += 1
        rendering = bool(attrs.get("COMPB_Rendering"))
        saw_rendering = saw_rendering or rendering
        if not rendering and (saw_rendering or samples > 1):
            return {
                "completed": True,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "samples": samples,
                "last_frame_rendered": attrs.get("COMPN_LastFrameRendered"),
            }
        time.sleep(poll_seconds)
    return {
        "completed": False,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "samples": samples,
        "last_attrs": plain_value(last_attrs),
    }


def _invalid_clip(operation: str, value: Any) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="INVALID_SAVER_CLIP",
        error_message="Saver Clip must be a non-empty string path.",
        likely_cause="The requested Clip value was empty or not text.",
        suggested_fix="Use an absolute output path such as /tmp/example.exr.",
    ) | {"requested_value": plain_value(value)}
