"""Live end-to-end test of the v0.2 Phase 2 mask tools against a running Fusion Studio.

Opt in with RUN_FUSION_LIVE_TESTS=1. Creates new compositions (never closes or saves
them) and renders preview PNGs to the temp folder. Every shape is checked by render:
the rendered alpha coverage must match the analytic area within 2%.

Shape coordinates: X is a fraction of image width and Y of image height, so a
shape's area as a fraction of the frame is its shoelace area in those units.
"""

from __future__ import annotations

import math
import os

import pytest

from fusion_mcp.tools.comps import fusion_new_comp
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import fusion_set_node_input
from fusion_mcp.tools.mask_shapes import (
    fusion_animate_mask,
    fusion_edit_mask_points,
    fusion_get_mask_shape,
    fusion_set_mask_shape,
)
from fusion_mcp.tools.masks import (
    fusion_attach_mask_to_track,
    fusion_create_mask,
    fusion_mask_from_matte_sequence,
    fusion_multipoly_add_shape,
    fusion_set_mask_properties,
)
from fusion_mcp.tools.preview import fusion_render_preview_frame
from fusion_mcp.tools.settings import fusion_paste_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests create compositions in a running Fusion Studio.",
)

ASPECT = 16 / 9  # default 1920x1080 frame


def _hexagon(radius: float, cx: float = 0.0, cy: float = 0.0) -> list[dict[str, float]]:
    return [
        {"x": cx + radius * math.cos(math.pi / 3 * i), "y": cy + radius * math.sin(math.pi / 3 * i)}
        for i in range(6)
    ]


def _square(half: float, cx: float = 0.0, cy: float = 0.0) -> list[dict[str, float]]:
    return [
        {"x": cx - half, "y": cy - half},
        {"x": cx + half, "y": cy - half},
        {"x": cx + half, "y": cy + half},
        {"x": cx - half, "y": cy + half},
    ]


def _area(points: list[dict[str, float]]) -> float:
    total = 0.0
    for a, b in zip(points, points[1:] + points[:1]):
        total += a["x"] * b["y"] - b["x"] * a["y"]
    return abs(total) / 2


def _stats(node: str, frame: float = 0) -> dict:
    response = fusion_render_preview_frame(node, frame=frame)
    assert response["success"] is True, response
    return response["stats"]


def _coverage(node: str, frame: float = 0) -> float:
    return _stats(node, frame)["alpha_coverage"]


def _assert_cover(node: str, frame: float, expected: float, rel: float = 0.02) -> None:
    got = _coverage(node, frame)
    assert math.isclose(got, expected, rel_tol=rel), (node, frame, got, expected)


def _new_comp_with_plate(name: str = "LM_Plate") -> str:
    assert fusion_new_comp(0, 20)["success"] is True
    created = fusion_create_node("Background", name=name, x=0, y=0)
    assert created["success"] is True, created
    for channel in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha"):
        assert fusion_set_node_input(name, channel, 1.0)["success"] is True
    return name


def _max_error(got: list[dict[str, float]], want: list[dict[str, float]]) -> float:
    assert len(got) == len(want), (got, want)
    return max(abs(g[k] - w[k]) for g, w in zip(got, want) for k in ("x", "y"))


