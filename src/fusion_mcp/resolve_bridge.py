"""DaVinci Resolve bridge: connection, timeline-item lookup, and the Fusion target.

Resolve Studio exposes its scripting server through the same ``fusionscript`` module as
Fusion Studio, so ``scriptapp("Resolve")`` needs no extra library (live, Resolve Studio
21.2.1 with Fusion Studio 21.2's ``fusionscript.pyd``).

The Fusion target decides which comp the ``fusion_*`` tools act on:

- default: standalone Fusion Studio's current comp. When Fusion Studio is closed,
  ``scriptapp("Fusion")`` reaches Resolve's built-in Fusion instead (live 21.2.1), so
  ``connect_to_fusion`` refuses that rather than edit Resolve without being asked.
- after ``resolve_target_fusion_page_comp``: one named comp on one Resolve timeline item,
  looked up again on every call (handles are not kept between calls).
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fusion_mcp.fusion_connection import import_fusionscript, plain_value, safe_call

RESOLVE_APP_NAME = "Resolve"
DEFAULT_RESOLVE_PATHS = (
    Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"),
    Path("/Applications/DaVinci Resolve/DaVinci Resolve.app"),
    Path("/opt/resolve/bin/resolve"),
)
TRACK_TYPES = ("video",)


class FusionTargetError(RuntimeError):
    """The requested Fusion target is unavailable; carries a result-shaped failure."""

    def __init__(self, error_code: str, error_message: str, likely_cause: str, suggested_fix: str) -> None:
        super().__init__(error_message)
        self.error_code = error_code
        self.error_message = error_message
        self.likely_cause = likely_cause
        self.suggested_fix = suggested_fix

    def as_failure(self, operation: str) -> dict[str, Any]:
        from fusion_mcp.errors import failure

        return failure(
            operation=operation,
            error_code=self.error_code,
            error_message=self.error_message,
            likely_cause=self.likely_cause,
            suggested_fix=self.suggested_fix,
        ) | {"fusion_target": target_summary()}


@dataclass(frozen=True, slots=True)
class ResolveTarget:
    project_name: str
    timeline_name: str
    item_id: str
    item_name: str
    comp_name: str


_TARGET: ResolveTarget | None = None


def resolve_installed() -> bool:
    """True when Resolve looks installed, or FUSION_MCP_ENABLE_RESOLVE=1 forces the bridge on."""

    flag = os.environ.get("FUSION_MCP_ENABLE_RESOLVE")
    if flag is not None:
        return flag.strip() not in {"", "0", "false", "False"}
    return any(path.exists() for path in DEFAULT_RESOLVE_PATHS)


def connect_to_resolve() -> Any | None:
    return import_fusionscript().scriptapp(RESOLVE_APP_NAME)


def app_kind(fusion: Any) -> str | None:
    """'Fusion' for Fusion Studio, 'Resolve' for Resolve's built-in Fusion, else None."""

    version = safe_call(fusion, "GetVersion")
    if isinstance(version, dict) and isinstance(version.get("App"), str):
        return version["App"]
    return None


# --------------------------------------------------------------------------- target state


def get_target() -> ResolveTarget | None:
    return _TARGET


def set_target(target: ResolveTarget | None) -> None:
    global _TARGET
    _TARGET = target


def target_summary() -> dict[str, Any]:
    if _TARGET is None:
        return {"kind": "fusion_studio"}
    return {"kind": "resolve"} | asdict(_TARGET)


# --------------------------------------------------------------------------- lookups


def current_project(resolve: Any) -> Any | None:
    manager = safe_call(resolve, "GetProjectManager")
    return safe_call(manager, "GetCurrentProject") if manager else None


def find_timeline(project: Any, timeline_name: str | None) -> Any | None:
    if not timeline_name:
        return safe_call(project, "GetCurrentTimeline")
    count = safe_call(project, "GetTimelineCount") or 0
    for index in range(1, int(count) + 1):
        timeline = safe_call(project, "GetTimelineByIndex", index)
        if timeline is not None and safe_call(timeline, "GetName") == timeline_name:
            return timeline
    return None


def timeline_items(timeline: Any) -> list[tuple[str, int, Any]]:
    """(track type, track index, item) for every video item on the timeline."""

    found: list[tuple[str, int, Any]] = []
    for track_type in TRACK_TYPES:
        count = safe_call(timeline, "GetTrackCount", track_type) or 0
        for index in range(1, int(count) + 1):
            for item in safe_call(timeline, "GetItemListInTrack", track_type, index) or []:
                if item is not None:
                    found.append((track_type, index, item))
    return found


