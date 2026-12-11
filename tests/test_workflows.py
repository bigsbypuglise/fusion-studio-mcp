"""Unit tests for the v0.6 Phase 6 workflow macros: argument checks before any change, step
order, directions, and stopping at a failed step or an unfinished job (sub-tools are stubbed)."""

from __future__ import annotations

from typing import Any

import pytest

from fusion_mcp.tools import workflows as wf


class Recorder:
    def __init__(self, monkeypatch, existing: set[str], render_range: tuple[float, float] = (0.0, 20.0)) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self.existing = set(existing)
        self.fail: dict[str, dict[str, Any]] = {}
        self.job_state = "finished"
        monkeypatch.setattr(wf, "_active_comp", lambda operation: (object(), None))
        monkeypatch.setattr(wf, "_find_tool", lambda comp, name: (name, object() if name in self.existing else None))
        monkeypatch.setattr(wf, "composition_summary", lambda comp: {})
        monkeypatch.setattr(wf, "attrs_for", lambda comp: {"COMPN_RenderStart": render_range[0], "COMPN_RenderEnd": render_range[1]})
        for name in (
            "fusion_magic_mask_create", "fusion_magic_mask_track", "fusion_tracker_create", "fusion_tracker_run",
            "fusion_tracker_stabilize_setup", "fusion_create_node", "fusion_connect_nodes", "fusion_set_node_input",
            "fusion_create_mask", "fusion_attach_mask_to_track", "fusion_planar_tracker_create", "fusion_planar_tracker_run",
            "fusion_planar_tracker_set_mode", "fusion_camera_tracker_create", "fusion_camera_tracker_auto_track",
            "fusion_camera_tracker_solve", "fusion_camera_tracker_export_scene",
        ):
            monkeypatch.setattr(wf, name, self._stub(name))

    def _stub(self, name: str):
        def call(*args: Any, **kwargs: Any) -> dict[str, Any]:
            self.calls.append((name, args, kwargs))
            if name in self.fail:
                return {"success": False, "operation": name, **self.fail[name]}
            response: dict[str, Any] = {"success": True, "operation": name, "summary": f"{name} ok"}
            created = kwargs.get("name")
            if created and name.endswith(("_create", "create_node", "create_mask")):
                self.existing.add(created)
                response["node_name"] = created
            if name.endswith(("_track", "_run", "auto_track", "_solve")):
                response["job"] = {"job_id": "job-1", "state": self.job_state, "elapsed_s": 1.0}
            if name == "fusion_camera_tracker_auto_track":
                response["tracks"] = {"usable": 40}
            if name == "fusion_camera_tracker_solve":
                response["solve"] = {"average_solve_error_px": 0.2}
            if name == "fusion_camera_tracker_export_scene":
                response["roles"] = {"camera": "Camera3D1", "renderer": "Renderer3D1", "merge3d": "Merge3D1"}
                response["created_nodes"] = [{"name": "Camera3D1", "tool_type": "Camera3D"}]
            return response
        return call

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]


@pytest.fixture
def rec(monkeypatch) -> Recorder:
    return Recorder(monkeypatch, {"Plate", "Insert"})


# --------------------------------------------------------------------------- refusals before any change


def test_roto_refusals_change_nothing(rec) -> None:
    assert wf.fusion_setup_roto("Nope", points=[{"x": 0.5, "y": 0.5}], confirm=True)["error_code"] == "NODE_NOT_FOUND"
    assert wf.fusion_setup_roto("Plate", method="lasso")["error_code"] == "INVALID_METHOD"
    assert wf.fusion_setup_roto("Plate", points=[{"x": 0.5, "y": 0.5}])["error_code"] == "CONFIRMATION_REQUIRED"
    assert wf.fusion_setup_roto("Plate", method="polygon", points=[{"x": 0.1, "y": 0.1}])["error_code"] == "INVALID_POINTS"
    assert wf.fusion_setup_roto("Plate", method="ellipse", center={"x": 0.5, "y": 0.5})["error_code"] == "INVALID_SHAPE"
    assert wf.fusion_setup_roto("Plate", points=[{"x": 0.5, "y": 0.5}], reference_frame=99, confirm=True)["error_code"] == "INVALID_FRAME"
    assert wf.fusion_setup_roto("Plate", points=[{"x": 0.5, "y": 0.5}], name_prefix="bad name", confirm=True)["error_code"] == "INVALID_NAME"
    rec.existing.add("R_MagicMask")
    assert wf.fusion_setup_roto("Plate", points=[{"x": 0.5, "y": 0.5}], name_prefix="R", confirm=True)["error_code"] == "NAME_IN_USE"
    assert rec.calls == []


