"""Live end-to-end tests of the v0.4 Phase 4 tools (Magic Mask, Camera Tracker, Surface
Tracker) against a running Fusion Studio.

Opt in with RUN_FUSION_LIVE_TESTS=1. These tools exist only in Fusion Studio, so the tests
are also marked ``studio_only``. They create new compositions (never closed or saved),
run tracks and solves as jobs and render preview PNGs to the temp folder.

Pass criteria (brief, section 6):
- Magic Mask: one positive point on a synthetic moving shape, tracked 10+ frames, matte
  IoU against the ground-truth alpha > 0.9 on every checked frame.
- Camera Tracker: synthetic dolly (Camera3D trucking past textured planes at several
  depths); average solve error < 1.0 px; the solved camera path is a straight, evenly
  paced truck with no rotation (the solve's scale is free, so the path is compared after
  scaling); the exported camera reprojects solved 3D points onto their 2D tracks within
  2 px in a render.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

from fusion_mcp.camera_solve import marker_at, tool_entry
from fusion_mcp.png import read_png
from fusion_mcp.tools.animation import fusion_set_expression
from fusion_mcp.tools.buttons import fusion_press_button
from fusion_mcp.tools.camera_tracker import (
    fusion_camera_tracker_auto_track,
    fusion_camera_tracker_create,
    fusion_camera_tracker_export_scene,
    fusion_camera_tracker_get_solve_report,
    fusion_camera_tracker_solve,
    fusion_surface_tracker_create,
    fusion_surface_tracker_track,
)
from fusion_mcp.tools.comps import fusion_new_comp
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import _active_comp, _find_tool, fusion_set_node_input
from fusion_mcp.tools.composition import fusion_set_current_frame
from fusion_mcp.tools.magic_mask import (
    fusion_magic_mask_create,
    fusion_magic_mask_set_finesse,
    fusion_magic_mask_status,
    fusion_magic_mask_track,
)
from fusion_mcp.tools.masks import fusion_create_mask
from fusion_mcp.tools.preview import fusion_render_preview_frame
from fusion_mcp.tools.settings import fusion_get_tool_settings, save_settings

pytestmark = [
    pytest.mark.studio_only,
    pytest.mark.skipif(
        os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
        reason="Live Fusion tests create compositions in a running Fusion Studio.",
    ),
]

W, H = 1920, 1080


def _ok(response: dict) -> dict:
    assert response["success"] is True, response
    return response


def _node(tool_id: str, name: str, x: float, y: float, **inputs: float | str) -> None:
    _ok(fusion_create_node(tool_id, name=name, x=x, y=y))
    for input_name, value in inputs.items():
        _ok(fusion_set_node_input(name, input_name, value))


def _render(node: str, frame: float) -> dict:
    return _ok(fusion_render_preview_frame(node, frame=frame))


def _alpha_mask(path: str) -> list[bool]:
    img = read_png(Path(path))
    channels, depth = img["channels"], img["depth"]
    assert channels == 4, "preview PNG has no alpha"
    scale = 255 if depth == 8 else 65535
    mask: list[bool] = []
    for row in img["rows"]:
        values = row if depth == 8 else [int.from_bytes(row[i:i + 2], "big") for i in range(0, len(row), 2)]
        mask.extend(value > scale / 2 for value in values[3::4])
    return mask


def _iou(path_a: str, path_b: str) -> float:
    a, b = _alpha_mask(path_a), _alpha_mask(path_b)
    assert len(a) == len(b)
    inter = sum(1 for x, y in zip(a, b) if x and y)
    union = sum(1 for x, y in zip(a, b) if x or y)
    return inter / union if union else 0.0


# --------------------------------------------------------------------------- Magic Mask

ELLIPSE = (0.3, 0.5, 0.02)  # centre x0, y, dx per frame


def _ellipse_clip(prefix: str) -> str:
    """An orange ellipse moving right over a dark plate; returns the Merge name. The
    ellipse's own Background (alpha = ellipse) is the ground truth, f"{prefix}_Fg"."""

    _ok(fusion_new_comp(0, 12))
    _node("Background", f"{prefix}_Bg", 0, 0, TopLeftRed=0.1, TopLeftGreen=0.1, TopLeftBlue=0.12, TopLeftAlpha=1.0)
    _node("Background", f"{prefix}_Fg", 0, 1, TopLeftRed=0.9, TopLeftGreen=0.3, TopLeftBlue=0.1, TopLeftAlpha=1.0)
    _ok(fusion_create_mask("ellipse", name=f"{prefix}_Ell", width=0.16, height=0.16 * W / H, attach_to=f"{prefix}_Fg"))
    x0, y0, dx = ELLIPSE
    _ok(fusion_set_expression(f"{prefix}_Ell", "Center", f"Point({x0} + {dx}*time, {y0})"))
    _node("Merge", f"{prefix}_Merge", 1, 0)
    _ok(fusion_connect_nodes(f"{prefix}_Bg", "Output", f"{prefix}_Merge", "Background"))
    _ok(fusion_connect_nodes(f"{prefix}_Fg", "Output", f"{prefix}_Merge", "Foreground"))
    return f"{prefix}_Merge"


