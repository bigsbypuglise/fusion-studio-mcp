"""Camera Tracker and Surface Tracker tools (v0.4 Phase 4).

Live behaviour these tools rely on (Fusion Studio 21.2; FUSION_API_NOTES.md,
"Confirmed Fusion 21.2 Behavior (v0.4 Phase 4)"):

- Camera Tracker (``Dimension.CameraTracker``): image input ``ImageToTrack``, mask input
  ``TrackMask``. ``AutoTrack`` runs as a render job. ``DoSolve`` shows a self-closing
  "Solving frames" progress window, then writes ``Reconstruction`` into the saved
  settings and animates ``SolvedCamera.*`` through six BezierSplines. Solve with no
  tracks opened a modal dialog that froze the bridge, so solving is refused below
  ``MIN_SOLVE_TRACKS`` usable tracks.
- ``RunExporter`` works from a script with no dialog: it builds Camera3D (animated),
  PointCloud3D, a ground-plane Shape3D, LensDistort, Merge3D and Renderer3D per the
  ``Export.*`` checkboxes and points the ``PreviousExport.*`` inputs at them. Pressing it
  again builds a second, separate set; ``UpdatePreviousExport`` changed nothing in probes,
  so it is not offered.
- Surface Tracker: the boundary is ``BoundaryCustom``, a ``BoundaryCollection`` whose
  ``BoundaryPoints[1]`` is a flat list x1, y1, x2, y2, ... (0..1); it round-trips through
  ``comp.Paste``. Its track buttons return True from a script and track nothing, so
  tracking is UI-only on 21.2.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

from fusion_mcp.camera_solve import MIN_SOLVE_TRACKS, solve_summary, tool_entry, track_summary
from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, composition_summary, plain_value, safe_call
from fusion_mcp.safety import add_tool_detached, composition_edit_scope
from fusion_mcp.tools.buttons import fusion_press_button
from fusion_mcp.tools.editing import _active_comp, _find_tool, _node_not_found, _tool_name
from fusion_mcp.tools.settings import save_settings, to_fusion_table
from fusion_mcp.tools.trackers import (
    _bad,
    _confirm,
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

CAMERA_TRACKER = "Dimension.CameraTracker"
SURFACE_TRACKER = "SurfaceTracker"
TRACK_CHANNELS = {"luminance": "Luminance", "red": "Red", "green": "Green", "blue": "Blue"}
SOLVED_CAMERA = {
    "tx": "SolvedCamera.Translate.X",
    "ty": "SolvedCamera.Translate.Y",
    "tz": "SolvedCamera.Translate.Z",
    "rx": "SolvedCamera.Rotate.X",
    "ry": "SolvedCamera.Rotate.Y",
    "rz": "SolvedCamera.Rotate.Z",
}
EXPORT_OPTIONS = {
    "camera": "Export.Camera",
    "image_plane": "Export.EnableCameraImagePlane",
    "point_cloud": "Export.PointCloud",
    "ground_plane": "Export.GroundPlane",
    "renderer": "Export.Renderer",
    "lens_distort": "Export.LensDistort",
}
EXPORT_ALIASES = {"pointcloud": "point_cloud", "renderer3d": "renderer", "groundplane": "ground_plane"}
PREVIOUS_EXPORT = {
    "camera": "PreviousExport.Camera",
    "point_cloud": "PreviousExport.PointCloud",
    "ground_plane": "PreviousExport.GroundPlane",
    "lens_distort": "PreviousExport.LensDistort",
    "renderer": "PreviousExport.Renderer",
}
SURFACE_QUALITY = {"faster": "TrackingQualityFaster", "better": "TrackingQualityBetter"}
MAX_SAMPLES = 2000


def _typed(operation: str, comp: Any, node_name: str, reg_id: str, label: str) -> tuple[Any, dict[str, Any] | None]:
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return None, _node_not_found(operation, node_name, comp)
    actual = attrs_for(tool).get("TOOLS_RegID")
    if actual != reg_id:
        return None, _bad(operation, "WRONG_TOOL_TYPE", f"{node_name} is a {actual} tool, not a {label}.", f"Pass a {label} node.")
    return tool, None


def _entry(tool: Any) -> dict[str, Any]:
    return tool_entry(save_settings(tool), _tool_name(tool) or "")


def _min_length(tool: Any) -> int:
    value = _number(safe_call(tool, "GetInput", "TrackFiltering.MinimumTrackLength"))
    return int(value) if value else 6


def _connected_name(tool: Any, input_id: str) -> str | None:
    link = _input(tool, input_id)
    output = safe_call(link, "GetConnectedOutput") if link is not None else None
    return _tool_name(safe_call(output, "GetTool")) if output is not None else None


def _source_output(operation: str, comp: Any, node_name: str | None, kind: str = "Output") -> tuple[Any, dict[str, Any] | None]:
    if not node_name:
        return None, None
    _, source = _find_tool(comp, node_name)
    if not source:
        return None, _node_not_found(operation, node_name, comp)
    if kind == "Mask":
        outputs = safe_call(source, "GetOutputList") or {}
        for output in (outputs.values() if isinstance(outputs, dict) else []):
            if attrs_for(output).get("OUTS_DataType") in {"Mask", "Image"}:
                return output, None
    else:
        output = _main_output(source)
        if output is not None:
            return output, None
    return None, _bad(operation, "OUTPUT_NOT_FOUND", f"{node_name} has no {kind.lower()} output.", f"Pass a node with a {kind.lower()} output.")


# --------------------------------------------------------------------------- Camera Tracker


def fusion_camera_tracker_create(
    source_node: str | None = None,
    name: str | None = None,
    focal_length_mm: float | None = None,
    film_gate: str | None = None,
    aperture_w_in: float | None = None,
    aperture_h_in: float | None = None,
    refine_focal_length: bool | None = None,
    mask_node: str | None = None,
    track_channel: str | None = None,
    detection_threshold: float | None = None,
    min_feature_separation: float | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a Camera Tracker on ``source_node`` (ImageToTrack), with the camera's focal
    length / film gate / aperture and an optional ``mask_node`` on TrackMask (white =
    tracked area). Run fusion_camera_tracker_auto_track, then _solve."""

    operation = "fusion_camera_tracker_create"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    values: dict[str, Any] = {"OpenConsoleOnSolve": 0.0}
    for key, input_id, value, low in (
        ("focal_length_mm", "Camera.FocalLength", focal_length_mm, 0.0),
        ("aperture_w_in", "Camera.ApertureW", aperture_w_in, 0.0),
        ("aperture_h_in", "Camera.ApertureH", aperture_h_in, 0.0),
        ("detection_threshold", "DetectionThreshold", detection_threshold, 0.0),
        ("min_feature_separation", "MinimumFeatureSeparation", min_feature_separation, 0.0),
    ):
        if value is None:
            continue
        number = _number(value)
        if number is None or number <= low:
            return _bad(operation, "INVALID_VALUE", f"{key} must be a positive number.", f"Fix {key}.")
        values[input_id] = number
    if film_gate is not None:
        if not isinstance(film_gate, str) or not film_gate:
            return _bad(operation, "INVALID_VALUE", "film_gate must be a Fusion film-gate id such as 'BMD_URSA_4K_16x9'.", "Fix film_gate.")
        values["Camera.FilmGate"] = film_gate
    if refine_focal_length is not None:
        values["RefineFocalLength"] = 1.0 if refine_focal_length else 0.0
    if track_channel is not None:
        if track_channel not in TRACK_CHANNELS:
            return _bad(operation, "INVALID_VALUE", f"Unknown track_channel {track_channel!r}.", f"Use one of {sorted(TRACK_CHANNELS)}.")
        values["TrackChannel"] = TRACK_CHANNELS[track_channel]
    image, error = _source_output(operation, comp, source_node)
    if error:
        return error
    mask, error = _source_output(operation, comp, mask_node, "Mask")
    if error:
        return error

    tool = None
    try:
        with composition_edit_scope(comp, "Create Camera Tracker"):
            tool = add_tool_detached(comp, CAMERA_TRACKER, x, y)
            if not tool:
                raise RuntimeError("Fusion returned no Camera Tracker.")
            if name:
                safe_call(tool, "SetAttrs", {"TOOLS_Name": name})
            if image is not None and safe_call(_input(tool, "ImageToTrack"), "ConnectTo", image) is False:
                raise RuntimeError(f"Could not connect {source_node} to ImageToTrack.")
            if mask is not None and safe_call(_input(tool, "TrackMask"), "ConnectTo", mask) is False:
                raise RuntimeError(f"Could not connect {mask_node} to TrackMask.")
            changes = _set_inputs(tool, values)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        if tool is not None:
            safe_call(tool, "Delete")
        return failure(
            operation=operation,
            error_code="CREATE_CAMERA_TRACKER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected part of the setup (e.g. an unknown film gate id).",
            suggested_fix="Check the values; the new tool was removed.",
        ) | {"rolled_back": True}
    assert tool is not None
    _confirm(tool, changes)
    node_name = _tool_name(tool) or CAMERA_TRACKER
    errors = [
        f"{change['input']} reads back {change['after']!r}, asked for {change['requested']!r}."
        for change in changes
        if isinstance(change["requested"], str) and change["after"] != change["requested"]
    ]
    warnings = ["Open Console on Solve is switched off so a solve does not pop up Fusion's console."]
    if image is None:
        warnings.append("No source_node: connect footage to ImageToTrack before tracking.")
    return {
        "success": not errors,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "tool_type": CAMERA_TRACKER,
        "source_node": source_node,
        "mask_node": mask_node,
        "camera": {
            "focal_length_mm": plain_value(safe_call(tool, "GetInput", "Camera.FocalLength")),
            "film_gate": plain_value(safe_call(tool, "GetInput", "Camera.FilmGate")),
            "aperture_w_in": plain_value(safe_call(tool, "GetInput", "Camera.ApertureW")),
            "aperture_h_in": plain_value(safe_call(tool, "GetInput", "Camera.ApertureH")),
        },
        "changes": changes,
        "warnings": warnings,
        "errors": errors,
        "summary": f"Created {node_name}" + (f" on {source_node}" if source_node else "") + ".",
    }


