from __future__ import annotations

import os
import tempfile
import time

import pytest

from fusion_mcp.tools.animation import (
    fusion_delete_keyframe,
    fusion_get_expression,
    fusion_get_keyframes,
    fusion_remove_expression,
    fusion_set_expression,
    fusion_set_keyframe,
)
from fusion_mcp.tools.connections import fusion_create_node


TMP = tempfile.gettempdir().replace("\\", "/")

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests edit the active disposable composition.",
)


def test_live_animation_expressions_and_configurable_creation() -> None:
    suffix = str(int(time.time()))
    tx = f"FMC_Anim_TX_{suffix}"
    saver = f"FMC_Anim_Saver_{suffix}"
    bg = f"FMC_Anim_BG_{suffix}"
    clip_path = f"{TMP}/fusionmcp_live_{suffix}.exr"

    tx_response = fusion_create_node("Transform", name=tx, x=3, y=6)
    saver_response = fusion_create_node(
        "Saver",
        name=saver,
        x=5,
        y=6,
        settings={"Clip": clip_path},
    )
    partial_settings = fusion_create_node(
        "Background",
        name=bg,
        x=1,
        y=6,
        settings={"TopLeftRed": {"r": 1, "g": 0, "b": 0}, "TopLeftBlue": 0.5},
    )

    assert tx_response["success"] is True
    assert saver_response["success"] is True
    assert saver_response["warnings"] == []
    assert saver_response["confirmed_state"]["settings"][0]["confirmed_value"] == clip_path
    assert partial_settings["success"] is False
    assert partial_settings["error_code"] == "CREATE_NODE_PARTIAL_SETTINGS_FAILED"
    assert any(item["success"] for item in partial_settings["partial_changes"])
    assert any(not item["success"] for item in partial_settings["partial_changes"])

    assert fusion_set_keyframe(tx, "Size", 0, 1.0)["success"] is True
    assert fusion_set_keyframe(tx, "Size", 10, 2.0, replace=True)["success"] is True
    assert fusion_set_keyframe(tx, "Size", 20, 3.0, replace=True)["success"] is True
    assert fusion_set_keyframe(tx, "Center", 0, {"x": 0.25, "y": 0.25})["success"] is True
    assert fusion_set_keyframe(tx, "Center", 20, {"x": 0.75, "y": 0.75}, replace=True)["success"] is True

    size_keys = fusion_get_keyframes(tx, "Size")
    center_keys = fusion_get_keyframes(tx, "Center")
    assert size_keys["success"] is True
    assert [item["frame"] for item in size_keys["keyframes"]] == [0.0, 10.0, 20.0]
    assert center_keys["state"]["modifier_type"] == "Path"
    assert [item["frame"] for item in center_keys["keyframes"]] == [0.0, 20.0]

    duplicate = fusion_set_keyframe(tx, "Size", 10, 9.0)
    assert duplicate["success"] is False
    assert duplicate["error_code"] == "ANIMATION_STATE_OCCUPIED"

    delete_without_confirm = fusion_delete_keyframe(tx, "Size", 10)
    assert delete_without_confirm["success"] is False
    assert delete_without_confirm["error_code"] == "CONFIRMATION_REQUIRED"

    deleted = fusion_delete_keyframe(tx, "Size", 10, confirm=True)
    assert deleted["success"] is True
    assert [item["frame"] for item in deleted["confirmed_state"]["keyframes"]] == [0.0, 20.0]

    expression = fusion_set_expression(tx, "Angle", "time/10")
    assert expression["success"] is True
    assert fusion_get_expression(tx, "Angle")["expression"] == "time/10"

    occupied_expression = fusion_set_expression(tx, "Size", "time/100")
    assert occupied_expression["success"] is False
    assert occupied_expression["error_code"] == "ANIMATION_STATE_OCCUPIED"

    remove_without_confirm = fusion_remove_expression(tx, "Angle")
    assert remove_without_confirm["success"] is False
    assert remove_without_confirm["error_code"] == "CONFIRMATION_REQUIRED"

    removed = fusion_remove_expression(tx, "Angle", confirm=True)
    assert removed["success"] is True
    assert removed["confirmed_state"]["state_type"] == "static"

    bad_expression = fusion_set_expression(tx, "Aspect", "bad +++ expr")
    assert bad_expression["success"] is False
    assert bad_expression["error_code"] == "SET_EXPRESSION_FAILED"

    invalid_frame = fusion_set_keyframe(tx, "Size", "nope", 1.0)
    non_animatable = fusion_set_keyframe(tx, "Input", 0, 1.0)
    missing_node = fusion_set_keyframe("DefinitelyMissingNode", "Size", 0, 1.0)

    assert invalid_frame["error_code"] == "INVALID_FRAME"
    assert non_animatable["error_code"] == "INPUT_NOT_ANIMATABLE"
    assert missing_node["error_code"] == "NODE_NOT_FOUND"