def test_live_magic_mask_create_track_status_and_finesse() -> None:
    plate = _ellipse_clip("MM")

    # Refusals before any change.
    assert fusion_magic_mask_create(plate, points=[{"x": 0.3, "y": 0.5, "positive": False}])["error_code"] == "INVALID_POINTS"
    assert fusion_magic_mask_create(plate, points=[{"x": 1.3, "y": 0.5}])["error_code"] == "INVALID_POINTS"

    created = _ok(fusion_magic_mask_create(
        plate, points=[{"x": 0.3, "y": 0.5, "positive": True}, {"x": 0.9, "y": 0.9, "positive": False}],
        name="MM_Fwd", quality="better", reference_frame=0,
    ))
    assert created["strokes"] == {0.0: {"positive": 1, "negative": 1}}
    status = _ok(fusion_magic_mask_status("MM_Fwd"))
    assert status["tracked"] is False and status["quality"] == "better" and status["source_node"] == plate

    assert fusion_magic_mask_track("MM_Fwd")["error_code"] == "CONFIRMATION_REQUIRED"
    job = _ok(fusion_magic_mask_track("MM_Fwd", direction="forward", confirm=True))
    assert job["job"]["state"] == "finished", job
    assert job["processed_range"] == [0.0, 12.0], job

    for frame in (0, 4, 8, 12):
        iou = _iou(_render("MM_Fwd", frame)["path"], _render("MM_Fg", frame)["path"])
        print(f"magic mask forward frame {frame}: IoU {iou:.4f}")
        assert iou > 0.9, (frame, iou)
    status = _ok(fusion_magic_mask_status("MM_Fwd"))
    assert status["tracked"] is True and status["processed_range"] == [0.0, 12.0]

    # Matte finesse changes the tracked matte without a re-track.
    before = _render("MM_Fwd", 6)["stats"]["alpha_coverage"]
    changed = _ok(fusion_magic_mask_set_finesse("MM_Fwd", {"erode_dilate": -0.02}))
    assert changed["changes"][0]["after"] == pytest.approx(-0.02)
    after = _render("MM_Fwd", 6)["stats"]["alpha_coverage"]
    print(f"magic mask erode: coverage {before:.5f} -> {after:.5f}")
    assert after < before * 0.9

    # Reverse from a reference frame at the end of the clip.
    _ok(fusion_magic_mask_create(plate, points=[{"x": 0.3 + 0.02 * 12, "y": 0.5}], name="MM_Rev", reference_frame=12))
    job = _ok(fusion_magic_mask_track("MM_Rev", direction="reverse", confirm=True))
    assert job["job"]["state"] == "finished", job
    for frame in (0, 6):
        iou = _iou(_render("MM_Rev", frame)["path"], _render("MM_Fg", frame)["path"])
        print(f"magic mask reverse frame {frame}: IoU {iou:.4f}")
        assert iou > 0.9, (frame, iou)

    # One-frame steps from the current frame (the "FromCurrentTime" buttons track one frame).
    _ok(fusion_magic_mask_create(plate, points=[{"x": 0.3 + 0.02 * 6, "y": 0.5}], name="MM_Step", reference_frame=6))
    _ok(fusion_set_current_frame(6))
    step = _ok(fusion_magic_mask_track("MM_Step", direction="one_frame_fwd", confirm=True))
    assert step["start_frame"] == 6.0 and step["processed_range"][1] == 7.0, step
    _ok(fusion_set_current_frame(7))
    step = _ok(fusion_magic_mask_track("MM_Step", direction="one_frame_fwd", confirm=True))
    assert step["processed_range"][1] == 8.0, step
    print(f"magic mask one-frame steps: processed {step['processed_range']}, rendered {step.get('rendered_range')}")