def test_live_polygon_static_keys_edit_and_render() -> None:
    plate = _new_comp_with_plate()
    hexagon = _hexagon(0.15)
    created = fusion_create_mask("polygon", name="LM_Poly", points=hexagon, attach_to=plate, x=1, y=1)
    assert created["success"] is True, created
    assert created["shape"] == {"kind": "static", "empty": False, "point_count": 6}

    read = fusion_get_mask_shape("LM_Poly")
    assert read["state"]["kind"] == "static"
    assert _max_error(read["points"], hexagon) < 1e-6
    _assert_cover(plate, 0, _area(hexagon))

    # Overwriting needs replace; a 5-point key next to 6-point keys is refused.
    assert fusion_set_mask_shape("LM_Poly", _hexagon(0.2))["error_code"] == "SHAPE_REPLACE_REQUIRED"
    keys = [{"frame": 0, "points": _hexagon(0.1)}, {"frame": 10, "points": _hexagon(0.15)}, {"frame": 20, "points": _hexagon(0.2)}]
    assert fusion_animate_mask("LM_Poly", keys)["error_code"] == "SHAPE_REPLACE_REQUIRED"
    animated = fusion_animate_mask("LM_Poly", keys, replace=True, clear_existing=True)
    assert animated["success"] is True, animated
    assert animated["confirmed_state"]["keyframes"] == [0.0, 10.0, 20.0]
    assert animated["max_point_error"] < 1e-6
    assert fusion_set_mask_shape("LM_Poly", _hexagon(0.1)[:5], frame=30)["error_code"] == "POINT_COUNT_MISMATCH"
    assert fusion_set_mask_shape("LM_Poly", _hexagon(0.12), frame=10)["error_code"] == "KEYFRAME_EXISTS"

    for frame, radius in ((0, 0.1), (20, 0.2)):
        _assert_cover(plate, frame, _area(_hexagon(radius)))
    mid = fusion_get_mask_shape("LM_Poly", frame=5)
    assert mid["evaluation"] == "interpolated"
    assert all(0.1 - 1e-9 <= math.hypot(p["x"], p["y"]) <= 0.15 + 1e-9 for p in mid["points"])
    _assert_cover(plate, 5, _area(mid["points"]))  # render agrees with the interpolated read-back

    # Edit point 3 at frame 10, then insert a point (applied to every key).
    moved = fusion_edit_mask_points("LM_Poly", [{"op": "move", "index": 3, "dx": -0.05}], frame=10)
    assert moved["success"] is True, moved
    expected = _hexagon(0.15)
    expected[3]["x"] -= 0.05
    at10 = fusion_get_mask_shape("LM_Poly", frame=10)
    assert at10["evaluation"] == "key" and _max_error(at10["points"], expected) < 1e-6
    _assert_cover(plate, 10, _area(expected))
    inserted = fusion_edit_mask_points("LM_Poly", [{"op": "insert", "index": 1, "x": 0.2, "y": 0.2}], frame=20)
    assert inserted["success"] is True, inserted
    assert inserted["confirmed_state"]["point_count"] == 7
    assert fusion_get_mask_shape("LM_Poly", frame=0)["point_count"] == 7

    # Image space: a static polygon placed by absolute frame coordinates.
    square_image = [{"x": 0.2, "y": 0.2}, {"x": 0.4, "y": 0.2}, {"x": 0.4, "y": 0.5}, {"x": 0.2, "y": 0.5}]
    in_image = fusion_create_mask("polygon", name="LM_ImgPoly", points=square_image, space="image", x=1, y=2)
    assert in_image["success"] is True, in_image
    stats = _stats("LM_ImgPoly")
    assert math.isclose(stats["alpha_coverage"], 0.2 * 0.3, rel_tol=0.02)
    assert all(math.isclose(a, b, abs_tol=0.005) for a, b in zip(stats["alpha_centroid"], (0.3, 0.35)))

    # Properties, and a mask on a Blur's EffectMask.
    props = fusion_set_mask_properties("LM_ImgPoly", {"invert": True, "soft_edge": 0.0})
    assert props["success"] is True, props
    _assert_cover("LM_ImgPoly", 0, 1 - 0.06)
    assert fusion_set_mask_properties("LM_ImgPoly", {"sparkle": 1})["error_code"] == "UNKNOWN_PROPERTY"
    assert fusion_create_node("Blur", name="LM_Blur", x=3, y=0)["success"] is True
    on_blur = fusion_create_mask("ellipse", name="LM_BlurMask", width=0.3, attach_to="LM_Blur", x=3, y=1)
    assert on_blur["success"] is True, on_blur
    assert on_blur["attached_to"] == "LM_Blur.EffectMask"


