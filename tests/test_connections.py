from __future__ import annotations

from typing import Any

from fusion_mcp.tools import connections, editing


class FakeOutput:
    def __init__(self, tool: Any, output_id: str = "Output", data_type: str = "Image") -> None:
        self.tool = tool
        self.inputs: dict[str, Any] = {}
        self._attrs = {"OUTS_ID": output_id, "OUTS_Name": output_id, "OUTS_DataType": data_type}

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetTool(self) -> Any:
        return self.tool

    def GetConnectedInputs(self) -> dict[str, Any]:
        return self.inputs


class FakeInput:
    def __init__(self, tool: Any, input_id: str = "Input", data_type: str = "Image") -> None:
        self.tool = tool
        self.connected_output: FakeOutput | None = None
        self._attrs = {
            "INPS_ID": input_id,
            "INPS_Name": input_id,
            "INPS_DataType": data_type,
        }

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        attrs = dict(self._attrs)
        attrs["INPB_Connected"] = self.connected_output is not None
        return attrs

    def GetConnectedOutput(self) -> Any:
        return self.connected_output

    def ConnectTo(self, output: FakeOutput | None = None) -> bool:
        if self.connected_output:
            self.connected_output.inputs.pop(self.tool.GetAttrs("TOOLS_Name"), None)
        self.connected_output = output
        if output:
            output.inputs[self.tool.GetAttrs("TOOLS_Name")] = self
        return True


class FakeTool:
    def __init__(self, name: str, tool_type: str = "Transform") -> None:
        self.deleted = False
        self._attrs = {
            "TOOLS_Name": name,
            "TOOLS_RegID": tool_type,
            "TOOLB_Selected": False,
            "TOOLB_PassThrough": False,
            "TOOLB_Locked": False,
        }
        self._outputs = {"Output": FakeOutput(self)}
        self._inputs = {
            "Input": FakeInput(self),
            "Blend": FakeInput(self, "Blend", "Number"),
            "Center": FakeInput(self, "Center", "Point"),
            "Clip": FakeInput(self, "Clip", "Text"),
            "Filter": FakeInput(self, "Filter", "FuID"),
        }
        self._inputs["Filter"]._attrs["INPIDT_MultiButtonControl_ID"] = {
            "1": "Box",
            "2": "Gaussian",
        }
        self._values: dict[str, Any] = {"Blend": 1.0, "Clip": "", "Filter": "Box"}
        self.set_input_calls: list[tuple[str, Any]] = []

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
        self.set_input_calls.append((input_id, value))
        self._values[input_id] = value

    def Delete(self) -> None:
        self.deleted = True


class FakeFlow:
    def GetPosTable(self, tool: FakeTool) -> dict[int, float]:
        return {1: 0.0, 2: 0.0}


class FakeFrame:
    FlowView = FakeFlow()


class FakeComp:
    CurrentFrame = FakeFrame()

    def __init__(self) -> None:
        self.tools = {
            "1": FakeTool("Background1", "Background"),
            "2": FakeTool("Transform1", "Transform"),
            "3": FakeTool("Blur1", "Blur"),
        }
        self.next_id = 4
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
        tools = {key: tool for key, tool in self.tools.items() if not tool.deleted}
        if selected:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs("TOOLB_Selected")
            }
        if tool_type:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs("TOOLS_RegID") == tool_type
            }
        return tools

    def AddTool(self, tool_id: str, *args: Any) -> FakeTool | None:
        if tool_id == "BadTool":
            return None
        tool = FakeTool(f"{tool_id}{self.next_id}", tool_id)
        self.tools[str(self.next_id)] = tool
        self.next_id += 1
        return tool

    def Lock(self) -> None:
        self.lock_count += 1

    def Unlock(self) -> None:
        self.unlock_count += 1

    def StartUndo(self, label: str) -> None:
        self.start_undo_count += 1

    def EndUndo(self, keep: bool) -> None:
        self.end_undo_count += 1


