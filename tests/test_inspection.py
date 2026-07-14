from __future__ import annotations

from typing import Any

from fusion_mcp.fusion_connection import agent_comp_summary, list_nodes
from fusion_mcp.tools import inspection


class FakeLink:
    def __init__(self, attrs: dict[str, Any], tool: Any = None) -> None:
        self._attrs = attrs
        self._tool = tool

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetTool(self) -> Any:
        return self._tool


class FakeInput(FakeLink):
    def __init__(
        self,
        attrs: dict[str, Any],
        tool: Any = None,
        connected_output: Any = None,
    ) -> None:
        super().__init__(attrs, tool)
        self._connected_output = connected_output

    def GetConnectedOutput(self) -> Any:
        return self._connected_output


class FakeOutput(FakeLink):
    def __init__(
        self,
        attrs: dict[str, Any],
        tool: Any = None,
        connected_inputs: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(attrs, tool)
        self._connected_inputs = connected_inputs or {}

    def GetConnectedInputs(self) -> dict[str, Any]:
        return self._connected_inputs


class FakeTool:
    def __init__(
        self,
        name: str,
        tool_type: str,
        *,
        selected: bool = False,
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        values: dict[str, Any] | None = None,
    ) -> None:
        self._attrs = {
            "TOOLS_Name": name,
            "TOOLS_RegID": tool_type,
            "TOOLB_Selected": selected,
            "TOOLB_PassThrough": False,
            "TOOLB_Locked": False,
        }
        self._inputs = inputs or {}
        self._outputs = outputs or {}
        self._values = values or {}

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetInputList(self) -> dict[str, Any]:
        return self._inputs

    def GetOutputList(self) -> dict[str, Any]:
        return self._outputs

    def GetInput(self, input_id: str, time: Any = None) -> Any:
        return self._values.get(input_id)


class FakeFlowView:
    def GetPosTable(self, tool: FakeTool) -> dict[int, float]:
        name = tool.GetAttrs()["TOOLS_Name"]
        return {1: 4.0, 2: 7.0} if name == "Blur1" else {1: 2.0, 2: 7.0}


class FakeFrame:
    FlowView = FakeFlowView()


class FakeComp:
    CurrentFrame = FakeFrame()

    def __init__(self, tools: dict[str, Any]) -> None:
        self._tools = tools

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {
            "COMPS_Name": "MockComp",
            "COMPN_CurrentTime": 12.0,
            "COMPN_GlobalStart": 0.0,
            "COMPN_GlobalEnd": 100.0,
            "COMPN_RenderStart": 10.0,
            "COMPN_RenderEnd": 90.0,
        }
        if attr_name:
            return attrs.get(attr_name)
        return attrs

    def GetToolList(self, selected: bool = False, tool_type: str | None = None) -> dict[str, Any]:
        tools = self._tools
        if selected:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs().get("TOOLB_Selected")
            }
        if tool_type:
            tools = {
                key: tool for key, tool in tools.items() if tool.GetAttrs().get("TOOLS_RegID") == tool_type
            }
        return tools


def make_mock_comp() -> FakeComp:
    blur = FakeTool("Blur1", "Blur", selected=True, values={"Blend": 0.75})
    merge = FakeTool("Merge1", "Merge", values={"Blend": 1.0})

    blur_output = FakeOutput(
        {"OUTS_ID": "Output", "OUTS_Name": "Output", "OUTS_DataType": "Image"},
        tool=blur,
    )
    merge_fg = FakeInput(
        {"INPS_ID": "Foreground", "INPS_Name": "Foreground", "INPS_DataType": "Image"},
        tool=merge,
        connected_output=blur_output,
    )
    blur_blend = FakeInput(
        {"INPS_ID": "Blend", "INPS_Name": "Blend", "INPS_DataType": "Number"},
        tool=blur,
    )
    blur_output._connected_inputs = {"Foreground": merge_fg}

    blur._inputs = {"Blend": blur_blend}
    blur._outputs = {"Output": blur_output}
    merge._inputs = {
        "Foreground": merge_fg,
        "Blend": FakeInput(
            {"INPS_ID": "Blend", "INPS_Name": "Blend", "INPS_DataType": "Number"},
            tool=merge,
        ),
    }
    merge._outputs = {
        "Output": FakeOutput(
            {"OUTS_ID": "Output", "OUTS_Name": "Output", "OUTS_DataType": "Image"},
            tool=merge,
        )
    }
    return FakeComp({"Blur1": blur, "Merge1": merge})


def test_list_nodes_returns_positions_io_and_key_settings() -> None:
    nodes = list_nodes(make_mock_comp())
    blur = next(node for node in nodes if node["name"] == "Blur1")

    assert blur["tool_type"] == "Blur"
    assert blur["flow_position"] == {"x": 4.0, "y": 7.0, "raw": {"1": 4.0, "2": 7.0}}
    assert blur["selected"] is True
    assert blur["inputs"][0]["id"] == "Blend"
    assert blur["inputs"][0]["value"] == 0.75
    assert blur["outputs"][0]["connected_inputs"][0]["tool"]["name"] == "Merge1"
    assert blur["key_settings"] == [
        {
            "id": "Blend",
            "name": "Blend",
            "data_type": "Number",
            "value": 0.75,
            "connected": False,
        }
    ]


def test_selected_nodes_filter_uses_fusion_selection() -> None:
    nodes = list_nodes(make_mock_comp(), selected_only=True)
    assert [node["name"] for node in nodes] == ["Blur1"]


def test_agent_comp_summary_is_compact() -> None:
    comp = make_mock_comp()
    nodes = list_nodes(comp)
    summary = agent_comp_summary(
        {"name": "MockComp", "global_start": 0, "global_end": 100, "current_time": 12},
        nodes,
    )

    assert summary["node_count"] == 2
    assert summary["selected_nodes"] == ["Blur1"]
    assert summary["tool_type_counts"] == {"Blur": 1, "Merge": 1}


def test_get_node_missing_returns_structured_error(monkeypatch) -> None:
    monkeypatch.setattr(
        inspection,
        "inspect_current_composition",
        lambda: {
            "success": True,
            "composition": {"name": "MockComp"},
            "nodes": [],
            "warnings": [],
        },
    )

    response = inspection.fusion_get_node("Nope1")
    assert response["success"] is False
    assert response["error_code"] == "NODE_NOT_FOUND"
    assert response["composition"] == {"name": "MockComp"}
