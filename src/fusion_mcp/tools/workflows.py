"""Workflow macros (v0.6 Phase 6): one call builds a whole setup from the tested tools.

Each macro runs the same tools an agent would call one by one (``fusion_tracker_create``,
``fusion_planar_tracker_run``, ``fusion_camera_tracker_solve``, ...), so every step keeps its own
edit scope, guards and job handling. A macro checks its arguments, names and ``confirm`` before it
changes anything, then stops at the first step that fails or whose tracking job has not finished,
and reports the nodes it had created (``partial_changes``) and the steps it ran.

- ``fusion_setup_roto``: Magic Mask from stroke points, or a mask shape (polygon, bspline, ellipse,
  rectangle) cut out with a MatteControl and optionally following a tracked feature.
- ``fusion_setup_screen_replace``: Planar Tracker on the screen, tracked, then corner-pins the
  replacement image onto the four screen corners.
- ``fusion_setup_stabilize``: Tracker (match move, Merge "BG only") or Planar Tracker (steady).
- ``fusion_setup_camera_track_scene``: Camera Tracker auto track, solve and scene export.
"""

from __future__ import annotations

from typing import Any, Callable

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, composition_summary
from fusion_mcp.tools.camera_tracker import (
    EXPORT_ALIASES,
    EXPORT_OPTIONS,
    fusion_camera_tracker_auto_track,
    fusion_camera_tracker_create,
    fusion_camera_tracker_export_scene,
    fusion_camera_tracker_solve,
)
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import _active_comp, _find_tool, fusion_set_node_input
from fusion_mcp.tools.magic_mask import fusion_magic_mask_create, fusion_magic_mask_track
from fusion_mcp.tools.masks import fusion_attach_mask_to_track, fusion_create_mask
from fusion_mcp.tools.trackers import (
    _number,
    _unique_name,
    _xy,
    fusion_planar_tracker_create,
    fusion_planar_tracker_run,
    fusion_planar_tracker_set_mode,
    fusion_tracker_create,
    fusion_tracker_run,
    fusion_tracker_stabilize_setup,
)

ROTO_METHODS = ("magic_mask", "polygon", "bspline", "ellipse", "rectangle")
SCREEN_CORNERS = ("top_left", "top_right", "bottom_right", "bottom_left")
STABILIZE_METHODS = ("tracker", "planar")
DEFAULT_EXPORT = ["camera", "point_cloud", "ground_plane", "renderer"]


class StepFailed(Exception):
    def __init__(self, step: str, response: dict[str, Any]) -> None:
        super().__init__(step)
        self.step, self.response = step, response


class Macro:
    """Runs tool calls as named steps and collects what they created."""

    def __init__(self, operation: str, comp: Any) -> None:
        self.operation, self.comp = operation, comp
        self.steps: list[dict[str, Any]] = []
        self.nodes: dict[str, str] = {}
        self.warnings: list[str] = []

    def run(self, step: str, fn: Callable[..., dict[str, Any]], *args: Any, role: str | None = None, **kwargs: Any) -> dict[str, Any]:
        response = fn(*args, **kwargs)
        entry: dict[str, Any] = {"step": step, "operation": response.get("operation"), "success": response.get("success") is True}
        if response.get("summary"):
            entry["summary"] = response["summary"]
        job = response.get("job")
        if isinstance(job, dict):
            entry["job"] = {key: job.get(key) for key in ("job_id", "state", "elapsed_s")}
        self.steps.append(entry)
        self.warnings.extend(f"{step}: {warning}" for warning in response.get("warnings") or [])
        if response.get("success") is not True:
            raise StepFailed(step, response)
        if role and response.get("node_name"):
            self.nodes[role] = response["node_name"]
        if isinstance(job, dict) and job.get("state") not in (None, "finished"):
            raise StepFailed(step, failure(
                operation=str(response.get("operation") or step),
                error_code="JOB_NOT_FINISHED",
                error_message=f"The {step} job is {job.get('state')!r} after the wait (job {job.get('job_id')}).",
                likely_cause="Tracking took longer than timeout_s, or stopped early.",
                suggested_fix="Poll fusion_get_job_status with the job_id, then run the remaining steps by hand, "
                              "or retry the macro with a larger timeout_s on a fresh setup.",
            ) | {"job": job})
        return response

    def failed(self, exc: StepFailed, remaining: list[str]) -> dict[str, Any]:
        response = exc.response
        return failure(
            operation=self.operation,
            error_code=str(response.get("error_code") or "STEP_FAILED"),
            error_message=f"Step {exc.step!r} failed: {response.get('error_message') or 'no message'}",
            likely_cause=str(response.get("likely_cause") or "See step_response."),
            suggested_fix=str(response.get("suggested_fix") or "Fix the cause, delete the partial nodes, and retry."),
            partial_changes=[{"created_node": name, "role": role} for role, name in self.nodes.items()],
        ) | {
            "failed_step": exc.step,
            "step_response": response,
            "steps": self.steps,
            "remaining_steps": remaining,
            "nodes": dict(self.nodes),
            "warnings": self.warnings,
        }

    def done(self, output_node: str, summary: str, **extra: Any) -> dict[str, Any]:
        return {
            "success": True,
            "operation": self.operation,
            "composition": composition_summary(self.comp),
            "nodes": dict(self.nodes),
            "output_node": output_node,
            "steps": self.steps,
            "warnings": self.warnings,
            "errors": [],
            "summary": summary,
        } | extra