def _require_image(operation: str, tool: Any, node_name: str) -> dict[str, Any] | None:
    if _connected_name(tool, "ImageToTrack") is None:
        return _bad(operation, "NO_INPUT_IMAGE", f"{node_name} has no image on ImageToTrack.", "Connect footage first.",
                    "A Camera Tracker with no image has nothing to track.")
    return None


def fusion_camera_tracker_auto_track(
    node_name: str, confirm: bool = False, wait: bool = True, timeout_s: float = 600.0
) -> dict[str, Any]:
    """Run the Camera Tracker's Auto Track over its track range as a job (confirm=true:
    it replaces the auto tracks). Returns track counts once finished."""

    operation = "fusion_camera_tracker_auto_track"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed(operation, comp, node_name, CAMERA_TRACKER, "Camera Tracker")
    if error:
        return error
    error = _require_image(operation, tool, node_name)
    if error:
        return error
    start = _number((attrs_for(comp) or {}).get("COMPN_RenderStart")) or 0.0
    response = dict(fusion_press_button(node_name, "AutoTrack", at_time=start, confirm=confirm, wait=wait, timeout_s=timeout_s))
    response["operation"] = operation
    if response.get("job", {}).get("state") == "finished":
        tracks = track_summary(_entry(tool).get("TrackSet"), _min_length(tool))
        response["tracks"] = tracks
        if tracks["usable"] < MIN_SOLVE_TRACKS:
            response.setdefault("warnings", []).append(
                f"Only {tracks['usable']} usable track(s); a solve needs {MIN_SOLVE_TRACKS}+. "
                "Lower DetectionThreshold or MinimumFeatureSeparation, or use footage with more texture."
            )
        response["summary"] = f"Auto Track made {tracks['total']} track(s), {tracks['usable']} usable for solving."
    return response