# --------------------------------------------------------------------------- Camera Tracker

# Noise-textured planes (name, tx, ty, tz, rotate x, scale); the camera trucks along X.
PLANES = [
    ("Back", 0.0, 0.0, -4.0, 0.0, 14.0),
    ("Ground", 0.0, -1.5, 0.0, -90.0, 16.0),
    ("MidL", -1.3, -0.2, 1.0, 0.0, 1.6),
    ("MidR", 1.2, 0.3, 2.2, 0.0, 1.0),
    ("Near", 0.2, -0.9, 3.2, 0.0, 0.6),
]
CAM_X0, CAM_DX = -1.5, 0.1  # truth: camera X = -1.5 + 0.1 * frame, Y 0.3, Z 6, no rotation
END = 30


def _dolly_scene() -> str:
    _ok(fusion_new_comp(0, END))
    _node("Merge3D", "CT_Merge", 6, 0)
    for k, (name, tx, ty, tz, rx, scale) in enumerate(PLANES):
        _node("FastNoise", f"CT_N{name}", 0, k, Detail=10.0, Contrast=3.0, XScale=20.0 + 7 * k, YScale=20.0 + 7 * k,
              Color1Alpha=1.0)
        _node("ImagePlane3D", f"CT_P{name}", 2, k, **{
            "Transform3DOp.Translate.X": tx, "Transform3DOp.Translate.Y": ty, "Transform3DOp.Translate.Z": tz,
            "Transform3DOp.Rotate.X": rx, "Transform3DOp.Scale.X": scale,
        })
        _ok(fusion_connect_nodes(f"CT_N{name}", "Output", f"CT_P{name}", "MaterialInput"))
        _ok(fusion_connect_nodes(f"CT_P{name}", "Output", "CT_Merge", f"SceneInput{k + 1}"))
    _node("Camera3D", "CT_Cam", 4, 6, **{"Transform3DOp.Translate.Y": 0.3, "Transform3DOp.Translate.Z": 6.0})
    _ok(fusion_set_expression("CT_Cam", "Transform3DOp.Translate.X", f"{CAM_X0} + {CAM_DX}*time"))
    _ok(fusion_connect_nodes("CT_Cam", "Output", "CT_Merge", f"SceneInput{len(PLANES) + 1}"))
    _node("Renderer3D", "CT_Render", 7, 0)
    _ok(fusion_connect_nodes("CT_Merge", "Output", "CT_Render", "SceneInput"))
    return "CT_Render"


