"""Unit tests for the v0.3 Phase 3 tracking tools (mocked Fusion objects)."""

from __future__ import annotations

import math
from typing import Any

from fusion_mcp.tools import buttons, preview, trackers

from test_connections import FakeComp, FakeInput, FakeTool

IDENTITY = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


# --------------------------------------------------------------------------- fakes


class TrackTool(FakeTool):
    """Tracker / Planar Tracker with numbered inputs, timed SetInput and SaveSettings."""

    def __init__(self, name: str, reg_id: str, input_ids: list[str], saved: dict[str, Any] | None = None) -> None:
        super().__init__(name, reg_id)
        for input_id in input_ids:
            self._inputs[input_id] = FakeInput(self, input_id, "Number")
        self.saved = saved
        self.loaded: dict[str, Any] | None = None

    def SetInput(self, input_id: str, value: Any, *time: Any) -> bool:
        self.set_input_calls.append((input_id, value))
        self._values[input_id] = value
        return True

    def SaveSettings(self) -> Any:
        return self.saved

    def LoadSettings(self, table: dict[str, Any]) -> bool:
        self.loaded = table
        self.saved = table
        return True


class TrackComp(FakeComp):
    def __init__(self) -> None:
        super().__init__()
        self.pasted: list[dict[str, Any]] = []
        self.attrs = {"COMPS_Name": "MockComp", "COMPN_CurrentTime": 0.0, "COMPN_RenderStart": 0.0, "COMPN_RenderEnd": 20.0}

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        return self.attrs.get(attr_name) if attr_name else dict(self.attrs)

    def SetAttrs(self, attrs: dict[str, Any]) -> None:
        self.attrs.update(attrs)

    def SetActiveTool(self, tool: Any) -> None:
        pass

    def Paste(self, table: dict[str, Any]) -> bool:
        self.pasted.append(table)
        for name, entry in table["Tools"].items():
            if entry.get("__ctor") == "Tracker":
                slots = [f"PatternCenter{n}" for n in entry["Trackers"]]
                tool = TrackTool(name, "Tracker", slots + ["Foreground"])
                tool.saved = {"Tools": {name: {"Inputs": entry["Inputs"]}}}
                self.tools[str(self.next_id)] = tool
                self.next_id += 1
        return True

    def add(self, tool: FakeTool) -> FakeTool:
        self.tools[str(self.next_id)] = tool
        self.next_id += 1
        return tool


def _comp(monkeypatch) -> TrackComp:
    comp = TrackComp()
    monkeypatch.setattr(trackers, "_active_comp", lambda operation: (comp, None))
    return comp


def _tracker(comp: TrackComp, name: str = "Trk", points: int = 1, connected: bool = True) -> TrackTool:
    slots = [f"PatternCenter{n}" for n in range(1, points + 1)]
    tool = TrackTool(name, "Tracker", slots + ["Foreground", "Operation", "Merge", "TopLeft", "TopRight", "BottomLeft", "BottomRight"])
    tool.saved = {"Tools": {name: {"Inputs": {}}}}
    if connected:
        tool._inputs["Input"].ConnectTo(comp.tools["1"].GetOutputList()["Output"])
    return comp.add(tool)


def _planar(comp: TrackComp, name: str = "PT", operation: str = "Track", region: int = 0, keys: dict | None = None) -> TrackTool:
    tool = TrackTool(name, "Dimension.PlanarTracker", ["Background", "Pattern.Polygon", "Track", "Operation", "ReferenceTime"])
    tool._values.update({"Operation": operation, "ReferenceTime": 0.0})
    if region:
        tool._values["Pattern.Polygon"] = {"Closed": True, "Points": {i + 1: {"X": 0.0, "Y": 0.0} for i in range(region)}}
    tool._inputs["Background"].ConnectTo(comp.tools["1"].GetOutputList()["Output"])
    tool.saved = {"Tools": {name: {"Inputs": {"Track": {"__ctor": "Input", "SourceOp": f"{name}Track", "Source": "Value"}}},
                            f"{name}Track": {"__ctor": "BezierSpline", "KeyFrames": keys or {}}}}
    return comp.add(tool)


# --------------------------------------------------------------------------- pure helpers