def set_active_comp(monkeypatch, comp: FakeComp) -> FakeComp:
    monkeypatch.setattr(connections, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(editing, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(
        connections,
        "_tool_registry",
        lambda tool_id: {
            "REGS_ID": tool_id,
            "REGS_Name": tool_id,
            "REGI_ClassType": 3.0 if tool_id != "MediaOut" else 0.0,
            "REGB_Hide": False,
        }
        if tool_id != "DefinitelyMissingTool"
        else None,
    )
    return comp


def test_create_node_success(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node("Blur", name="BlurCreated", x=1, y=2)

    assert response["success"] is True
    assert response["node_name"] == "BlurCreated"
    assert response["previous_state"]["node_count"] == 3
    assert response["confirmed_state"]["node_count"] == 4
    assert comp.start_undo_count == 1
    assert comp.end_undo_count == 1


def test_create_native_composite_operator_class(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    monkeypatch.setattr(
        connections,
        "_tool_registry",
        lambda tool_id: {
            "REGS_ID": tool_id,
            "REGS_Name": tool_id,
            "REGI_ClassType": 131.0,
            "REGB_Hide": False,
        },
    )

    response = connections.fusion_create_node("Merge", name="MergeCreated")

    assert response["success"] is True
    assert response["node_name"] == "MergeCreated"


def test_create_node_applies_settings(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node(
        "Blur",
        name="BlurWithSettings",
        settings={"Blend": 0.5, "Filter": "Gaussian"},
    )

    assert response["success"] is True
    assert response["confirmed_state"]["settings"][0]["success"] is True
    assert response["confirmed_state"]["settings"][1]["confirmed_value"] == "Gaussian"


def test_create_node_reports_partial_setting_failures(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node(
        "Blur",
        name="BlurPartial",
        settings={"Blend": 0.5, "Filter": "DefinitelyBad"},
    )

    assert response["success"] is False
    assert response["error_code"] == "CREATE_NODE_PARTIAL_SETTINGS_FAILED"
    assert response["partial_changes"][0]["success"] is True
    assert response["partial_changes"][1]["success"] is False


def test_create_saver_uses_supplied_clip_setting(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node(
        "Saver",
        name="SaverWithClip",
        settings={"Clip": "/tmp/custom.exr"},
    )

    assert response["success"] is True
    assert response["confirmed_state"]["settings"][0]["confirmed_value"] == "/tmp/custom.exr"
    assert response["warnings"] == []


def test_create_node_rejects_invalid_tool_id(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node("DefinitelyMissingTool")

    assert response["success"] is False
    assert response["error_code"] == "TOOL_ID_NOT_FOUND"


def test_create_node_rejects_non_creatable_registry(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_create_node("MediaOut")

    assert response["success"] is False
    assert response["error_code"] == "TOOL_ID_NOT_CREATABLE"


def test_connect_disconnect_and_get_connections(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    connected = connections.fusion_connect_nodes("Background1", "Output", "Transform1", "Input")
    assert connected["success"] is True
    assert connected["confirmed_state"]["node"] == "Background1"

    graph = connections.fusion_get_connections()
    assert graph["success"] is True
    assert graph["connections"] == [
        {
            "source_node": "Background1",
            "source_output": "Output",
            "target_node": "Transform1",
            "target_input": "Input",
            "data_type": "Image",
            "connection_kind": "image",
        }
    ]

    disconnected = connections.fusion_disconnect_input("Transform1", "Input")
    assert disconnected["success"] is True
    assert disconnected["confirmed_state"] is None


def test_connect_rejects_occupied_input_without_replace(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    assert connections.fusion_connect_nodes("Background1", "Output", "Transform1", "Input")["success"]

    response = connections.fusion_connect_nodes("Blur1", "Output", "Transform1", "Input")

    assert response["success"] is False
    assert response["error_code"] == "TARGET_INPUT_OCCUPIED"


def test_connect_replace_occupied_input(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    assert connections.fusion_connect_nodes("Background1", "Output", "Transform1", "Input")["success"]

    response = connections.fusion_connect_nodes("Blur1", "Output", "Transform1", "Input", replace=True)

    assert response["success"] is True
    assert response["confirmed_state"]["node"] == "Blur1"


def test_connect_rejects_incompatible_socket_types(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp())
    comp.tools["2"]._inputs["Blend"] = FakeInput(comp.tools["2"], "Blend", "Number")

    response = connections.fusion_connect_nodes("Background1", "Output", "Transform1", "Blend")

    assert response["success"] is False
    assert response["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"


def test_connect_rejects_obvious_cycle(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    assert connections.fusion_connect_nodes("Background1", "Output", "Transform1", "Input")["success"]
    assert connections.fusion_connect_nodes("Transform1", "Output", "Blur1", "Input")["success"]

    response = connections.fusion_connect_nodes("Blur1", "Output", "Background1", "Input")

    assert response["success"] is False
    assert response["error_code"] == "CYCLE_REJECTED"


def test_delete_requires_confirmation(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_delete_node("Blur1")

    assert response["success"] is False
    assert response["error_code"] == "DELETE_CONFIRMATION_REQUIRED"


def test_delete_node_success(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, FakeComp())

    response = connections.fusion_delete_node("Blur1", confirm=True)

    assert response["success"] is True
    assert response["confirmed_state"]["node_exists"] is False
    assert comp.end_undo_count == 1


def test_fuid_validation_uses_discovered_values() -> None:
    attrs = {
        "INPS_DataType": "FuID",
        "INPIDT_MultiButtonControl_ID": {"1": "Box", "2": "Gaussian"},
    }

    accepted, accepted_reason = editing._coerce_input_value(attrs, "Gaussian")
    rejected, rejected_reason = editing._coerce_input_value(attrs, "Lanczos")

    assert accepted == "Gaussian"
    assert accepted_reason is None
    assert rejected is None
    assert "Box" in rejected_reason