def _camera_path(tool: Any, frames: list[float]) -> list[dict[str, Any]]:
    return [
        {"frame": frame, **{key: plain_value(safe_call(tool, "GetInput", input_id, frame)) for key, input_id in SOLVED_CAMERA.items()}}
        for frame in frames
    ]


def _sample_frames(solve: dict[str, Any], sample_every: float | None) -> list[float]:
    start, end = (solve.get("solve_range") or [None, None])[:2]
    if sample_every is None or start is None or end is None:
        return []
    step = max(float(sample_every), 1.0)
    frames, frame = [], float(start)
    while frame <= end + 1e-9 and len(frames) < MAX_SAMPLES:
        frames.append(frame)
        frame += step
    if frames and frames[-1] != end:
        frames.append(float(end))
    return frames


def fusion_camera_tracker_get_solve_report(
    node_name: str, sample_every: float | None = None
) -> dict[str, Any]:
    """Report a Camera Tracker's tracks (counts, lengths, thinnest frame) and solve
    (average solve error in pixels, converged, locators, focal length, lens, seed frames).
    ``sample_every`` adds the solved camera's position/rotation every N frames."""

    operation = "fusion_camera_tracker_get_solve_report"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed(operation, comp, node_name, CAMERA_TRACKER, "Camera Tracker")
    if error:
        return error
    if sample_every is not None and (_number(sample_every) is None or float(sample_every) <= 0):
        return _bad(operation, "INVALID_VALUE", "sample_every must be a positive number of frames.", "Pass e.g. sample_every=5.")
    entry = _entry(tool)
    tracks = track_summary(entry.get("TrackSet"), _min_length(tool))
    solve = solve_summary(entry.get("Reconstruction"))
    warnings = []
    if not tracks["total"]:
        warnings.append("No tracks yet: run fusion_camera_tracker_auto_track.")
    elif not solve["solved"]:
        warnings.append("Not solved yet: run fusion_camera_tracker_solve.")
    elif not solve["converged"]:
        warnings.append("The solve did not converge; add tracks, mask moving objects, or check the focal length.")
    elif not solve["solve_error_below_1px"]:
        warnings.append("Average solve error is 1 px or more; clean bad tracks (Track Filtering) and solve again.")
    response = {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "source_node": _connected_name(tool, "ImageToTrack"),
        "tracks": tracks,
        "solve": solve,
        "export": {role: _connected_name(tool, input_id) for role, input_id in PREVIOUS_EXPORT.items()},
        "warnings": warnings,
        "errors": [],
    }
    if solve["solved"]:
        response["camera_path"] = _camera_path(tool, _sample_frames(solve, sample_every))
        response["summary"] = (
            f"{node_name}: {tracks['total']} tracks; solve "
            f"{'converged' if solve['converged'] else 'did not converge'}, average error "
            f"{solve['average_solve_error_px']:.4f} px, {solve['locators']} locators."
        )
    else:
        response["summary"] = f"{node_name}: {tracks['total']} tracks; not solved."
    return response