def test_live_parametric_bspline_and_multipoly() -> None:
    plate = _new_comp_with_plate()
    ellipse = fusion_create_mask("ellipse", name="LM_Ell", width=0.2, height=0.2, x=1, y=0)
    assert ellipse["success"] is True, ellipse
    _assert_cover("LM_Ell", 0, math.pi * 0.1 * 0.1 * ASPECT)  # Ellipse Height is width-relative
    rect = fusion_create_mask("rectangle", name="LM_Rect", width=0.2, height=0.3, x=2, y=0)
    assert rect["success"] is True, rect
    _assert_cover("LM_Rect", 0, 0.2 * 0.3)  # Rectangle Height is height-relative
    corners = [{"x": 0.2, "y": 0.2}, {"x": 0.6, "y": 0.2}, {"x": 0.4, "y": 0.7}]
    triangle = fusion_create_mask("triangle", name="LM_Tri", points=corners, x=3, y=0)
    assert triangle["success"] is True, triangle
    _assert_cover("LM_Tri", 0, _area(corners))

    # B-spline: control points of a +-0.2 square give a rounder shape (live-measured 0.108461).
    bspline = fusion_create_mask("bspline", name="LM_BS", points=_square(0.2), x=4, y=0)
    assert bspline["success"] is True, bspline
    read = fusion_get_mask_shape("LM_BS")
    assert _max_error(read["points"], _square(0.2)) < 1e-6
    ratio = 0.108461 / _area(_square(0.2))
    _assert_cover("LM_BS", 0, 0.108461)
    keyed = fusion_animate_mask(
        "LM_BS", [{"frame": 0, "points": _square(0.1)}, {"frame": 20, "points": _square(0.3)}], replace=True, clear_existing=True
    )
    assert keyed["success"] is True, keyed
    assert keyed["confirmed_state"]["keyframes"] == [0.0, 20.0]
    _assert_cover("LM_BS", 0, ratio * _area(_square(0.1)))
    _assert_cover("LM_BS", 20, ratio * _area(_square(0.3)))
    between = fusion_get_mask_shape("LM_BS", frame=10)
    assert between["evaluation"] == "estimated_linear" and between["warnings"]

    # MultiPoly: two squares merged, a third subtracted.
    multi = fusion_create_mask("multipoly", name="LM_Multi", points=_square(0.1, -0.2), x=5, y=0)
    assert multi["success"] is True, multi
    _assert_cover("LM_Multi", 0, 0.04)
    second = fusion_multipoly_add_shape("LM_Multi", _square(0.1, 0.2))
    assert second["success"] is True and second["shape_index"] == 2, second
    third = fusion_multipoly_add_shape("LM_Multi", _square(0.05, 0.2), paint_mode="Subtract")
    assert third["success"] is True and third["shape_index"] == 3, third
    _assert_cover("LM_Multi", 0, 0.07)
    sub = fusion_get_mask_shape("LM_Multi", shape_index=3)
    assert _max_error(sub["points"], _square(0.05, 0.2)) < 1e-6
    assert fusion_set_mask_shape("LM_Multi", _square(0.1), shape_index=9)["error_code"] == "SHAPE_INDEX_NOT_FOUND"

    # Combine: the new mask is applied onto combine_with, so Subtract = rectangle minus ellipse.
    base = fusion_create_mask("rectangle", name="LM_Base", width=0.4, height=0.4, x=1, y=2)
    assert base["success"] is True, base
    combined = fusion_create_mask(
        "ellipse", name="LM_Hole", width=0.2, height=0.2, combine_with="LM_Base", paint_mode="Subtract", attach_to=plate, x=2, y=2
    )
    assert combined["success"] is True, combined
    _assert_cover(plate, 0, 0.4 * 0.4 - math.pi * 0.1 * 0.1 * ASPECT)