def _line_fit(points: list[tuple[float, float, float]]) -> tuple[float, float]:
    """(max distance from the best-fit line, max deviation from even spacing), both as a
    fraction of the path length."""

    n = len(points)
    mean = [sum(p[i] for p in points) / n for i in range(3)]
    first, last = points[0], points[-1]
    direction = [last[i] - first[i] for i in range(3)]
    length = math.sqrt(sum(d * d for d in direction))
    unit = [d / length for d in direction]
    worst_off, worst_pace = 0.0, 0.0
    for index, p in enumerate(points):
        rel = [p[i] - mean[i] for i in range(3)]
        along = sum(rel[i] * unit[i] for i in range(3))
        off = math.sqrt(max(sum(r * r for r in rel) - along * along, 0.0))
        worst_off = max(worst_off, off / length)
        expected = sum((first[i] - mean[i]) * unit[i] for i in range(3)) + length * index / (n - 1)
        worst_pace = max(worst_pace, abs(along - expected) / length)
    return worst_off, worst_pace


def test_live_camera_tracker_track_solve_report_and_export() -> None:
    plate = _dolly_scene()
    _ok(fusion_camera_tracker_create(plate, name="CT_Track", focal_length_mm=35.0))

    refused = fusion_camera_tracker_solve("CT_Track", confirm=True)
    assert refused["error_code"] == "NOT_ENOUGH_TRACKS", refused  # no dialog, nothing pressed
    assert fusion_camera_tracker_export_scene("CT_Track")["error_code"] == "NOT_SOLVED"

    tracked = _ok(fusion_camera_tracker_auto_track("CT_Track", confirm=True))
    assert tracked["job"]["state"] == "finished", tracked
    tracks = tracked["tracks"]
    print(f"auto track: {tracks}")
    assert tracks["usable"] >= 20 and tracks["frames"] == [0.0, float(END)]

    solved = _ok(fusion_camera_tracker_solve("CT_Track", confirm=True))
    assert solved["job"]["state"] == "finished", solved
    solve = solved["solve"]
    print(f"solve: {solve}")
    assert solve["converged"] is True
    assert solve["average_solve_error_px"] < 1.0
    assert solve["locators"] >= 20

    report = _ok(fusion_camera_tracker_get_solve_report("CT_Track", sample_every=5))
    assert report["solve"]["average_solve_error_px"] == solve["average_solve_error_px"]
    path = report["camera_path"]
    assert [sample["frame"] for sample in path] == [0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0]
    positions = [(s["tx"], s["ty"], s["tz"]) for s in path]
    off, pace = _line_fit(positions)
    rotation = max(abs(s[axis]) for s in path for axis in ("rx", "ry", "rz"))
    travel = math.dist(positions[0], positions[-1])
    print(f"solved path: off-line {off:.5f}, pace {pace:.5f} of length, max rotation {rotation:.4f} deg, "
          f"travel {travel:.4f} (truth {CAM_DX * END:.1f}, scale is free)")
    assert off < 0.01 and pace < 0.01
    assert rotation < 0.5

    exported = _ok(fusion_camera_tracker_export_scene(
        "CT_Track", include={"camera": True, "image_plane": False, "point_cloud": True, "ground_plane": True,
                             "renderer": True, "lens_distort": False},
    ))
    roles = exported["roles"]
    print(f"export: {exported['created_nodes']}, image plane removed: {exported['image_plane_removed']}")
    for role in ("camera", "point_cloud", "ground_plane", "renderer", "merge3d"):
        assert roles[role], (role, roles)
    again = fusion_camera_tracker_export_scene("CT_Track")
    assert again["error_code"] == "EXPORT_EXISTS"

    # The exported renderer renders the point cloud and ground plane through the camera.
    # The point cloud draws coloured crosses with no alpha; there is no full-frame image plane.
    scene = _render(roles["renderer"], 15)["stats"]
    assert scene["channels"]["red"]["max"] > 0.1 and scene["channels"]["red"]["mean"] < 0.05, scene
    assert scene["alpha_coverage"] < 0.9, scene

    # Reprojection through the exported camera: a small sphere at a solved point lands on
    # that point's 2D track in a render.
    settings = _ok(fusion_get_tool_settings(roles["point_cloud"]))["settings"]
    entry = next(iter(settings["Tools"].values()))
    points = [p for key, p in entry["Positions"].items() if key != "Version" and isinstance(p, dict)]
    comp, _ = _active_comp("test")
    trackset = tool_entry(save_settings(_find_tool(comp, "CT_Track")[1]), "CT_Track")["TrackSet"]
    checked = 0
    _node("Shape3D", "CT_Probe", 10, 2, Shape="SurfaceSphereInputs", **{"SurfaceSphereInputs.Radius": 0.015})
    _node("Merge3D", "CT_ProbeMerge", 11, 2)
    _ok(fusion_connect_nodes(roles["camera"], "Output", "CT_ProbeMerge", "SceneInput1"))
    _ok(fusion_connect_nodes("CT_Probe", "Output", "CT_ProbeMerge", "SceneInput2"))
    _node("Renderer3D", "CT_ProbeRender", 12, 2)
    _ok(fusion_connect_nodes("CT_ProbeMerge", "Output", "CT_ProbeRender", "SceneInput"))
    worst = 0.0
    for point in points:
        name = str(point.get("4", point.get(4, "")))
        if not name.startswith("auto_"):
            continue
        track_id = int(name.split("_")[1])
        frames = [f for f in (0.0, 15.0, 30.0) if marker_at(trackset, track_id, f)]
        if len(frames) < 2:
            continue
        xyz = [float(point.get(str(i), point.get(i))) for i in (1, 2, 3)]
        for axis, value in zip("XYZ", xyz):
            _ok(fusion_set_node_input("CT_Probe", f"Transform3DOp.Translate.{axis}", value))
        for frame in frames:
            stats = _render("CT_ProbeRender", frame)["stats"]
            centroid = stats["alpha_centroid"]
            marker = marker_at(trackset, track_id, frame)
            assert centroid is not None and marker is not None
            error = math.hypot((centroid[0] - marker[0]) * W, (centroid[1] - marker[1]) * H)
            worst = max(worst, error)
            print(f"reprojection {name} frame {frame:g}: {error:.3f} px")
        checked += 1
        if checked == 4:
            break
    assert checked == 4
    assert worst < 2.0, worst


