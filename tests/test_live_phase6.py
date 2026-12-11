"""Live tests for the v0.6 Phase 6 workflow macros.

Opt in with RUN_FUSION_LIVE_TESTS=1. Each test builds a fresh synthetic comp (the same plates the
Phase 3 and 4 tests use, so the truth is known), runs one macro, and checks its finished output
by pixels. Magic Mask and Camera Tracker need Fusion Studio, so those tests are ``studio_only``.
"""

from __future__ import annotations

import os

import pytest

from fusion_mcp.tools.animation import fusion_set_expression
from fusion_mcp.tools.comps import fusion_new_comp
from fusion_mcp.tools.connections import fusion_connect_nodes
from fusion_mcp.tools.inspection import fusion_list_nodes
from fusion_mcp.tools.masks import fusion_create_mask
from fusion_mcp.tools.workflows import (
    fusion_setup_camera_track_scene,
    fusion_setup_roto,
    fusion_setup_screen_replace,
    fusion_setup_stabilize,
)

from test_live_phase4 import ELLIPSE, _dolly_scene, _ellipse_clip, _iou, _render
from test_live_trackers import (
    SQUARE,
    W,
    H,
    _drift,
    _moved,
    _node,
    _ok,
    _px,
    _quad_centroid,
    _square_clip,
    _stats,
    _warped_plate,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests create compositions in a running Fusion Studio.",
)

REGION = [{"x": 0.3, "y": 0.3}, {"x": 0.7, "y": 0.3}, {"x": 0.7, "y": 0.7}, {"x": 0.3, "y": 0.7}]


def _node_count() -> int:
    return len(_ok(fusion_list_nodes())["nodes"])


# --------------------------------------------------------------------------- roto


@pytest.mark.studio_only
def test_live_setup_roto_magic_mask() -> None:
    plate = _ellipse_clip("R6M")
    points = [{"x": ELLIPSE[0], "y": ELLIPSE[1], "positive": True}, {"x": 0.9, "y": 0.9, "positive": False}]
    before = _node_count()
    assert fusion_setup_roto(plate, points=points)["error_code"] == "CONFIRMATION_REQUIRED"
    assert _node_count() == before  # refused before any change

    roto = _ok(fusion_setup_roto(plate, points=points, confirm=True, name_prefix="R6M_Roto"))
    assert roto["output_node"] == "R6M_Roto_MagicMask" and [s["step"] for s in roto["steps"]] == ["create Magic Mask", "track Magic Mask"]
    for frame in (0, 6, 12):
        iou = _iou(_render(roto["output_node"], frame)["path"], _render("R6M_Fg", frame)["path"])
        print(f"magic mask roto frame {frame}: IoU {iou:.4f}")
        assert iou > 0.97, (frame, iou)


def _textured_ellipse_clip(prefix: str) -> str:
    """The Phase 4 moving ellipse, filled with noise so a Tracker has a pattern to follow."""

    _ok(fusion_new_comp(0, 12))
    _node("Background", f"{prefix}_Bg", 0, 0, TopLeftRed=0.1, TopLeftGreen=0.1, TopLeftBlue=0.12, TopLeftAlpha=1.0)
    _node("FastNoise", f"{prefix}_Fg", 0, 1, Detail=8.0, Contrast=3.0, XScale=30.0, Color1Alpha=1.0, Color2Alpha=1.0)
    _ok(fusion_create_mask("ellipse", name=f"{prefix}_Ell", width=0.16, height=0.16 * W / H, attach_to=f"{prefix}_Fg"))
    x0, y0, dx = ELLIPSE
    _ok(fusion_set_expression(f"{prefix}_Ell", "Center", f"Point({x0} + {dx}*time, {y0})"))
    _ok(fusion_set_expression(f"{prefix}_Fg", "Center", f"Point(0.5 + {dx}*time, 0.5)"))  # texture moves with it
    _node("Merge", f"{prefix}_Merge", 1, 0)
    _ok(fusion_connect_nodes(f"{prefix}_Bg", "Output", f"{prefix}_Merge", "Background"))
    _ok(fusion_connect_nodes(f"{prefix}_Fg", "Output", f"{prefix}_Merge", "Foreground"))
    return f"{prefix}_Merge"


