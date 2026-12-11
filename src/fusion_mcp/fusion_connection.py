"""Connection and inspection helpers for standalone Fusion Studio."""

from __future__ import annotations

import builtins
from collections import OrderedDict
import importlib
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from collections.abc import Iterable
from typing import Any

from .errors import failure

# Fusion's Python bridge rebuilds ordered Lua tables by evaluating code that names
# ``OrderedDict`` in the caller's namespace. Without this, ``tool.SaveSettings()``
# raises "NameError: name 'OrderedDict' is not defined" inside the bridge and
# returns ``{"Tools": None}`` (live-confirmed on Fusion Studio 21.2, Windows).
if not hasattr(builtins, "OrderedDict"):
    builtins.OrderedDict = OrderedDict  # type: ignore[attr-defined]

DEFAULT_FUSION_LIBRARY_PATHS = [
    Path("/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries"),
    Path("/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries"),
    Path("/Applications/Blackmagic Fusion/Fusion.app/Contents/Libraries"),
    Path(r"C:\Program Files\Blackmagic Design\Fusion 21"),
    Path(r"C:\Program Files\Blackmagic Design\Fusion 20"),
]
FUSIONSCRIPT_MODULE_FILES = ("fusionscript.so", "fusionscript.pyd")


@dataclass(frozen=True, slots=True)
class FusionRuntime:
    app_name: str
    library_path: str | None
    python_executable: str
    python_version: str


def runtime_info() -> FusionRuntime:
    return FusionRuntime(
        app_name=os.environ.get("FUSION_APP_NAME", "Fusion"),
        library_path=find_fusion_library_path(),
        python_executable=sys.executable,
        python_version=sys.version,
    )


def runtime_response(runtime: FusionRuntime) -> dict[str, Any]:
    return asdict(runtime)


def find_fusion_library_path() -> str | None:
    configured = os.environ.get("FUSION_SCRIPT_LIB")
    if configured and Path(configured).exists():
        return configured
    for path in DEFAULT_FUSION_LIBRARY_PATHS:
        if any((path / name).exists() for name in FUSIONSCRIPT_MODULE_FILES):
            return str(path)
    return None


def ensure_fusion_library_path() -> str | None:
    path = find_fusion_library_path()
    if path and path not in sys.path:
        sys.path.insert(0, path)
    return path


def import_fusionscript() -> Any:
    ensure_fusion_library_path()
    return importlib.import_module("fusionscript")


def connect_to_fusion() -> Any | None:
    """Fusion Studio, or the Resolve comp chosen with resolve_target_fusion_page_comp.

    Raises resolve_bridge.FusionTargetError when only Resolve answers as "Fusion" or the
    Resolve target is gone, so no fusion_* tool edits Resolve unasked."""

    from fusion_mcp.resolve_bridge import connect_target_fusion

    fusionscript = import_fusionscript()
    return connect_target_fusion(fusionscript, os.environ.get("FUSION_APP_NAME", "Fusion"))


def _target_failure(operation: str, exc: Exception) -> dict[str, Any] | None:
    """A result for a Fusion-target refusal (connected to Resolve, stale Resolve target)."""

    from fusion_mcp.resolve_bridge import FusionTargetError

    return exc.as_failure(operation) if isinstance(exc, FusionTargetError) else None


def get_current_comp(fusion: Any) -> Any | None:
    if not fusion:
        return None
    method = getattr(fusion, "GetCurrentComp", None)
    if not callable(method):
        return None
    return method()


def safe_call(obj: Any, method_name: str, *args: Any) -> Any:
    method = getattr(obj, method_name, None)
    if not callable(method):
        return None
    return method(*args)


def safe_getattr(obj: Any, attr_name: str) -> Any:
    try:
        return getattr(obj, attr_name, None)
    except Exception:  # noqa: BLE001 - Fusion bridge objects can raise from attribute access
        return None


def plain_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(k): plain_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_value(v) for v in value]
    return repr(value)


def attrs_for(obj: Any, attr_name: str | None = None) -> dict[str, Any]:
    if attr_name:
        value = safe_call(obj, "GetAttrs", attr_name)
        return {attr_name: plain_value(value)} if value is not None else {}
    attrs = safe_call(obj, "GetAttrs")
    if isinstance(attrs, dict):
        return {str(k): plain_value(v) for k, v in attrs.items()}
    return {}