def find_item(timeline: Any, item_id: str) -> tuple[Any | None, int | None]:
    for _, track, item in timeline_items(timeline):
        if safe_call(item, "GetUniqueId") == item_id:
            return item, track
    return None, None


def comp_names(item: Any) -> list[str]:
    names = safe_call(item, "GetFusionCompNameList") or []
    if isinstance(names, dict):
        names = [names[key] for key in sorted(names)]
    return [str(name) for name in names]


def comp_index(item: Any, comp_name: str) -> int | None:
    names = comp_names(item)
    return names.index(comp_name) + 1 if comp_name in names else None


def comp_tool_names(comp: Any) -> list[str]:
    tools = safe_call(comp, "GetToolList", False) or {}
    return sorted(str(safe_call(tool, "GetAttrs", "TOOLS_Name") or "") for tool in tools.values())


def item_summary(item: Any, track: int | None = None) -> dict[str, Any]:
    names = comp_names(item)
    return {
        "item_id": safe_call(item, "GetUniqueId"),
        "name": safe_call(item, "GetName"),
        "track": track,
        "start": plain_value(safe_call(item, "GetStart")),
        "end": plain_value(safe_call(item, "GetEnd")),
        "duration": plain_value(safe_call(item, "GetDuration")),
        "fusion_comps": names,
    }


def resolve_target_comp() -> Any:
    """The targeted Resolve comp, looked up again. Raises FusionTargetError."""

    target = _TARGET
    assert target is not None
    resolve = connect_to_resolve()
    if not resolve:
        raise FusionTargetError(
            "RESOLVE_NOT_RUNNING",
            "The Fusion target is a Resolve comp, but Resolve is not reachable.",
            "Resolve was closed after resolve_target_fusion_page_comp.",
            "Start Resolve, or call resolve_target_fusion_page_comp(clear=true) to go back to Fusion Studio.",
        )
    project = current_project(resolve)
    if project is None or safe_call(project, "GetName") != target.project_name:
        raise FusionTargetError(
            "RESOLVE_TARGET_STALE",
            f"The Fusion target is in project {target.project_name!r}, which is not open in Resolve.",
            "Another project was opened in Resolve.",
            "Reopen that project, or set a new target with resolve_target_fusion_page_comp.",
        )
    timeline = find_timeline(project, target.timeline_name)
    item = find_item(timeline, target.item_id)[0] if timeline is not None else None
    comp = safe_call(item, "GetFusionCompByName", target.comp_name) if item is not None else None
    if comp is None:
        raise FusionTargetError(
            "RESOLVE_TARGET_STALE",
            f"Comp {target.comp_name!r} on item {target.item_name!r} ({target.timeline_name}) no longer exists.",
            "The item, its timeline or the comp was deleted or renamed in Resolve.",
            "Set a new target with resolve_target_fusion_page_comp.",
        )
    return comp


class ResolveCompFusion:
    """Resolve's Fusion object with GetCurrentComp pinned to the targeted comp.

    NewComp and LoadComp return None: on a Resolve target they would open comps the
    target does not track (fusion_new_comp / fusion_open_comp refuse first)."""

    def __init__(self, fusion: Any, comp: Any) -> None:
        self._fusion = fusion
        self._comp = comp

    def GetCurrentComp(self) -> Any:  # noqa: N802 - Fusion API name
        return self._comp

    def NewComp(self, *args: Any) -> None:  # noqa: N802
        return None

    def LoadComp(self, *args: Any) -> None:  # noqa: N802
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._fusion, name)


def connect_target_fusion(fusionscript: Any, app_name: str) -> Any | None:
    """What connect_to_fusion returns: Fusion Studio, or the pinned Resolve comp."""

    if _TARGET is not None:
        comp = resolve_target_comp()
        resolve = connect_to_resolve()
        return ResolveCompFusion(safe_call(resolve, "Fusion"), comp)
    fusion = fusionscript.scriptapp(app_name)
    if fusion and app_kind(fusion) == RESOLVE_APP_NAME and app_name != RESOLVE_APP_NAME:
        raise FusionTargetError(
            "CONNECTED_TO_RESOLVE",
            "Fusion Studio is not running; the only Fusion scripting app found is DaVinci Resolve.",
            "Fusion Studio is closed while Resolve is open, and fusion_* tools never edit Resolve unasked.",
            "Start Fusion Studio, or target a Resolve comp with resolve_target_fusion_page_comp.",
        )
    return fusion