def _bad(operation: str, code: str, message: str, fix: str) -> dict[str, Any]:
    return failure(operation=operation, error_code=code, error_message=message,
                   likely_cause="The macro's arguments were checked before any change.", suggested_fix=fix)


def _confirm_needed(operation: str, what: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="CONFIRMATION_REQUIRED",
        error_message=f"{what}; pass confirm=true.",
        likely_cause="The macro runs long tracking jobs over the render range.",
        suggested_fix="Retry with confirm=true, or with track=false to only build the nodes.",
    )


def _start(operation: str, source_node: str, prefix: str | None, default_prefix: str, roles: list[str]) -> tuple[Any, dict[str, str], dict[str, Any] | None]:
    """Active comp, the planned node names {role: name}, or an error. Nothing is changed."""

    comp, error = _active_comp(operation)
    if error:
        return None, {}, error
    assert comp is not None
    if not isinstance(source_node, str) or _find_tool(comp, source_node)[1] is None:
        return comp, {}, _bad(operation, "NODE_NOT_FOUND", f"Source node {source_node!r} was not found.",
                              "Call fusion_list_nodes and pass an existing node name.")
    if prefix is None:
        prefix = _unique_name(comp, default_prefix)
    if not isinstance(prefix, str) or not prefix.strip() or not prefix.replace("_", "").isalnum():
        return comp, {}, _bad(operation, "INVALID_NAME", f"name_prefix {prefix!r} must be letters, digits and _.",
                              "Pass a name_prefix such as 'Shot1Roto', or omit it.")
    names = {role: f"{prefix}_{role}" for role in roles}
    taken = [name for name in names.values() if _find_tool(comp, name)[1] is not None]
    if taken:
        return comp, {}, _bad(operation, "NAME_IN_USE", f"Node name(s) already used: {taken}.", "Pass another name_prefix, or omit it.")
    return comp, names, None


def _range(comp: Any) -> tuple[float, float]:
    attrs = attrs_for(comp) or {}
    start = _number(attrs.get("COMPN_RenderStart")) or 0.0
    end = _number(attrs.get("COMPN_RenderEnd"))
    return start, start if end is None else end


PATTERN_KEYS = ("pattern_width", "pattern_height", "search_width", "search_height")


def _points(value: Any, minimum: int, keep: tuple[str, ...] = ()) -> list[dict[str, Any]] | None:
    """[{x, y}] in 0..1 (dicts or [x, y] pairs), keeping the optional ``keep`` keys."""

    if not isinstance(value, list) or len(value) < minimum:
        return None
    out = []
    for item in value:
        point = _xy(item)
        if point is None or not (0.0 <= point[0] <= 1.0 and 0.0 <= point[1] <= 1.0):
            return None
        extra = {key: item[key] for key in keep if isinstance(item, dict) and key in item}
        out.append({"x": point[0], "y": point[1], **extra})
    return out


# --------------------------------------------------------------------------- roto