def _pasted_path_tracker(name: str = "LM_Trk") -> dict:
    """A Tracker whose TrackedCenter1 follows (0.3, 0.4) -> (0.7, 0.6) over frames 0..20 (no tracking run)."""

    samples = [(f, 0.3 + 0.02 * f, 0.4 + 0.01 * f) for f in range(21)]
    path, displacement = f"{name}Point1Path", f"{name}Point1PathDisplacement"
    points = {
        str(i + 1): {"Linear": True, "LockY": True, "X": x - 0.5, "Y": y - 0.5, "LX": 0.0, "LY": 0.0, "RX": 0.0, "RY": 0.0}
        for i, (_, x, y) in enumerate(samples)
    }
    lengths = [0.0]
    for (_, x0, y0), (_, x1, y1) in zip(samples, samples[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    keys = {f"{f}.0": {"1": lengths[i] / lengths[-1], "Flags": {"Linear": True, "LockedY": True}} for i, (f, _, _) in enumerate(samples)}
    return {
        "Tools": {
            name: {
                "__ctor": "Tracker",
                "Inputs": {
                    "Name1": {"__ctor": "Input", "Value": "Tracker 1"},
                    "PatternCenter1": {"__ctor": "Input", "Value": {"1": 0.3, "2": 0.4}},
                    "TrackedCenter1": {"__ctor": "Input", "SourceOp": path, "Source": "Position"},
                },
            },
            path: {
                "__ctor": "PolyPath",
                "DrawMode": "ModifyOnly",
                "Inputs": {
                    "Displacement": {"__ctor": "Input", "SourceOp": displacement, "Source": "Value"},
                    "PolyLine": {"__ctor": "Input", "Value": {"__ctor": "Polyline", "Points": points}},
                },
            },
            displacement: {"__ctor": "BezierSpline", "KeyFrames": keys},
        }
    }


def test_live_attach_mask_to_tracker() -> None:
    plate = _new_comp_with_plate()
    pasted = fusion_paste_settings(_pasted_path_tracker())
    assert pasted["success"] is True, pasted
    tracker = next(tool["name"] for tool in pasted["created_tools"] if tool["tool_type"] == "Tracker")
    assert fusion_connect_nodes(plate, "Output", tracker, "Input")["success"] is True  # outputs need an image

    centred = fusion_create_mask("rectangle", name="LM_Follow", width=0.1, height=0.1, x=2, y=0)
    offset = fusion_create_mask("ellipse", name="LM_FollowOffset", width=0.1, height=0.1, center=[0.3, 0.4], x=2, y=1)
    assert centred["success"] is True and offset["success"] is True

    attached = fusion_attach_mask_to_track("LM_Follow", tracker)
    if attached.get("error_code") == "TRACKER_LINK_FREEZE_RISK":
        # Pasted path trackers keep an IntelliTrack slot; linking to UnsteadyPosition did not freeze in probes.
        attached = fusion_attach_mask_to_track("LM_Follow", tracker, allow_risky=True)
    assert attached["success"] is True, attached
    assert attached["applied"][0]["route"] == "link"
    kept = fusion_attach_mask_to_track("LM_FollowOffset", tracker, allow_risky=True)
    assert kept["success"] is True, kept
    assert kept["applied"][0]["route"] == "expression"
    again = fusion_attach_mask_to_track("LM_Follow", tracker, allow_risky=True)
    assert again["error_code"] == "TARGET_INPUT_OCCUPIED"

    for frame in (0, 10, 20):
        shift = (0.02 * frame, 0.01 * frame)
        for node, base in (("LM_Follow", (0.5, 0.5)), ("LM_FollowOffset", (0.3, 0.4))):
            centroid = _stats(node, frame)["alpha_centroid"]
            want = (base[0] + shift[0], base[1] + shift[1])
            assert all(math.isclose(a, b, abs_tol=0.005) for a, b in zip(centroid, want)), (node, frame, centroid, want)


def _identity() -> dict[str, float]:
    return {str(i): (1.0 if i in (0, 5, 10, 15) else 0.0) for i in range(16)}


def test_live_attach_mask_to_planar_tracker() -> None:
    plate = _new_comp_with_plate()
    moved = _identity()
    moved["12"], moved["13"] = 0.2, 0.1  # ToRef translation: maps the current frame back to the reference
    table = {
        "Tools": {
            "LM_Planar": {
                "__ctor": "Dimension.PlanarTracker",
                "Inputs": {"Track": {"__ctor": "Input", "SourceOp": "LM_PlanarTrack", "Source": "Value"}},
            },
            "LM_PlanarTrack": {
                "__ctor": "BezierSpline",
                "KeyFrames": {
                    "0.0": {"1": 0.0, "Flags": {"Linear": True, "LockedY": True},
                            "Value": {"__ctor": "Matrix", "RefTime": 0.0, "ToRef": _identity()}},
                    "20.0": {"1": 1.0, "Flags": {"Linear": True, "LockedY": True},
                             "Value": {"__ctor": "Matrix", "RefTime": 0.0, "ToRef": moved}},
                },
            },
        }
    }
    pasted = fusion_paste_settings(table)
    assert pasted["success"] is True, pasted
    planar = next(tool["name"] for tool in pasted["created_tools"] if tool["tool_type"] == "Dimension.PlanarTracker")
    mask = fusion_create_mask("rectangle", name="LM_PlanarMask", width=0.1, height=0.1, attach_to=plate, x=1, y=1)
    assert mask["success"] is True, mask

    attached = fusion_attach_mask_to_track("LM_PlanarMask", planar)
    assert attached["success"] is True, attached
    assert attached["mode"] == "planar"
    assert attached["rerouted_inputs"] == [f"{plate}.EffectMask"]
    assert fusion_attach_mask_to_track("LM_PlanarMask", planar)["error_code"] == "ALREADY_ATTACHED"
    for frame, want in ((0, (0.5, 0.5)), (20, (0.3, 0.4))):
        stats = _stats(plate, frame)
        assert math.isclose(stats["alpha_coverage"], 0.1 * 0.1, rel_tol=0.02)
        assert all(math.isclose(a, b, abs_tol=0.005) for a, b in zip(stats["alpha_centroid"], want)), (frame, stats["alpha_centroid"])


def test_live_mask_from_matte() -> None:
    _new_comp_with_plate("LM_MattePlate")
    ellipse = fusion_create_mask("ellipse", name="LM_Source", width=0.3, height=0.3, x=1, y=0)
    assert ellipse["success"] is True, ellipse
    expected = math.pi * 0.15 * 0.15 * ASPECT
    rendered = fusion_render_preview_frame("LM_Source", frame=0)
    assert rendered["success"] is True, rendered
    assert math.isclose(rendered["stats"]["alpha_coverage"], expected, rel_tol=0.02)

    # A clean comp: the matte file through a Loader into a BitmapMask on a plate.
    plate = _new_comp_with_plate()
    matte = fusion_mask_from_matte_sequence(path=rendered["path"], name="LM_Matte", attach_to=plate)
    assert matte["success"] is True, matte
    _assert_cover(plate, 0, expected)
    inverted = fusion_mask_from_matte_sequence(source_node=matte["loader_node"], name="LM_MatteInv", invert=True)
    assert inverted["success"] is True, inverted
    _assert_cover("LM_MatteInv", 0, 1 - expected)
    assert fusion_mask_from_matte_sequence()["error_code"] == "INVALID_SOURCE"