def compact_attrs(attrs: dict[str, Any], prefixes: tuple[str, ...]) -> dict[str, Any]:
    return {key: value for key, value in attrs.items() if key.startswith(prefixes)}


def composition_summary(comp: Any) -> dict[str, Any]:
    attrs = attrs_for(comp)
    return {
        "name": attrs.get("COMPS_Name") or attrs.get("COMP_Name"),
        "path": attrs.get("COMPS_FileName") or attrs.get("COMP_FileName"),
        "render_start": attrs.get("COMPN_RenderStart"),
        "render_end": attrs.get("COMPN_RenderEnd"),
        "global_start": attrs.get("COMPN_GlobalStart"),
        "global_end": attrs.get("COMPN_GlobalEnd"),
        "current_time": plain_value(getattr(comp, "CurrentTime", None)),
        "width": attrs.get("COMPN_RenderWidth") or attrs.get("COMPN_Width"),
        "height": attrs.get("COMPN_RenderHeight") or attrs.get("COMPN_Height"),
        "frame_rate": attrs.get("COMPN_FrameRate"),
        "attrs": attrs,
    }


def current_time_for(comp: Any) -> Any:
    attrs = attrs_for(comp)
    return attrs.get("COMPN_CurrentTime") or plain_value(safe_getattr(comp, "CurrentTime"))


def flow_view_for(comp: Any) -> Any | None:
    current_frame = safe_getattr(comp, "CurrentFrame")
    return safe_getattr(current_frame, "FlowView") if current_frame else None


def flow_position_for(comp: Any, tool: Any) -> dict[str, Any] | None:
    flow = flow_view_for(comp)
    if not flow:
        return None

    raw_pos = safe_call(flow, "GetPosTable", tool)
    if raw_pos is None:
        raw_pos = safe_call(flow, "GetPos", tool)
    if raw_pos is None:
        return None

    if isinstance(raw_pos, dict):
        values = list(raw_pos.values())
        if len(values) >= 2:
            return {"x": plain_value(values[0]), "y": plain_value(values[1]), "raw": plain_value(raw_pos)}
        return {"raw": plain_value(raw_pos)}
    if isinstance(raw_pos, (list, tuple)) and len(raw_pos) >= 2:
        return {"x": plain_value(raw_pos[0]), "y": plain_value(raw_pos[1]), "raw": plain_value(raw_pos)}
    return {"raw": plain_value(raw_pos)}


