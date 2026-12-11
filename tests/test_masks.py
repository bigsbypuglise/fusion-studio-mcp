"""Unit tests (no Fusion needed) for the v0.2 Phase 2 mask tools.

The fakes model the Fusion 21.2 behaviour recorded in FUSION_API_NOTES.md: a static
polygon lives in the input value; AddModifier("BezierSpline") seeds a key at the
comp's current time; ``input[frame] = table`` writes a key; ``input[frame]`` reads
the (linearly) interpolated shape; SaveSettings lists keys under the modifier.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fusion_mcp import safety
from fusion_mcp.png import channel_stats
from fusion_mcp.tools import mask_shapes, masks

from test_connections import FakeComp, FakeInput, FakeOutput, FakeTool
from test_phase1_foundations import _write_png

SQUARE = [{"x": -0.1, "y": -0.1}, {"x": 0.1, "y": -0.1}, {"x": 0.1, "y": 0.1}, {"x": -0.1, "y": 0.1}]


def _scaled(points: list[dict[str, float]], factor: float) -> list[dict[str, float]]:
    return [{"x": p["x"] * factor, "y": p["y"] * factor} for p in points]


# --------------------------------------------------------------------------- fakes


class SplineTool:
    """A BezierSpline modifier holding polyline keys."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.keys: dict[float, dict[str, Any]] = {}
        self.output = FakeOutput(self, "Value", "Polyline")

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {"TOOLS_Name": self.name, "TOOLS_RegID": "BezierSpline"}
        return attrs.get(attr_name) if attr_name else attrs

    def DeleteKeyFrames(self, frame: float, end: float | None = None) -> None:  # noqa: ARG002
        self.keys.pop(float(frame), None)


class ShapeInput(FakeInput):
    """The Polyline input: static value, or keyed through a SplineTool."""

    def __init__(self, tool: Any, input_id: str) -> None:
        super().__init__(tool, input_id, "Polyline")
        self.static: dict[str, Any] = {"Closed": True, "Points": {}}
        self.spline: SplineTool | None = None

    def ConnectTo(self, output: Any = None) -> bool:
        if output is None and self.spline is not None:
            self.static = self[self.tool.comp_time()] or self.static
            self.spline = None
        self.connected_output = output
        return True

    def GetConnectedOutput(self) -> Any:
        return self.spline.output if self.spline else None

    def __setitem__(self, frame: float, value: dict[str, Any]) -> None:
        assert self.spline is not None, "item assignment needs a modifier"
        self.spline.keys[float(frame)] = value

    def __getitem__(self, frame: float) -> dict[str, Any] | None:
        if self.spline is None:
            return self.static
        keys = self.spline.keys
        if not keys:
            return None
        frames = sorted(keys)
        if frame <= frames[0]:
            return keys[frames[0]]
        if frame >= frames[-1]:
            return keys[frames[-1]]
        before = max(f for f in frames if f <= frame)
        after = min(f for f in frames if f >= frame)
        if before == after:
            return keys[before]
        t = (frame - before) / (after - before)
        a, b = keys[before]["Points"], keys[after]["Points"]
        points = {i: {k: a[i][k] + (b[i][k] - a[i][k]) * t for k in a[i]} for i in a}
        return {"Closed": keys[before]["Closed"], "Points": points}