def test_matrix_conversion_round_trip() -> None:
    h = [[1.1, 0.05, 0.02], [-0.03, 0.95, -0.04], [0.01, -0.02, 1.0]]
    flat = trackers._from_3x3(h)
    assert sorted(flat) == list(range(16))
    assert flat[2] == flat[6] == flat[8] == flat[9] == flat[11] == flat[14] == 0.0 and flat[10] == 1.0
    back = trackers._to_3x3(flat)
    assert back is not None
    assert max(abs(back[r][c] - h[r][c]) for r in range(3) for c in range(3)) < 1e-12
    inverse = trackers._inverse_3x3(h)
    assert inverse is not None
    product = [[sum(h[r][k] * inverse[k][c] for k in range(3)) for c in range(3)] for r in range(3)]
    scale = product[2][2]
    assert max(abs(product[r][c] / scale - IDENTITY[r][c]) for r in range(3) for c in range(3)) < 1e-12
    assert trackers._inverse_3x3([[1, 2, 3], [2, 4, 6], [0, 0, 1]]) is None
    assert trackers._to_3x3({0: 1.0}) is None
    # Translation-only ToRef (current -> reference) lives in m12, m13.
    assert trackers._to_3x3(trackers._from_3x3([[1, 0, -0.06], [0, 1, -0.04], [0, 0, 1]]))[0][2] == -0.06


def test_parse_track_frames() -> None:
    parsed, reason = trackers._parse_track_frames([{"frame": 0, "to_reference": IDENTITY}, {"frame": 1, "from_reference": [[2, 0, 0], [0, 2, 0], [0, 0, 1]]}])
    assert reason is None and parsed is not None
    assert math.isclose(parsed[1.0][0][0], 0.5)
    assert trackers._parse_track_frames([])[1]
    assert trackers._parse_track_frames([{"frame": 0}])[1]
    assert trackers._parse_track_frames([{"frame": 0, "to_reference": [[1, 0], [0, 1]]}])[1]
    assert trackers._parse_track_frames([{"frame": 0, "to_reference": IDENTITY}, {"frame": 0, "to_reference": IDENTITY}])[1]


def test_path_tables_and_samples() -> None:
    samples, reason = trackers._path_samples([{"frame": 2, "x": 0.5, "y": 0.5}, {"frame": 0, "x": 0.3, "y": 0.4}, {"frame": 1, "x": 0.4, "y": 0.45}])
    assert reason is None and samples is not None and [s[0] for s in samples] == [0, 1, 2]
    polyline, keys = trackers._path_tables(samples)
    assert polyline["Points"][1]["X"] == -0.2 and math.isclose(polyline["Points"][1]["Y"], -0.1)
    assert [round(keys[f][1], 12) for f in (0.0, 1.0, 2.0)] == [0.0, 0.5, 1.0]
    assert trackers._path_samples([{"frame": 0, "x": 0, "y": 0}])[1]
    assert trackers._path_samples([{"frame": 0, "x": 0, "y": 0}, {"frame": 0, "x": 1, "y": 1}])[1] == "frames must be unique."
    # A still path keeps a valid displacement (no division by zero).
    _, still = trackers._path_tables([(0, 0.5, 0.5), (1, 0.5, 0.5)])
    assert [still[0.0][1], still[1.0][1]] == [0.0, 1.0]


def test_slot_settings_and_polygon_validation() -> None:
    slot, reason = trackers._slot_settings({"x": 0.3, "y": 0.4, "pattern_width": 0.1}, 0, 5.0)
    assert reason is None and slot == {"x": 0.3, "y": 0.4, "pattern_width": 0.1, "pattern_frame": 5.0, "name": "Pattern 1"}
    assert "pattern_width" in trackers._slot_settings({"x": 0.3, "y": 0.4, "pattern_width": 2}, 0, 0)[1]
    assert trackers._slot_settings({"x": "a", "y": 0.4}, 0, 0)[1]
    assert trackers._slot_settings([0.3, 0.4], 0, 0)[1]
    polygon, reason = trackers._polygon([[0.3, 0.3], {"x": 0.7, "y": 0.3}, {1: 0.7, 2: 0.7}], (0.5, 0.5))
    assert reason is None and math.isclose(polygon["Points"][1]["X"], -0.2) and math.isclose(polygon["Points"][3]["Y"], 0.2)
    assert trackers._polygon([[0.3, 0.3], [0.4, 0.4]], (0.5, 0.5))[1]


# --------------------------------------------------------------------------- Tracker


