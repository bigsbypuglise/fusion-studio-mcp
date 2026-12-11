"""Unit tests for the v0.4 Phase 4 tools: Magic Mask, Camera Tracker, Surface Tracker
(mocked Fusion objects; the live behaviour is in tests/test_live_phase4.py)."""

from __future__ import annotations

import threading
import time
from typing import Any

from fusion_mcp import camera_solve, dialogs
from fusion_mcp.tools import buttons, camera_tracker, magic_mask

from test_trackers import TrackComp, TrackTool


def _trackset(lengths: list[int]) -> dict[str, Any]:
    tracks = {}
    for index, length in enumerate(lengths, 1):
        markers = {k + 1: {"Time": float(k), "Correlation": 1.0, "Center": {1: 0.1 * index, 2: 0.01 * k}} for k in range(length)}
        tracks[index] = {"ID": 10 + index, "BaseName": "auto", "EndStatus": "Lost" if index % 2 else "CrossCheck", "Markers": markers}
    return {"Version": {}, "Resolution": {"Width": 1920, "Height": 1080}, "Tracks": tracks}


RECONSTRUCTION = {
    "SolveCalled": True,
    "SolveConverged": True,
    "SolveError": 0.0312,
    "SolveNumTracks": 142,
    "Locators": {1: {"TrackID": 11, "SolveError": {"Avg": 0.05}}, 2: {"TrackID": 12, "SolveError": {"Avg": 0.2}}},
    "FocalLength": 35.0,
    "FocalLengthEstimate": 35.0,
    "PrinciplePoint": {1: 0.5, 2: 0.5},
    "Lens": {"k1": 0.0, "k2": 0.0},
    "SeedTime1": 10.0,
    "SeedTime2": 15.0,
    "SolveRange": {"Start": 0.0, "End": 30.0},
    "SolveTime": 0.14,
}


# --------------------------------------------------------------------------- camera_solve


def test_track_summary_and_usable_tracks() -> None:
    trackset = _trackset([3, 6, 12, 31])
    assert camera_solve.track_lengths(trackset) == [3, 6, 12, 31]
    assert camera_solve.usable_tracks(trackset, 6) == 3
    summary = camera_solve.track_summary(trackset, 6)
    assert summary["total"] == 4 and summary["usable"] == 3
    assert (summary["length_min"], summary["length_median"], summary["length_max"]) == (3, 12, 31)
    assert summary["frames"] == [0.0, 30.0]
    assert summary["fewest_tracks_on_a_frame"] == {"frame": 12.0, "tracks": 1}
    assert summary["end_status"] == {"Lost": 2, "CrossCheck": 2}
    assert camera_solve.track_summary({}, 6)["total"] == 0
    assert camera_solve.marker_at(trackset, 12, 5.0) == (0.2, 0.05)
    assert camera_solve.marker_at(trackset, 11, 5.0) is None  # track 11 is only 3 frames long
    assert camera_solve.marker_at(trackset, 99, 0.0) is None


def test_solve_summary() -> None:
    assert camera_solve.solve_summary({}) == {"solved": False}
    summary = camera_solve.solve_summary(RECONSTRUCTION)
    assert summary["solved"] and summary["converged"] and summary["solve_error_below_1px"]
    assert summary["average_solve_error_px"] == 0.0312
    assert summary["locators"] == 2 and summary["locator_error_px"] == {"median": 0.2, "max": 0.2}
    assert summary["seed_frames"] == [10.0, 15.0] and summary["solve_range"] == [0.0, 30.0]
    assert summary["focal_length_mm"] == 35.0 and summary["principal_point"] == [0.5, 0.5]
    assert camera_solve.solve_summary(RECONSTRUCTION | {"SolveError": 1.5})["solve_error_below_1px"] is False


def test_tool_entry_finds_the_camera_tracker() -> None:
    saved = {"Tools": {"XOffset": {"__ctor": "BezierSpline"}, "CT1": {"__ctor": "Dimension.CameraTracker", "TrackSet": {}}}}
    assert camera_solve.tool_entry(saved, "CT1")["TrackSet"] == {}
    assert camera_solve.tool_entry(saved, "Other")["__ctor"] == "Dimension.CameraTracker"
    assert camera_solve.tool_entry(None, "CT1") == {}


