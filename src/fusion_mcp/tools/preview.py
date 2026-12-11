"""Render one frame of any node to PNG and measure it: the render-verification primitive.

Uses the canonical Saver transaction confirmed in Phase 0: add a temporary
Saver while the comp is locked, render one frame with ``Wait``, delete the
Saver. A Mask output is rendered through a temporary opaque white Background
whose EffectMask is the mask, so the PNG's alpha equals the mask.
"""

from __future__ import annotations

import glob
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from fusion_mcp.dialogs import check_dialogs
from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, safe_call
from fusion_mcp.png import channel_stats
from fusion_mcp.safety import add_tool_detached, composition_edit_scope, quiet_render
from fusion_mcp.tools.connections import _find_output, _output_not_found
from fusion_mcp.tools.editing import _active_comp, _find_tool, _node_not_found, _tool_name

PREVIEW_DIR = Path(tempfile.gettempdir()) / "fusion_mcp_previews"
# Off-screen FlowView position for the temporary tools. Not -32768, Fusion's auto-place
# value: with a tool active, an auto-placed Background is merged into the active tool
# through a new Merge (live 21.2), which once rewired a user's BitmapMask input. The
# tools are also added with no active tool (add_tool_detached).
RIG_POS = (-30000.0, -30000.0)


def _connect_or_raise(input_link: Any, output_link: Any, what: str) -> None:
    if input_link.ConnectTo(output_link) is False or input_link.GetConnectedOutput() is None:
        raise RuntimeError(f"Fusion refused the temporary {what} connection.")


def _preview_output(tool: Any, output_name: str | None) -> tuple[str | None, Any | None, dict[str, Any]]:
    if output_name:
        return _find_output(tool, output_name)
    for candidate in ("Output", "Mask"):
        found = _find_output(tool, candidate)
        if found[1] is not None:
            return found
    return None, None, {}


def _restore_time(comp: Any, before: dict[str, Any]) -> None:
    keys = ("COMPN_RenderStart", "COMPN_RenderEnd")
    saved = {key: before[key] for key in keys if isinstance(before.get(key), (int, float))}
    if saved and any(attrs_for(comp).get(key) != value for key, value in saved.items()):
        safe_call(comp, "SetAttrs", saved)
    current = before.get("COMPN_CurrentTime")
    if isinstance(current, (int, float)) and attrs_for(comp).get("COMPN_CurrentTime") != current:
        try:
            comp.CurrentTime = current
        except Exception:  # noqa: BLE001 - Fusion bridge can raise opaque errors
            safe_call(comp, "SetAttrs", {"COMPN_CurrentTime": current})


def fusion_render_preview_frame(
    node_name: str,
    frame: float | None = None,
    output_name: str | None = None,
    output_dir: str | None = None,
    measure: bool = True,
) -> dict[str, Any]:
    operation = "fusion_render_preview_frame"
    dialog_error, dialog_warnings = check_dialogs(operation)
    if dialog_error:
        return dialog_error
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    output_id, output_link, output_attrs = _preview_output(tool, output_name)
    if not output_link:
        return _output_not_found(operation, node_name, output_name or "Output", tool)
    data_type = output_attrs.get("OUTS_DataType")
    if data_type not in {"Image", "Mask"}:
        return failure(
            operation=operation,
            error_code="OUTPUT_NOT_RENDERABLE",
            error_message=f"{node_name}.{output_id} is a {data_type!r} output.",
            likely_cause="Only Image and Mask outputs can be rendered to a picture.",
            suggested_fix="Pick an Image or Mask output (see fusion_get_node).",
        )
    at = float(frame) if frame is not None else float(safe_call(comp, "GetAttrs", "COMPN_CurrentTime") or 0)

    out_dir = Path(output_dir).expanduser() if output_dir else PREVIEW_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", f"{_tool_name(tool) or node_name}_{int(time.time() * 1000)}")
    clip = out_dir / f"{stem}_.png"
    temp_tools: list[Any] = []
    warnings: list[str] = list(dialog_warnings)
    try:
        with composition_edit_scope(comp, f"Preview {node_name}"):
            source = output_link
            if data_type == "Mask":
                rig = add_tool_detached(comp, "Background", RIG_POS[0], RIG_POS[1])
                temp_tools.append(rig)
                for channel in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha"):
                    rig.SetInput(channel, 1.0)
                _connect_or_raise(rig.EffectMask, output_link, "mask rig")
                source = rig.Output
                warnings.append("Mask output rendered as alpha of an opaque white Background (alpha == mask).")
            saver = add_tool_detached(comp, "Saver", RIG_POS[0], RIG_POS[1] + 1)
            temp_tools.append(saver)
            saver.SetInput("Clip", str(clip))
            saver.SetInput("OutputFormat", "PNGFormat")
            _connect_or_raise(saver.Input, source, "Saver")
        # comp.Render(Start, End) leaves the comp's render range and current time at the
        # rendered frame (live 21.2); put them back so a preview changes nothing.
        before = attrs_for(comp)
        try:
            rendered = quiet_render(comp, {"Start": at, "End": at, "Tool": saver, "Wait": True, "HiQ": True, "Force": True})
        finally:
            _restore_time(comp, before)
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        rendered = False
        warnings.append(f"{type(exc).__name__}: {exc}")
        if temp_tools:
            with composition_edit_scope(comp, f"Remove preview tools for {node_name}"):
                for temp in reversed(temp_tools):
                    safe_call(temp, "Delete")
            temp_tools = []
        return failure(
            operation=operation,
            error_code="PREVIEW_RIG_FAILED",
            error_message=f"Could not build the preview render for {node_name}: {exc}",
            likely_cause="Fusion refused a temporary connection, so the frame would not show this node.",
            suggested_fix="Check the node's output in a viewer; report the node type if it keeps failing.",
        ) | {"warnings": warnings}
    finally:
        if temp_tools:
            with composition_edit_scope(comp, f"Remove preview tools for {node_name}"):
                for temp in reversed(temp_tools):
                    safe_call(temp, "Delete")

    files = sorted(glob.glob(str(out_dir / f"{stem}_*.png")))
    if not files:
        return failure(
            operation=operation,
            error_code="PREVIEW_RENDER_FAILED",
            error_message=f"No PNG was written for {node_name} at frame {at:g}.",
            likely_cause="The node has no valid image at that frame, or Fusion's render failed.",
            suggested_fix="Check the node renders in the viewer at that frame; see Fusion's console.",
        ) | {"fusion_render_returned": rendered, "warnings": warnings}
    path = Path(files[-1])
    response: dict[str, Any] = {
        "success": True,
        "operation": operation,
        "node_name": _tool_name(tool) or node_name,
        "tool_type": attrs_for(tool).get("TOOLS_RegID"),
        "output": output_id,
        "output_data_type": data_type,
        "frame": at,
        "path": str(path),
        "warnings": warnings,
        "errors": [],
        "summary": f"Rendered {node_name} frame {at:g} to {path.name}.",
    }
    if measure:
        try:
            response["stats"] = channel_stats(path)
        except Exception as exc:  # noqa: BLE001 - unusual PNG layouts
            response["warnings"].append(f"Could not measure the PNG: {type(exc).__name__}: {exc}")
    return response