def test_live_setup_roto_tracked_ellipse_and_static_polygon() -> None:
    plate = _textured_ellipse_clip("R6E")
    x0, y0, _ = ELLIPSE
    roto = _ok(fusion_setup_roto(
        plate, method="ellipse", center={"x": x0, "y": y0}, width=0.16, height=0.16 * W / H,
        track_point={"x": x0, "y": y0, "pattern_width": 0.06, "pattern_height": 0.1, "search_width": 0.12, "search_height": 0.2},
        confirm=True, name_prefix="R6E_Roto",
    ))
    assert roto["output_node"] == "R6E_Roto_Matte"
    assert set(roto["nodes"]) == {"Tracker", "Matte", "Mask"}
    for frame in (0, 6, 12):
        iou = _iou(_render("R6E_Roto_Matte", frame)["path"], _render("R6E_Fg", frame)["path"])
        print(f"tracked ellipse roto frame {frame}: IoU {iou:.4f}")
        assert iou > 0.95, (frame, iou)

    # Static polygon, build only: the cut-out sits where the points say.
    square = [{"x": 0.6, "y": 0.6}, {"x": 0.8, "y": 0.6}, {"x": 0.8, "y": 0.8}, {"x": 0.6, "y": 0.8}]
    poly = _ok(fusion_setup_roto(plate, method="polygon", points=square, track=False, name_prefix="R6P_Roto"))
    assert [s["step"] for s in poly["steps"]][0] == "create MatteControl"
    centroid = _stats("R6P_Roto_Matte", 0)["alpha_centroid"]
    print(f"polygon roto alpha centroid {centroid}")
    assert _px(centroid, (0.7, 0.7)) < 2

    # A name clash is refused before any change.
    before = _node_count()
    assert fusion_setup_roto(plate, method="polygon", points=square, track=False, name_prefix="R6P_Roto")["error_code"] == "NAME_IN_USE"
    assert _node_count() == before


# --------------------------------------------------------------------------- screen replace


def test_live_setup_screen_replace() -> None:
    plate = _warped_plate("SR6", red_dot=True)  # cyan noise: only the insert (and the dot under it) is red
    _node("Background", "SR6_Insert", 3, 3, TopLeftRed=1.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=1.0)
    corners = {"top_left": {"x": 0.35, "y": 0.65}, "top_right": {"x": 0.65, "y": 0.65},
               "bottom_right": {"x": 0.65, "y": 0.35}, "bottom_left": {"x": 0.35, "y": 0.35}}
    assert fusion_setup_screen_replace(plate, {"top_left": [0.3, 0.3]}, "SR6_Insert", confirm=True)["error_code"] == "INVALID_CORNERS"
    result = _ok(fusion_setup_screen_replace(plate, corners, "SR6_Insert", region=REGION, confirm=True, name_prefix="SR6_Screen"))
    assert result["output_node"] == "SR6_Screen_PlanarTracker"
    for frame in (0, 10, 20):
        quad = [_moved((corners[n]["x"], corners[n]["y"]), frame) for n in ("bottom_left", "bottom_right", "top_right", "top_left")]
        _, cx, cy = _quad_centroid(quad)
        got = _stats(result["output_node"], frame)["red_centroid"]
        print(f"screen replace frame {frame}: {_px(got, (cx, cy)):.3f} px")
        assert _px(got, (cx, cy)) < 2, (frame, got, (cx, cy))


# --------------------------------------------------------------------------- stabilize


def test_live_setup_stabilize_tracker_and_planar() -> None:
    _square_clip()
    assert fusion_setup_stabilize("Syn_Merge", points=[{"x": 0.3, "y": 0.4}], rotation=True, confirm=True)["error_code"] == "INVALID_POINTS"
    stab = _ok(fusion_setup_stabilize("Syn_Merge", points=[{"x": 0.3, "y": 0.4, **SQUARE}], confirm=True, name_prefix="ST6"))
    assert stab["output_node"] == "ST6_Tracker"
    assert _drift(stab["output_node"]) < 1

    plate = _warped_plate("SP6", red_dot=True)
    planar = _ok(fusion_setup_stabilize(plate, method="planar", points=REGION, confirm=True, name_prefix="SP6_Stab"))
    assert planar["output_node"] == "SP6_Stab_PlanarTracker"
    assert _drift(planar["output_node"]) < 1


# --------------------------------------------------------------------------- camera track scene


@pytest.mark.studio_only
def test_live_setup_camera_track_scene() -> None:
    source = _dolly_scene()
    scene = _ok(fusion_setup_camera_track_scene(source, focal_length_mm=35.0, confirm=True, name_prefix="CT6", timeout_s=900))
    print(f"camera track scene: {scene['summary']}")
    assert [s["step"] for s in scene["steps"]] == ["create Camera Tracker", "auto track", "solve", "export scene"]
    assert scene["solve"]["average_solve_error_px"] < 1.0
    renderer = scene["output_node"]
    assert renderer != "CT6_CameraTracker" and "export_camera" in scene["nodes"]
    # As in Phase 4: the point cloud draws coloured crosses with no alpha, so look at red.
    stats = _render(renderer, 10)["stats"]["channels"]
    print(f"exported renderer {renderer}: red max {stats['red']['max']:.3f}, red mean {stats['red']['mean']:.4f}")
    assert stats["red"]["max"] > 0.1 and stats["red"]["mean"] < 0.05, stats