# --------------------------------------------------------------------------- Surface Tracker


def test_live_surface_tracker_create_and_press_guard() -> None:
    _ok(fusion_new_comp(0, 10))
    _node("FastNoise", "ST_Noise", 0, 0, Detail=8.0, Contrast=3.0, XScale=30.0, Color1Alpha=1.0)
    boundary = [{"x": 0.3, "y": 0.3}, {"x": 0.7, "y": 0.3}, {"x": 0.7, "y": 0.7}, {"x": 0.3, "y": 0.7}]
    assert fusion_surface_tracker_create("ST_Noise", boundary=boundary[:2])["error_code"] == "INVALID_BOUNDARY"
    created = _ok(fusion_surface_tracker_create(
        "ST_Noise", boundary=boundary, name="ST_Track", quality="better", motion_range=0.2, mesh_rigidity=0.6,
    ))
    assert created["boundary"] == [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]
    assert created["quality"] == "better" and created["tracking_from_script"] is True

    # A bare button press tracks nothing before the mesh exists, so it is refused.
    refused = fusion_press_button("ST_Track", "TrackForward", at_time=0, confirm=True)
    assert refused["error_code"] == "SURFACE_TRACKER_NOT_READY"

    # The untracked Surface Tracker passes its input through.
    source = _render("ST_Noise", 0)["stats"]["channels"]["red"]["mean"]
    output = _render("ST_Track", 0)["stats"]["channels"]["red"]["mean"]
    print(f"surface tracker pass-through: source {source:.5f}, output {output:.5f}")
    assert abs(source - output) < 0.01