def test_build_only_needs_no_confirm(rec) -> None:
    result = wf.fusion_setup_roto("Plate", method="polygon", points=[[0.1, 0.1], [0.3, 0.1], [0.2, 0.3]], track=False, name_prefix="P")
    assert result["success"], result
    assert rec.names() == ["fusion_create_node", "fusion_connect_nodes", "fusion_set_node_input", "fusion_set_node_input", "fusion_create_mask"]
    mask_kwargs = rec.calls[-1][2]
    assert mask_kwargs["attach_to"] == "P_Matte" and mask_kwargs["attach_input"] == "Garbage.Matte" and mask_kwargs["space"] == "image"
    assert result["output_node"] == "P_Matte" and result["nodes"] == {"Matte": "P_Matte", "Mask": "P_Mask"}


# --------------------------------------------------------------------------- step order and directions


@pytest.mark.parametrize(("reference", "direction"), [(None, "forward"), (20, "reverse"), (8, "forward_then_reverse")])
def test_roto_magic_mask_direction_follows_reference(rec, reference, direction) -> None:
    result = wf.fusion_setup_roto("Plate", points=[{"x": 0.5, "y": 0.5}], reference_frame=reference, confirm=True, name_prefix=f"M{direction[:3]}")
    assert result["success"] and rec.names() == ["fusion_magic_mask_create", "fusion_magic_mask_track"]
    assert rec.calls[1][2]["direction"] == direction and rec.calls[1][2]["confirm"] is True


def test_roto_tracked_shape_attaches_mask(rec) -> None:
    result = wf.fusion_setup_roto("Plate", method="ellipse", center={"x": 0.4, "y": 0.5}, width=0.2, height=0.3,
                                  track_point={"x": 0.4, "y": 0.5, "pattern_width": 0.05, "junk": 1}, confirm=True, name_prefix="E")
    assert result["success"], result
    assert rec.names()[:2] == ["fusion_tracker_create", "fusion_tracker_run"] and rec.names()[-1] == "fusion_attach_mask_to_track"
    assert rec.calls[0][1][0] == [{"x": 0.4, "y": 0.5, "pattern_width": 0.05, "pattern_frame": 0.0}]
    assert rec.calls[-1][1] == ("E_Mask", "E_Tracker")
    assert result["nodes"] == {"Tracker": "E_Tracker", "Matte": "E_Matte", "Mask": "E_Mask"}


def test_screen_replace_steps(rec) -> None:
    corners = {"top_left": {"x": 0.3, "y": 0.7}, "top_right": [0.7, 0.7], "bottom_right": {"x": 0.7, "y": 0.3}, "bottom_left": [0.3, 0.3]}
    assert wf.fusion_setup_screen_replace("Plate", corners, "Missing", confirm=True)["error_code"] == "NODE_NOT_FOUND"
    assert wf.fusion_setup_screen_replace("Plate", corners, "Insert")["error_code"] == "CONFIRMATION_REQUIRED"
    result = wf.fusion_setup_screen_replace("Plate", corners, "Insert", reference_frame=20, confirm=True, name_prefix="S")
    assert result["success"], result
    assert rec.names() == ["fusion_planar_tracker_create", "fusion_planar_tracker_run", "fusion_planar_tracker_set_mode"]
    assert rec.calls[0][2]["region"][0] == {"x": 0.3, "y": 0.7} and rec.calls[0][2]["reference_frame"] == 20
    assert rec.calls[1][2]["direction"] == "to_start"
    assert rec.calls[2][2]["corner_pin_corners"]["top_right"] == [0.7, 0.7] and rec.calls[2][2]["corner_pin_image"] == "Insert"


def test_stabilize_tracker_and_planar(rec) -> None:
    assert wf.fusion_setup_stabilize("Plate", points=[{"x": 0.5, "y": 0.5}], scaling=True, confirm=True)["error_code"] == "INVALID_POINTS"
    assert wf.fusion_setup_stabilize("Plate", method="planar", points=[{"x": 0.5, "y": 0.5}] * 3, rotation=True, confirm=True)["error_code"] == "OPTION_NOT_USED"
    assert wf.fusion_setup_stabilize("Plate", points=[{"x": 0.5, "y": 0.5}], reference="frame", confirm=True)["error_code"] == "INVALID_FRAME"
    result = wf.fusion_setup_stabilize("Plate", points=[{"x": 0.5, "y": 0.5}], reference="frame", reference_frame=5, confirm=True, name_prefix="T")
    assert result["success"] and rec.names() == ["fusion_tracker_create", "fusion_tracker_run", "fusion_tracker_stabilize_setup"]
    assert rec.calls[2][2]["reference_frame"] == 5
    rec.calls.clear()
    planar = wf.fusion_setup_stabilize("Plate", method="planar", points=[[0.3, 0.3], [0.7, 0.3], [0.5, 0.7]], reference="end", confirm=True, name_prefix="Q")
    assert planar["success"] and rec.names() == ["fusion_planar_tracker_create", "fusion_planar_tracker_run", "fusion_planar_tracker_set_mode"]
    assert rec.calls[2][1] == ("Q_PlanarTracker", "steady") and rec.calls[2][2]["steady_frame"] == 20.0