def fusion_camera_tracker_solve(
    node_name: str, confirm: bool = False, wait: bool = True, timeout_s: float = 600.0, allow_risky: bool = False
) -> dict[str, Any]:
    """Solve the camera from the existing tracks as a job (confirm=true: it replaces the
    previous solve). Refused with fewer than 8 usable tracks (Solve without tracks opened
    a bridge-freezing dialog on 21.2). Returns the solve report once finished."""

    operation = "fusion_camera_tracker_solve"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed(operation, comp, node_name, CAMERA_TRACKER, "Camera Tracker")
    if error:
        return error
    error = _require_image(operation, tool, node_name)
    if error:
        return error
    start = _number((attrs_for(comp) or {}).get("COMPN_RenderStart")) or 0.0
    response = dict(fusion_press_button(
        node_name, "DoSolve", at_time=start, confirm=confirm, wait=wait, timeout_s=timeout_s, allow_risky=allow_risky
    ))
    response["operation"] = operation
    if response.get("job", {}).get("state") == "finished":
        report = fusion_camera_tracker_get_solve_report(node_name)
        response["solve"] = report.get("solve")
        response["tracks"] = report.get("tracks")
        response["warnings"] = list(response.get("warnings", [])) + list(report.get("warnings", []))
        response["summary"] = report.get("summary", response.get("summary"))
        if not (report.get("solve") or {}).get("solved"):
            response["success"] = False
            response["errors"] = ["The Solve job ended but Fusion recorded no solve."]
    return response


def _export_flags(include: Any) -> tuple[dict[str, float] | None, str | None]:
    if include is None:
        return {}, None
    if not isinstance(include, dict):
        return None, "include must be an object like {'camera': true, 'point_cloud': true, 'renderer': false}."
    flags: dict[str, float] = {}
    for key, value in include.items():
        role = EXPORT_ALIASES.get(key, key)
        if role == "merge3d":
            continue  # Fusion always builds the Merge3D that joins the exported pieces
        if role not in EXPORT_OPTIONS:
            return None, f"Unknown include key {key!r}; use {sorted(EXPORT_OPTIONS)}."
        if not isinstance(value, bool):
            return None, f"include.{key} must be true or false."
        flags[EXPORT_OPTIONS[role]] = 1.0 if value else 0.0
    return flags, None


def _settled_new_tools(comp: Any, before: set[str], timeout_s: float = 10.0) -> dict[str, str | None]:
    """New tools (name -> registry id) once the count stops changing: Export adds its nodes
    over a moment after the press returns (live 21.2)."""

    deadline = time.time() + timeout_s
    last: dict[str, str | None] = {}
    stable = 0
    while True:
        current = {}
        for tool in (safe_call(comp, "GetToolList", False) or {}).values():
            name = _tool_name(tool)
            if name and name not in before:
                current[name] = attrs_for(tool).get("TOOLS_RegID")
        stable = stable + 1 if current and current == last else 0
        last = current
        if stable >= 2 or time.time() >= deadline:
            return current
        time.sleep(0.5)


