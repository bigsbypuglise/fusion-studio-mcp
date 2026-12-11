from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

import pytest

from fusion_mcp.tools.batch import fusion_batch_set_keyframes, fusion_create_graph
from fusion_mcp.tools.composition import (
    fusion_get_comp_path,
    fusion_get_comp_settings,
    fusion_get_current_frame,
    fusion_save_comp,
    fusion_set_current_frame,
)
from fusion_mcp.tools.connections import fusion_get_connections
from fusion_mcp.tools.inspection import fusion_get_node


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests edit and save the active disposable composition.",
)


def test_live_batch_graph_composition_save_and_rollback() -> None:
    suffix = str(int(time.time()))
    bg = f"FMC_Batch_BG_{suffix}"
    tx = f"FMC_Batch_TX_{suffix}"
    blur = f"FMC_Batch_Blur_{suffix}"
    saver = f"FMC_Batch_Saver_{suffix}"
    clip_path = str(Path(tempfile.gettempdir()) / f"fusionmcp_batch_{suffix}.exr")
    comp_path = str(Path(tempfile.gettempdir()) / f"fusionmcp_batch_{suffix}.comp")

    graph = fusion_create_graph(
        nodes=[
            {
                "id": "bg",
                "tool_id": "Background",
                "name": bg,
                "x": -6,
                "y": 9,
                "settings": {
                    "TopLeftRed": 0.2,
                    "TopLeftGreen": 0.4,
                    "TopLeftBlue": 0.8,
                    "TopLeftAlpha": 1.0,
                },
            },
            {"id": "tx", "tool_id": "Transform", "name": tx, "x": -4, "y": 9},
            {
                "id": "blur",
                "tool_id": "Blur",
                "name": blur,
                "x": -2,
                "y": 9,
                "settings": {"XBlurSize": 3.0},
            },
            {
                "id": "saver",
                "tool_id": "Saver",
                "name": saver,
                "x": 0,
                "y": 9,
                "settings": {"Clip": clip_path},
            },
        ],
        connections=[
            {"source": "bg", "target": "tx", "source_output": "Output", "target_input": "Input"},
            {"source": "tx", "target": "blur", "source_output": "Output", "target_input": "Input"},
            {"source": "blur", "target": "saver", "source_output": "Output", "target_input": "Input"},
        ],
        comp_settings={"start_frame": 1, "end_frame": 48},
    )
    assert graph["success"] is True
    assert graph["status"] == "success"

    keys = fusion_batch_set_keyframes(
        [
            {"node_name": tx, "input_name": "Size", "frame": 1, "value": 1.0},
            {"node_name": tx, "input_name": "Size", "frame": 24, "value": 1.5},
            {"node_name": tx, "input_name": "Center", "frame": 1, "value": {"x": 0.35, "y": 0.5}},
            {"node_name": tx, "input_name": "Center", "frame": 48, "value": {"x": 0.65, "y": 0.5}},
        ]
    )
    assert keys["success"] is True

    settings = fusion_get_comp_settings()
    assert settings["settings"]["global_start"] == 1.0
    assert settings["settings"]["global_end"] == 48.0

    assert fusion_set_current_frame(24)["success"] is True
    assert fusion_get_current_frame()["current_frame"] == 24.0

    connections = fusion_get_connections()
    assert any(edge["source_node"] == bg and edge["target_node"] == tx for edge in connections["connections"])
    assert any(edge["source_node"] == tx and edge["target_node"] == blur for edge in connections["connections"])
    assert any(edge["source_node"] == blur and edge["target_node"] == saver for edge in connections["connections"])
    assert fusion_get_node(saver)["node"]["key_settings"]

    saved = fusion_save_comp(comp_path)
    assert saved["success"] is True
    path_response = fusion_get_comp_path()
    assert path_response["success"] is True
    assert path_response["path"] == comp_path

    bad_prefix = f"FMC_Batch_Rollback_{suffix}"
    rollback = fusion_create_graph(
        nodes=[
            {"id": "bg", "tool_id": "Background", "name": f"{bad_prefix}_BG"},
            {"id": "tx", "tool_id": "Transform", "name": f"{bad_prefix}_TX"},
        ],
        connections=[
            {"source": "bg", "target": "tx", "source_output": "Output", "target_input": "Blend"},
        ],
    )
    assert rollback["success"] is False
    assert rollback["status"] == "rolled_back"
    assert fusion_get_node(f"{bad_prefix}_BG")["success"] is False
    assert fusion_get_node(f"{bad_prefix}_TX")["success"] is False
