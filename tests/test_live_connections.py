from __future__ import annotations

import os
import time

import pytest

from fusion_mcp.tools.connections import (
    fusion_connect_nodes,
    fusion_create_node,
    fusion_delete_node,
    fusion_disconnect_input,
    fusion_get_connections,
)
from fusion_mcp.tools.editing import (
    fusion_get_node_input,
    fusion_set_node_input,
    fusion_set_node_name,
    fusion_set_node_position,
)


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests edit the active disposable composition.",
)


def test_live_connection_editing_node_creation_and_deletion() -> None:
    suffix = str(int(time.time()))
    bg = f"FMC_Conn_BG_{suffix}"
    bg_2 = f"FMC_Conn_BG2_{suffix}"
    tx = f"FMC_Conn_TX_{suffix}"
    blur = f"FMC_Conn_Blur_{suffix}"
    saver = f"FMC_Conn_Saver_{suffix}"

    bg_response = fusion_create_node("Background", name=bg, x=-4, y=4)
    bg2_response = fusion_create_node("Background", name=bg_2, x=-4, y=5)
    tx_response = fusion_create_node("Transform", name=tx, x=-2, y=4)
    blur_response = fusion_create_node("Blur", name=blur, x=0, y=4)
    saver_response = fusion_create_node("Saver", name=saver, x=2, y=4)

    assert bg_response["success"] is True
    assert bg2_response["success"] is True
    assert tx_response["success"] is True
    assert blur_response["success"] is True
    assert saver_response["success"] is True
    assert saver_response["warnings"]

    invalid_tool = fusion_create_node("DefinitelyMissingTool")
    assert invalid_tool["success"] is False
    assert invalid_tool["error_code"] == "TOOL_ID_NOT_FOUND"

    media_out = fusion_create_node("MediaOut")
    assert media_out["success"] is False
    assert media_out["error_code"] == "TOOL_ID_NOT_CREATABLE"

    incompatible = fusion_connect_nodes(bg, "Output", tx, "Blend")
    assert incompatible["success"] is False
    assert incompatible["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"

    connect_1 = fusion_connect_nodes(bg, "Output", tx, "Input")
    connect_2 = fusion_connect_nodes(tx, "Output", blur, "Input")
    assert connect_1["success"] is True
    assert connect_2["success"] is True

    occupied = fusion_connect_nodes(bg_2, "Output", tx, "Input")
    assert occupied["success"] is False
    assert occupied["error_code"] == "TARGET_INPUT_OCCUPIED"

    replaced = fusion_connect_nodes(bg_2, "Output", tx, "Input", replace=True)
    assert replaced["success"] is True
    assert replaced["previous_state"]["node"] == bg
    assert replaced["confirmed_state"]["node"] == bg_2

    graph = fusion_get_connections()
    assert graph["success"] is True
    assert any(edge["source_node"] == bg_2 and edge["target_node"] == tx for edge in graph["connections"])
    assert any(edge["source_node"] == tx and edge["target_node"] == blur for edge in graph["connections"])

    disconnected = fusion_disconnect_input(blur, "Input")
    assert disconnected["success"] is True
    assert disconnected["confirmed_state"] is None

    reconnected = fusion_connect_nodes(tx, "Output", blur, "Input")
    assert reconnected["success"] is True

    renamed = f"{blur}_Renamed"
    rename_response = fusion_set_node_name(blur, renamed)
    position_response = fusion_set_node_position(renamed, 1.0, 4.5)
    assert rename_response["success"] is True
    assert position_response["success"] is True

    color_red = fusion_set_node_input(bg, "TopLeftRed", 0.25)
    color_green = fusion_set_node_input(bg, "TopLeftGreen", 0.5)
    color_blue = fusion_set_node_input(bg, "TopLeftBlue", 0.75)
    assert color_red["success"] is True
    assert color_green["success"] is True
    assert color_blue["success"] is True
    assert fusion_get_node_input(bg, "TopLeftRed")["input"]["value"] == 0.25

    missing = fusion_connect_nodes("MissingNode", "Output", tx, "Input")
    assert missing["success"] is False
    assert missing["error_code"] == "NODE_NOT_FOUND"

    delete_without_confirm = fusion_delete_node(renamed)
    assert delete_without_confirm["success"] is False
    assert delete_without_confirm["error_code"] == "DELETE_CONFIRMATION_REQUIRED"

    deleted = fusion_delete_node(renamed, confirm=True)
    assert deleted["success"] is True
    assert deleted["confirmed_state"]["node_exists"] is False