def fusion_camera_tracker_export_scene(
    node_name: str, include: dict[str, bool] | None = None, new_export: bool = False
) -> dict[str, Any]:
    """Export the solved scene with Fusion's own Export button: an animated Camera3D,
    PointCloud3D, ground plane, LensDistort, Merge3D and Renderer3D, chosen by ``include``.
    A second export builds a second set; it is refused unless new_export=true."""

    operation = "fusion_camera_tracker_export_scene"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed(operation, comp, node_name, CAMERA_TRACKER, "Camera Tracker")
    if error:
        return error
    flags, reason = _export_flags(include)
    if reason:
        return _bad(operation, "INVALID_INCLUDE", reason, f"Use keys from {sorted(EXPORT_OPTIONS)}.")
    assert flags is not None
    solve = solve_summary(_entry(tool).get("Reconstruction"))
    if not solve.get("solved"):
        return _bad(operation, "NOT_SOLVED", f"{node_name} has no camera solve to export.", "Run fusion_camera_tracker_solve first.",
                    "Export builds the scene from the solve.")
    previous = {role: name for role, input_id in PREVIOUS_EXPORT.items() if (name := _connected_name(tool, input_id))}
    if previous and not new_export:
        return _bad(operation, "EXPORT_EXISTS", f"{node_name} was already exported ({previous}).",
                    "Pass new_export=true to build a second, separate set of nodes.",
                    "Pressing Export again does not update the previous export; it adds new nodes.") | {"previous_export": previous}
    before = _tool_names(comp)
    try:
        with composition_edit_scope(comp, f"Export options on {node_name}"):
            changes = _set_inputs(tool, flags)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="EXPORT_OPTIONS_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion refused an Export option.",
            suggested_fix="Check the include values.",
        )
    _confirm(tool, changes)
    pressed = fusion_press_button(node_name, "RunExporter")
    if not pressed.get("success"):
        return dict(pressed) | {"operation": operation}
    created_tools = _settled_new_tools(comp, before)
    created = sorted(created_tools)
    nodes = [
        {"name": name, "tool_type": reg}
        for name in created
        if (reg := created_tools[name]) and reg != "BezierSpline"
    ]
    roles = {role: _connected_name(tool, input_id) for role, input_id in PREVIOUS_EXPORT.items()}
    merges = [node["name"] for node in nodes if node["tool_type"] == "Merge3D"]
    roles["merge3d"] = merges[0] if merges else None
    errors = [] if nodes else ["Export was pressed but no new nodes appeared."]
    warnings = [
        "Export puts the scene in the Camera Tracker's aligned space (3D Scene Transform); "
        "re-export after changing the alignment."
    ]
    # Live 21.2: with Export.EnableCameraImagePlane = 0 the exported Camera3D still had the
    # tracked image on its ImageInput, rendering as a full-frame image plane. Honour the request.
    image_plane_removed = False
    if (include or {}).get("image_plane") is False and roles.get("camera"):
        _, camera = _find_tool(comp, roles["camera"])
        image_input = _input(camera, "ImageInput") if camera is not None else None
        if image_input is not None and safe_call(image_input, "GetConnectedOutput") is not None:
            with composition_edit_scope(comp, f"Remove image plane from {roles['camera']}"):
                safe_call(image_input, "ConnectTo")
            image_plane_removed = safe_call(image_input, "GetConnectedOutput") is None
            if image_plane_removed:
                warnings.append(f"Fusion wired the tracked image to {roles['camera']}'s image plane anyway; it was disconnected.")
            else:
                errors.append(f"Could not disconnect {roles['camera']}'s image plane.")
    return {
        "success": not errors,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "export_options": {role: plain_value(safe_call(tool, "GetInput", input_id)) for role, input_id in EXPORT_OPTIONS.items()},
        "changes": changes,
        "created_nodes": nodes,
        "roles": roles,
        "animated_splines": len(created) - len(nodes),
        "image_plane_removed": image_plane_removed,
        "warnings": warnings,
        "errors": errors,
        "summary": f"Exported {len(nodes)} node(s) from {node_name}: " + ", ".join(f"{n['name']} ({n['tool_type']})" for n in nodes) + ".",
    }


# --------------------------------------------------------------------------- Surface Tracker


def _boundary(points: Any) -> tuple[dict[int, float] | None, str | None]:
    if not isinstance(points, list) or len(points) < 3:
        return None, "boundary needs 3 or more points like [{'x': 0.3, 'y': 0.3}, ...]."
    flat: dict[int, float] = {}
    for index, point in enumerate(points):
        xy = _xy(point)
        if xy is None or not all(0.0 <= value <= 1.0 for value in xy):
            return None, f"boundary[{index}] needs x and y in 0..1 (origin bottom-left)."
        flat[2 * index + 1], flat[2 * index + 2] = xy
    return flat, None