def _red_centroid_x(path: str) -> float | None:
    img = read_png(Path(path))
    step, xs = img["channels"] * img["depth"] // 8, []
    byte = img["depth"] // 8
    for row in img["rows"]:
        for x in range(img["width"]):
            i = x * step
            if row[i] > 200 and row[i + byte] < 60 and row[i + 2 * byte] < 60:
                xs.append(x)
    return sum(xs) / len(xs) / img["width"] if xs else None


def test_live_surface_tracker_tracks_from_a_script() -> None:
    """A noise plate slides right 0.015 of the width per frame; the tracked surface warps a small
    red overlay, which must follow the plate."""

    _ok(fusion_new_comp(0, 10))
    _node("Background", "STT_Bg", 0, 0, TopLeftRed=0.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=1.0)
    _node("FastNoise", "STT_Noise", 0, 1, Detail=8.0, Contrast=3.0, XScale=30.0, Color1Alpha=1.0)
    _node("Transform", "STT_Move", 1, 1, Size=0.6)
    _node("Merge", "STT_Plate", 1, 0)
    _ok(fusion_connect_nodes("STT_Noise", "Output", "STT_Move", "Input"))
    _ok(fusion_connect_nodes("STT_Bg", "Output", "STT_Plate", "Background"))
    _ok(fusion_connect_nodes("STT_Move", "Output", "STT_Plate", "Foreground"))
    _ok(fusion_set_expression("STT_Move", "Center", "Point(0.5 + 0.015*time, 0.5)"))
    _node("Background", "STT_Red", 3, 1, TopLeftRed=1.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=1.0)
    _ok(fusion_create_mask("rectangle", name="STT_Box", center={"x": 0.5, "y": 0.5}, width=0.04, height=0.04, attach_to="STT_Red"))
    boundary = [{"x": 0.4, "y": 0.4}, {"x": 0.6, "y": 0.4}, {"x": 0.6, "y": 0.6}, {"x": 0.4, "y": 0.6}]
    _ok(fusion_surface_tracker_create("STT_Plate", boundary=boundary, name="STT_Track", overlay_node="STT_Red"))
    _ok(fusion_set_node_input("STT_Track", "OverlaySource", "OverlayFrameFirst"))

    assert fusion_surface_tracker_track("STT_Track")["error_code"] == "CONFIRMATION_REQUIRED"
    tracked = _ok(fusion_surface_tracker_track("STT_Track", confirm=True))
    print(f"surface track: {tracked['summary']} job {tracked['job'].get('state')} in {tracked['job'].get('elapsed_s')} s")
    assert tracked["tracked_range"] == [0.0, 10.0] and tracked["covers_render_range"] is True

    _ok(fusion_set_node_input("STT_Track", "ProcessStage", 3.0))  # Result
    errors = []
    for frame in (0, 4, 7, 10):
        x = _red_centroid_x(_render("STT_Track", frame)["path"])
        assert x is not None, frame
        errors.append(abs(x - (0.5 + 0.015 * frame)) * W)
    print(f"overlay vs plate motion, px error per frame: {[round(e, 2) for e in errors]}")
    assert max(errors) < 2.0

    refused = fusion_surface_tracker_track("STT_Track", confirm=True)
    assert refused["error_code"] == "TRACK_DATA_EXISTS"
    redone = _ok(fusion_surface_tracker_track("STT_Track", direction="reverse", confirm=True, replace=True))
    backup = Path(redone["prepared"]["backup_path"])
    assert backup.is_file() and redone["tracked_range"] == [0.0, 10.0]
    backup.unlink()
    _ok(fusion_set_node_input("STT_Track", "ProcessStage", 3.0))
    xs = {f: _red_centroid_x(_render("STT_Track", f)["path"]) for f in (0, 5, 10)}
    assert all(x is not None for x in xs.values()), xs
    reverse = [abs((xs[f] - xs[0]) - 0.015 * f) * W for f in (5, 10)]  # motion relative to frame 0
    print(f"reverse track, overlay px error: {[round(e, 2) for e in reverse]}")
    assert max(reverse) < 2.0

