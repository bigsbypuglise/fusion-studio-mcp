"""Live end-to-end test of the v0.2 Phase 1 tools against a running Fusion Studio.

Opt in with RUN_FUSION_LIVE_TESTS=1. Creates new compositions (never closes or
saves them) and renders preview PNGs to the temp folder.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from fusion_mcp.tools.buttons import fusion_get_job_status, fusion_list_buttons, fusion_press_button
from fusion_mcp.tools.comps import fusion_add_loader, fusion_new_comp, fusion_open_comp, fusion_probe_capabilities
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import fusion_set_node_input
from fusion_mcp.tools.links import fusion_connect_mask, fusion_link_input
from fusion_mcp.tools.preview import fusion_render_preview_frame
from fusion_mcp.tools.settings import fusion_apply_tool_settings, fusion_get_tool_settings, fusion_paste_settings

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_FUSION_LIVE_TESTS") != "1",
    reason="Live Fusion tests create compositions in a running Fusion Studio.",
)

FIXTURES = Path(__file__).parent / "fixtures"
# White square: 8% of frame width, moving (0.3, 0.4) -> (0.7, 0.6) over frames 0..20 on black.
SQUARE_AREA = 0.08 * (0.08 * 16 / 9)


def _new_synthetic_comp() -> dict[str, str]:
    assert fusion_new_comp(0, 20)["success"] is True
    pasted = fusion_paste_settings(json.loads((FIXTURES / "synthetic_square_clip.json").read_text()))
    assert pasted["success"] is True, pasted
    names = {tool["name"] for tool in pasted["created_tools"]}
    assert {"Syn_Black", "Syn_White", "Syn_Rect", "Syn_Merge"} <= names
    return {"merge": "Syn_Merge", "rect": "Syn_Rect"}


def _alpha_cover(node: str, frame: float) -> float:
    response = fusion_render_preview_frame(node, frame=frame)
    assert response["success"] is True, response
    return response["stats"]["alpha_coverage"]


def test_live_capabilities_and_comp_lifecycle() -> None:
    caps = fusion_probe_capabilities()
    assert caps["success"] is True
    assert caps["modal_dialog_detection"]["modal_open"] is False
    assert all(caps["studio_tools_registered"].values())

    opened = fusion_open_comp(str(FIXTURES / "Composition28MAGICKMASK.comp"))
    assert opened["success"] is True, opened
    assert opened["missing_media"], "fixture footage path is a placeholder and should be reported missing"

    missing = fusion_open_comp(str(FIXTURES / "does_not_exist.comp"))
    assert missing["error_code"] == "COMP_FILE_NOT_FOUND"


def test_live_preview_settings_masks_and_loader() -> None:
    nodes = _new_synthetic_comp()

    frame0 = fusion_render_preview_frame(nodes["merge"], frame=0)
    assert frame0["success"] is True, frame0
    red = frame0["stats"]["channels"]["red"]["mean"]
    assert math.isclose(red, SQUARE_AREA, rel_tol=0.1), red

    # Mask output preview: alpha == mask.
    assert math.isclose(_alpha_cover(nodes["rect"], 0), SQUARE_AREA, rel_tol=0.1)

    # Settings round trip: the Rect's Center is linked to its Path modifier.
    settings = fusion_get_tool_settings(nodes["rect"])
    assert settings["success"] is True
    assert "Center" in settings["linked_inputs"]
    dry = fusion_apply_tool_settings(nodes["rect"], settings["settings"], dry_run=True)
    assert dry["success"] is True and dry["planned_changes"] == []
    width_only = {"Tools": {nodes["rect"]: {"__ctor": "RectangleMask", "Inputs": {"Width": {"__ctor": "Input", "Value": 0.16}}}}}
    applied = fusion_apply_tool_settings(nodes["rect"], width_only)
    assert applied["success"] is True
    assert [change["input"] for change in applied["confirmed_changes"]] == ["Width"]

    # Mask chain: an ellipse with its lower half cut away by a subtracted rectangle.
    for tool_id, name in (("Background", "FMC_Plate"), ("EllipseMask", "FMC_Ellipse"), ("RectangleMask", "FMC_Cut")):
        created = fusion_create_node(tool_id, name=name)
        assert created["success"] is True, {k: v for k, v in created.items() if k != "composition"}
    for channel in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha"):
        assert fusion_set_node_input("FMC_Plate", channel, 1.0)["success"] is True
    for input_id, value in (("Width", 0.5), ("Height", 0.5)):
        assert fusion_set_node_input("FMC_Ellipse", input_id, value)["success"] is True
    for input_id, value in (("Width", 1.0), ("Height", 1.0), ("Center", [0.5, 0.0])):  # bottom half of frame
        assert fusion_set_node_input("FMC_Cut", input_id, value)["success"] is True

    full_ellipse = math.pi * 0.25 * 0.25 * 16 / 9  # Ellipse Height is width-relative; frame is 16:9
    assert math.isclose(_alpha_cover("FMC_Ellipse", 0), full_ellipse, rel_tol=0.02)

    wrong = fusion_connect_mask("FMC_Plate", "FMC_Ellipse")
    assert wrong["error_code"] == "NOT_A_MASK_NODE"
    bad_mode = fusion_connect_mask("FMC_Ellipse", "FMC_Cut", paint_mode="Sideways")
    assert bad_mode["error_code"] == "INVALID_PAINT_MODE"
    chained = fusion_connect_mask("FMC_Ellipse", "FMC_Cut", paint_mode="Subtract")  # Ellipse minus Cut
    assert chained["success"] is True, chained
    connected = fusion_connect_mask("FMC_Cut", "FMC_Plate")
    assert connected["success"] is True, connected
    occupied = fusion_connect_mask("FMC_Ellipse", "FMC_Plate")
    assert occupied["error_code"] == "TARGET_INPUT_OCCUPIED"

    coverage = _alpha_cover("FMC_Plate", 0)
    assert math.isclose(coverage, full_ellipse / 2, rel_tol=0.05), coverage

    loader = fusion_add_loader(fusion_render_preview_frame("FMC_Plate", frame=0)["path"], name="FMC_Loader")
    assert loader["success"] is True, loader
    assert fusion_add_loader("Z:/definitely/missing.png")["error_code"] == "MEDIA_NOT_FOUND"


def test_live_point_track_and_link() -> None:
    nodes = _new_synthetic_comp()
    assert fusion_create_node("Tracker", name="FMC_Tracker")["success"] is True
    assert fusion_connect_nodes(nodes["merge"], "Output", "FMC_Tracker", "Input")["success"] is True

    listed = fusion_list_buttons("FMC_Tracker")
    allowed = {button["id"] for button in listed["buttons"] if button["allowed"]}
    assert {"TrackForward", "AddPointTracker"} <= allowed

    no_confirm = fusion_press_button("FMC_Tracker", "TrackForward")
    assert no_confirm["error_code"] == "CONFIRMATION_REQUIRED"
    intelli = fusion_press_button("FMC_Tracker", "TrackForward", confirm=True)
    assert intelli["error_code"] == "INTELLITRACK_SLOT_ENABLED"
    not_allowed = fusion_press_button("FMC_Tracker", "RotateClockwise")
    assert not_allowed["error_code"] == "BUTTON_NOT_ALLOWED"

    assert fusion_press_button("FMC_Tracker", "AddPointTracker", at_time=0)["success"] is True
    for input_id, value in (
        ("Enabled1", 0),
        ("PatternCenter2", [0.3, 0.4]),
        ("PatternWidth2", 0.14),
        ("PatternHeight2", 0.25),
        ("SearchWidth2", 0.3),
        ("SearchHeight2", 0.5),
    ):
        assert fusion_set_node_input("FMC_Tracker", input_id, value)["success"] is True

    started = fusion_press_button("FMC_Tracker", "TrackForward", at_time=0, confirm=True, wait=True, timeout_s=90)
    assert started["success"] is True, started
    assert started["job"]["state"] == "finished", started
    again = fusion_get_job_status(started["job"]["job_id"])
    assert again["job"]["state"] == "finished"

    settings = fusion_get_tool_settings("FMC_Tracker")
    assert "TrackedCenter2" in settings["linked_inputs"]

    # Linking to this tracked Tracker froze Fusion 21.2 in live runs; the tool refuses it.
    guarded = fusion_link_input("FMC_Follow_Missing", "Center", "FMC_Tracker", "SteadyPosition")
    assert guarded["error_code"] == "NODE_NOT_FOUND"
    assert fusion_create_node("Transform", name="FMC_Follow", x=2, y=2)["success"] is True
    guarded = fusion_link_input("FMC_Follow", "Center", "FMC_Tracker", "SteadyPosition")
    assert guarded["error_code"] == "TRACKER_LINK_FREEZE_RISK"


def test_live_link_input_on_untracked_tracker() -> None:
    nodes = _new_synthetic_comp()
    assert fusion_create_node("Tracker", name="FMC_Tracker", x=2, y=0)["success"] is True
    assert fusion_connect_nodes(nodes["merge"], "Output", "FMC_Tracker", "Input")["success"] is True
    assert fusion_create_node("Transform", name="FMC_Follow", x=4, y=0)["success"] is True
    bad = fusion_link_input("FMC_Follow", "Center", "FMC_Tracker", "Output")
    assert bad["error_code"] == "USE_OTHER_CONNECTION_TOOL"
    mismatch = fusion_link_input("FMC_Follow", "Angle", "FMC_Tracker", "SteadyPosition")
    assert mismatch["error_code"] == "INCOMPATIBLE_SOCKET_TYPES"
    linked = fusion_link_input("FMC_Follow", "Center", "FMC_Tracker", "SteadyPosition")
    assert linked["success"] is True, linked
    occupied = fusion_link_input("FMC_Follow", "Center", "FMC_Tracker", "UnsteadyPosition")
    assert occupied["error_code"] == "TARGET_INPUT_OCCUPIED"
    replaced = fusion_link_input("FMC_Follow", "Center", "FMC_Tracker", "UnsteadyPosition", replace=True)
    assert replaced["success"] is True, replaced
    assert replaced["confirmed_state"]["output"] == "UnsteadyPosition"
    cycle = fusion_link_input("FMC_Tracker", "Blend", "FMC_Follow", "Output")
    assert cycle["success"] is False


def test_live_magic_mask_strokes_and_track() -> None:
    nodes = _new_synthetic_comp()
    name = "FMC_MagicMask"
    table = {
        "Tools": {
            name: {
                "__ctor": "MagicMask",
                "Inputs": {
                    "Mode": {"__ctor": "Input", "Value": {"__ctor": "FuID", "1": "Better"}},
                    "ReferenceTime": {"__ctor": "Input", "Value": 0},
                    "UseLegacyMagicMask": {"__ctor": "Input", "Value": 0},
                    "Strokes": {"__ctor": "Input", "SourceOp": f"{name}Strokes", "Source": "Value"},
                },
            },
            f"{name}Strokes": {
                "__ctor": "BezierSpline",
                "KeyFrames": {
                    "0.0": {
                        "1": 0,
                        "Flags": {"Linear": True, "LockedY": True},
                        "Value": {
                            "__ctor": "MagicMaskStrokes",
                            "PosStrokes": {"1": {"1": 0.3, "2": 0.4}},
                            "NegStrokes": {"1": {"1": 0.9, "2": 0.9}},
                        },
                    }
                },
            },
        }
    }
    pasted = fusion_paste_settings(table)
    assert pasted["success"] is True, pasted
    mm = next(tool["name"] for tool in pasted["created_tools"] if tool["tool_type"] == "MagicMask")
    assert fusion_connect_nodes(nodes["merge"], "Output", mm, "Input")["success"] is True
    done = fusion_press_button(mm, "TrackForward", at_time=0, confirm=True, wait=True, timeout_s=180)
    assert done["success"] is True and done["job"]["state"] == "finished", done
    for frame in (0, 10, 20):
        response = fusion_render_preview_frame(mm, frame=frame)
        assert response["success"] is True, response
        coverage = response["stats"]["channels"]["alpha"]["mean"]
        assert math.isclose(coverage, SQUARE_AREA, rel_tol=0.15), (frame, coverage)
