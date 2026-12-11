"""Unit tests (no Fusion needed) for the v0.2 Phase 1 modules."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any

from fusion_mcp import dialogs
from fusion_mcp.png import channel_stats
from fusion_mcp.safety import quiet_render
from fusion_mcp.tools import buttons, links, settings

from test_connections import FakeComp, FakeInput, FakeOutput, FakeTool


# --------------------------------------------------------------------------- settings tables


def test_json_and_fusion_table_round_trip() -> None:
    fusion = {"Tools": {"T": {"KeyFrames": {0.0: {1: 0.5}, 20.0: {1: 1.0}}, "Points": {1: {"X": 0.1}}}}}
    as_json = settings.to_json_table(fusion)
    assert as_json == {"Tools": {"T": {"KeyFrames": {"0.0": {"1": 0.5}, "20.0": {"1": 1.0}}, "Points": {"1": {"X": 0.1}}}}}
    assert settings.to_fusion_table(as_json) == fusion


def test_merged_table_keeps_inputs_the_request_does_not_name() -> None:
    current = {
        "Tools": {
            "Rect": {"__ctor": "RectangleMask", "Inputs": {"Width": {"Value": 0.5}, "Center": {"SourceOp": "Path1"}}},
            "Path1": {"__ctor": "Path"},
        }
    }
    requested = {"Tools": {"Rect": {"__ctor": "RectangleMask", "Inputs": {"Width": {"Value": 0.2}}}}}
    merged = settings._merged_table(current, requested, "Rect")
    assert merged["Tools"]["Rect"]["Inputs"] == {"Width": {"Value": 0.2}, "Center": {"SourceOp": "Path1"}}
    assert "Path1" in merged["Tools"]
    assert current["Tools"]["Rect"]["Inputs"]["Width"] == {"Value": 0.5}  # not mutated


def test_tool_entry_rekeys_same_type_and_drops_foreign_links() -> None:
    table = {"Tools": {"Other": {"__ctor": "Blur", "Inputs": {"XBlurSize": {"Value": 3}, "Blend": {"SourceOp": "X"}}}}}
    resolved = settings._tool_entry(table, "Blur1", "Blur")
    assert resolved is not None
    full, entry = resolved
    assert list(full["Tools"]) == ["Blur1"]
    assert entry["Inputs"] == {"XBlurSize": {"Value": 3}}
    assert settings._tool_entry(table, "Blur1", "Transform") is None


# --------------------------------------------------------------------------- dialogs


def test_modal_state_from_windows() -> None:
    main_enabled = {"title": "Fusion Studio - [C1]", "owned": False, "enabled": True, "size": [1, 1]}
    main_disabled = dict(main_enabled, enabled=False)
    dialog = {"title": " ", "owned": True, "enabled": True, "size": [500, 170]}
    assert dialogs.modal_state_from_windows(None)["supported"] is False
    assert dialogs.modal_state_from_windows([main_enabled])["modal_open"] is False
    state = dialogs.modal_state_from_windows([main_disabled, dialog])
    assert state["modal_open"] is True
    assert state["dialogs"] == [{"title": "(untitled)", "size": [500, 170]}]


def test_render_messages_are_informational() -> None:
    done = [{"title": "C1", "text": ["Render completed!", "Rendered Range: 0 to 0"], "buttons": ["OK"]}]
    failed = [{"title": "C1", "text": ["WARNING! Render did not complete!"], "buttons": []}]
    save = [{"title": " ", "text": ["The composition could not be saved:"], "buttons": ["OK"]}]
    assert dialogs.is_informational(done) is True
    assert dialogs.is_informational(failed) is True
    assert dialogs.is_informational(save) is False
    assert dialogs.is_informational([]) is False


def test_check_dialogs_blocks_only_on_real_modals(monkeypatch) -> None:
    monkeypatch.setattr(dialogs, "fusion_modal_state", lambda: {"modal_open": True, "dialogs": [{"title": "x"}]})
    monkeypatch.setattr(dialogs, "dialog_contents", lambda: [{"title": "x", "text": ["Render completed!"], "buttons": []}])
    error, warnings = dialogs.check_dialogs("op")
    assert error is None and warnings
    monkeypatch.setattr(dialogs, "dialog_contents", lambda: [{"title": "x", "text": ["Solve failed"], "buttons": []}])
    error, _ = dialogs.check_dialogs("op")
    assert error is not None and error["error_code"] == "BLOCKED_BY_DIALOG"


# --------------------------------------------------------------------------- quiet render


def test_quiet_render_locks_and_unlocks() -> None:
    comp = FakeComp()
    calls: list[Any] = []
    comp.Render = lambda *args: calls.append(args) or True  # type: ignore[attr-defined]
    assert quiet_render(comp, {"Start": 0}) is True
    assert calls == [({"Start": 0},)]
    assert comp.lock_count == comp.unlock_count == 1


# --------------------------------------------------------------------------- buttons


class ButtonTool(FakeTool):
    def __init__(self, name: str, tool_type: str, button_ids: list[str]) -> None:
        super().__init__(name, tool_type)
        for button_id in button_ids:
            button = FakeInput(self, button_id, "Number")
            button._attrs["INPID_InputControl"] = "ButtonControl"
            self._inputs[button_id] = button

    def SetInput(self, input_id: str, value: Any, time: Any = None) -> None:  # noqa: ARG002
        self.set_input_calls.append((input_id, value))
        self._values[input_id] = value


def _button_comp(monkeypatch, tool: FakeTool) -> FakeComp:
    comp = FakeComp()
    comp.tools["9"] = tool
    monkeypatch.setattr(buttons, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(buttons, "check_dialogs", lambda operation: (None, []))
    return comp


def test_list_buttons_marks_allow_list(monkeypatch) -> None:
    tool = ButtonTool("Trk", "Tracker", ["TrackForward", "RotateClockwise", "AddPointTracker"])
    _button_comp(monkeypatch, tool)
    listed = {b["id"]: b for b in buttons.fusion_list_buttons("Trk")["buttons"]}
    assert listed["TrackForward"]["allowed"] and listed["TrackForward"]["needs_confirm"]
    assert listed["AddPointTracker"]["kind"] == buttons.QUICK
    assert listed["RotateClockwise"]["allowed"] is False


def test_press_button_guards(monkeypatch) -> None:
    tool = ButtonTool("Trk", "Tracker", ["TrackForward", "RotateClockwise", "AddPointTracker"])
    tool._inputs["IntelliTrack1"] = FakeInput(tool, "IntelliTrack1", "Number")
    tool._values["Enabled1"] = 1.0
    _button_comp(monkeypatch, tool)
    assert buttons.fusion_press_button("Trk", "RotateClockwise")["error_code"] == "BUTTON_NOT_ALLOWED"
    assert buttons.fusion_press_button("Trk", "Missing")["error_code"] == "BUTTON_NOT_ALLOWED"
    assert buttons.fusion_press_button("Trk", "TrackForward")["error_code"] == "CONFIRMATION_REQUIRED"
    risky = buttons.fusion_press_button("Trk", "TrackForward", confirm=True)
    assert risky["error_code"] == "INTELLITRACK_SLOT_ENABLED"
    quick = buttons.fusion_press_button("Trk", "AddPointTracker", at_time=0)
    assert quick["success"] is True
    assert ("AddPointTracker", 1) in tool.set_input_calls


def test_planar_hybrid_preflight(monkeypatch) -> None:
    tool = ButtonTool("Pl", "Dimension.PlanarTracker", ["TrackToEnd"])
    tool._values["TrackerType"] = "Hybrid"
    _button_comp(monkeypatch, tool)
    response = buttons.fusion_press_button("Pl", "TrackToEnd", confirm=True)
    assert response["error_code"] == "RISKY_TRACKER_TYPE"


def test_job_status_unknown_job() -> None:
    assert buttons.fusion_get_job_status("job-missing")["error_code"] == "JOB_NOT_FOUND"
    assert buttons.fusion_cancel_job("job-missing")["error_code"] == "JOB_NOT_FOUND"


# --------------------------------------------------------------------------- links


class MaskTool(FakeTool):
    def __init__(self, name: str, tool_type: str = "EllipseMask") -> None:
        super().__init__(name, tool_type)
        self._outputs = {"Mask": FakeOutput(self, "Mask", "Mask")}
        self._inputs["EffectMask"] = FakeInput(self, "EffectMask", "Mask")
        paint = FakeInput(self, "PaintMode", "FuID")
        paint._attrs["INPIDT_MultiButtonControl_ID"] = {"1": "Merge", "2": "Subtract"}
        self._inputs["PaintMode"] = paint

    def SetInput(self, input_id: str, value: Any, time: Any = None) -> None:  # noqa: ARG002
        self.set_input_calls.append((input_id, value))
        self._values[input_id] = value


def _link_comp(monkeypatch, *tools: FakeTool) -> FakeComp:
    comp = FakeComp()
    for index, tool in enumerate(tools, start=10):
        comp.tools[str(index)] = tool
    monkeypatch.setattr(links, "_active_comp", lambda operation: (comp, None))
    return comp


def test_connect_mask_sets_paint_mode_on_target(monkeypatch) -> None:
    ellipse, rect = MaskTool("Ell"), MaskTool("Rect", "RectangleMask")
    _link_comp(monkeypatch, ellipse, rect)
    assert links.fusion_connect_mask("Ell", "Rect", paint_mode="Sideways")["error_code"] == "INVALID_PAINT_MODE"
    response = links.fusion_connect_mask("Ell", "Rect", paint_mode="Subtract")
    assert response["success"] is True, response
    assert ("PaintMode", "Subtract") in rect.set_input_calls
    assert ("PaintMode", "Subtract") not in ellipse.set_input_calls
    occupied = links.fusion_connect_mask("Ell", "Rect")
    assert occupied["error_code"] == "TARGET_INPUT_OCCUPIED"


def test_connect_mask_rejects_non_masks(monkeypatch) -> None:
    _link_comp(monkeypatch, MaskTool("Ell"))
    assert links.fusion_connect_mask("Background1", "Ell")["error_code"] == "NOT_A_MASK_NODE"
    assert links.fusion_connect_mask("Ell", "Transform1", "Blend")["error_code"] == "NOT_A_MASK_CONNECTION"


def test_link_input_type_rules(monkeypatch) -> None:
    source = FakeTool("Trk", "Tracker")
    source._outputs["SteadyPosition"] = FakeOutput(source, "SteadyPosition", "Point")
    _link_comp(monkeypatch, source)
    assert links.fusion_link_input("Transform1", "Center", "Trk", "Output")["error_code"] == "USE_OTHER_CONNECTION_TOOL"
    assert links.fusion_link_input("Transform1", "Blend", "Trk", "SteadyPosition")["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"
    linked = links.fusion_link_input("Transform1", "Center", "Trk", "SteadyPosition")
    assert linked["success"] is True, linked


def test_link_input_refuses_tracked_intellitrack_tracker(monkeypatch) -> None:
    source = FakeTool("Trk", "Tracker")
    source._outputs["SteadyPosition"] = FakeOutput(source, "SteadyPosition", "Point")
    source._inputs["IntelliTrack1"] = FakeInput(source, "IntelliTrack1", "Number")
    tracked = FakeInput(source, "TrackedCenter2", "Point")
    tracked.connected_output = FakeOutput(FakeTool("TrkPoint2Path", "PolyPath"), "Position", "Point")
    source._inputs["TrackedCenter2"] = tracked
    _link_comp(monkeypatch, source)
    refused = links.fusion_link_input("Transform1", "Center", "Trk", "SteadyPosition")
    assert refused["error_code"] == "TRACKER_LINK_FREEZE_RISK"
    allowed = links.fusion_link_input("Transform1", "Center", "Trk", "SteadyPosition", allow_risky=True)
    assert allowed["success"] is True


# --------------------------------------------------------------------------- png


def _write_png(path: Path, width: int, height: int, rgba_rows: list[list[tuple[int, int, int, int]]]) -> None:
    raw = b"".join(b"\x00" + bytes(v for px in row for v in px) for row in rgba_rows)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_channel_stats(tmp_path) -> None:
    png = tmp_path / "t.png"
    white, clear = (255, 255, 255, 255), (0, 0, 0, 0)
    _write_png(png, 2, 2, [[white, clear], [clear, clear]])
    stats = channel_stats(png)
    assert stats["width"] == 2 and stats["height"] == 2
    assert stats["channels"]["alpha"]["mean"] == 0.25
    assert stats["alpha_coverage"] == 0.25
    assert stats["channels"]["red"]["max"] == 1.0
