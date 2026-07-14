"""Connection and inspection helpers for standalone Fusion Studio."""

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .errors import failure

DEFAULT_FUSION_LIBRARY_PATHS = [
    Path("/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries"),
    Path("/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries"),
    Path("/Applications/Blackmagic Fusion/Fusion.app/Contents/Libraries"),
]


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
        if (path / "fusionscript.so").exists():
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
    fusionscript = import_fusionscript()
    return fusionscript.scriptapp(os.environ.get("FUSION_APP_NAME", "Fusion"))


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


def attrs_for(obj: Any) -> dict[str, Any]:
    attrs = safe_call(obj, "GetAttrs")
    if isinstance(attrs, dict):
        return {str(k): plain_value(v) for k, v in attrs.items()}
    return {}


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


def list_nodes(comp: Any, *, selected_only: bool = False, tool_type: str | None = None) -> list[dict[str, Any]]:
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
        attrs = attrs_for(tool)
        nodes.append(
            {
                "internal_id": str(key),
                "name": attrs.get("TOOLS_Name") or str(key),
                "tool_type": attrs.get("TOOLS_RegID") or attrs.get("TOOLST_Registration") or attrs.get("REGS_ID"),
                "selected": attrs.get("TOOLB_Selected"),
                "enabled": not bool(attrs.get("TOOLB_PassThrough")),
                "attrs": attrs,
            }
        )
    return nodes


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

    return {
        "success": True,
        "operation": operation,
        "runtime": runtime_response(runtime),
        "composition": composition_summary(comp),
        "nodes": list_nodes(comp),
        "warnings": [],
        "errors": [],
        "summary": "Connected to Fusion and inspected the active composition.",
    }
