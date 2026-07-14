from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.tools import editing


class FakeInput:
    def __init__(self, input_id: str, data_type: str, name: str | None = None) -> None:
        self._attrs = {
            "INPS_ID": input_id,
            "INPS_Name": name or input_id,
            "INPS_DataType": data_type,
        }
        self._connected_output = None

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetConnectedOutput(self) -> Any:
        return self._connected_output


class FakeOutput:
    def __init__(self) -> None:
        self._attrs = {"OUTS_ID": "Output", "OUTS_Name": "Output", "OUTS_DataType": "Image"}

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetConnectedInputs(self) -> dict[str, Any]:
        return {}


class FakeTool:
    def __init__(self, name: str, *, fail_set_input: bool = False) -> None:
        self._attrs = {
            "TOOLS_Name": name,
            "TOOLS_RegID": "Transform",
            "TOOLB_Selected": False,
            "TOOLB_PassThrough": False,
            "TOOLB_Locked": False,
        }
        self._inputs = {
            "Blend": FakeInput("Blend", "Number"),
            "Center": FakeInput("Center", "Point"),
            "Comments": FakeInput("Comments", "Text"),
            "Input": FakeInput("Input", "Image"),
            "Custom": FakeInput("Custom", "ScriptVal"),
        }
        self._outputs = {"Output": FakeOutput()}
        self._values: dict[str, Any] = {"Blend": 1.0, "Center": {1: 0.5, 2: 0.5}, "Comments": ""}
        self.fail_set_input = fail_set_input

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def SetAttrs(self, attrs: dict[str, Any]) -> None:
        self._attrs.update(attrs)

    def GetInputList(self) -> dict[str, Any]:
        return self._inputs

    def GetOutputList(self) -> dict[str, Any]:
        return self._outputs

    def GetInput(self, input_id: str, time: Any = None) -> Any:
        return self._values.get(input_id)

    def SetInput(self, input_id: str, value: Any) -> None:
        if self.fail_set_input:
            raise RuntimeError("synthetic SetInput failure")
        self._values[input_id] = value


class FakeFlowView:
    def __init__(self) -> None:
        self.positions: dict[str, dict[int, float]] = {}

    def GetPosTable(self, tool: FakeTool) -> dict[int, float]:
        return self.positions.get(tool.GetAttrs("TOOLS_Name"), {1: 0.0, 2: 0.0})

    def SetPos(self, tool: FakeTool, x: float, y: float) -> None:
        self.positions[tool.GetAttrs("TOOLS_Name")] = {1: x, 2: y}

    def Select(self, tool: FakeTool, selected: bool) -> None:
        tool.SetAttrs({"TOOLB_Selected": selected})


class FakeFrame:
    def __init__(self, flow: FakeFlowView) -> None:
        self.FlowView = flow


class FakeComp:
    def __init__(self, tools: dict[str, FakeTool] | None = None) -> None:
        self._tools = tools or {"1": FakeTool("Transform1"), "2": FakeTool("Background1")}
        self.flow = FakeFlowView()
        self.CurrentFrame = FakeFrame(self.flow)
        self.lock_count = 0
        self.unlock_count = 0
        self.start_undo_count = 0
        self.end_undo_count = 0

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {"COMPS_Name": "MockComp", "COMPN_CurrentTime": 0}
        if attr_name:
            return attrs.get(attr_name)
        return attrs

    def GetToolList(self, selected: bool = False, tool_type: str | None = None) -> dict[str, Any]:
        tools: dict[str, Any] = self._tools
        if selected:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs("TOOLB_Selected")
            }
        if tool_type:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs("TOOLS_RegID") == tool_type
            }
        return tools

    def Lock(self) -> None:
        self.lock_count += 1

    def Unlock(self) -> None:
        self.unlock_count += 1

    def StartUndo(self, label: str) -> None:
        self.start_undo_count += 1

    def EndUndo(self, keep: bool) -> None:
        self.end_undo_count += 1

    def SetActiveTool(self, tool: FakeTool) -> bool:
        tool.SetAttrs({"TOOLB_Selected": True})
        return True