class PolygonTool(FakeTool):
    def __init__(self, name: str, comp: ShapeComp, reg_id: str = "PolylineMask") -> None:
        super().__init__(name, reg_id)
        self.comp = comp
        self._outputs = {"Mask": FakeOutput(self, "Mask", "Mask")}
        self._inputs["EffectMask"] = FakeInput(self, "EffectMask", "Mask")
        self._inputs["Polyline"] = ShapeInput(self, "Polyline")
        for input_id, data_type in (("Size", "Number"), ("ZRotation", "Number"), ("SoftEdge", "Number"), ("Level", "Number")):
            self._inputs[input_id] = FakeInput(self, input_id, data_type)
        self._values.update({"Center": {1: 0.5, 2: 0.5}, "Size": 1.0, "ZRotation": 0.0, "SoftEdge": 0.0, "Level": 1.0})
        self.load_calls: list[dict[str, Any]] = []

    def comp_time(self) -> float:
        return float(self.comp.time)

    @property
    def shape(self) -> ShapeInput:
        return self._inputs["Polyline"]

    def GetInput(self, input_id: str, time: Any = None) -> Any:
        if input_id == "Polyline":
            return self.shape[self.comp_time() if time is None else time]
        return super().GetInput(input_id, time)

    def SetInput(self, input_id: str, value: Any, time: Any = None) -> bool:  # noqa: ARG002
        self.set_input_calls.append((input_id, value))
        if input_id == "Polyline":
            if self.shape.spline is not None:
                return False
            self.shape.static = value
            return True
        self._values[input_id] = value
        return True

    def AddModifier(self, input_id: str, modifier: str) -> bool:
        assert input_id == "Polyline" and modifier == "BezierSpline"
        seed = self.shape.static
        self.shape.spline = SplineTool(f"{self.GetAttrs('TOOLS_Name')}Polyline")
        self.shape.spline.keys[self.comp_time()] = seed
        return True

    def SaveSettings(self) -> dict[str, Any]:
        name = self.GetAttrs("TOOLS_Name")
        tools: dict[str, Any] = {name: {"__ctor": self.GetAttrs("TOOLS_RegID"), "Inputs": {}}}
        spline = self.shape.spline
        if spline is None:
            tools[name]["Inputs"]["Polyline"] = {"__ctor": "Input", "Value": self.shape.static}
        else:
            tools[name]["Inputs"]["Polyline"] = {"__ctor": "Input", "SourceOp": spline.name, "Source": "Value"}
            tools[spline.name] = {
                "__ctor": "BezierSpline",
                "KeyFrames": {
                    frame: {1: float(i), "Flags": {"Linear": True}, "Value": value}
                    for i, (frame, value) in enumerate(sorted(spline.keys.items()))
                },
            }
        return {"Tools": tools}

    def LoadSettings(self, table: dict[str, Any]) -> bool:
        self.load_calls.append(table)
        return True


class ShapeComp(FakeComp):
    def __init__(self) -> None:
        super().__init__()
        self.time = 0.0

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {"COMPS_Name": "MockComp", "COMPN_CurrentTime": self.time}
        return attrs.get(attr_name) if attr_name else attrs

    def SetAttrs(self, attrs: dict[str, Any]) -> None:
        if "COMPN_CurrentTime" in attrs:
            self.time = float(attrs["COMPN_CurrentTime"])

    def __setattr__(self, key: str, value: Any) -> None:
        if key == "CurrentTime":
            key, value = "time", float(value)
        super().__setattr__(key, value)