# --------------------------------------------------------------------------- dialogs / buttons


def test_progress_dialog_detection() -> None:
    assert dialogs.is_progress({"dialogs": [{"title": "Solving frames: CT1"}]})
    assert not dialogs.is_progress({"dialogs": [{"title": "CameraTracker1"}]})
    assert not dialogs.is_progress({"dialogs": [{"title": "Solving frames: CT1"}, {"title": "(untitled)"}]})
    assert not dialogs.is_progress({"dialogs": []})


def test_job_waits_through_a_progress_dialog(monkeypatch) -> None:
    comp = TrackComp()
    comp.attrs["COMPB_Rendering"] = False
    states = [
        {"modal_open": True, "dialogs": [{"title": "Solving frames: CT1"}]},
        {"modal_open": True, "dialogs": [{"title": "Solving frames: CT1"}]},
        {"modal_open": False, "dialogs": []},
    ]
    monkeypatch.setattr(buttons, "fusion_modal_state", lambda: states.pop(0) if len(states) > 1 else states[0])
    monkeypatch.setattr(buttons, "dialog_contents", lambda: (_ for _ in ()).throw(AssertionError("not a blocking dialog")))
    monkeypatch.setattr(buttons, "_console_tail", lambda comp, n=6: ["Solve CONVERGED"])
    monkeypatch.setattr(buttons.time, "sleep", lambda s: None)
    thread = threading.Thread(target=lambda: None)
    thread.start()
    thread.join()
    job = buttons.Job("job-x", "CT1", "Dimension.CameraTracker", "DoSolve", time.time(), thread, comp=comp)
    buttons._JOBS[job.job_id] = job
    try:
        response = buttons.fusion_get_job_status(job.job_id, wait=True, timeout_s=5)
    finally:
        buttons._JOBS.pop(job.job_id, None)
    assert response["success"] is True and response["job"]["state"] == "finished", response


def test_job_stays_running_while_the_press_has_not_returned() -> None:
    comp = TrackComp()
    comp.attrs["COMPB_Rendering"] = False
    release = threading.Event()
    thread = threading.Thread(target=release.wait)
    thread.start()
    job = buttons.Job("job-y", "CT1", "Dimension.CameraTracker", "DoSolve", time.time(), thread, comp=comp)
    buttons._refresh(job, comp)
    assert job.state == "running"
    release.set()
    thread.join()


def test_allow_list_phase4() -> None:
    surface = buttons.BUTTON_ALLOW_LIST["SurfaceTracker"]
    assert surface["TrackForward"] == (buttons.TRACK, True) and surface["TrackReverse"] == (buttons.TRACK, True)
    assert surface["StopTracking"][0] == buttons.STOP
    camera = buttons.BUTTON_ALLOW_LIST["Dimension.CameraTracker"]
    assert camera["AutoTrack"] == (buttons.TRACK, True) and camera["DoSolve"] == (buttons.TRACK, True)
    assert camera["RunExporter"] == (buttons.QUICK, True)


def _camera(comp: TrackComp, name: str = "CT1", lengths: list[int] | None = None, solved: bool = False,
            connected: bool = True) -> TrackTool:
    entry: dict[str, Any] = {"__ctor": "Dimension.CameraTracker", "TrackSet": _trackset(lengths or [])}
    if solved:
        entry["Reconstruction"] = RECONSTRUCTION
    ids = ["ImageToTrack", "TrackMask", "TrackFiltering.MinimumTrackLength", *camera_tracker.EXPORT_OPTIONS.values(),
           *camera_tracker.PREVIOUS_EXPORT.values(), *camera_tracker.SOLVED_CAMERA.values()]
    tool = TrackTool(name, camera_tracker.CAMERA_TRACKER, ids, saved={"Tools": {name: entry}})
    tool._values["TrackFiltering.MinimumTrackLength"] = 6.0
    if connected:
        tool._inputs["ImageToTrack"].ConnectTo(comp.tools["1"].GetOutputList()["Output"])
    return comp.add(tool)