def fusion_setup_roto(
    source_node: str,
    method: str = "magic_mask",
    points: list[dict[str, Any]] | None = None,
    center: Any = None,
    width: float | None = None,
    height: float | None = None,
    soft_edge: float | None = None,
    track_point: Any = None,
    reference_frame: float | None = None,
    track: bool = True,
    confirm: bool = False,
    name_prefix: str | None = None,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    """Cut a subject out of ``source_node`` (alpha = the subject).

    - method="magic_mask": ``points`` are Magic Mask strokes [{x, y, positive}] at
      ``reference_frame`` (default: render start); track=true tracks the matte over the range.
      The Magic Mask's output is the cut-out.
    - method="polygon" / "bspline" (``points``) or "ellipse" / "rectangle" (``center``, ``width``,
      ``height``): a mask shape on a MatteControl (Garbage matte inverted, post-multiplied). With
      ``track_point`` {x, y} a Tracker tracks that feature and the mask follows it (offset kept).

    Tracking needs confirm=true; track=false only builds the nodes.
    """

    operation = "fusion_setup_roto"
    if method not in ROTO_METHODS:
        return _bad(operation, "INVALID_METHOD", f"Unknown method {method!r}.", f"Use one of {list(ROTO_METHODS)}.")
    shape_method = method != "magic_mask"
    tracked_shape = shape_method and track_point is not None
    roles = ["MagicMask"] if not shape_method else (["Tracker"] if tracked_shape else []) + ["Mask", "Matte"]
    comp, names, error = _start(operation, source_node, name_prefix, "Roto", roles)
    if error:
        return error
    start, end = _range(comp)
    ref = start if reference_frame is None else _number(reference_frame)
    if ref is None or not start <= ref <= end:
        return _bad(operation, "INVALID_FRAME", f"reference_frame {reference_frame!r} is outside {start:g}-{end:g}.",
                    "Pass a frame inside the render range, or omit it.")
    if method == "magic_mask":
        if not isinstance(points, list) or not points:
            return _bad(operation, "INVALID_POINTS", "magic_mask needs stroke points [{x, y, positive}].",
                        "Pass points=[{'x': 0.5, 'y': 0.5, 'positive': true}].")
    elif method in ("polygon", "bspline") and _points(points, 3) is None:
        return _bad(operation, "INVALID_POINTS", f"{method} needs 3+ points in 0..1.", "Pass points=[{'x':..,'y':..}, ...].")
    elif method in ("ellipse", "rectangle") and (_xy(center) is None or _number(width) is None or _number(height) is None):
        return _bad(operation, "INVALID_SHAPE", f"{method} needs center {{x, y}}, width and height (0..1).",
                    "Pass center={'x': 0.5, 'y': 0.5}, width=0.2, height=0.3.")
    if tracked_shape and _points([track_point], 1) is None:
        return _bad(operation, "INVALID_POINTS", f"track_point {track_point!r} must be {{x, y}} in 0..1.", "Pass track_point={'x':..,'y':..}.")
    runs_track = track and (method == "magic_mask" or tracked_shape)
    if runs_track and confirm is not True:
        return _confirm_needed(operation, f"Roto of {source_node} tracks every frame of {start:g}-{end:g}")

    macro = Macro(operation, comp)
    try:
        if method == "magic_mask":
            remaining = ["create Magic Mask", "track Magic Mask"]
            macro.run("create Magic Mask", fusion_magic_mask_create, source_node, points=points, name=names["MagicMask"],
                      reference_frame=ref, role="MagicMask")
            remaining.pop(0)
            if track:
                direction = "forward" if ref == start else "reverse" if ref == end else "forward_then_reverse"
                macro.run("track Magic Mask", fusion_magic_mask_track, names["MagicMask"], direction=direction,
                          confirm=True, timeout_s=timeout_s)
            return macro.done(names["MagicMask"], f"Magic Mask roto of {source_node}: {names['MagicMask']}"
                              + (" (tracked)." if track else " (not tracked yet)."))

        remaining = (["create Tracker", "track feature"] if tracked_shape else []) + ["create MatteControl", "create mask"] \
            + (["attach mask to track"] if tracked_shape else [])
        if tracked_shape:
            tp = _points([track_point], 1, PATTERN_KEYS)[0]  # type: ignore[index]
            macro.run("create Tracker", fusion_tracker_create, [{**tp, "pattern_frame": ref}], source_node=source_node,
                      name=names["Tracker"], role="Tracker")
            remaining.pop(0)
            if track:
                direction = "forward" if ref == start else "reverse" if ref == end else "bidirectional"
                macro.run("track feature", fusion_tracker_run, names["Tracker"], direction=direction, start_frame=ref,
                          confirm=True, timeout_s=timeout_s)
            remaining.pop(0)
        macro.run("create MatteControl", fusion_create_node, "MatteControl", name=names["Matte"], role="Matte")
        macro.run("connect source", fusion_connect_nodes, source_node, "Output", names["Matte"], "Background")
        for input_name in ("Garbage.MaskInverted", "PostMultiplyImage"):
            macro.run(f"set {input_name}", fusion_set_node_input, names["Matte"], input_name, 1)
        remaining.pop(0)
        shape: dict[str, Any] = {"points": _points(points, 3), "space": "image"} if method in ("polygon", "bspline") else \
            {"center": center, "width": width, "height": height}
        macro.run("create mask", fusion_create_mask, method, name=names["Mask"], frame=ref, soft_edge=soft_edge,
                  attach_to=names["Matte"], attach_input="Garbage.Matte", **shape)
        macro.nodes["Mask"] = names["Mask"]
        remaining.pop(0)
        if tracked_shape:
            macro.run("attach mask to track", fusion_attach_mask_to_track, names["Mask"], names["Tracker"], keep_offset=True)
        return macro.done(names["Matte"], f"{method} roto of {source_node}: {names['Mask']} on {names['Matte']}"
                          + (f", following {names['Tracker']}." if tracked_shape else "."))
    except StepFailed as exc:
        return macro.failed(exc, remaining)


# --------------------------------------------------------------------------- screen replace


def fusion_setup_screen_replace(
    plate_node: str,
    corners: dict[str, Any],
    replacement_node: str,
    region: list[dict[str, Any]] | None = None,
    reference_frame: float | None = None,
    motion_type: str = "perspective",
    track: bool = True,
    confirm: bool = False,
    name_prefix: str | None = None,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    """Replace a screen (or any flat surface) in ``plate_node`` with ``replacement_node``.

    ``corners`` {top_left, top_right, bottom_right, bottom_left: {x, y}} are the screen's corners at
    ``reference_frame`` (default: render start), in 0..1 image coordinates. A Planar Tracker tracks
    ``region`` (default: the corner quad) over the render range, then corner-pins the replacement
    onto the screen; the tracker's output is the finished plate. confirm=true is needed to track;
    track=false only builds the tracker.
    """

    operation = "fusion_setup_screen_replace"
    comp, names, error = _start(operation, plate_node, name_prefix, "ScreenReplace", ["PlanarTracker"])
    if error:
        return error
    if _find_tool(comp, replacement_node)[1] is None:
        return _bad(operation, "NODE_NOT_FOUND", f"Replacement node {replacement_node!r} was not found.",
                    "Pass the node holding the new screen image.")
    if not isinstance(corners, dict) or set(corners) != set(SCREEN_CORNERS) or any(_points([corners[c]], 1) is None for c in SCREEN_CORNERS):
        return _bad(operation, "INVALID_CORNERS", "corners needs top_left, top_right, bottom_right, bottom_left as {x, y} in 0..1.",
                    "Pass corners={'top_left': {'x': .3, 'y': .7}, ...}.")
    quad = [_points([corners[c]], 1)[0] for c in SCREEN_CORNERS]  # type: ignore[index]
    track_region = quad if region is None else _points(region, 3)
    if track_region is None:
        return _bad(operation, "INVALID_REGION", "region needs 3+ points in 0..1.", "Omit region to track the screen quad.")
    start, end = _range(comp)
    ref = start if reference_frame is None else _number(reference_frame)
    if ref is None or not start <= ref <= end:
        return _bad(operation, "INVALID_FRAME", f"reference_frame {reference_frame!r} is outside {start:g}-{end:g}.",
                    "Pass a frame inside the render range, or omit it.")
    if track and confirm is not True:
        return _confirm_needed(operation, f"Screen replace tracks {plate_node} over {start:g}-{end:g}")

    macro = Macro(operation, comp)
    remaining = ["create Planar Tracker", "track plane", "corner pin replacement"]
    try:
        macro.run("create Planar Tracker", fusion_planar_tracker_create, source_node=plate_node, region=track_region,
                  name=names["PlanarTracker"], motion_type=motion_type, reference_frame=ref, role="PlanarTracker")
        remaining.pop(0)
        if track:
            direction = "to_end" if ref == start else "to_start" if ref == end else "bidirectional"
            macro.run("track plane", fusion_planar_tracker_run, names["PlanarTracker"], direction=direction,
                      confirm=True, timeout_s=timeout_s)
        remaining.pop(0)
        macro.run("corner pin replacement", fusion_planar_tracker_set_mode, names["PlanarTracker"], "corner_pin",
                  corner_pin_image=replacement_node,
                  corner_pin_corners={c: [corners[c]["x"] if isinstance(corners[c], dict) else corners[c][0],
                                          corners[c]["y"] if isinstance(corners[c], dict) else corners[c][1]]
                                      for c in SCREEN_CORNERS})
        return macro.done(names["PlanarTracker"], f"{replacement_node} pinned onto the screen in {plate_node} by "
                          f"{names['PlanarTracker']}" + (" (tracked)." if track else " (not tracked yet)."))
    except StepFailed as exc:
        return macro.failed(exc, remaining)


# --------------------------------------------------------------------------- stabilize


def fusion_setup_stabilize(
    source_node: str,
    method: str = "tracker",
    points: list[dict[str, Any]] | None = None,
    rotation: bool = False,
    scaling: bool = False,
    reference: str = "start",
    reference_frame: float | None = None,
    track: bool = True,
    confirm: bool = False,
    name_prefix: str | None = None,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    """Stabilise ``source_node``; the new tracker's output is the steadied plate.

    - method="tracker": ``points`` are features to track [{x, y}] (2+ for rotation or scaling).
      The Tracker runs forward from the render start, then is set to Match Move with Merge
      "BG only", referenced at the start / end / ``reference_frame`` (reference="frame").
    - method="planar": ``points`` are a planar region (3+ points) on a flat surface. The Planar
      Tracker runs forward, then its Steady mode holds the plane as at ``reference_frame``.

    Tracking needs confirm=true; track=false only builds the tracker.
    """

    operation = "fusion_setup_stabilize"
    if method not in STABILIZE_METHODS:
        return _bad(operation, "INVALID_METHOD", f"Unknown method {method!r}.", f"Use one of {list(STABILIZE_METHODS)}.")
    role = "Tracker" if method == "tracker" else "PlanarTracker"
    comp, names, error = _start(operation, source_node, name_prefix, "Stabilize", [role])
    if error:
        return error
    minimum = 1 if method == "tracker" else 3
    if method == "tracker" and (rotation or scaling):
        minimum = 2
    features = _points(points, minimum, PATTERN_KEYS if method == "tracker" else ())
    if features is None:
        return _bad(operation, "INVALID_POINTS",
                    f"method={method!r} needs {minimum}+ points in 0..1" + (" (rotation/scaling need 2)." if minimum == 2 else "."),
                    "Pass points=[{'x':..,'y':..}, ...].")
    if method == "planar" and (rotation or scaling):
        return _bad(operation, "OPTION_NOT_USED", "rotation and scaling apply to method='tracker'; Steady holds the whole plane.",
                    "Omit rotation/scaling.")
    if reference not in ("start", "end", "frame"):
        return _bad(operation, "INVALID_REFERENCE", f"Unknown reference {reference!r}.", "Use start, end or frame.")
    start, end = _range(comp)
    ref = {"start": start, "end": end}.get(reference, _number(reference_frame))
    if ref is None or not start <= ref <= end:
        return _bad(operation, "INVALID_FRAME", f"reference_frame {reference_frame!r} is outside {start:g}-{end:g}.",
                    "Pass reference='frame' with a frame inside the render range.")
    if track and confirm is not True:
        return _confirm_needed(operation, f"Stabilizing {source_node} tracks every frame of {start:g}-{end:g}")

    macro = Macro(operation, comp)
    try:
        if method == "tracker":
            remaining = ["create Tracker", "track features", "stabilize"]
            macro.run("create Tracker", fusion_tracker_create, [{**p, "pattern_frame": start} for p in features],
                      source_node=source_node, name=names[role], role=role)
            remaining.pop(0)
            if track:
                macro.run("track features", fusion_tracker_run, names[role], direction="forward", start_frame=start,
                          confirm=True, timeout_s=timeout_s)
            remaining.pop(0)
            macro.run("stabilize", fusion_tracker_stabilize_setup, names[role], position=True, rotation=rotation,
                      scaling=scaling, reference=reference, reference_frame=ref if reference == "frame" else None)
        else:
            remaining = ["create Planar Tracker", "track plane", "steady"]
            macro.run("create Planar Tracker", fusion_planar_tracker_create, source_node=source_node, region=features,
                      name=names[role], reference_frame=start, role=role)
            remaining.pop(0)
            if track:
                macro.run("track plane", fusion_planar_tracker_run, names[role], direction="to_end", confirm=True,
                          timeout_s=timeout_s)
            remaining.pop(0)
            macro.run("steady", fusion_planar_tracker_set_mode, names[role], "steady", steady_frame=ref)
        return macro.done(names[role], f"{source_node} stabilised by {names[role]} ({method}, reference frame {ref:g})"
                          + ("." if track else "; track it before the output is steady."))
    except StepFailed as exc:
        return macro.failed(exc, remaining)


# --------------------------------------------------------------------------- camera track scene


def fusion_setup_camera_track_scene(
    source_node: str,
    focal_length_mm: float | None = None,
    film_gate: str | None = None,
    mask_node: str | None = None,
    export: list[str] | None = None,
    confirm: bool = False,
    name_prefix: str | None = None,
    timeout_s: float = 900.0,
) -> dict[str, Any]:
    """Camera-track ``source_node`` into a 3D scene: Camera Tracker, Auto Track, Solve, then
    Fusion's Export (default: camera, point cloud, ground plane, renderer). ``focal_length_mm`` /
    ``film_gate`` describe the real camera; ``mask_node`` (white = tracked) keeps moving objects
    out. Stops before solving when too few tracks survive. confirm=true is required.
    Returns the solve error (pixels) and the exported nodes; the renderer is the output.
    """

    operation = "fusion_setup_camera_track_scene"
    comp, names, error = _start(operation, source_node, name_prefix, "CameraTrack", ["CameraTracker"])
    if error:
        return error
    wanted = DEFAULT_EXPORT if export is None else export
    roles = [EXPORT_ALIASES.get(r, r) for r in wanted] if isinstance(wanted, list) else None
    if not roles or any(not isinstance(r, str) or r not in EXPORT_OPTIONS for r in roles):
        return _bad(operation, "INVALID_EXPORT", f"export must be a non-empty list of {sorted(EXPORT_OPTIONS)}.",
                    f"Use items from {sorted(EXPORT_OPTIONS)}.")
    # Every option set explicitly, so a choice left from an earlier export does not leak in.
    include = {role: role in roles for role in EXPORT_OPTIONS}
    if mask_node is not None and _find_tool(comp, mask_node)[1] is None:
        return _bad(operation, "NODE_NOT_FOUND", f"mask_node {mask_node!r} was not found.", "Pass an existing mask node, or omit it.")
    if confirm is not True:
        return _confirm_needed(operation, f"Camera tracking {source_node} auto-tracks and solves the whole range")

    macro = Macro(operation, comp)
    remaining = ["create Camera Tracker", "auto track", "solve", "export scene"]
    try:
        macro.run("create Camera Tracker", fusion_camera_tracker_create, source_node=source_node, name=names["CameraTracker"],
                  focal_length_mm=focal_length_mm, film_gate=film_gate, mask_node=mask_node, role="CameraTracker")
        remaining.pop(0)
        tracked = macro.run("auto track", fusion_camera_tracker_auto_track, names["CameraTracker"], confirm=True, timeout_s=timeout_s)
        remaining.pop(0)
        solved = macro.run("solve", fusion_camera_tracker_solve, names["CameraTracker"], confirm=True, timeout_s=timeout_s)
        remaining.pop(0)
        exported = macro.run("export scene", fusion_camera_tracker_export_scene, names["CameraTracker"], include=include)
        roles = exported.get("roles") or {}
        for key, value in roles.items():
            if isinstance(value, str):
                macro.nodes[f"export_{key}"] = value
        renderer = roles.get("renderer") if isinstance(roles.get("renderer"), str) else names["CameraTracker"]
        solve = solved.get("solve") or {}
        error_px = solve.get("average_solve_error_px", solve.get("solve_error"))
        error_text = f"{error_px:.3f}" if isinstance(error_px, (int, float)) else str(error_px)
        return macro.done(
            renderer,
            f"Camera tracked {source_node}: {tracked.get('tracks', {}).get('usable')} usable tracks, "
            f"solve error {error_text} px; scene exported.",
            tracks=tracked.get("tracks"),
            solve=solve,
            exported=exported.get("created_nodes"),
        )
    except StepFailed as exc:
        return macro.failed(exc, remaining)