def test_camera_track_scene(rec) -> None:
    assert wf.fusion_setup_camera_track_scene("Plate")["error_code"] == "CONFIRMATION_REQUIRED"
    assert wf.fusion_setup_camera_track_scene("Plate", export=[], confirm=True)["error_code"] == "INVALID_EXPORT"
    result = wf.fusion_setup_camera_track_scene("Plate", focal_length_mm=35, confirm=True, name_prefix="C")
    assert result["success"], result
    assert rec.names() == ["fusion_camera_tracker_create", "fusion_camera_tracker_auto_track", "fusion_camera_tracker_solve",
                           "fusion_camera_tracker_export_scene"]
    assert result["output_node"] == "Renderer3D1" and result["nodes"]["export_camera"] == "Camera3D1"
    assert result["solve"]["average_solve_error_px"] == 0.2 and "0.200 px" in result["summary"]
    # The export tool takes an object; every option is set explicitly.
    from fusion_mcp.tools.camera_tracker import _export_flags
    include = rec.calls[3][2]["include"]
    assert _export_flags(include)[1] is None
    assert include == {"camera": True, "image_plane": False, "point_cloud": True, "ground_plane": True,
                       "renderer": True, "lens_distort": False}
    assert wf.fusion_setup_camera_track_scene("Plate", export=["camera", "teapot"], confirm=True)["error_code"] == "INVALID_EXPORT"


# --------------------------------------------------------------------------- stopping


def test_failed_step_reports_partial_nodes(rec) -> None:
    rec.fail["fusion_camera_tracker_solve"] = {"error_code": "NOT_ENOUGH_TRACKS", "error_message": "3 tracks", "suggested_fix": "mask less"}
    result = wf.fusion_setup_camera_track_scene("Plate", confirm=True, name_prefix="C")
    assert result["success"] is False and result["error_code"] == "NOT_ENOUGH_TRACKS"
    assert result["failed_step"] == "solve" and result["remaining_steps"] == ["solve", "export scene"]
    assert result["partial_changes"] == [{"created_node": "C_CameraTracker", "role": "CameraTracker"}]
    assert "fusion_camera_tracker_export_scene" not in rec.names()


def test_unfinished_job_stops_the_macro(rec) -> None:
    rec.job_state = "running"
    result = wf.fusion_setup_screen_replace(
        "Plate", {c: [0.5, 0.5] for c in wf.SCREEN_CORNERS}, "Insert", confirm=True, name_prefix="S")
    assert result["error_code"] == "JOB_NOT_FINISHED" and result["failed_step"] == "track plane"
    assert result["step_response"]["job"]["job_id"] == "job-1"
    assert "fusion_planar_tracker_set_mode" not in rec.names()


def test_expression_driven_input_is_reported_not_evaluated():
    from fusion_mcp.fusion_connection import inspect_input, input_value_for

    class Link:
        def __init__(self, expression):
            self.expression = expression

        def GetAttrs(self):  # noqa: N802 - Fusion API name
            return {"INPS_ID": "Center", "INPS_Name": "Center", "INPS_DataType": "Point"}

        def GetExpression(self):  # noqa: N802
            return self.expression

        def GetConnectedOutput(self):  # noqa: N802
            return None

    class Tool:
        reads = 0

        def __init__(self, expression):
            self.Center = Link(expression)

        def GetInput(self, *args):  # noqa: N802
            Tool.reads += 1
            return {1: 0.5, 2: 0.5}

    driven = Tool("Point(Trk.UnsteadyPosition.X, Trk.UnsteadyPosition.Y)")
    entry = inspect_input(driven, "Center", driven.Center, 3.0)
    assert entry["value"] is None and entry["expression"].startswith("Point(")
    assert input_value_for(driven, "Center", 3.0) is None
    assert Tool.reads == 0  # never evaluated
    plain = Tool("")
    assert "expression" not in inspect_input(plain, "Center", plain.Center, 3.0)
    assert Tool.reads == 1