def test_solve_preflight_refuses_without_enough_tracks() -> None:
    comp = TrackComp()
    few = _camera(comp, "CT1", lengths=[10] * 5 + [3] * 20)
    risk = buttons._preflight(few, "Dimension.CameraTracker", "DoSolve")
    assert risk and risk["error_code"] == "NOT_ENOUGH_TRACKS" and "5 track(s)" in risk["error_message"]
    plenty = _camera(comp, "CT2", lengths=[10] * 8)
    assert buttons._preflight(plenty, "Dimension.CameraTracker", "DoSolve") is None
    assert buttons._preflight(few, "Dimension.CameraTracker", "AutoTrack") is None


# --------------------------------------------------------------------------- Camera Tracker tools


def _ct_comp(monkeypatch) -> TrackComp:
    comp = TrackComp()
    monkeypatch.setattr(camera_tracker, "_active_comp", lambda operation: (comp, None))
    return comp


def test_camera_tracker_create_validates_before_adding(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    count = len(comp.tools)
    assert camera_tracker.fusion_camera_tracker_create("Background1", focal_length_mm=-5)["error_code"] == "INVALID_VALUE"
    assert camera_tracker.fusion_camera_tracker_create("Background1", track_channel="alpha")["error_code"] == "INVALID_VALUE"
    assert camera_tracker.fusion_camera_tracker_create("Nope")["error_code"] == "NODE_NOT_FOUND"
    assert camera_tracker.fusion_camera_tracker_create("Background1", name="Transform1")["error_code"] == "INVALID_NODE_NAME"
    assert len(comp.tools) == count


def test_camera_tracker_auto_track_and_solve_refusals(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    _camera(comp, "CT1", connected=False)
    assert camera_tracker.fusion_camera_tracker_auto_track("CT1", confirm=True)["error_code"] == "NO_INPUT_IMAGE"
    assert camera_tracker.fusion_camera_tracker_solve("CT1", confirm=True)["error_code"] == "NO_INPUT_IMAGE"
    assert camera_tracker.fusion_camera_tracker_solve("Transform1", confirm=True)["error_code"] == "WRONG_TOOL_TYPE"


def test_camera_tracker_auto_track_reports_tracks(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    _camera(comp, "CT1", lengths=[12] * 10)
    calls = []

    def press(node, button, **kw):
        calls.append((node, button, kw))
        return {"success": True, "job": {"state": "finished"}, "warnings": []}

    monkeypatch.setattr(camera_tracker, "fusion_press_button", press)
    response = camera_tracker.fusion_camera_tracker_auto_track("CT1", confirm=True)
    assert calls[0][:2] == ("CT1", "AutoTrack") and calls[0][2]["confirm"] is True
    assert response["tracks"]["usable"] == 10 and "10 usable" in response["summary"]


def test_camera_tracker_solve_report_and_path(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    tool = _camera(comp, "CT1", lengths=[12] * 10, solved=True)
    tool._values["SolvedCamera.Translate.X"] = 1.0
    report = camera_tracker.fusion_camera_tracker_get_solve_report("CT1", sample_every=10)
    assert report["success"] and report["solve"]["average_solve_error_px"] == 0.0312
    assert [sample["frame"] for sample in report["camera_path"]] == [0.0, 10.0, 20.0, 30.0]
    assert report["camera_path"][0]["tx"] == 1.0
    assert "0.0312 px" in report["summary"]
    assert camera_tracker.fusion_camera_tracker_get_solve_report("CT1", sample_every=0)["error_code"] == "INVALID_VALUE"
    unsolved = _camera(comp, "CT2", lengths=[12] * 10)
    assert unsolved is not None
    report = camera_tracker.fusion_camera_tracker_get_solve_report("CT2")
    assert report["solve"] == {"solved": False} and "Not solved yet" in report["warnings"][0]


def test_camera_tracker_solve_returns_the_report(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    _camera(comp, "CT1", lengths=[12] * 10, solved=True)
    monkeypatch.setattr(camera_tracker, "fusion_press_button",
                        lambda node, button, **kw: {"success": True, "job": {"state": "finished"}, "warnings": []})
    response = camera_tracker.fusion_camera_tracker_solve("CT1", confirm=True)
    assert response["success"] and response["solve"]["converged"] and response["tracks"]["total"] == 10


def test_export_scene_refusals_and_flags(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    _camera(comp, "CT1", lengths=[12] * 10)
    assert camera_tracker.fusion_camera_tracker_export_scene("CT1")["error_code"] == "NOT_SOLVED"
    solved = _camera(comp, "CT2", lengths=[12] * 10, solved=True)
    assert camera_tracker.fusion_camera_tracker_export_scene("CT2", include={"lights": True})["error_code"] == "INVALID_INCLUDE"
    assert camera_tracker.fusion_camera_tracker_export_scene("CT2", include={"camera": "yes"})["error_code"] == "INVALID_INCLUDE"
    flags, reason = camera_tracker._export_flags({"pointcloud": True, "renderer3d": False, "merge3d": True})
    assert reason is None and flags == {"Export.PointCloud": 1.0, "Export.Renderer": 0.0}
    solved._inputs["PreviousExport.Camera"].ConnectTo(comp.tools["2"].GetOutputList()["Output"])
    exists = camera_tracker.fusion_camera_tracker_export_scene("CT2")
    assert exists["error_code"] == "EXPORT_EXISTS" and exists["previous_export"] == {"camera": "Transform1"}


def test_export_scene_reports_new_nodes(monkeypatch) -> None:
    comp = _ct_comp(monkeypatch)
    _camera(comp, "CT1", lengths=[12] * 10, solved=True)

    def press(node, button, **kw):
        assert button == "RunExporter"
        comp.add(TrackTool("Camera3D1", "Camera3D", []))
        comp.add(TrackTool("Camera3D1XOffset", "BezierSpline", []))
        comp.add(TrackTool("Merge3D1", "Merge3D", []))
        return {"success": True}

    monkeypatch.setattr(camera_tracker, "fusion_press_button", press)
    response = camera_tracker.fusion_camera_tracker_export_scene("CT1", include={"image_plane": False})
    assert response["success"], response
    assert response["created_nodes"] == [{"name": "Camera3D1", "tool_type": "Camera3D"}, {"name": "Merge3D1", "tool_type": "Merge3D"}]
    assert response["roles"]["merge3d"] == "Merge3D1" and response["animated_splines"] == 1
    assert response["changes"] == [{"input": "Export.EnableCameraImagePlane", "before": None, "requested": 0.0, "after": 0.0}]


# --------------------------------------------------------------------------- Surface Tracker


def test_surface_boundary_flattening() -> None:
    flat, reason = camera_tracker._boundary([{"x": 0.3, "y": 0.3}, [0.7, 0.3], {"x": 0.5, "y": 0.8}])
    assert reason is None and flat == {1: 0.3, 2: 0.3, 3: 0.7, 4: 0.3, 5: 0.5, 6: 0.8}
    assert camera_tracker._boundary([{"x": 0.3, "y": 0.3}, {"x": 0.7, "y": 0.3}])[1]
    assert camera_tracker._boundary([{"x": 0.3, "y": 0.3}, {"x": 1.7, "y": 0.3}, {"x": 0.5, "y": 0.8}])[1]


class SurfaceComp(TrackComp):
    def Paste(self, table: dict[str, Any]) -> bool:
        self.pasted.append(table)
        for name, entry in table["Tools"].items():
            tool = TrackTool(name, entry["__ctor"], ["Overlay", "TrackingQuality"])
            tool.saved = {"Tools": {name: {"Inputs": entry["Inputs"]}}}
            quality = entry["Inputs"].get("TrackingQuality")
            if quality:
                tool._values["TrackingQuality"] = quality["Value"][1]
            self.add(tool)
        return True


def test_surface_tracker_create_pastes_a_flat_boundary(monkeypatch) -> None:
    comp = SurfaceComp()
    monkeypatch.setattr(camera_tracker, "_active_comp", lambda operation: (comp, None))
    boundary = [{"x": 0.3, "y": 0.3}, {"x": 0.7, "y": 0.3}, {"x": 0.7, "y": 0.7}]
    response = camera_tracker.fusion_surface_tracker_create("Background1", boundary=boundary, name="ST", quality="better")
    assert response["success"], response
    inputs = comp.pasted[0]["Tools"]["ST"]["Inputs"]
    assert inputs["BoundaryCustom"]["Value"]["BoundaryPoints"][1] == {1: 0.3, 2: 0.3, 3: 0.7, 4: 0.3, 5: 0.7, 6: 0.7}
    assert response["boundary"] == [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7]]
    assert response["quality"] == "better" and response["tracking_from_script"] is True
    assert response["next_step"].startswith("fusion_surface_tracker_track('ST'")
    assert camera_tracker.fusion_surface_tracker_create("Background1", boundary=boundary, quality="best")["error_code"] == "INVALID_QUALITY"


class FakeSurface:
    """A Surface Tracker as probed live: entering the Mesh stage while viewed builds a mesh at the
    current time (TrackedRange start..start); RegenerateMesh resets a track to the same."""

    def __init__(self, comp: "FakeSurfaceComp", tracked: tuple[float, float] | None = None, builds_mesh: bool = True) -> None:
        self.comp, self.builds_mesh, self.calls = comp, builds_mesh, []
        self.values: dict[str, Any] = {"ProcessStage": 0.0,
                                       "TrackedRange": {1: tracked[0], 2: tracked[1], 3: 0.0} if tracked else {1: -1.0, 2: -1.0, 3: 0.0}}

    def GetInput(self, key: str, *args: Any) -> Any:  # noqa: N802
        return self.values.get(key)

    def SetInput(self, key: str, value: Any, *args: Any) -> bool:  # noqa: N802
        self.calls.append((key, value))
        t = self.comp.CurrentTime
        if key == "ProcessStage" and value == 1.0 and self.builds_mesh and self.values["TrackedRange"][1] == -1.0:
            self.values["TrackedRange"] = {1: t, 2: t, 3: 0.0}
        if key == "RegenerateMesh":
            self.values["TrackedRange"] = {1: t, 2: t, 3: 0.0}
        self.values[key] = value
        return True

    def SaveSettings(self, path: str | None = None) -> Any:  # noqa: N802
        if path:
            open(path, "w", encoding="utf-8").write("{}")
            return True
        return {"Tools": {}}


class FakeSurfaceComp:
    def __init__(self) -> None:
        self.CurrentTime = 0.0
        self.CurrentFrame = self
        self.locks = 0

    def SetActiveTool(self, tool: Any) -> None:  # noqa: N802
        pass

    def ViewOn(self, tool: Any, view: int) -> bool:  # noqa: N802
        return True

    def Lock(self) -> None:  # noqa: N802
        self.locks += 1

    def Unlock(self) -> None:  # noqa: N802
        pass

    def StartUndo(self, label: str) -> None:  # noqa: N802
        pass

    def EndUndo(self, keep: bool) -> None:  # noqa: N802
        pass


def _surface(monkeypatch, tracked=None, builds_mesh=True, boundary=True, connected=True):
    comp = FakeSurfaceComp()
    tool = FakeSurface(comp, tracked, builds_mesh)
    pressed: list[tuple] = []

    def press(node, button, at_time=None, confirm=False, wait=True, timeout_s=0.0):
        pressed.append((button, at_time, tool.values["ProcessStage"]))
        tool.values["TrackedRange"] = {1: 0.0, 2: 10.0, 3: 0.0}
        return {"success": True, "operation": "fusion_press_button", "job": {"state": "finished"}}

    monkeypatch.setattr(camera_tracker, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(camera_tracker, "_typed", lambda *a: (tool, None))
    monkeypatch.setattr(camera_tracker, "_connected_name", lambda t, i: "Plate" if connected else None)
    monkeypatch.setattr(camera_tracker, "_saved_boundary", lambda t: [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6]] if boundary else [])
    monkeypatch.setattr(camera_tracker, "attrs_for", lambda c: {"COMPN_RenderStart": 0.0, "COMPN_RenderEnd": 10.0})
    monkeypatch.setattr(camera_tracker, "fusion_press_button", press)
    monkeypatch.setattr(camera_tracker.time, "sleep", lambda s: None)
    monkeypatch.setattr(camera_tracker, "MESH_TIMEOUT_S", 0.05)
    return comp, tool, pressed


def test_surface_tracker_track_prepares_then_presses(monkeypatch) -> None:
    comp, tool, pressed = _surface(monkeypatch)
    assert camera_tracker.fusion_surface_tracker_track("ST")["error_code"] == "CONFIRMATION_REQUIRED"
    assert tool.calls == []  # nothing changed before confirm
    response = camera_tracker.fusion_surface_tracker_track("ST", confirm=True)
    assert response["success"], response
    assert [c for c in tool.calls if c[0] == "ProcessStage"] == [("ProcessStage", 1.0), ("ProcessStage", 2.0)]
    assert pressed == [("TrackForward", 0.0, 2.0)]
    assert response["tracked_range"] == [0.0, 10.0] and response["covers_render_range"] is True


def test_surface_tracker_track_reverse_starts_at_the_end(monkeypatch) -> None:
    comp, tool, pressed = _surface(monkeypatch)
    response = camera_tracker.fusion_surface_tracker_track("ST", direction="reverse", confirm=True)
    assert response["success"] and pressed[0][:2] == ("TrackReverse", 10.0)
    assert response["prepared"]["start_frame"] == 10.0


def test_surface_tracker_track_refusals(monkeypatch) -> None:
    _surface(monkeypatch)
    assert camera_tracker.fusion_surface_tracker_track("ST", direction="up", confirm=True)["error_code"] == "INVALID_DIRECTION"
    assert camera_tracker.fusion_surface_tracker_track("ST", start_frame=50, confirm=True)["error_code"] == "INVALID_FRAME"
    _surface(monkeypatch, connected=False)
    assert camera_tracker.fusion_surface_tracker_track("ST", confirm=True)["error_code"] == "NO_INPUT_IMAGE"
    _surface(monkeypatch, boundary=False)
    assert camera_tracker.fusion_surface_tracker_track("ST", confirm=True)["error_code"] == "NO_BOUNDARY"
    _, tool, pressed = _surface(monkeypatch, builds_mesh=False)
    failed = camera_tracker.fusion_surface_tracker_track("ST", confirm=True)
    assert failed["error_code"] == "MESH_NOT_BUILT" and pressed == []


def test_surface_tracker_retrack_needs_replace_and_backs_up(monkeypatch) -> None:
    _, tool, pressed = _surface(monkeypatch, tracked=(0.0, 10.0))
    refused = camera_tracker.fusion_surface_tracker_track("ST", confirm=True)
    assert refused["error_code"] == "TRACK_DATA_EXISTS" and refused["tracked_range"] == [0.0, 10.0]
    assert pressed == [] and tool.calls == []
    response = camera_tracker.fusion_surface_tracker_track("ST", confirm=True, replace=True)
    assert response["success"] and ("RegenerateMesh", 1) in tool.calls
    backup = response["prepared"]["backup_path"]
    assert backup.endswith(".setting") and response["prepared"]["replaced_range"] == [0.0, 10.0]
    import os
    os.remove(backup)


def test_press_button_preflight_refuses_unprepared_surface_tracker() -> None:
    comp = FakeSurfaceComp()
    tool = FakeSurface(comp)
    risk = buttons._preflight(tool, "SurfaceTracker", "TrackForward")
    assert risk["error_code"] == "SURFACE_TRACKER_NOT_READY"
    tool.values.update({"ProcessStage": 2.0, "TrackedRange": {1: 0.0, 2: 0.0, 3: 0.0}})
    assert buttons._preflight(tool, "SurfaceTracker", "TrackForward") is None


# --------------------------------------------------------------------------- Magic Mask


class MaskComp(TrackComp):
    def Paste(self, table: dict[str, Any]) -> bool:
        self.pasted.append(table)
        tools = table["Tools"]
        for name, entry in tools.items():
            if entry["__ctor"] == "MagicMask":
                tool = TrackTool(name, "MagicMask", ["Strokes", "ReferenceTime", "Mode", "UseLegacyMagicMask",
                                                      *(spec[0] for spec in magic_mask.MATTE_FINESSE.values())])
                tool._values.update({"ReferenceTime": entry["Inputs"]["ReferenceTime"]["Value"], "Mode": "Better"})
                tool.saved = {"Tools": {name: {"Inputs": {}}}}
                spline_name = entry["Inputs"]["Strokes"]["SourceOp"]
                spline = TrackTool(spline_name, "BezierSpline", [])
                spline.saved = {"Tools": {spline_name: tools[spline_name]}}
                self.add(spline)
                tool._inputs["Strokes"].ConnectTo(spline.GetOutputList()["Output"])
                self.add(tool)
        return True


def _mm_comp(monkeypatch) -> MaskComp:
    comp = MaskComp()
    monkeypatch.setattr(magic_mask, "_active_comp", lambda operation: (comp, None))
    return comp


def test_magic_mask_point_and_finesse_validation() -> None:
    strokes, reason = magic_mask._points([{"x": 0.3, "y": 0.4}, {"x": 0.9, "y": 0.9, "positive": False}, {"x": 0.5, "y": 0.5}])
    assert reason is None and strokes == {
        "PosStrokes": {1: {1: 0.3, 2: 0.4}, 2: {1: 0.5, 2: 0.5}},
        "NegStrokes": {1: {1: 0.9, 2: 0.9}},
    }
    assert magic_mask._points([])[1]
    assert magic_mask._points([{"x": 0.3, "y": 0.4, "positive": False}])[1]  # needs a positive point
    assert magic_mask._points([{"x": 0.3, "y": 1.4}])[1]
    assert magic_mask._points([{"x": 0.3, "y": 0.4, "positive": "yes"}])[1]
    values, reason = magic_mask._finesse({"blur": 2, "invert": True})
    assert reason is None and values == {"MatteBlur": 2.0, "InvertMatte": 1.0}
    assert magic_mask._finesse({"glow": 1})[1]
    assert magic_mask._finesse({"invert": 1})[1]


def test_magic_mask_create_pastes_strokes_at_the_reference_frame(monkeypatch) -> None:
    comp = _mm_comp(monkeypatch)
    response = magic_mask.fusion_magic_mask_create(
        "Background1", points=[{"x": 0.3, "y": 0.4}, {"x": 0.9, "y": 0.9, "positive": False}],
        name="MM", quality="faster", reference_frame=5, matte_finesse={"blur": 1.5},
    )
    assert response["success"], response
    tools = comp.pasted[0]["Tools"]
    inputs = tools["MM"]["Inputs"]
    assert inputs["Mode"]["Value"][1] == "Faster" and inputs["ReferenceTime"]["Value"] == 5.0
    assert inputs["Strokes"] == {"__ctor": "Input", "SourceOp": "MMStrokes", "Source": "Value"}
    assert inputs["MatteBlur"]["Value"] == 1.5
    key = tools["MMStrokes"]["KeyFrames"][5.0]
    assert key["Value"]["PosStrokes"] == {1: {1: 0.3, 2: 0.4}} and key["Value"]["NegStrokes"] == {1: {1: 0.9, 2: 0.9}}
    assert response["strokes"] == {5.0: {"positive": 1, "negative": 1}}


def test_magic_mask_create_refusals(monkeypatch) -> None:
    comp = _mm_comp(monkeypatch)
    count = len(comp.tools)
    assert magic_mask.fusion_magic_mask_create("Background1", points=None)["error_code"] == "INVALID_POINTS"
    assert magic_mask.fusion_magic_mask_create("Background1", points=[{"x": 0.3, "y": 0.4}], quality="best")["error_code"] == "INVALID_QUALITY"
    assert magic_mask.fusion_magic_mask_create("Background1", points=[{"x": 0.3, "y": 0.4}], matte_finesse={"x": 1})["error_code"] == "INVALID_MATTE_FINESSE"
    assert magic_mask.fusion_magic_mask_create("Nope", points=[{"x": 0.3, "y": 0.4}])["error_code"] == "NODE_NOT_FOUND"
    assert len(comp.tools) == count


def test_magic_mask_track_maps_directions(monkeypatch) -> None:
    comp = _mm_comp(monkeypatch)
    magic_mask.fusion_magic_mask_create(None, points=[{"x": 0.3, "y": 0.4}], name="MM", reference_frame=4)
    calls = []
    monkeypatch.setattr(magic_mask, "fusion_press_button",
                        lambda node, button, **kw: calls.append((button, kw["at_time"])) or {"success": True, "job": {"state": "running"}})
    assert magic_mask.fusion_magic_mask_track("MM", direction="sideways")["error_code"] == "INVALID_DIRECTION"
    assert magic_mask.fusion_magic_mask_track("MM", confirm=True)["error_code"] == "NO_INPUT_IMAGE"
    mm = next(t for t in comp.tools.values() if t.GetAttrs("TOOLS_Name") == "MM")
    mm._inputs["Input"].ConnectTo(comp.tools["1"].GetOutputList()["Output"])
    comp.attrs["COMPN_CurrentTime"] = 9.0
    for direction in magic_mask.DIRECTIONS:
        assert magic_mask.fusion_magic_mask_track("MM", direction=direction, confirm=True)["success"]
    assert calls == [
        ("TrackForward", 4.0), ("TrackReverse", 4.0), ("TrackBidirectional", 4.0),
        ("TrackForwardFromCurrentTime", 9.0), ("TrackReverseFromCurrentTime", 9.0),
    ]


def test_magic_mask_status_and_processed_range(monkeypatch) -> None:
    comp = _mm_comp(monkeypatch)
    magic_mask.fusion_magic_mask_create("Background1", points=[{"x": 0.3, "y": 0.4}], name="MM", reference_frame=0)
    mm = next(t for t in comp.tools.values() if t.GetAttrs("TOOLS_Name") == "MM")
    status = magic_mask.fusion_magic_mask_status("MM")
    assert status["success"] and status["tracked"] is False and status["quality"] == "better"
    assert status["source_node"] == "Background1"
    mm.saved = {"Tools": {"MM": {"Inputs": {"ProcessedFramesLow": {"__flags": 256, "Disabled": True},
                                            "ProcessedFramesHigh": {"Value": 20.0, "Disabled": True}}}}}
    status = magic_mask.fusion_magic_mask_status("MM")
    assert status["tracked"] is True and status["processed_range"] == [0.0, 20.0]
    assert "tracked frames 0-20" in status["summary"]
    assert magic_mask.fusion_magic_mask_status("Transform1")["error_code"] == "WRONG_TOOL_TYPE"


def test_magic_mask_set_finesse(monkeypatch) -> None:
    _mm_comp(monkeypatch)
    magic_mask.fusion_magic_mask_create("Background1", points=[{"x": 0.3, "y": 0.4}], name="MM")
    response = magic_mask.fusion_magic_mask_set_finesse("MM", {"erode_dilate": -0.02, "invert": False})
    assert response["success"], response
    assert {c["input"]: c["after"] for c in response["changes"]} == {"ErodeDilate": -0.02, "InvertMatte": 0.0}
    assert magic_mask.fusion_magic_mask_set_finesse("MM", {})["error_code"] == "INVALID_MATTE_FINESSE"


# --------------------------------------------------------------------------- 3D graph edits


def test_connect_nodes_accepts_3d_scene_and_image_material_links(monkeypatch) -> None:
    from fusion_mcp.tools import connections
    from test_connections import FakeComp, FakeInput, FakeOutput, set_active_comp

    comp = set_active_comp(monkeypatch, FakeComp())
    plane, merge = comp.tools["2"], comp.tools["3"]
    plane._outputs["Output"] = FakeOutput(plane, "Output", "DataType3D")
    plane._inputs["MaterialInput"] = FakeInput(plane, "MaterialInput", "MtlGraph3D")
    merge._inputs["SceneInput1"] = FakeInput(merge, "SceneInput1", "DataType3D")
    merge._inputs["Mask"] = FakeInput(merge, "Mask", "Mask")
    assert connections.fusion_connect_nodes("Background1", "Output", "Transform1", "MaterialInput")["success"]
    assert connections.fusion_connect_nodes("Transform1", "Output", "Blur1", "SceneInput1")["success"]
    assert connections.fusion_connect_nodes("Background1", "Output", "Blur1", "SceneInput1")["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"
    assert connections.VALID_TOOL_CLASS_TYPES >= {2051.0, 2059.0, 2307.0, 2951179.0}


def test_magic_mask_rendered_range_from_console() -> None:
    from fusion_mcp.tools import magic_mask

    line = "Render started at Thu 11:49PM  (Range: 5.0 to 5.0)"
    assert magic_mask._rendered_range(["other", line]) == [5.0, 5.0]
    assert magic_mask._rendered_range([]) is None
