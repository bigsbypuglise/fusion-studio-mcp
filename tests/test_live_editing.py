from __future__ import annotations

import os
import time

import pytest

from fusion_mcp.fusion_connection import (
    attrs_for,
    connect_to_fusion,
    get_current_comp,
    safe_call,
)
from fusion_mcp.tools.editing import (
    fusion_get_node_input,
    fusion_select_nodes,
    fusion_set_node_input,
    fusion_set_node_name,
    fusion_set_node_position,
)
from fusion_mcp.tools.inspection import fusion_list_nodes, fusion_summarize_comp


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests edit the active disposable composition.",
)


def _image_input(tool):
    for input_link in (safe_call(tool, "GetInputList") or {}).values():
        attrs = attrs_for(input_link)
        if attrs.get("INPS_DataType") == "Image" and attrs.get("INPS_ID") == "Input":
            return input_link
    raise AssertionError("No Image/Input link found")


def _output(tool):
    outputs = safe_call(tool, "GetOutputList") or {}
    return outputs.get(1) or outputs.get("Output") or next(iter(outputs.values()))


def _prepare_live_chain() -> tuple[str, str, bool]:
    fusion = connect_to_fusion()
    assert fusion, "Fusion is not running"
    comp = get_current_comp(fusion)
    assert comp, "Fusion has no active composition"

    suffix = str(int(time.time()))
    bg_name = f"FMC_Live_Background_{suffix}"
    tx_name = f"FMC_Live_Transform_{suffix}"

    comp.Lock()
    comp.StartUndo("Prepare FusionMCP live editing pytest chain")
    try:
        bg = safe_call(comp, "AddTool", "Background", -2, 2)
        tx = safe_call(comp, "AddTool", "Transform", 0, 2)
        media_out = safe_call(comp, "AddTool", "MediaOut", 2, 2)
        assert bg and tx
        safe_call(bg, "SetAttrs", {"TOOLS_Name": bg_name})
        safe_call(tx, "SetAttrs", {"TOOLS_Name": tx_name})
        _image_input(tx).ConnectTo(_output(bg))
    finally:
        comp.EndUndo(True)
        comp.Unlock()

    return bg_name, tx_name, bool(media_out)


def test_live_inspection_and_safe_editing_roundtrip() -> None:
    bg_name, tx_name, media_out_created = _prepare_live_chain()

    nodes = fusion_list_nodes()
    assert nodes["success"] is True
    assert any(node["name"] == bg_name and node["tool_type"] == "Background" for node in nodes["nodes"])
    assert any(node["name"] == tx_name and node["tool_type"] == "Transform" for node in nodes["nodes"])

    input_response = fusion_get_node_input(tx_name, "Blend")
    assert input_response["success"] is True
    assert input_response["input"]["data_type"] == "Number"

    scalar_response = fusion_set_node_input(tx_name, "Blend", 0.5)
    assert scalar_response["success"] is True
    assert scalar_response["previous_value"] is not None
    assert scalar_response["requested_value"] == 0.5
    assert scalar_response["confirmed_value"] == 0.5

    point_response = fusion_set_node_input(tx_name, "Center", {"x": 0.4, "y": 0.6})
    assert point_response["success"] is True
    assert point_response["confirmed_value"]["1"] == 0.4
    assert point_response["confirmed_value"]["2"] == 0.6

    renamed = f"{tx_name}_Renamed"
    rename_response = fusion_set_node_name(tx_name, renamed)
    assert rename_response["success"] is True
    assert rename_response["confirmed_value"] == renamed

    position_response = fusion_set_node_position(renamed, 1.0, 2.0)
    assert position_response["success"] is True
    assert position_response["confirmed_value"]["x"] == 1.0
    assert position_response["confirmed_value"]["y"] == 2.0

    select_response = fusion_select_nodes([bg_name, renamed])
    assert select_response["success"] is True
    assert select_response["confirmed_value"] == [bg_name, renamed]

    summary = fusion_summarize_comp()
    assert summary["success"] is True
    assert renamed in summary["agent_summary"]["selected_nodes"]

    missing = fusion_set_node_input("DefinitelyMissingNode", "Blend", 0.1)
    assert missing["success"] is False
    assert missing["error_code"] == "NODE_NOT_FOUND"

    invalid = fusion_get_node_input(renamed, "DefinitelyMissingInput")
    assert invalid["success"] is False
    assert invalid["error_code"] == "INPUT_NOT_FOUND"

    unsupported = fusion_set_node_input(renamed, "Input", 1)
    assert unsupported["success"] is False
    assert unsupported["error_code"] == "UNSUPPORTED_INPUT_VALUE"

    # Standalone Fusion Studio 21.0.2 does not currently create Resolve's MediaOut node.
    assert media_out_created is False
