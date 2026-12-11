from __future__ import annotations


from typing import Any

from fusion_mcp.tools import batch, composition, connections
from tests.test_connections import FakeComp, set_active_comp as set_connections_comp


class CompWithSettings(FakeComp):
    def __init__(self) -> None:
        super().__init__()
        self.attrs = {
            "COMPS_Name": "MockComp",
            "COMPN_CurrentTime": 0.0,
            "COMPN_GlobalStart": 0.0,
            "COMPN_GlobalEnd": 100.0,
            "COMPN_RenderStart": 0.0,
            "COMPN_RenderEnd": 100.0,
            "COMPS_FileName": "",
        }
        self.CurrentTime = 0.0
        self.saved_paths: list[str | None] = []

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self.attrs.get(attr_name)
        attrs = dict(self.attrs)
        attrs["COMPN_CurrentTime"] = self.CurrentTime
        return attrs

    def SetAttrs(self, attrs: dict[str, Any]) -> None:
        self.attrs.update(attrs)
        if "COMPN_CurrentTime" in attrs:
            self.CurrentTime = attrs["COMPN_CurrentTime"]

    def Save(self, path: str | None = None) -> bool:
        self.saved_paths.append(path)
        if path:
            self.attrs["COMPS_FileName"] = path
        return True


def set_active_comp(monkeypatch, comp: CompWithSettings) -> CompWithSettings:
    monkeypatch.setattr(batch, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(composition, "_active_comp", lambda operation: (comp, None))
    set_connections_comp(monkeypatch, comp)
    return comp


def test_composition_range_frame_and_save(monkeypatch, tmp_path) -> None:
    comp = set_active_comp(monkeypatch, CompWithSettings())

    range_response = composition.fusion_set_comp_range(10, 42)
    frame_response = composition.fusion_set_current_frame(12)
    settings = composition.fusion_get_comp_settings()
    missing = composition.fusion_save_comp(str(tmp_path / "missing" / "mock.comp"))
    assert missing["error_code"] == "SAVE_FOLDER_NOT_FOUND"
    save_response = composition.fusion_save_comp(str(tmp_path / "mock.comp"))
    path_response = composition.fusion_get_comp_path()

    assert range_response["success"] is True
    assert comp.attrs["COMPN_RenderStart"] == 10.0
    assert frame_response["confirmed_state"]["frame"] == 12.0
    assert settings["settings"]["current_time"] == 12.0
    assert save_response["success"] is True
    assert path_response["path"] == str(tmp_path / "mock.comp")
    assert comp.start_undo_count == 3
    assert comp.end_undo_count == 3


def test_create_graph_success(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, CompWithSettings())

    response = batch.fusion_create_graph(
        nodes=[
            {"id": "bg", "tool_id": "Background", "name": "GraphBG", "x": -2, "y": 1, "settings": {"Blend": 0.8}},
            {"id": "tx", "tool_id": "Transform", "name": "GraphTX", "x": 0, "y": 1},
            {"id": "blur", "tool_id": "Blur", "name": "GraphBlur", "x": 2, "y": 1},
        ],
        connections=[
            {"source": "bg", "target": "tx", "source_output": "Output", "target_input": "Input"},
            {"source": "tx", "target": "blur", "source_output": "Output", "target_input": "Input"},
        ],
        comp_settings={"start_frame": 1, "end_frame": 24},
    )

    assert response["success"] is True
    assert response["status"] == "success"
    assert len(response["node_results"]) == 3
    assert len(response["connection_results"]) == 2
    assert comp.attrs["COMPN_GlobalEnd"] == 24.0
    assert comp.start_undo_count == 1
    assert comp.end_undo_count == 1


def test_create_graph_rolls_back_created_nodes_on_invalid_connection(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, CompWithSettings())

    response = batch.fusion_create_graph(
        nodes=[
            {"id": "bg", "tool_id": "Background", "name": "RollbackBG"},
            {"id": "tx", "tool_id": "Transform", "name": "RollbackTX"},
        ],
        connections=[
            {"source": "bg", "target": "tx", "source_output": "Output", "target_input": "Blend"},
        ],
    )

    assert response["success"] is False
    assert response["status"] == "rolled_back"
    assert response["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"
    assert any(item["kind"] == "node" and item["success"] for item in response["rollback_results"])
    assert connections._find_tool(comp, "RollbackBG")[1] is None
    assert connections._find_tool(comp, "RollbackTX")[1] is None


def test_create_graph_rejects_duplicate_names_and_missing_refs(monkeypatch) -> None:
    set_active_comp(monkeypatch, CompWithSettings())

    duplicate = batch.fusion_create_graph(
        nodes=[
            {"id": "a", "tool_id": "Background", "name": "Same"},
            {"id": "b", "tool_id": "Transform", "name": "Same"},
        ],
        connections=[],
    )
    missing_ref = batch.fusion_create_graph(
        nodes=[{"id": "a", "tool_id": "Background", "name": "OnlyA"}],
        connections=[{"source": "a", "target": "missing"}],
    )

    assert duplicate["success"] is False
    assert duplicate["error_code"] == "INVALID_BATCH_REQUEST"
    assert missing_ref["success"] is False
    assert missing_ref["error_code"] == "INVALID_BATCH_REQUEST"


def test_batch_set_inputs_and_delete_nodes(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, CompWithSettings())

    inputs = batch.fusion_batch_set_inputs(
        [
            {"node_name": "Background1", "input_name": "Blend", "value": 0.4},
            {"node_name": "Transform1", "input_name": "Center", "value": {"x": 0.1, "y": 0.9}},
        ]
    )
    no_confirm = batch.fusion_batch_delete_nodes(["Blur1"])
    deleted = batch.fusion_batch_delete_nodes(["Blur1"], confirm=True)

    assert inputs["success"] is True
    assert inputs["status"] == "success"
    assert comp.tools["1"].GetInput("Blend") == 0.4
    assert no_confirm["success"] is False
    assert no_confirm["error_code"] == "DELETE_CONFIRMATION_REQUIRED"
    assert deleted["success"] is True
    assert deleted["confirmed_state"][0]["node_exists"] is False


def test_batch_set_inputs_validates_unsupported_values_before_undo(monkeypatch) -> None:
    comp = set_active_comp(monkeypatch, CompWithSettings())

    response = batch.fusion_batch_set_inputs(
        [{"node_name": "Transform1", "input_name": "Input", "value": 1}]
    )

    assert response["success"] is False
    assert response["error_code"] == "UNSUPPORTED_INPUT_VALUE"
    assert comp.start_undo_count == 0
