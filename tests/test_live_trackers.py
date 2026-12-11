"""Live end-to-end test of the v0.3 Phase 3 tracking tools against a running Fusion Studio.

Opt in with RUN_FUSION_LIVE_TESTS=1. Creates new compositions (never closes or saves
them), runs tracks as jobs and renders preview PNGs to the temp folder.

Pass criteria (kickoff brief, section 4c), all measured in pixels of a 1920x1080 frame:
- point tracker forward and reverse: mean error < 0.5 px, max < 2 px;
- steady link: the tracked square stays put, centroid drift < 1 px;
- corner positioning: 4 points pin an insert within 2 px;
- planar tracker: corner error < 2 px, steady drift < 1 px;
- external (imported) tracks: the same thresholds.

The synthetic square clip (tests/fixtures/synthetic_square_clip.json) moves a white
square from (0.3, 0.4) by (0.02, 0.01) per frame. The warped plate is FastNoise pinned by
a CornerPositioner whose corners move linearly, merged over an opaque full-frame plate
(the Planar Tracker needs a stationary full-frame image area); ground truth is the
homography between the corner quads.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from fusion_mcp.tools.animation import fusion_set_expression
from fusion_mcp.tools.comps import fusion_new_comp
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import fusion_set_node_input
from fusion_mcp.tools.masks import fusion_create_mask
from fusion_mcp.tools.preview import fusion_render_preview_frame
from fusion_mcp.tools.settings import fusion_paste_settings
from fusion_mcp.tools.trackers import (
    fusion_planar_tracker_create,
    fusion_planar_tracker_create_planar_transform,
    fusion_planar_tracker_get_track_data,
    fusion_planar_tracker_run,
    fusion_planar_tracker_set_mode,
    fusion_planar_tracker_set_region,
    fusion_planar_tracker_set_track_data,
    fusion_tracker_add_point,
    fusion_tracker_create,
    fusion_tracker_get_path,
    fusion_tracker_link_output,
    fusion_tracker_run,
    fusion_tracker_set_operation,
    fusion_tracker_set_path,
    fusion_tracker_stabilize_setup,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests create compositions in a running Fusion Studio.",
)

W, H = 1920, 1080
FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_square_clip.json"
SQUARE = {"pattern_width": 0.14, "pattern_height": 0.25, "search_width": 0.3, "search_height": 0.5}

# Corner -> (x0, y0, dx, dy): the CornerPositioner corner at frame f is (x0 + dx f, y0 + dy f).
WARP = {
    "TopLeft": (0.15, 0.85, 0.004, -0.002),
    "TopRight": (0.85, 0.88, 0.002, -0.004),
    "BottomLeft": (0.12, 0.15, 0.003, 0.003),
    "BottomRight": (0.88, 0.12, -0.002, 0.002),
}
UV = {"TopLeft": (0, 1), "TopRight": (1, 1), "BottomLeft": (0, 0), "BottomRight": (1, 0)}


# --------------------------------------------------------------------------- geometry


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col:
                factor = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= factor * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def _homography(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> list[list[float]]:
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    h = _solve(a, b)
    return [[h[0], h[1], h[2]], [h[3], h[4], h[5]], [h[6], h[7], 1.0]]


def _apply(h: list[list[float]], p: tuple[float, float]) -> tuple[float, float]:
    w = h[2][0] * p[0] + h[2][1] * p[1] + h[2][2]
    return ((h[0][0] * p[0] + h[0][1] * p[1] + h[0][2]) / w, (h[1][0] * p[0] + h[1][1] * p[1] + h[1][2]) / w)


def _warp_at(frame: float) -> list[list[float]]:
    return _homography([UV[n] for n in UV], [(c[0] + c[2] * frame, c[1] + c[3] * frame) for c in WARP.values()])


def _moved(p: tuple[float, float], frame: float) -> tuple[float, float]:
    """Where a point at p in frame 0 of the warped plate is at ``frame``."""

    inverse = _homography([(c[0], c[1]) for c in WARP.values()], [UV[n] for n in UV])
    return _apply(_warp_at(frame), _apply(inverse, p))


def _quad_centroid(quad: list[tuple[float, float]]) -> tuple[float, float, float]:
    """(area, cx, cy) of a simple polygon in pixel-free 0..1 units."""

    area = cx = cy = 0.0
    for a, b in zip(quad, quad[1:] + quad[:1]):
        cross = a[0] * b[1] - b[0] * a[1]
        area += cross
        cx += (a[0] + b[0]) * cross
        cy += (a[1] + b[1]) * cross
    area /= 2
    return abs(area), cx / (6 * area), cy / (6 * area)


def _px(a: tuple[float, float] | list[float], b: tuple[float, float] | list[float]) -> float:
    return math.hypot((a[0] - b[0]) * W, (a[1] - b[1]) * H)


def _square_at(frame: float) -> tuple[float, float]:
    return (0.3 + 0.02 * frame, 0.4 + 0.01 * frame)


# --------------------------------------------------------------------------- scene helpers


def _ok(response: dict) -> dict:
    assert response["success"] is True, response
    return response


def _square_clip() -> None:
    _ok(fusion_new_comp(0, 20))
    _ok(fusion_paste_settings(json.loads(FIXTURE.read_text())))


def _stats(node: str, frame: float) -> dict:
    return _ok(fusion_render_preview_frame(node, frame=frame))["stats"]


def _drift(node: str, key: str = "red_centroid") -> float:
    centroids = [_stats(node, frame)[key] for frame in (0, 5, 10, 15, 20)]
    assert all(centroids), centroids
    drift = max(_px(c, centroids[0]) for c in centroids)
    print(f"{node} drift: {drift:.4f} px")
    return drift


def _path_errors(node: str, point: int, truth) -> tuple[float, float]:
    samples = _ok(fusion_tracker_get_path(node, point=point, start_frame=0, end_frame=20))["samples"]
    assert len(samples) == 21
    errors = [_px((s["x"], s["y"]), truth(s["frame"])) for s in samples]
    print(f"{node} point {point}: mean {sum(errors) / len(errors):.4f} px, max {max(errors):.4f} px")
    return sum(errors) / len(errors), max(errors)


def _node(tool_id: str, name: str, x: float, y: float, **inputs: float) -> None:
    _ok(fusion_create_node(tool_id, name=name, x=x, y=y))
    for input_name, value in inputs.items():
        _ok(fusion_set_node_input(name, input_name, value))


def _warped_plate(prefix: str, red_dot: bool = False) -> str:
    """Noise (cyan when red_dot, with a red dot) pinned by a moving CornerPositioner over an
    opaque plate. Returns the Merge name."""

    _ok(fusion_new_comp(0, 20))
    noise = {"Detail": 8.0, "XScale": 12.0, "YScale": 12.0, "Contrast": 2.0, "Color1Alpha": 1.0}
    if red_dot:
        noise["Color2Red"] = 0.0
    _node("FastNoise", f"{prefix}_Noise", 0, 0, **noise)
    texture = f"{prefix}_Noise"
    if red_dot:
        _node("Background", f"{prefix}_Dot", 0, -1, TopLeftRed=1.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=1.0)
        _ok(fusion_create_mask("rectangle", name=f"{prefix}_DotMask", center=[0.62, 0.41], width=0.03, height=0.0533,
                               attach_to=f"{prefix}_Dot"))
        _node("Merge", f"{prefix}_Tex", 1, -1)
        _ok(fusion_connect_nodes(f"{prefix}_Noise", "Output", f"{prefix}_Tex", "Background"))
        _ok(fusion_connect_nodes(f"{prefix}_Dot", "Output", f"{prefix}_Tex", "Foreground"))
        texture = f"{prefix}_Tex"
    _node("CornerPositioner", f"{prefix}_Warp", 2, 0)
    _ok(fusion_connect_nodes(texture, "Output", f"{prefix}_Warp", "Input"))
    for corner, (x0, y0, dx, dy) in WARP.items():
        _ok(fusion_set_expression(f"{prefix}_Warp", corner, f"Point({x0} + {dx}*time, {y0} + {dy}*time)"))
    _node("Background", f"{prefix}_Plate", 1, 1, TopLeftAlpha=1.0)
    _node("Merge", f"{prefix}_Merge", 2, 1)
    _ok(fusion_connect_nodes(f"{prefix}_Plate", "Output", f"{prefix}_Merge", "Background"))
    _ok(fusion_connect_nodes(f"{prefix}_Warp", "Output", f"{prefix}_Merge", "Foreground"))
    return f"{prefix}_Merge"


# --------------------------------------------------------------------------- point tracker


def test_live_tracker_forward_reverse_steady_stabilize_and_add_point() -> None:
    _square_clip()

    created = _ok(fusion_tracker_create([{"x": 0.3, "y": 0.4, **SQUARE}], source_node="Syn_Merge", name="LT_Fwd"))
    assert created["intellitrack_slots"] == []
    assert fusion_tracker_run("LT_Fwd")["success"] is False  # tracking replaces data: confirm first
    job = _ok(fusion_tracker_run("LT_Fwd", confirm=True, timeout_s=120))
    assert job["job"]["state"] == "finished", job
    mean, worst = _path_errors("LT_Fwd", 1, _square_at)
    assert mean < 0.5 and worst < 2, (mean, worst)

    # Reverse: pattern taken at the last frame, tracked back to 0.
    end = _square_at(20)
    _ok(fusion_tracker_create([{"x": end[0], "y": end[1], "pattern_frame": 20, **SQUARE}], source_node="Syn_Merge", name="LT_Rev"))
    job = _ok(fusion_tracker_run("LT_Rev", direction="reverse", confirm=True, timeout_s=120))
    assert job["start_frame"] == 20 and job["job"]["state"] == "finished", job
    mean, worst = _path_errors("LT_Rev", 1, _square_at)
    assert mean < 0.5 and worst < 2, (mean, worst)

    # Steady link: a Transform driven by SteadyPosition holds the square still.
    _ok(fusion_create_node("Transform", name="LT_Follow", x=4, y=0))
    _ok(fusion_connect_nodes("Syn_Merge", "Output", "LT_Follow", "Input"))
    _ok(fusion_tracker_link_output("LT_Fwd", "LT_Follow", "Center"))
    assert _drift("LT_Follow") < 1

    # Stabilise: the Tracker's own Output is the input held still.
    stab = _ok(fusion_tracker_stabilize_setup("LT_Fwd"))
    assert {c["input"]: c["after"] for c in stab["changes"]}["Merge"] == 0
    assert _drift("LT_Fwd") < 1

    # add_point: a second pattern point on a tracker whose first point is switched off.
    _ok(fusion_tracker_create([{"x": 0.9, "y": 0.9}], source_node="Syn_Merge", name="LT_Add"))
    _ok(fusion_set_node_input("LT_Add", "Enabled1", 0))
    added = _ok(fusion_tracker_add_point("LT_Add", 0.3, 0.4, **SQUARE))
    assert added["point"] == 2 and added["warnings"] == []
    _ok(fusion_tracker_run("LT_Add", confirm=True, timeout_s=120))
    mean, worst = _path_errors("LT_Add", 2, _square_at)
    assert mean < 0.5 and worst < 2, (mean, worst)


def test_live_tracker_imported_path_and_set_path() -> None:
    _square_clip()
    truth = [{"frame": f, "x": _square_at(f)[0], "y": _square_at(f)[1]} for f in range(21)]

    created = _ok(fusion_tracker_create([{"x": 0.3, "y": 0.4, "path": truth}], source_node="Syn_Merge", name="LI_Trk"))
    assert created["points"][0]["imported_path"] is True
    assert created["points"][0]["path_max_error"] <= 1e-6
    mean, worst = _path_errors("LI_Trk", 1, _square_at)
    assert worst < 0.01, (mean, worst)

    # The imported (external) track drives a steady link like a native one.
    _ok(fusion_create_node("Transform", name="LI_Follow", x=4, y=0))
    _ok(fusion_connect_nodes("Syn_Merge", "Output", "LI_Follow", "Input"))
    _ok(fusion_tracker_link_output("LI_Trk", "LI_Follow", "Center"))
    assert _drift("LI_Follow") < 1

    # Rewrite needs replace; then reads back exactly.
    shifted = [dict(s, x=s["x"] + 0.01) for s in truth]
    assert fusion_tracker_set_path("LI_Trk", 1, shifted)["error_code"] == "TRACK_PATH_EXISTS"
    written = _ok(fusion_tracker_set_path("LI_Trk", 1, shifted, replace=True))
    assert written["max_readback_error"] <= 1e-6
    mean, worst = _path_errors("LI_Trk", 1, lambda f: (_square_at(f)[0] + 0.01, _square_at(f)[1]))
    assert worst < 0.01, (mean, worst)

    # A point with no path cannot be written from a script: refused with the fix.
    _ok(fusion_tracker_create([{"x": 0.5, "y": 0.5}], name="LI_Empty"))
    assert fusion_tracker_set_path("LI_Empty", 1, truth, replace=True)["error_code"] == "NO_PATH_MODIFIER"
    assert fusion_tracker_get_path("LI_Empty", 1)["error_code"] == "NO_TRACK_PATH"
    assert fusion_tracker_run("LI_Empty", confirm=True)["error_code"] == "NO_INPUT_IMAGE"


def test_live_tracker_corner_positioning() -> None:
    plate = _warped_plate("LC")
    corners = [(0.3, 0.7), (0.7, 0.7), (0.3, 0.3), (0.7, 0.3)]  # TL, TR, BL, BR
    size = {"pattern_width": 0.05, "pattern_height": 0.09, "search_width": 0.12, "search_height": 0.2}
    _ok(fusion_tracker_create([{"x": x, "y": y, **size} for x, y in corners], source_node=plate, name="LC_Trk",
                              adaptive_mode="every_frame"))
    _ok(fusion_tracker_run("LC_Trk", confirm=True, timeout_s=180))
    for point, corner in enumerate(corners, 1):
        mean, worst = _path_errors("LC_Trk", point, lambda f, c=corner: _moved(c, f))
        assert mean < 0.5 and worst < 2, (point, mean, worst)

    _node("Background", "LC_White", 3, 2, TopLeftRed=1.0, TopLeftGreen=1.0, TopLeftBlue=1.0, TopLeftAlpha=1.0)
    assert fusion_tracker_set_operation("LC_Trk", "corner_positioning", corners={"top_left": 9})["error_code"] == "INVALID_CORNERS"
    _ok(fusion_tracker_set_operation("LC_Trk", "corner_positioning", foreground_node="LC_White", merge="fg_only"))
    for frame in (0, 10, 20):
        stats = _stats("LC_Trk", frame)
        quad = [_moved(corners[i], frame) for i in (2, 3, 1, 0)]  # BL BR TR TL
        area, cx, cy = _quad_centroid(quad)
        print(f"corner positioning frame {frame}: centroid {_px(stats['alpha_centroid'], (cx, cy)):.3f} px, "
              f"coverage {stats['alpha_coverage']:.5f} vs {area:.5f}")
        assert math.isclose(stats["alpha_coverage"], area, rel_tol=0.02), (frame, stats["alpha_coverage"], area)
        assert _px(stats["alpha_centroid"], (cx, cy)) < 2, (frame, stats["alpha_centroid"], (cx, cy))


# --------------------------------------------------------------------------- planar tracker


def test_live_planar_tracker_track_steady_corner_pin_transform_and_track_data() -> None:
    plate = _warped_plate("LP", red_dot=True)
    region = [{"x": 0.3, "y": 0.3}, {"x": 0.7, "y": 0.3}, {"x": 0.7, "y": 0.7}, {"x": 0.3, "y": 0.7}]

    # No region yet: refused before Fusion can open its modal "Track failed" dialog.
    _ok(fusion_planar_tracker_create(source_node=plate, name="LP_Empty"))
    assert fusion_planar_tracker_run("LP_Empty", confirm=True)["error_code"] == "NO_TRACK_REGION"
    set_region = _ok(fusion_planar_tracker_set_region("LP_Empty", region))
    assert set_region["points_after"] == 4

    created = _ok(fusion_planar_tracker_create(source_node=plate, region=region, name="LP_Trk"))
    assert created["region_points"] == 4
    job = _ok(fusion_planar_tracker_run("LP_Trk", confirm=True, timeout_s=180))
    assert job["job"]["state"] == "finished", job

    data = _ok(fusion_planar_tracker_get_track_data("LP_Trk"))
    assert data["reference_frame"] == 0 and len(data["frames"]) == 21
    worst = max(
        _px(_apply(entry["from_reference"], (p["x"], p["y"])), _moved((p["x"], p["y"]), entry["frame"]))
        for entry in data["frames"] for p in region
    )
    print(f"planar region corners: max {worst:.4f} px")
    assert worst < 2, worst

    # Steady: the red dot holds still.
    _ok(fusion_planar_tracker_set_mode("LP_Trk", "steady"))
    assert _drift("LP_Trk") < 1

    # Corner pin: a red insert pinned at the reference corners follows the plane.
    _node("Background", "LP_Insert", 3, 3, TopLeftRed=1.0, TopLeftGreen=0.0, TopLeftBlue=0.0, TopLeftAlpha=1.0)
    pin = {"top_left": [0.35, 0.65], "top_right": [0.65, 0.65], "bottom_left": [0.35, 0.35], "bottom_right": [0.65, 0.35]}
    _ok(fusion_planar_tracker_set_mode("LP_Trk", "corner_pin", corner_pin_image="LP_Insert", corner_pin_corners=pin))
    for frame in (0, 10, 20):
        quad = [_moved(tuple(pin[n]), frame) for n in ("bottom_left", "bottom_right", "top_right", "top_left")]
        _, cx, cy = _quad_centroid(quad)
        got = _stats("LP_Trk", frame)["red_centroid"]
        print(f"corner pin frame {frame}: {_px(got, (cx, cy)):.3f} px")
        assert _px(got, (cx, cy)) < 2, (frame, got, (cx, cy))
    assert fusion_planar_tracker_set_mode("LP_Trk", "stabilize")["error_code"] == "MODE_NOT_SUPPORTED"
    assert fusion_planar_tracker_run("LP_Trk", confirm=True)["error_code"] == "NOT_IN_TRACK_MODE"
    _ok(fusion_planar_tracker_set_mode("LP_Trk", "track"))

    # PlanarTransform: a small dot drawn at the reference frame moves with the plane.
    _node("Background", "LP_Spot", 4, 0, TopLeftRed=1.0, TopLeftGreen=1.0, TopLeftBlue=1.0, TopLeftAlpha=1.0)
    _ok(fusion_create_mask("rectangle", name="LP_SpotMask", center=[0.4, 0.6], width=0.01, height=0.0178, attach_to="LP_Spot"))
    made = _ok(fusion_planar_tracker_create_planar_transform("LP_Trk", input_node="LP_Spot", name="LP_Xf"))
    assert made["node_name"] == "LP_Xf"
    for frame in (0, 10, 20):
        got = _stats("LP_Xf", frame)["alpha_centroid"]
        print(f"planar transform frame {frame}: {_px(got, _moved((0.4, 0.6), frame)):.3f} px")
        assert _px(got, _moved((0.4, 0.6), frame)) < 2, (frame, got)

    # Track data written to another tracker reproduces the same steady result.
    frames = [{"frame": e["frame"], "to_reference": e["to_reference"]} for e in data["frames"]]
    _ok(fusion_planar_tracker_create(source_node=plate, name="LP_Copy"))
    written = _ok(fusion_planar_tracker_set_track_data("LP_Copy", frames))
    assert written["frames_written"] == 21 and written["max_readback_error"] <= 1e-9
    assert fusion_planar_tracker_set_track_data("LP_Copy", frames)["error_code"] == "TRACK_DATA_EXISTS"
    _ok(fusion_planar_tracker_set_mode("LP_Copy", "steady"))
    assert _drift("LP_Copy") < 1