def test_tracker_create_paste_table(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    response = trackers.fusion_tracker_create(
        [{"x": 0.3, "y": 0.4, "pattern_width": 0.1}, {"x": 0.6, "y": 0.5, "path": [{"frame": 0, "x": 0.6, "y": 0.5}, {"frame": 5, "x": 0.7, "y": 0.5}]}],
        source_node="Background1", name="T1", operation_mode="match_move", adaptive_mode="every_frame",
    )
    table = comp.pasted[0]["Tools"]
    entry = table["T1"]
    assert entry["__ctor"] == "Tracker"
    assert entry["Trackers"][1] == {"IsAI": False, "ID": 0, "PatternTime": 0.0, "PatternX": 0.3, "PatternY": 0.4}
    assert entry["Inputs"]["Operation"]["Value"] == 1.0 and entry["Inputs"]["AdaptiveMode"]["Value"] == 1.0
    assert entry["Inputs"]["PatternWidth1"]["Value"] == 0.1
    assert entry["Inputs"]["TrackedCenter2"] == {"__ctor": "Input", "SourceOp": "T1Point2Path", "Source": "Position"}
    assert table["T1Point2Path"]["__ctor"] == "PolyPath" and table["T1Point2PathDisplacement"]["__ctor"] == "BezierSpline"
    tracker = trackers._find_tool(comp, "T1")[1]
    assert tracker._inputs["Input"].GetConnectedOutput() is comp.tools["1"].GetOutputList()["Output"]
    # The fake does not evaluate the pasted path, so the read-back check reports it honestly.
    assert response["success"] is False and "reads back wrong" in response["errors"][0]


def test_tracker_create_validation_and_rollback(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    assert trackers.fusion_tracker_create([])["error_code"] == "INVALID_POINTS"
    assert trackers.fusion_tracker_create([{"x": 0.3}])["error_code"] == "INVALID_POINTS"
    assert trackers.fusion_tracker_create([{"x": 0.3, "y": 0.4}], operation_mode="spin")["error_code"] == "INVALID_OPERATION"
    assert trackers.fusion_tracker_create([{"x": 0.3, "y": 0.4}], adaptive_mode="x")["error_code"] == "INVALID_ADAPTIVE_MODE"
    assert trackers.fusion_tracker_create([{"x": 0.3, "y": 0.4}], name="Blur1")["error_code"] == "INVALID_NODE_NAME"
    assert trackers.fusion_tracker_create([{"x": 0.3, "y": 0.4}], source_node="Nope")["error_code"] == "NODE_NOT_FOUND"
    assert comp.pasted == []

    monkeypatch.setattr(comp, "Paste", lambda table: False)
    failed = trackers.fusion_tracker_create([{"x": 0.3, "y": 0.4}], name="T2")
    assert failed["error_code"] == "CREATE_TRACKER_FAILED" and failed["rolled_back"] is True
    assert trackers._find_tool(comp, "T2")[1] is None


def test_tracker_run_guards(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    _tracker(comp, "Loose", connected=False)
    _tracker(comp, "Trk")
    assert trackers.fusion_tracker_run("Blur1")["error_code"] == "WRONG_TOOL_TYPE"
    assert trackers.fusion_tracker_run("Trk", direction="sideways")["error_code"] == "INVALID_DIRECTION"
    assert trackers.fusion_tracker_run("Loose", confirm=True)["error_code"] == "NO_INPUT_IMAGE"
    assert trackers.fusion_tracker_run("Trk", start_frame="x")["error_code"] == "INVALID_FRAME"

    calls = []
    monkeypatch.setattr(trackers, "fusion_press_button", lambda node, button, **kw: calls.append((node, button, kw)) or {"success": True})
    response = trackers.fusion_tracker_run("Trk", direction="reverse", confirm=True)
    assert calls[0][1] == "TrackReverse" and calls[0][2]["at_time"] == 20.0 and calls[0][2]["confirm"] is True
    assert response["operation"] == "fusion_tracker_run" and response["start_frame"] == 20.0


def test_tracker_set_path_rules(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    tool = _tracker(comp, "Trk")
    samples = [{"frame": 0, "x": 0.3, "y": 0.4}, {"frame": 1, "x": 0.32, "y": 0.41}]
    assert trackers.fusion_tracker_set_path("Trk", 2, samples)["error_code"] == "POINT_NOT_FOUND"
    assert trackers.fusion_tracker_set_path("Trk", 1, samples)["error_code"] == "NO_PATH_MODIFIER"
    assert trackers.fusion_tracker_get_path("Trk", 1)["error_code"] == "NO_TRACK_PATH"
    tool.saved = {"Tools": {
        "Trk": {"Inputs": {"TrackedCenter1": {"__ctor": "Input", "SourceOp": "TrkPath", "Source": "Position"}}},
        "TrkPath": {"__ctor": "PolyPath", "Inputs": {"Displacement": {"__ctor": "Input", "SourceOp": "TrkDisp", "Source": "Value"}}},
        "TrkDisp": {"__ctor": "BezierSpline", "KeyFrames": {0.0: {1: 0.0}}},
    }}
    assert trackers.fusion_tracker_set_path("Trk", 1, samples)["error_code"] == "TRACK_PATH_EXISTS"
    response = trackers.fusion_tracker_set_path("Trk", 1, samples, replace=True)
    assert tool.loaded is not None
    assert sorted(tool.loaded["Tools"]["TrkDisp"]["KeyFrames"]) == [0.0, 1.0]
    assert tool.loaded["Tools"]["TrkPath"]["Inputs"]["PolyLine"]["Value"]["Points"][2]["X"] == 0.32 - 0.5
    assert response["success"] is False  # the fake cannot evaluate the path; reported, not hidden


def test_tracker_operation_corners(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    _tracker(comp, "Two", points=2)
    tool = _tracker(comp, "Four", points=4)
    assert trackers.fusion_tracker_set_operation("Two", "corner_positioning")["error_code"] == "NOT_ENOUGH_POINTS"
    assert trackers.fusion_tracker_set_operation("Four", "corner_positioning", corners={"top_left": 7})["error_code"] == "INVALID_CORNERS"
    assert trackers.fusion_tracker_set_operation("Four", "match_move", corners={"top_left": 1})["error_code"] == "CORNERS_NOT_USED"
    assert trackers.fusion_tracker_set_operation("Four", "match_move", merge="sideways")["error_code"] == "INVALID_MERGE"
    assert trackers.fusion_tracker_set_operation("Four", "match_move", foreground_node="Nope")["error_code"] == "NODE_NOT_FOUND"
    corners = {"top_left": 4, "top_right": 3, "bottom_left": 2, "bottom_right": 1}
    response = trackers.fusion_tracker_set_operation("Four", "corner_positioning", corners=corners, merge="fg_only",
                                                     foreground_node="Transform1")
    assert response["success"] is True, response
    assert tool._values["Operation"] == 2 and tool._values["Merge"] == 1
    assert [tool._values[k] for k in ("TopLeft", "TopRight", "BottomLeft", "BottomRight")] == [3, 2, 1, 0]
    assert tool._inputs["Foreground"].GetConnectedOutput() is not None

    stab = trackers.fusion_tracker_stabilize_setup("Four", rotation=True, reference_frame=7)
    assert stab["success"] is True
    assert tool._values["Merge"] == 0 and tool._values["Reference"] == 4 and tool._values["CustomTime"] == 7.0
    assert trackers.fusion_tracker_stabilize_setup("Four", reference="middle")["error_code"] == "INVALID_REFERENCE"


def test_tracker_link_output_names(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    _tracker(comp, "Trk", points=2)
    assert trackers.fusion_tracker_link_output("Trk", "Transform1", "Center", output="position")["error_code"] == "POINT_REQUIRED"
    assert trackers.fusion_tracker_link_output("Trk", "Transform1", "Center", output="steady_angle", point=1)["error_code"] == "POINT_NOT_SUPPORTED"
    assert trackers.fusion_tracker_link_output("Trk", "Transform1", "Center", output="position", point=3)["error_code"] == "POINT_NOT_FOUND"
    calls = []
    monkeypatch.setattr(trackers, "fusion_link_input", lambda *args, **kw: calls.append(args) or {"success": True})
    assert trackers.fusion_tracker_link_output("Trk", "Transform1", "Center", output="position", point=2)["tracker_output"] == "Position2"
    assert trackers.fusion_tracker_link_output("Trk", "Transform1", "Center")["tracker_output"] == "SteadyPosition"
    assert calls[0] == ("Transform1", "Center", "Trk", "Position2")


# --------------------------------------------------------------------------- Planar Tracker


def test_planar_run_guards(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    _planar(comp, "NoRegion")
    _planar(comp, "Steady", operation="Steady", region=4)
    _planar(comp, "Ready", region=4)
    assert trackers.fusion_planar_tracker_run("Trk")["error_code"] == "NODE_NOT_FOUND"
    assert trackers.fusion_planar_tracker_run("NoRegion", confirm=True)["error_code"] == "NO_TRACK_REGION"
    assert trackers.fusion_planar_tracker_run("Steady", confirm=True)["error_code"] == "NOT_IN_TRACK_MODE"
    calls = []
    monkeypatch.setattr(trackers, "fusion_press_button", lambda node, button, **kw: calls.append((button, kw["at_time"])) or {"success": True})
    trackers.fusion_planar_tracker_run("Ready", direction="to_start", confirm=True)
    assert calls == [("TrackToStart", 0.0)]


def test_planar_set_mode_validation(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    tool = _planar(comp, "PT", region=4)
    assert trackers.fusion_planar_tracker_set_mode("PT", "stabilize")["error_code"] == "MODE_NOT_SUPPORTED"
    assert trackers.fusion_planar_tracker_set_mode("PT", "wobble")["error_code"] == "INVALID_MODE"
    assert trackers.fusion_planar_tracker_set_mode("PT", "track", steady_frame=3)["error_code"] == "OPTION_NOT_USED"
    assert trackers.fusion_planar_tracker_set_mode("PT", "steady", corner_pin_image="Transform1")["error_code"] == "OPTION_NOT_USED"
    assert trackers.fusion_planar_tracker_set_mode("PT", "corner_pin", corner_pin_corners={"middle": [0, 0]})["error_code"] == "INVALID_CORNERS"
    steady = trackers.fusion_planar_tracker_set_mode("PT", "steady", steady_frame=5)
    assert steady["success"] is True and tool._values["SteadyTime"] == 5.0
    assert any("no track data" in w for w in steady["warnings"])


def test_track_keys_skip_placeholder_and_set_track_data(monkeypatch) -> None:
    comp = _comp(monkeypatch)
    placeholder = {20.0: {1: 0.0, "Value": {"__ctor": "Matrix", "IsBogus": True, "ToRef": trackers._from_3x3(IDENTITY)}}}
    tool = _planar(comp, "PT", keys=placeholder)
    assert trackers._track_keys(tool) == ("PTTrack", {})
    assert trackers.fusion_planar_tracker_get_track_data("PT")["error_code"] == "NO_PLANAR_TRACK"
    assert trackers.fusion_planar_tracker_create_planar_transform("PT")["error_code"] == "NO_PLANAR_TRACK"

    shift = [[1.0, 0.0, -0.06], [0.0, 1.0, -0.04], [0.0, 0.0, 1.0]]
    written = trackers.fusion_planar_tracker_set_track_data("PT", [{"frame": 0, "to_reference": IDENTITY}, {"frame": 20, "to_reference": shift}])
    assert written["success"] is True and written["route"] == "load_settings", written
    keys = tool.loaded["Tools"]["PTTrack"]["KeyFrames"]
    assert sorted(keys) == [0.0, 20.0] and keys[20.0]["Value"]["ToRef"][12] == -0.06 and keys[20.0]["Value"]["RefTime"] == 0.0
    assert trackers.fusion_planar_tracker_set_track_data("PT", [{"frame": 0, "to_reference": IDENTITY}])["error_code"] == "TRACK_DATA_EXISTS"

    data = trackers.fusion_planar_tracker_get_track_data("PT")
    assert [f["frame"] for f in data["frames"]] == [0.0, 20.0]
    assert data["frames"][1]["from_reference"][0][2] == 0.06 and data["reference_frame"] == 0.0


# --------------------------------------------------------------------------- shared fixes


def test_console_since_reads_only_new_lines() -> None:
    class Console:
        def GetConsoleHistory(self, sequence: int) -> dict[Any, Any]:
            lines = {1: "old", 2: "older render", 3: "Render started", 4: "Render failed at frame 3"}
            entries = {n: {"Text": text + "\n"} for n, text in lines.items() if n >= sequence}
            return entries | {"First": sequence, "Last": 4, "Count": len(entries), "Total": 4}

    assert buttons._console_total(Console()) == 4
    assert buttons._console_since(Console(), 2) == ["Render started", "Render failed at frame 3"]
    assert buttons._console_since(Console(), 4) == []


def test_preview_restores_render_range_and_time() -> None:
    comp = TrackComp()
    before = dict(comp.attrs)
    comp.attrs.update({"COMPN_RenderStart": 7.0, "COMPN_RenderEnd": 7.0, "COMPN_CurrentTime": 7.0})
    preview._restore_time(comp, before)
    assert (comp.attrs["COMPN_RenderStart"], comp.attrs["COMPN_RenderEnd"]) == (0.0, 20.0)