def _saved_boundary(tool: Any) -> list[list[float]]:
    saved = save_settings(tool) or {}
    entry = (saved.get("Tools") or {}).get(_tool_name(tool) or "", {})
    value = ((entry.get("Inputs") or {}).get("BoundaryCustom") or {}).get("Value") or {}
    points = (value.get("BoundaryPoints") or {}).get(1) or {}
    numbers = [points[key] for key in sorted(k for k in points if isinstance(k, int))]
    return [[round(numbers[i], 6), round(numbers[i + 1], 6)] for i in range(0, len(numbers) - 1, 2)]


def fusion_surface_tracker_create(
    source_node: str | None = None,
    boundary: list[dict[str, float]] | None = None,
    name: str | None = None,
    overlay_node: str | None = None,
    quality: str | None = None,
    motion_range: float | None = None,
    mesh_rigidity: float | None = None,
    point_limit: float | None = None,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, Any]:
    """Create a Surface Tracker on ``source_node`` with a ``boundary`` polygon (0..1 image
    coordinates) and optional ``overlay_node``. Tracking it is UI-only on Fusion 21.2:
    press Track Forward in Fusion's Inspector; the track buttons do nothing from scripts."""

    operation = "fusion_surface_tracker_create"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if name is not None and not _valid_new_name(comp, name):
        return _bad(operation, "INVALID_NODE_NAME", f"Name {name!r} is empty or already used.", "Pick a unique name or omit it.")
    flat, reason = _boundary(boundary)
    if reason:
        return _bad(operation, "INVALID_BOUNDARY", reason, "Pass boundary=[{'x': 0.3, 'y': 0.3}, {'x': 0.7, 'y': 0.3}, ...].")
    assert flat is not None and boundary is not None
    inputs: dict[str, Any] = {
        "BoundaryCustom": {
            "__ctor": "Input",
            "Value": {"__ctor": "BoundaryCollection", "NumPositiveBounds": 1, "BoundaryPoints": {1: flat}},
        }
    }
    if quality is not None:
        if quality not in SURFACE_QUALITY:
            return _bad(operation, "INVALID_QUALITY", f"Unknown quality {quality!r}.", f"Use one of {sorted(SURFACE_QUALITY)}.")
        inputs["TrackingQuality"] = {"__ctor": "Input", "Value": {"__ctor": "FuID", 1: SURFACE_QUALITY[quality]}}
    for key, input_id, value in (
        ("motion_range", "MotionRange", motion_range),
        ("mesh_rigidity", "MeshRigidity", mesh_rigidity),
        ("point_limit", "PointNumberLimit", point_limit),
    ):
        if value is None:
            continue
        number = _number(value)
        if number is None or number < 0:
            return _bad(operation, "INVALID_VALUE", f"{key} must be a non-negative number.", f"Fix {key}.")
        inputs[input_id] = {"__ctor": "Input", "Value": number}
    image, error = _source_output(operation, comp, source_node)
    if error:
        return error
    overlay, error = _source_output(operation, comp, overlay_node)
    if error:
        return error

    node_name = name or _unique_name(comp, "SurfaceTracker")
    table = to_fusion_table({"Tools": {node_name: {"__ctor": SURFACE_TRACKER, "Inputs": inputs}}})
    before = _tool_names(comp)
    tool = None
    try:
        with composition_edit_scope(comp, f"Create Surface Tracker {node_name}"):
            active = getattr(comp, "ActiveTool", None)
            safe_call(comp, "SetActiveTool", None)  # Paste wires into the active tool otherwise
            try:
                if safe_call(comp, "Paste", table) is False:
                    raise RuntimeError("Fusion returned false from comp.Paste(surface tracker settings).")
            finally:
                if active is not None:
                    safe_call(comp, "SetActiveTool", active)
            created = [
                item for item in (safe_call(comp, "GetToolList", False) or {}).values()
                if _tool_name(item) not in before and attrs_for(item).get("TOOLS_RegID") == SURFACE_TRACKER
            ]
            if not created:
                raise RuntimeError("The pasted Surface Tracker did not appear.")
            tool = created[0]
            if image is not None and safe_call(_input(tool, "Input"), "ConnectTo", image) is False:
                raise RuntimeError(f"Could not connect {source_node} to Input.")
            if overlay is not None and safe_call(_input(tool, "Overlay"), "ConnectTo", overlay) is False:
                raise RuntimeError(f"Could not connect {overlay_node} to Overlay.")
            _place(comp, tool, x, y)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        _delete_new(comp, before)
        return failure(
            operation=operation,
            error_code="CREATE_SURFACE_TRACKER_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the Surface Tracker settings table.",
            suggested_fix="Check the boundary and values; nothing was left in the comp.",
        ) | {"rolled_back": True}
    assert tool is not None
    final_name = _tool_name(tool) or node_name
    stored = _saved_boundary(tool)
    wanted = [[round(flat[2 * i + 1], 6), round(flat[2 * i + 2], 6)] for i in range(len(boundary))]
    errors = []
    if len(stored) != len(wanted) or any(abs(a - b) > 1e-6 for p, q in zip(stored, wanted) for a, b in zip(p, q)):
        errors.append(f"The boundary reads back as {stored}, asked for {wanted}.")
    quality_now = plain_value(safe_call(tool, "GetInput", "TrackingQuality"))
    if quality is not None and quality_now != SURFACE_QUALITY[quality]:
        errors.append(f"TrackingQuality reads back {quality_now!r}, asked for {SURFACE_QUALITY[quality]!r}.")
    warnings = []
    if image is None:
        warnings.append("No source_node: connect footage to Input before tracking.")
    return {
        "success": not errors,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": final_name,
        "tool_type": SURFACE_TRACKER,
        "source_node": source_node,
        "overlay_node": overlay_node,
        "boundary": stored,
        "quality": next((key for key, value in SURFACE_QUALITY.items() if value == quality_now), quality_now),
        "tracking_from_script": True,
        "next_step": f"fusion_surface_tracker_track('{final_name}', confirm=true)",
        "warnings": warnings,
        "errors": errors,
        "summary": f"Created {final_name} with a {len(stored)}-point boundary" + (f" on {source_node}" if source_node else "") + ".",
    }


