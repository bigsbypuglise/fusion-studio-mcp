"""Composition lifecycle (new / open), Loader creation and a capability report.

These tools never close or overwrite a composition: ``comp.Close()`` on a
modified comp opens a "save changes?" dialog that blocks the scripting bridge
(live-confirmed on Fusion Studio 21.2), so closing stays a manual step.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fusion_mcp.dialogs import check_dialogs, fusion_modal_state
from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    _target_failure,
    attrs_for,
    composition_summary,
    connect_to_fusion,
    find_fusion_library_path,
    import_fusionscript,
    plain_value,
    safe_call,
)
from fusion_mcp.resolve_bridge import get_target, target_summary
from fusion_mcp.safety import add_tool_detached, composition_edit_scope
from fusion_mcp.tools.editing import _active_comp, _find_tool, _tool_name

# Phase 0 capability table (Fusion Studio 21.2, Windows); see FUSION_API_NOTES.md.
CAPABILITIES: dict[str, dict[str, str]] = {
    "polygon_mask_points": {"status": "scriptable", "route": "fusion_create_mask / fusion_set_mask_shape (static Polyline dict)"},
    "polygon_mask_keyframes": {"status": "scriptable", "route": "fusion_animate_mask / fusion_edit_mask_points (Polyline[frame] = dict)"},
    "bspline_mask_points": {"status": "settings-only", "route": "fusion_set_mask_shape / fusion_animate_mask via LoadSettings; in-between frames not readable"},
    "multipoly_masks": {"status": "scriptable", "route": "fusion_multipoly_add_shape (AddPolygon; per-shape PaintMode)"},
    "ellipse_rectangle_masks": {"status": "scriptable", "route": "fusion_create_mask; Rectangle Height is height-relative, Ellipse width-relative"},
    "bitmap_masks": {"status": "scriptable", "route": "fusion_mask_from_matte_sequence (Loader or image node -> BitmapMask)"},
    "mask_chains": {"status": "scriptable", "route": "fusion_connect_mask / fusion_create_mask combine_with, paint_mode on the receiving mask"},
    "mask_follows_tracker": {"status": "scriptable", "route": "fusion_attach_mask_to_track: Center <- UnsteadyPosition (expression keeps offset)"},
    "mask_follows_planar": {"status": "scriptable", "route": "fusion_attach_mask_to_track: PlanarTransform on the tracker's Track spline"},
    "point_number_links": {"status": "scriptable", "route": "fusion_link_input"},
    "point_tracking": {"status": "scriptable", "route": "fusion_tracker_create (pattern slots, IsAI=False) + fusion_tracker_run; 0.01 px forward/reverse"},
    "tracker_operations": {"status": "scriptable", "route": "fusion_tracker_set_operation / _stabilize_setup / _link_output (steady drift 0 px)"},
    "intellitrack": {"status": "not-reliable", "route": "stalls under scripting on 21.2; fusion_tracker_create never adds it"},
    "tracker_path_import": {"status": "settings-only", "route": "fusion_tracker_create points[].path (new tracker) / fusion_tracker_set_path (existing path)"},
    "planar_tracking": {"status": "scriptable", "route": "fusion_planar_tracker_*: TrackerType Point; needs a stationary full-frame input; < 0.5 px"},
    "planar_modes": {"status": "scriptable", "route": "Track / Steady / CornerPin; Stabilize needs ComputeStabilization (not offered)"},
    "planar_track_data": {"status": "settings-only", "route": "fusion_planar_tracker_get/set_track_data: Track spline Matrix keys (ToRef, column-major)"},
    "create_planar_transform_button": {"status": "not-scriptable", "route": "returns True, creates nothing; fusion_planar_tracker_create_planar_transform builds it"},
    "magic_mask_strokes": {"status": "scriptable", "route": "fusion_magic_mask_create (pasted MagicMaskStrokes spline; positive/negative points)"},
    "magic_mask_tracking": {"status": "scriptable", "route": "fusion_magic_mask_track forward/reverse (IoU >= 0.999 vs ground truth); fusion_magic_mask_status"},
    "magic_mask_finesse": {"status": "scriptable", "route": "fusion_magic_mask_set_finesse; applies to tracked frames without a re-track"},
    "camera_tracker": {"status": "scriptable", "route": "fusion_camera_tracker_create/_auto_track/_solve/_get_solve_report (synthetic dolly; solve refused below 8 tracks)"},
    "camera_tracker_export": {"status": "scriptable", "route": "fusion_camera_tracker_export_scene (RunExporter); UpdatePreviousExport not offered"},
    "surface_tracker": {"status": "scriptable", "route": "fusion_surface_tracker_create, then fusion_surface_tracker_track (views the tool, builds the mesh, sets the Track stage, presses the track button)"},
    "workflow_macros": {"status": "scriptable", "route": "fusion_setup_roto / _screen_replace / _stabilize / _camera_track_scene chain the tools above; stop at the first failed step or unfinished job"},
    "modal_dialog_detection": {"status": "windows-only", "route": "main window disabled while a modal is open (Fusion, or Resolve on a Resolve target)"},
    "resolve_fusion_comps": {"status": "scriptable", "route": "resolve_import/export/load_fusion_comp, resolve_target_fusion_page_comp (fusion_* tools on a Resolve comp)"},
    "resolve_clip_operations": {"status": "scriptable", "route": "resolve_stabilize_clip, resolve_smart_reframe (needs scaleToCrop), resolve_create_fusion_clip"},
    "resolve_magic_mask": {"status": "needs-strokes", "route": "resolve_create_magic_mask runs analysis only; strokes must be drawn on the Color page"},
}

STUDIO_ONLY_TOOLS = ("MagicMask", "Dimension.CameraTracker", "SurfaceTracker", "Dimension.PlanarTracker")


def _fusion(operation: str) -> tuple[Any | None, dict[str, Any] | None]:
    dialog_error, _ = check_dialogs(operation)
    if dialog_error:
        return None, dialog_error
    try:
        import_fusionscript()
        fusion = connect_to_fusion()
    except Exception as exc:  # noqa: BLE001
        target_failure = _target_failure(operation, exc)
        if target_failure:
            return None, target_failure
        return None, failure(
            operation=operation,
            error_code="FUSION_SCRIPT_IMPORT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion's scripting module failed to load in this Python runtime.",
            suggested_fix="Set FUSION_SCRIPT_LIB to the folder holding fusionscript (.so on macOS, .pyd on Windows).",
        )
    if not fusion:
        return None, failure(
            operation=operation,
            error_code="FUSION_NOT_RUNNING",
            error_message="Could not connect to a running standalone Fusion instance.",
            likely_cause="Fusion Studio is closed or scripting is unavailable.",
            suggested_fix="Open standalone Fusion Studio, then retry.",
        )
    return fusion, None


def _refuse_on_resolve_target(operation: str) -> dict[str, Any] | None:
    if get_target() is None:
        return None
    return failure(
        operation=operation,
        error_code="RESOLVE_TARGET_ACTIVE",
        error_message="fusion_* tools are targeting a Resolve comp; this tool opens comps in Fusion Studio.",
        likely_cause="resolve_target_fusion_page_comp is in effect.",
        suggested_fix="Call resolve_target_fusion_page_comp(clear=true) first, or use resolve_import_fusion_comp.",
    ) | {"fusion_target": target_summary()}


def fusion_new_comp(start_frame: int = 0, end_frame: int = 100) -> dict[str, Any]:
    operation = "fusion_new_comp"
    refused = _refuse_on_resolve_target(operation)
    if refused:
        return refused
    fusion, error = _fusion(operation)
    if error:
        return error
    if not isinstance(start_frame, int) or not isinstance(end_frame, int) or end_frame < start_frame:
        return failure(
            operation=operation,
            error_code="INVALID_FRAME_RANGE",
            error_message="start_frame and end_frame must be integers with end_frame >= start_frame.",
            likely_cause="The frame range was reversed or not whole numbers.",
            suggested_fix="Pass e.g. start_frame=0, end_frame=100.",
        )
    # NewComp(quiet, autoclose, hidden): quiet=False shows it, autoclose=True, hidden=False.
    comp = safe_call(fusion, "NewComp", False, True, False)
    if not comp:
        return failure(
            operation=operation,
            error_code="NEW_COMP_FAILED",
            error_message="Fusion did not return a new composition.",
            likely_cause="Fusion is busy or showing a dialog.",
            suggested_fix="Check Fusion's window and retry.",
        )
    safe_call(
        comp,
        "SetAttrs",
        {
            "COMPN_GlobalStart": start_frame,
            "COMPN_GlobalEnd": end_frame,
            "COMPN_RenderStart": start_frame,
            "COMPN_RenderEnd": end_frame,
        },
    )
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "warnings": [],
        "errors": [],
        "summary": f"Created a new composition ({start_frame}-{end_frame}); it is now active.",
    }


def fusion_open_comp(path: str) -> dict[str, Any]:
    operation = "fusion_open_comp"
    refused = _refuse_on_resolve_target(operation)
    if refused:
        return refused
    fusion, error = _fusion(operation)
    if error:
        return error
    comp_path = Path(str(path)).expanduser()
    if comp_path.suffix.lower() != ".comp" or not comp_path.is_file():
        return failure(
            operation=operation,
            error_code="COMP_FILE_NOT_FOUND",
            error_message=f"{comp_path} is not an existing .comp file.",
            likely_cause="The path is wrong or not a Fusion composition.",
            suggested_fix="Pass an absolute path to an existing .comp file.",
        ) | {"requested_state": {"path": str(comp_path)}}
    comp = safe_call(fusion, "LoadComp", str(comp_path), True)
    if not comp:
        return failure(
            operation=operation,
            error_code="OPEN_COMP_FAILED",
            error_message=f"Fusion could not open {comp_path.name}.",
            likely_cause="The file is damaged, from a newer Fusion, or Fusion is showing a dialog.",
            suggested_fix="Open it by hand in Fusion to see the error.",
        ) | {"requested_state": {"path": str(comp_path)}}
    missing = []
    for tool in (safe_call(comp, "GetToolList", False, "Loader") or {}).values():
        clip = safe_call(tool, "GetInput", "Clip")
        if isinstance(clip, str) and clip and not os.path.exists(clip):
            missing.append({"node": _tool_name(tool), "clip": clip})
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "missing_media": missing,
        "warnings": [f"{len(missing)} Loader(s) point to missing files."] if missing else [],
        "errors": [],
        "summary": f"Opened {comp_path.name}.",
    }


def fusion_add_loader(
    path: str,
    name: str | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    operation = "fusion_add_loader"
    dialog_error, dialog_warnings = check_dialogs(operation)
    if dialog_error:
        return dialog_error
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    media = Path(str(path)).expanduser()
    if not media.exists():
        return failure(
            operation=operation,
            error_code="MEDIA_NOT_FOUND",
            error_message=f"{media} does not exist.",
            likely_cause="The path is wrong or the drive is not mounted.",
            suggested_fix="Pass an absolute path to an existing image sequence frame or movie file.",
        ) | {"requested_state": {"path": str(media)}}
    if name and _find_tool(comp, name)[1] is not None:
        return failure(
            operation=operation,
            error_code="NODE_NAME_EXISTS",
            error_message=f"A node named {name!r} already exists.",
            likely_cause="Names must be unique in a composition.",
            suggested_fix="Choose another name or omit it.",
        )
    try:
        with composition_edit_scope(comp, "Add Loader"):
            # Detached: an auto-placed tool would otherwise be wired to the active tool.
            tool = add_tool_detached(comp, "Loader", x, y)
            if not tool:
                raise RuntimeError("Fusion returned no tool from AddTool('Loader').")
            tool.SetInput("Clip", str(media))
            if name:
                tool.SetAttrs({"TOOLS_Name": name})
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="ADD_LOADER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the Loader or its clip path.",
            suggested_fix="Try loading the file by hand in Fusion.",
        )
    attrs = attrs_for(tool)
    clip_attrs = {key: plain_value(value) for key, value in attrs.items() if key.startswith("TOOLIT_Clip") or key.startswith("TOOLST_Clip")}
    warnings = list(dialog_warnings)
    if not attrs.get("TOOLST_Clip_Name"):
        warnings.append("Fusion did not report clip metadata; the format may be unsupported.")
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": _tool_name(tool),
        "clip": clip_attrs,
        "warnings": warnings,
        "errors": [],
        "summary": f"Added Loader {_tool_name(tool)} for {media.name}.",
    }


def fusion_probe_capabilities() -> dict[str, Any]:
    """Report this Fusion's version, licence-gated tools and the known capability table.

    Read-only: checks the tool registry rather than creating tools.
    """

    operation = "fusion_probe_capabilities"
    modal = fusion_modal_state()
    response: dict[str, Any] = {
        "success": True,
        "operation": operation,
        "library_path": find_fusion_library_path(),
        "modal_dialog_detection": modal,
        "capabilities": CAPABILITIES,
        "capability_source": "Phase 0-4 and 6 on Fusion Studio 21.2, Phase 5 on Resolve Studio 21.2.1 (Windows); see FUSION_API_NOTES.md",
        "warnings": [],
        "errors": [],
    }
    if modal.get("modal_open"):
        response["warnings"].append("Fusion is showing a modal dialog; live checks were skipped.")
        response["summary"] = "Capability table returned; Fusion is blocked by a dialog."
        return response
    fusion, error = _fusion(operation)
    if error:
        response["warnings"].append(error["error_message"])
        response["summary"] = "Capability table returned; could not reach Fusion for live checks."
        return response
    version = safe_call(fusion, "GetVersion")
    registry = safe_call(fusion, "GetRegList") or {}
    present: set[str] = set()
    for item in registry.values() if isinstance(registry, dict) else []:
        try:
            reg_id = attrs_for(item).get("REGS_ID")
        except Exception:  # noqa: BLE001 - two registry entries raise UnicodeDecodeError on 21.2
            continue
        if reg_id:
            present.add(str(reg_id))
    response["fusion_version"] = plain_value(version)
    response["studio_tools_registered"] = {tool_id: tool_id in present for tool_id in STUDIO_ONLY_TOOLS}
    response["mocha_ofx_installed"] = any("mocha" in reg_id.lower() for reg_id in present)
    if not all(response["studio_tools_registered"].values()):
        response["warnings"].append("Some Studio-only tools are not registered: this may be free Fusion or a limited install.")
    response["summary"] = f"Fusion {plain_value(version)}; {sum(response['studio_tools_registered'].values())}/{len(STUDIO_ONLY_TOOLS)} Studio-only tools registered."
    return response