def _shape_comp(monkeypatch, *, empty: bool = True) -> tuple[ShapeComp, PolygonTool]:
    comp = ShapeComp()
    tool = PolygonTool("Poly", comp)
    comp.tools["20"] = tool
    monkeypatch.setattr(mask_shapes, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(masks, "_active_comp", lambda operation: (comp, None))
    if not empty:
        tool.shape.static = mask_shapes.to_fusion_polyline(mask_shapes.normalize_points(SQUARE, "polygon")[0], True, "polygon")
    return comp, tool


# --------------------------------------------------------------------------- point helpers


def test_normalize_points_forms_and_errors() -> None:
    points, reason = mask_shapes.normalize_points([[0.1, 0.2], {"X": 0.3, "Y": 0.4, "LX": 0.01}], "polygon")
    assert reason is None and points is not None
    assert points[0] == {"x": 0.1, "y": 0.2, "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0}
    assert points[1]["lx"] == 0.01
    assert mask_shapes.normalize_points("nope", "polygon")[0] is None
    assert mask_shapes.normalize_points([{"x": float("nan"), "y": 0}], "polygon")[0] is None
    assert mask_shapes.normalize_points([{"x": True, "y": 0}], "polygon")[0] is None
    assert "handles" in (mask_shapes.normalize_points([{"x": 0, "y": 0, "lx": 0.1}], "bspline")[1] or "")


def test_fusion_polyline_round_trip() -> None:
    points, _ = mask_shapes.normalize_points([{"x": 0.1, "y": -0.2, "rx": 0.05}, {"x": 0.3, "y": 0.4}], "polygon")
    table = mask_shapes.to_fusion_polyline(points, False, "polygon")
    assert table["Points"][1] == {"X": 0.1, "Y": -0.2, "LX": 0.0, "LY": 0.0, "RX": 0.05, "RY": 0.0}
    assert mask_shapes.from_fusion_polyline(table) == (points, False)
    # A GetInput-style table keeps the points at the top level, keyed by number.
    top_level = {1: table["Points"][1], 2: table["Points"][2], "Closed": True}
    assert mask_shapes.from_fusion_polyline(top_level) == (points, True)
    bspline = mask_shapes.to_fusion_polyline(points, True, "bspline")
    assert bspline["__ctor"] == "BSplinePolyline" and bspline["Points"][2] == {"X": 0.3, "Y": 0.4}


def test_space_conversion_round_trip() -> None:
    basis = {"cx": 0.4, "cy": 0.6, "size": 2.0}
    points, _ = mask_shapes.normalize_points([{"x": 0.1, "y": -0.05, "lx": 0.02}], "polygon")
    image = mask_shapes.to_image_space(points, basis)
    assert [round(image[0][k], 12) for k in ("x", "y", "lx")] == [0.6, 0.5, 0.04]
    back = mask_shapes.to_shape_space(image, basis)
    assert all(abs(back[0][k] - points[0][k]) < 1e-12 for k in points[0])


def test_apply_ops_and_structure() -> None:
    base, _ = mask_shapes.normalize_points(SQUARE, "polygon")
    edited, structural, reason = mask_shapes._apply_ops(
        base,
        [{"op": "move", "index": 0, "dx": 0.05}, {"op": "insert", "index": 1, "x": 0.0, "y": -0.2}, {"op": "delete", "index": 4}],
        "polygon",
        True,
    )
    assert reason is None and edited is not None
    assert [round(p["x"], 6) for p in edited] == [-0.05, 0.0, 0.1, 0.1]
    assert structural == [("insert", 1), ("delete", 4)]
    mirrored = mask_shapes._apply_structure(base, structural, True)
    assert len(mirrored) == 4 and mirrored[1]["x"] == 0.0 and mirrored[1]["y"] == -0.1
    assert mask_shapes._apply_ops(base, [{"op": "move", "index": 4}], "polygon", True)[2]
    assert mask_shapes._apply_ops(base, [{"op": "spin", "index": 0}], "polygon", True)[2]
    assert mask_shapes._apply_ops(base, [{"op": "set_handles", "index": 0, "lx": 1}], "bspline", True)[2]


# --------------------------------------------------------------------------- shape tools


def test_set_static_shape_and_replace_rule(monkeypatch) -> None:
    _, tool = _shape_comp(monkeypatch)
    first = mask_shapes.fusion_set_mask_shape("Poly", SQUARE)
    assert first["success"] is True, first
    assert first["max_point_error"] < 1e-6
    assert first["confirmed_state"] == {"kind": "static", "empty": False, "point_count": 4}
    again = mask_shapes.fusion_set_mask_shape("Poly", _scaled(SQUARE, 2))
    assert again["error_code"] == "SHAPE_REPLACE_REQUIRED"
    replaced = mask_shapes.fusion_set_mask_shape("Poly", _scaled(SQUARE, 2), replace=True)
    assert replaced["success"] is True
    assert tool.shape.static["Points"][1]["X"] == -0.2


def test_set_shape_image_space(monkeypatch) -> None:
    _, tool = _shape_comp(monkeypatch)
    tool._values.update({"Center": {1: 0.25, 2: 0.75}, "Size": 2.0})
    response = mask_shapes.fusion_set_mask_shape("Poly", [[0.05, 0.55], [0.45, 0.55], [0.45, 0.95]], space="image")
    assert response["success"] is True, response
    assert round(tool.shape.static["Points"][1]["X"], 9) == -0.1
    read = mask_shapes.fusion_get_mask_shape("Poly", space="image")
    assert [round(v, 9) for v in (read["points"][2]["x"], read["points"][2]["y"])] == [0.45, 0.95]
    tool._values["ZRotation"] = 15.0
    refused = mask_shapes.fusion_set_mask_shape("Poly", SQUARE, space="image", replace=True)
    assert refused["error_code"] == "IMAGE_SPACE_UNSUPPORTED"


def test_animate_reads_interpolated_frame(monkeypatch) -> None:
    comp, tool = _shape_comp(monkeypatch)
    comp.time = 7.0
    response = mask_shapes.fusion_animate_mask(
        "Poly", [{"frame": 0, "points": SQUARE}, {"frame": 10, "points": _scaled(SQUARE, 3)}]
    )
    assert response["success"] is True, response
    assert response["confirmed_state"]["keyframes"] == [0.0, 10.0]  # the seed key at frame 7 is gone
    assert comp.time == 7.0
    assert comp.start_undo_count == comp.end_undo_count == 1
    mid = mask_shapes.fusion_get_mask_shape("Poly", frame=5)
    assert mid["evaluation"] == "interpolated"
    assert abs(mid["points"][0]["x"] - (-0.2)) < 1e-9
    keys = mask_shapes.fusion_get_mask_shape("Poly", frame=0, include_keys=True)["keys"]
    assert [k["frame"] for k in keys] == [0.0, 10.0]
    assert tool.shape.spline is not None


def test_animate_point_count_and_overwrite_rules(monkeypatch) -> None:
    _, _ = _shape_comp(monkeypatch)
    mixed = mask_shapes.fusion_animate_mask("Poly", [{"frame": 0, "points": SQUARE}, {"frame": 5, "points": SQUARE[:3]}])
    assert mixed["error_code"] == "POINT_COUNT_MISMATCH"
    assert mask_shapes.fusion_animate_mask("Poly", [{"frame": 0, "points": SQUARE}])["success"] is True
    triangle = mask_shapes.fusion_set_mask_shape("Poly", SQUARE[:3], frame=20)
    assert triangle["error_code"] == "POINT_COUNT_MISMATCH"
    existing = mask_shapes.fusion_set_mask_shape("Poly", _scaled(SQUARE, 2), frame=0)
    assert existing["error_code"] == "KEYFRAME_EXISTS"
    overwrite = mask_shapes.fusion_set_mask_shape("Poly", _scaled(SQUARE, 2), frame=0, replace=True)
    assert overwrite["success"] is True
    static = mask_shapes.fusion_set_mask_shape("Poly", SQUARE)
    assert static["error_code"] == "SHAPE_REPLACE_REQUIRED"
    dup = mask_shapes.fusion_animate_mask("Poly", [{"frame": 3, "points": SQUARE}, {"frame": 3, "points": SQUARE}])
    assert dup["error_code"] == "INVALID_KEYS"


def test_animate_refuses_static_shape_without_replace(monkeypatch) -> None:
    _shape_comp(monkeypatch, empty=False)
    refused = mask_shapes.fusion_animate_mask("Poly", [{"frame": 0, "points": SQUARE}])
    assert refused["error_code"] == "SHAPE_REPLACE_REQUIRED"
    cleared = mask_shapes.fusion_animate_mask("Poly", [{"frame": 0, "points": SQUARE}], clear_existing=True)
    assert cleared["error_code"] == "SHAPE_REPLACE_REQUIRED"


def test_edit_points_static_and_keyed(monkeypatch) -> None:
    _, tool = _shape_comp(monkeypatch, empty=False)
    moved = mask_shapes.fusion_edit_mask_points("Poly", [{"op": "move", "index": 2, "x": 0.3, "y": 0.3}])
    assert moved["success"] is True, moved
    assert tool.shape.static["Points"][3]["X"] == 0.3
    bad = mask_shapes.fusion_edit_mask_points("Poly", [{"op": "move", "index": 9}])
    assert bad["error_code"] == "INVALID_OPS"

    mask_shapes.fusion_animate_mask("Poly", [{"frame": 0, "points": SQUARE}, {"frame": 10, "points": _scaled(SQUARE, 2)}], replace=True, clear_existing=True)
    assert mask_shapes.fusion_edit_mask_points("Poly", [{"op": "delete", "index": 0}])["error_code"] == "FRAME_REQUIRED"
    inserted = mask_shapes.fusion_edit_mask_points("Poly", [{"op": "insert", "index": 1, "x": 0.0, "y": -0.3}], frame=10)
    assert inserted["success"] is True, inserted
    assert inserted["applied_to_all_keys"] is True
    assert inserted["confirmed_state"]["point_count"] == 5
    assert len(tool.shape.spline.keys[0.0]["Points"]) == 5


def test_shape_tools_reject_non_shape_masks(monkeypatch) -> None:
    comp, _ = _shape_comp(monkeypatch)
    ellipse = PolygonTool("Ell", comp, "EllipseMask")
    ellipse._values.update({"Width": 0.3, "Height": 0.3, "Angle": 0.0})
    comp.tools["21"] = ellipse
    assert mask_shapes.fusion_set_mask_shape("Ell", SQUARE)["error_code"] == "NOT_A_SHAPE_MASK"
    params = mask_shapes.fusion_get_mask_shape("Ell")
    assert params["shape_kind"] == "parametric" and params["parameters"]["Width"] == 0.3
    assert mask_shapes.fusion_set_mask_shape("Poly", SQUARE, shape_index=2)["error_code"] == "SHAPE_INDEX_NOT_FOUND"
    assert mask_shapes.fusion_set_mask_shape("Poly", SQUARE, space="uv")["error_code"] == "INVALID_SPACE"


def test_bspline_keys_written_through_settings(monkeypatch) -> None:
    comp, _ = _shape_comp(monkeypatch)
    bspline = PolygonTool("BS", comp, "BSplineMask")
    comp.tools["22"] = bspline
    bspline.AddModifier("Polyline", "BezierSpline")  # Fusion creates BSplineMask animated, with an empty key
    bspline.shape.spline.keys = {0.0: {"__ctor": "BSplinePolyline", "Closed": True, "Points": {}}}
    response = mask_shapes.fusion_animate_mask("BS", [{"frame": 0, "points": SQUARE}, {"frame": 10, "points": _scaled(SQUARE, 2)}])
    # The fake's LoadSettings records the table instead of applying it, so read-back fails honestly.
    assert response["success"] is False
    table = bspline.load_calls[-1]["Tools"]["BSPolyline"]["KeyFrames"]
    assert sorted(table) == [0.0, 10.0]
    assert [table[f][1] for f in sorted(table)] == [0.0, 1.0]
    assert table[10.0]["Value"]["__ctor"] == "BSplinePolyline"
    assert table[10.0]["Value"]["Points"][1] == {"X": -0.2, "Y": -0.2}


# --------------------------------------------------------------------------- mask tools


def test_create_mask_validation(monkeypatch) -> None:
    _shape_comp(monkeypatch)
    assert masks.fusion_create_mask("blob")["error_code"] == "INVALID_MASK_TYPE"
    assert masks.fusion_create_mask("ellipse", points=SQUARE)["error_code"] == "POINTS_NOT_SUPPORTED"
    assert masks.fusion_create_mask("triangle", points=SQUARE)["error_code"] == "INVALID_POINTS"
    assert masks.fusion_create_mask("polygon", name="Poly")["error_code"] == "INVALID_NODE_NAME"
    assert masks.fusion_create_mask("ellipse", attach_to="Transform1", attach_input="Blend")["error_code"] == "NOT_A_MASK_INPUT"
    assert masks.fusion_create_mask("ellipse", image_source="Background1")["error_code"] == "IMAGE_SOURCE_NOT_SUPPORTED"
    assert masks.fusion_create_mask("ellipse", combine_with="Blur1")["error_code"] == "NOT_A_MASK_NODE"


def test_set_mask_properties_validates_everything_first(monkeypatch) -> None:
    _, tool = _shape_comp(monkeypatch)
    unknown = masks.fusion_set_mask_properties("Poly", {"soft_edge": 0.01, "sparkle": 1})
    assert unknown["error_code"] == "UNKNOWN_PROPERTY"
    assert ("SoftEdge", 0.01) not in tool.set_input_calls
    tool.AddModifier("Polyline", "BezierSpline")
    animated = masks.fusion_set_mask_properties("Poly", {"Polyline": {}})
    assert animated["error_code"] == "INPUT_ANIMATED"
    done = masks.fusion_set_mask_properties("Poly", {"soft_edge": 0.02, "level": 0.5})
    assert done["success"] is True, done
    assert ("SoftEdge", 0.02) in tool.set_input_calls and ("Level", 0.5) in tool.set_input_calls


def test_resolve_property_maps_angle_and_multipoly() -> None:
    poly = FakeTool("P", "PolylineMask")
    poly._inputs["ZRotation"] = FakeInput(poly, "ZRotation", "Number")
    assert masks._resolve_property(poly, "PolylineMask", "angle", None)[0] == "ZRotation"
    multi = FakeTool("M", "MultiPoly")
    multi._inputs["PolyMask2.SoftEdge"] = FakeInput(multi, "PolyMask2.SoftEdge", "Number")
    assert masks._resolve_property(multi, "MultiPoly", "soft_edge", 2)[0] == "PolyMask2.SoftEdge"
    wide = FakeTool("W", "PolylineMask")
    mask_width = FakeInput(wide, "MaskWidth", "Number")
    mask_width._attrs["INPS_Name"] = "Width"
    wide._inputs["MaskWidth"] = mask_width
    assert masks._resolve_property(wide, "PolylineMask", "width", None)[0] is None  # no name fallback


def test_follow_expression() -> None:
    expression = masks._follow_expression("Trk", "Center", "UnsteadyPosition", (-0.2, 0.1))
    assert expression == "Point(Trk.UnsteadyPosition.X + -0.2, Trk.UnsteadyPosition.Y + 0.1)"


# --------------------------------------------------------------------------- foundations


def test_add_tool_detached_clears_and_restores_active_tool() -> None:
    calls: list[Any] = []

    class Comp:
        ActiveTool = "Blur1"

        def SetActiveTool(self, tool: Any) -> None:
            calls.append(("active", tool))

        def AddTool(self, tool_id: str, x: float, y: float) -> str:
            calls.append(("add", tool_id, x, y))
            return "new"

    assert safety.add_tool_detached(Comp(), "Saver") == "new"
    assert calls == [("active", None), ("add", "Saver", -32768, -32768), ("active", "Blur1")]


def test_channel_stats_centroid_and_bbox(tmp_path: Path) -> None:
    png = tmp_path / "c.png"
    white, clear = (255, 255, 255, 255), (0, 0, 0, 0)
    # 4x2 image, opaque pixels in the top row's right half (PNG rows are top-down).
    _write_png(png, 4, 2, [[clear, clear, white, white], [clear, clear, clear, clear]])
    stats = channel_stats(png)
    assert stats["alpha_coverage"] == 0.25
    assert stats["alpha_centroid"] == [0.75, 0.75]
    assert stats["alpha_bbox"] == {"x_min": 0.5, "x_max": 1.0, "y_min": 0.5, "y_max": 1.0}