SURFACE_DIRECTIONS = {"forward": "TrackForward", "reverse": "TrackReverse", "bidirectional": "TrackBidirectional"}
STAGE_BOUNDS, STAGE_MESH, STAGE_TRACK = 0.0, 1.0, 2.0
MESH_TIMEOUT_S = 15.0


def _tracked_range(tool: Any) -> tuple[float, float] | None:
    """``TrackedRange`` as (first, last) frame, or None before a mesh exists (it reads -1, -1)."""

    value = plain_value(safe_call(tool, "GetInput", "TrackedRange"))
    if not isinstance(value, dict):
        return None
    first, last = _number(value.get(1, value.get("1"))), _number(value.get(2, value.get("2")))
    if first is None or last is None or (first < 0 and last < 0):
        return None
    return first, last


def _wait_for_range(tool: Any, done: Any, timeout_s: float) -> tuple[float, float] | None:
    deadline = time.time() + timeout_s
    current = _tracked_range(tool)
    while not done(current) and time.time() < deadline:
        time.sleep(0.25)
        current = _tracked_range(tool)
    return current


def _set_stage(comp: Any, tool: Any, stage: float) -> None:
    with composition_edit_scope(comp, "Surface Tracker stage"):
        if safe_call(tool, "SetInput", "ProcessStage", stage) is False:
            raise RuntimeError(f"Fusion returned false from SetInput('ProcessStage', {stage}).")