def set_active_comp(monkeypatch, comp: FakeComp) -> FakeComp:
    monkeypatch.setattr(editing, "_active_comp", lambda operation: (comp, None))
    return comp


def test_set_node_input_scalar_success(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_input("Transform1", "Blend", 0.25)

    assert response["success"] is True
    assert response["previous_value"] == 1.0
    assert response["requested_value"] == 0.25
    assert response["confirmed_value"] == 0.25
    assert comp.start_undo_count == 1
    assert comp.end_undo_count == 1


def test_set_node_input_point_success(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_input("Transform1", "Center", {"x": 0.25, "y": 0.75})

    assert response["success"] is True
    assert response["confirmed_value"] == {"1": 0.25, "2": 0.75}


def test_set_node_input_missing_node(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_input("Nope1", "Blend", 0.5)

    assert response["success"] is False
    assert response["error_code"] == "NODE_NOT_FOUND"


def test_get_node_input_invalid_input(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_get_node_input("Transform1", "Nope")

    assert response["success"] is False
    assert response["error_code"] == "INPUT_NOT_FOUND"
    assert any(item["id"] == "Blend" for item in response["available_inputs"])


def test_set_node_input_rejects_unsupported_value(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_input("Transform1", "Custom", {"anything": "goes"})

    assert response["success"] is False
    assert response["error_code"] == "UNSUPPORTED_INPUT_VALUE"
    assert response["input_data_type"] == "ScriptVal"


def test_set_node_input_rejects_image_input(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_input("Transform1", "Input", 1)

    assert response["success"] is False
    assert response["error_code"] == "UNSUPPORTED_INPUT_VALUE"


def test_set_node_name_success(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_name("Transform1", "TransformRenamed")

    assert response["success"] is True
    assert response["previous_value"] == "Transform1"
    assert response["confirmed_value"] == "TransformRenamed"


def test_set_node_position_success(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_set_node_position("Transform1", -2, 3.5)

    assert response["success"] is True
    assert response["confirmed_value"]["x"] == -2.0
    assert response["confirmed_value"]["y"] == 3.5


def test_select_nodes_success(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp())

    response = editing.fusion_select_nodes(["Background1", "Transform1"])

    assert response["success"] is True
    assert response["confirmed_value"] == ["Transform1", "Background1"]
    assert all(tool.GetAttrs("TOOLB_Selected") for tool in comp.GetToolList().values())


def test_undo_group_closes_on_failed_set_input(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp({"1": FakeTool("Transform1", fail_set_input=True)}))

    response = editing.fusion_set_node_input("Transform1", "Blend", 0.5)

    assert response["success"] is False
    assert response["error_code"] == "SET_INPUT_FAILED"
    assert comp.start_undo_count == 1
    assert comp.end_undo_count == 1
    assert comp.unlock_count == 1


def test_disconnected_fusion_response(monkeypatch) -> None:
    expected = failure(
        operation="fusion_select_nodes",
        error_code="FUSION_NOT_RUNNING",
        error_message="offline",
        likely_cause="Fusion closed.",
        suggested_fix="Open Fusion.",
    )
    monkeypatch.setattr(editing, "_active_comp", lambda operation: (None, expected))

    response = editing.fusion_select_nodes(["Transform1"])

    assert response["success"] is False
    assert response["error_code"] == "FUSION_NOT_RUNNING"


def test_no_active_comp_response(monkeypatch) -> None:
    expected = failure(
        operation="fusion_set_node_position",
        error_code="NO_ACTIVE_COMPOSITION",
        error_message="none",
        likely_cause="No comp.",
        suggested_fix="Create comp.",
    )
    monkeypatch.setattr(editing, "_active_comp", lambda operation: (None, expected))

    response = editing.fusion_set_node_position("Transform1", 0, 0)

    assert response["success"] is False
    assert response["error_code"] == "NO_ACTIVE_COMPOSITION"