def iter_link_items(raw_links: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(raw_links, dict):
        for key, value in raw_links.items():
            yield str(key), value
    elif isinstance(raw_links, (list, tuple)):
        for index, value in enumerate(raw_links):
            yield str(index), value


def link_tool_summary(link: Any) -> dict[str, Any] | None:
    tool = safe_call(link, "GetTool")
    if not tool:
        return None
    attrs = attrs_for(tool)
    return {
        "name": attrs.get("TOOLS_Name"),
        "tool_type": attrs.get("TOOLS_RegID") or attrs.get("TOOLST_Registration") or attrs.get("REGS_ID"),
    }


def output_link_summary(output: Any) -> dict[str, Any] | None:
    if not output:
        return None
    attrs = attrs_for(output)
    return {
        "id": attrs.get("OUTS_ID"),
        "name": attrs.get("OUTS_Name"),
        "data_type": attrs.get("OUTS_DataType"),
        "tool": link_tool_summary(output),
    }


def input_link_summary(input_link: Any) -> dict[str, Any] | None:
    if not input_link:
        return None
    attrs = attrs_for(input_link)
    return {
        "id": attrs.get("INPS_ID"),
        "name": attrs.get("INPS_Name"),
        "data_type": attrs.get("INPS_DataType"),
        "tool": link_tool_summary(input_link),
    }


def input_expression(tool: Any, input_id: str | None, input_link: Any = None) -> str | None:
    """The input's expression text, or None when it has none."""

    link = input_link if input_link is not None else (safe_getattr(tool, input_id) if input_id else None)
    if link is None:
        return None
    try:
        expression = safe_call(link, "GetExpression")
    except Exception:  # noqa: BLE001 - Fusion bridge objects can raise
        return None
    return expression if isinstance(expression, str) and expression else None


def input_value_for(tool: Any, input_id: str | None, current_time: Any, input_link: Any = None) -> Any:
    """Read an input's value at ``current_time``.

    Inputs driven by an expression are not evaluated: live 21.2, after a comp edit,
    reading a mask Center whose expression follows a Tracker's UnsteadyPosition
    froze Fusion. Callers report the expression text (``input_expression``) instead.
    """

    if not input_id:
        return None
    if input_expression(tool, input_id, input_link):
        return None
    value = safe_call(tool, "GetInput", input_id, current_time)
    if value is None:
        value = safe_call(tool, "GetInput", input_id)
    return plain_value(value)


def inspect_input(tool: Any, key: str, input_link: Any, current_time: Any) -> dict[str, Any]:
    attrs = attrs_for(input_link)
    input_id = attrs.get("INPS_ID") or key
    data_type = attrs.get("INPS_DataType")
    connected_output = safe_call(input_link, "GetConnectedOutput")
    expression = None if data_type == "Image" else input_expression(tool, str(input_id), input_link)
    value = None if data_type == "Image" or expression else input_value_for(tool, str(input_id), current_time, input_link)

    entry = {
        "key": key,
        "id": input_id,
        "name": attrs.get("INPS_Name") or input_id,
        "data_type": data_type,
        "value": value,
        "connected_output": output_link_summary(connected_output),
        "attrs": compact_attrs(attrs, ("INP",)),
    }
    if expression:
        entry["expression"] = expression  # value not evaluated (see input_value_for)
    return entry


def node_count(comp: Any) -> int:
    """Number of tools in the comp, without reading any input."""

    raw_tools = safe_call(comp, "GetToolList", False)
    return len(raw_tools) if isinstance(raw_tools, dict) else 0


def inspect_output(key: str, output_link: Any) -> dict[str, Any]:
    attrs = attrs_for(output_link)
    connected_inputs = [
        input_link_summary(input_link)
        for _, input_link in iter_link_items(safe_call(output_link, "GetConnectedInputs"))
    ]
    return {
        "key": key,
        "id": attrs.get("OUTS_ID") or key,
        "name": attrs.get("OUTS_Name") or attrs.get("OUTS_ID") or key,
        "data_type": attrs.get("OUTS_DataType"),
        "connected_inputs": [item for item in connected_inputs if item],
        "attrs": compact_attrs(attrs, ("OUT",)),
    }


def list_inputs(tool: Any, current_time: Any) -> list[dict[str, Any]]:
    raw_inputs = safe_call(tool, "GetInputList")
    return [
        inspect_input(tool, key, input_link, current_time)
        for key, input_link in iter_link_items(raw_inputs)
    ]


def list_outputs(tool: Any) -> list[dict[str, Any]]:
    raw_outputs = safe_call(tool, "GetOutputList")
    return [inspect_output(key, output_link) for key, output_link in iter_link_items(raw_outputs)]


def key_settings_for(inputs: list[dict[str, Any]], *, limit: int = 24) -> list[dict[str, Any]]:
    settings: list[dict[str, Any]] = []
    for input_item in inputs:
        data_type = input_item.get("data_type")
        if data_type == "Image":
            continue
        settings.append(
            {
                "id": input_item.get("id"),
                "name": input_item.get("name"),
                "data_type": data_type,
                "value": input_item.get("value"),
                "connected": input_item.get("connected_output") is not None,
            }
        )
        if len(settings) >= limit:
            break
    return settings


def inspect_node(comp: Any, internal_id: str, tool: Any) -> dict[str, Any]:
    attrs = attrs_for(tool)
    current_time = current_time_for(comp)
    inputs = list_inputs(tool, current_time)
    outputs = list_outputs(tool)
    tool_type = attrs.get("TOOLS_RegID") or attrs.get("TOOLST_Registration") or attrs.get("REGS_ID")
    name = attrs.get("TOOLS_Name") or internal_id
    selected = bool(attrs.get("TOOLB_Selected"))

    return {
        "internal_id": internal_id,
        "name": name,
        "tool_type": tool_type,
        "flow_position": flow_position_for(comp, tool),
        "selected": selected,
        "enabled": not bool(attrs.get("TOOLB_PassThrough")),
        "locked": bool(attrs.get("TOOLB_Locked")),
        "inputs": inputs,
        "outputs": outputs,
        "key_settings": key_settings_for(inputs),
        "attrs": compact_attrs(attrs, ("TOOL", "REGS_")),
    }


def list_nodes(
    comp: Any, *, selected_only: bool = False, tool_type: str | None = None
) -> list[dict[str, Any]]:
    args: tuple[Any, ...]
    if tool_type:
        args = (selected_only, tool_type)
    else:
        args = (selected_only,)
    raw_tools = safe_call(comp, "GetToolList", *args)
    if not isinstance(raw_tools, dict):
        return []

    nodes: list[dict[str, Any]] = []
    for key, tool in raw_tools.items():
        nodes.append(inspect_node(comp, str(key), tool))
    return nodes


def find_node(comp: Any, node_name: str) -> dict[str, Any] | None:
    for node in list_nodes(comp):
        if node.get("name") == node_name or node.get("internal_id") == node_name:
            return node
    return None


def agent_comp_summary(comp_summary: dict[str, Any], nodes: list[dict[str, Any]]) -> dict[str, Any]:
    type_counts: dict[str, int] = {}
    selected: list[str] = []
    terminal_nodes: list[str] = []
    for node in nodes:
        tool_type = str(node.get("tool_type") or "unknown")
        type_counts[tool_type] = type_counts.get(tool_type, 0) + 1
        if node.get("selected"):
            selected.append(str(node.get("name")))
        if not any(output.get("connected_inputs") for output in node.get("outputs", [])):
            terminal_nodes.append(str(node.get("name")))

    return {
        "composition_name": comp_summary.get("name"),
        "frame_range": {
            "global_start": comp_summary.get("global_start"),
            "global_end": comp_summary.get("global_end"),
            "render_start": comp_summary.get("render_start"),
            "render_end": comp_summary.get("render_end"),
            "current_time": comp_summary.get("current_time"),
        },
        "node_count": len(nodes),
        "selected_nodes": selected,
        "tool_type_counts": type_counts,
        "terminal_nodes": terminal_nodes,
        "plain_english": (
            f"Composition {comp_summary.get('name') or '<unnamed>'} has {len(nodes)} node(s); "
            f"{len(selected)} selected."
        ),
    }


def inspect_current_composition() -> dict[str, Any]:
    operation = "inspect_current_composition"
    try:
        runtime = runtime_info()
        fusion = connect_to_fusion()
    except ModuleNotFoundError as exc:
        return failure(
            operation=operation,
            error_code="FUSION_SCRIPT_MODULE_NOT_FOUND",
            error_message=str(exc),
            likely_cause="Python cannot find Fusion's fusionscript module.",
            suggested_fix="Set FUSION_SCRIPT_LIB or PYTHONPATH to Fusion.app/Contents/Libraries.",
        )
    except Exception as exc:  # noqa: BLE001 - scripting bridge can raise non-standard errors
        target_failure = _target_failure(operation, exc)
        if target_failure:
            return target_failure
        return failure(
            operation=operation,
            error_code="FUSION_SCRIPT_IMPORT_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion's scripting module failed to load in this Python runtime.",
            suggested_fix="Try Fusion's bundled fuscript interpreter or another Python version.",
        )

    if not fusion:
        return failure(
            operation=operation,
            error_code="FUSION_NOT_RUNNING",
            error_message="Could not connect to a running standalone Fusion instance.",
            likely_cause="Fusion Studio is closed, not fully launched, or scripting is unavailable.",
            suggested_fix="Open standalone Fusion Studio, create/open a disposable comp, then run the test again.",
        ) | {"runtime": runtime_response(runtime)}

    comp = get_current_comp(fusion)
    if not comp:
        return failure(
            operation=operation,
            error_code="NO_ACTIVE_COMPOSITION",
            error_message="Connected to Fusion, but no active composition was returned.",
            likely_cause="No composition is open or active.",
            suggested_fix="Create or open a disposable composition in standalone Fusion Studio.",
        ) | {"runtime": runtime_response(runtime)}

    comp_summary = composition_summary(comp)
    nodes = list_nodes(comp)
    selected_nodes = list_nodes(comp, selected_only=True)

    return {
        "success": True,
        "operation": operation,
        "runtime": runtime_response(runtime),
        "composition": comp_summary,
        "nodes": nodes,
        "selected_nodes": selected_nodes,
        "agent_summary": agent_comp_summary(comp_summary, nodes),
        "warnings": [],
        "errors": [],
        "summary": "Connected to Fusion and inspected the active composition.",
    }