def fusion_surface_tracker_track(
    node_name: str,
    direction: str = "forward",
    start_frame: float | None = None,
    confirm: bool = False,
    replace: bool = False,
    wait: bool = True,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    """Track a Surface Tracker over the render range (forward from the start, reverse from the
    end, or bidirectional from start_frame). Prepares the tool the way the Inspector does: views
    it, builds the mesh at the start frame (Mesh stage), switches to the Track stage, then presses
    the track button as a job. confirm=true is required. A tool that already holds tracking data
    is re-tracked only with replace=true; its settings are saved to a backup .setting first and the
    mesh is regenerated."""

    operation = "fusion_surface_tracker_track"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    tool, error = _typed(operation, comp, node_name, SURFACE_TRACKER, "Surface Tracker")
    if error:
        return error
    if _connected_name(tool, "Input") is None:
        return _bad(operation, "NO_INPUT_IMAGE", f"{node_name} has no image on Input.", "Connect footage first.",
                    "A Surface Tracker with no image has nothing to track.")
    if direction not in SURFACE_DIRECTIONS:
        return _bad(operation, "INVALID_DIRECTION", f"Unknown direction {direction!r}.", f"Use one of {sorted(SURFACE_DIRECTIONS)}.")
    if not _saved_boundary(tool):
        return _bad(operation, "NO_BOUNDARY", f"{node_name} has no boundary.",
                    "Create it with fusion_surface_tracker_create(boundary=[...]).", "The tracker meshes the area inside its boundary.")
    attrs = attrs_for(comp) or {}
    range_start = _number(attrs.get("COMPN_RenderStart")) or 0.0
    range_end = _number(attrs.get("COMPN_RenderEnd"))
    range_end = range_start if range_end is None else range_end
    start = _number(start_frame) if start_frame is not None else (range_end if direction == "reverse" else range_start)
    if start is None or not range_start <= start <= range_end:
        return _bad(operation, "INVALID_FRAME", f"start_frame {start_frame!r} is outside the render range {range_start:g}-{range_end:g}.",
                    "Pass a frame inside the render range, or omit start_frame.")
    if confirm is not True:
        return failure(
            operation=operation,
            error_code="CONFIRMATION_REQUIRED",
            error_message=f"Tracking {node_name} {direction} renders every frame of the range; pass confirm=true.",
            likely_cause="Tracking is long-running and changes the tool's mesh and track data.",
            suggested_fix="Retry with confirm=true.",
        )
    existing = _tracked_range(tool)
    has_track = existing is not None and existing[1] > existing[0]
    if has_track and replace is not True:
        return failure(
            operation=operation,
            error_code="TRACK_DATA_EXISTS",
            error_message=f"{node_name} already holds tracking data for frames {existing[0]:g}-{existing[1]:g}.",
            likely_cause="Re-tracking regenerates the mesh and discards the existing track.",
            suggested_fix="Pass replace=true to re-track (the old settings are saved to a backup .setting first).",
        ) | {"tracked_range": list(existing)}

    prepared: dict[str, Any] = {"start_frame": start, "replaced_range": list(existing) if has_track else None}
    try:
        if has_track:
            backup = Path(tempfile.gettempdir()) / "fusion_mcp_backups" / f"{node_name}_{time.strftime('%Y%m%d_%H%M%S')}.setting"
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not safe_call(tool, "SaveSettings", str(backup)) or not backup.is_file():
                return _bad(operation, "BACKUP_FAILED", f"Could not save {node_name}'s settings to {backup}.",
                            "Check the temp folder is writable, then retry.")
            prepared["backup_path"] = str(backup)
        comp.CurrentTime = start
        comp.SetActiveTool(tool)
        frame = getattr(comp, "CurrentFrame", None)
        if frame is None or safe_call(frame, "ViewOn", tool, 1) is False:
            raise RuntimeError("No viewer to view the Surface Tracker in; it only meshes and tracks while viewed.")
        time.sleep(0.5)
        _set_stage(comp, tool, STAGE_MESH)
        if has_track:
            safe_call(tool, "SetInput", "RegenerateMesh", 1, start)
        mesh = _wait_for_range(tool, lambda r: r is not None and r[0] == r[1] == start, MESH_TIMEOUT_S)
        if mesh is None or mesh[0] != start:
            return failure(
                operation=operation,
                error_code="MESH_NOT_BUILT",
                error_message=f"{node_name} built no mesh at frame {start:g} within {MESH_TIMEOUT_S:g} s (TrackedRange {mesh}).",
                likely_cause="The boundary covers too little texture, lies outside the image, or no viewer is open.",
                suggested_fix="Check the boundary and the input image, keep a viewer open, then retry.",
                partial_changes=[{"node": node_name, "ProcessStage": "Mesh"}],
            ) | {"prepared": prepared}
        _set_stage(comp, tool, STAGE_TRACK)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        return failure(
            operation=operation,
            error_code="PREPARE_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion refused to view the tool or change its stage.",
            suggested_fix="Open a viewer in Fusion and retry.",
        ) | {"prepared": prepared}

    response = dict(fusion_press_button(
        node_name, SURFACE_DIRECTIONS[direction], at_time=start, confirm=True, wait=wait, timeout_s=timeout_s
    ))
    response["operation"] = operation
    response["direction"] = direction
    response["prepared"] = prepared
    if response.get("job", {}).get("state") == "finished":
        want = (range_start, range_end) if direction == "bidirectional" or start in (range_start, range_end) else None
        done = (lambda r: r is not None and (r[0], r[1]) == want) if want else (lambda r: r is not None and r[1] > r[0])
        tracked = _wait_for_range(tool, done, 5.0)
        response["tracked_range"] = list(tracked) if tracked else None
        covered = tracked is not None and tracked[0] <= range_start and tracked[1] >= range_end
        response["covers_render_range"] = covered
        if not covered:
            response.setdefault("warnings", []).append(
                f"Tracked frames {tracked} do not cover the render range {range_start:g}-{range_end:g}; "
                "the track may have stopped where the surface left the frame or lost detail."
            )
        response["summary"] = f"Tracked {node_name} {direction}: frames {tracked[0]:g}-{tracked[1]:g}." if tracked else f"{node_name} reports no tracked frames."
    return response
