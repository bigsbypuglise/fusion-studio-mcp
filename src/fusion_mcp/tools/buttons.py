"""Press tool buttons (Track Forward, Add Point Tracker, ...) through an allow-list.

Live-confirmed on Fusion Studio 21.2 (see FUSION_API_NOTES.md, Phase 0):

- A button press is ``tool.SetInput(button_id, 1, time)``. Without the time
  argument the tracking range starts at -2000000000 and Fusion's render queue
  wedges until restart.
- Tracking only processes frames when the tool is viewed:
  ``comp.SetActiveTool(tool)`` then ``comp.CurrentFrame.ViewOn(tool, 1)``.
- Tracking runs asynchronously as a render; ``COMPB_Rendering`` goes False when done.
- Some presses open a modal dialog that blocks every scripting call
  (Planar Tracker with TrackerType Hybrid, Camera Tracker Solve with no tracks).
  The press therefore runs on a worker thread with a short timeout, and the
  modal-window check runs before any later bridge call.

Long-running presses become jobs: ``fusion_get_job_status`` polls them and
``fusion_cancel_job`` presses StopTracking (or aborts the render).
"""

from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from fusion_mcp.camera_solve import MIN_SOLVE_TRACKS, tool_entry, usable_tracks
from fusion_mcp.dialogs import (
    blocked_by_dialog_failure,
    check_dialogs,
    dialog_contents,
    fusion_modal_state,
    is_progress,
    is_informational,
)
from fusion_mcp.errors import failure
from fusion_mcp.safety import quiet_call
from fusion_mcp.fusion_connection import attrs_for, iter_link_items, safe_call
from fusion_mcp.tools.editing import (
    _active_comp,
    _find_input,
    _find_tool,
    _inputs_for,
    _node_not_found,
    _tool_name,
)

TRACK = "track"  # long-running render; needs confirm=true; becomes a job
QUICK = "quick"  # immediate, non-destructive
DESTRUCTIVE = "destructive"  # removes data; needs confirm=true
STOP = "stop"

_TRACK_POINT = ("TrackForward", "TrackReverse", "TrackBidirectional", "TrackForwardFromCurrentTime", "TrackReverseFromCurrentTime")

# button id -> (kind, verified-live-on-21.2)
BUTTON_ALLOW_LIST: dict[str, dict[str, tuple[str, bool]]] = {
    "Tracker": {
        **{button: (TRACK, button in {"TrackForward", "TrackReverse"}) for button in _TRACK_POINT},
        "StopTracking": (STOP, False),
        "AddPointTracker": (QUICK, True),
        "AddIntelliTrack": (QUICK, False),
        "SetCustomTimeToNow": (QUICK, False),
        "GoToCustomTime": (QUICK, False),
        "TrimToStart": (DESTRUCTIVE, False),
        "TrimToEnd": (DESTRUCTIVE, False),
        "Delete": (DESTRUCTIVE, False),
    },
    "Dimension.PlanarTracker": {
        "TrackToEnd": (TRACK, True),
        "TrackToStart": (TRACK, False),
        "TrackBidirectional": (TRACK, False),
        "TrackToNext": (TRACK, False),
        "TrackToPrevious": (TRACK, False),
        "StopTracking": (STOP, False),
        "SetReferenceTimeToNow": (QUICK, False),
        "GoToReferenceTime": (QUICK, False),
        "SetSteadyTimeToNow": (QUICK, False),
        "GoToSteadyTime": (QUICK, False),
        # CreatePlanarTransform is left out: pressed from a script on 21.2 it returns True
        # and creates nothing. fusion_planar_tracker_create_planar_transform builds one.
        "CreateCornerPin": (QUICK, False),
        "RemoveCornerPin": (DESTRUCTIVE, False),
        "TrimToStart": (DESTRUCTIVE, False),
        "TrimToEnd": (DESTRUCTIVE, False),
        "Delete": (DESTRUCTIVE, False),
    },
    "MagicMask": {
        # All five verified live on 21.2 (forward/reverse IoU >= 0.999; from-current steps one frame).
        **{button: (TRACK, True) for button in _TRACK_POINT},
        "StopTracking": (STOP, False),
        "GoToStart": (QUICK, False),
        "GoToRefTime": (QUICK, False),
        "GoToEnd": (QUICK, False),
        "DeleteStrokes": (DESTRUCTIVE, False),
        "ClearCurrent": (DESTRUCTIVE, False),
        "ClearRange": (DESTRUCTIVE, False),
        "ClearAll": (DESTRUCTIVE, False),
        "CacheClear": (DESTRUCTIVE, False),
    },
    # Surface Tracker track buttons track only when the tool is viewed, its mesh is built and
    # ProcessStage is Track (_preflight checks); fusion_surface_tracker_track prepares all three.
    "SurfaceTracker": {
        "TrackForward": (TRACK, True),
        "TrackReverse": (TRACK, True),
        "TrackBidirectional": (TRACK, False),
        "TrackForwardFromCurrentTime": (TRACK, False),
        "TrackReverseFromCurrentTime": (TRACK, False),
        "StopTracking": (STOP, False),
        "SeekToTrackStart": (QUICK, False),
        "SeekToTrackEnd": (QUICK, False),
        "RemoveTrackingDataBeforeThisFrame": (DESTRUCTIVE, False),
        "RemoveTrackingDataAtThisFrame": (DESTRUCTIVE, False),
        "RemoveTrackingDataAfterThisFrame": (DESTRUCTIVE, False),
    },
    "Dimension.CameraTracker": {
        "AutoTrack": (TRACK, True),
        "TrackSelected": (TRACK, False),
        "DoSolve": (TRACK, True),
        "RunExporter": (QUICK, True),
        "RefineSolve": (TRACK, False),
        "DeleteAllTracks": (DESTRUCTIVE, False),
        "DeleteSolve": (DESTRUCTIVE, False),
        "Reset": (DESTRUCTIVE, False),
    },
}

PRESS_TIMEOUT_S = 10.0


@dataclass
class Job:
    job_id: str
    node_name: str
    tool_type: str
    button_id: str
    started_at: float
    press_thread: threading.Thread
    comp: Any = None
    tool: Any = None
    viewer_released: bool = False
    press_result: dict[str, Any] = field(default_factory=dict)
    state: str = "running"
    finished_at: float | None = None
    console: list[str] = field(default_factory=list)
    console_start: int | None = None  # console sequence number before the press


_JOBS: dict[str, Job] = {}
_JOB_IDS = itertools.count(1)


def _console_tail(comp: Any, count: int = 6) -> list[str]:
    history = safe_call(comp, "GetConsoleHistory", 1) or {}
    if not isinstance(history, dict):
        return []
    lines = [str(entry.get("Text", "")).strip() for entry in history.values() if isinstance(entry, dict)]
    return [line for line in lines if line][-count:]


def _console_total(comp: Any) -> int | None:
    history = safe_call(comp, "GetConsoleHistory", 1)
    total = history.get("Total") if isinstance(history, dict) else None
    return int(total) if isinstance(total, (int, float)) else None


def _console_since(comp: Any, sequence: int) -> list[str]:
    """Console lines written after ``sequence`` (``GetConsoleHistory(n)`` starts at entry n)."""

    history = safe_call(comp, "GetConsoleHistory", sequence + 1) or {}
    if not isinstance(history, dict):
        return []
    entries = sorted((key, entry) for key, entry in history.items() if isinstance(key, int) and isinstance(entry, dict))
    lines = [str(entry.get("Text", "")).strip() for _, entry in entries]
    return [line for line in lines if line]


def _button_inputs(tool: Any, allow: dict[str, tuple[str, bool]]) -> list[dict[str, Any]]:
    """ButtonControl inputs, plus allow-listed ids drawn as other controls.

    The tracking transport (TrackForward, StopTracking, ...) is drawn as a
    MultiButtonControl on 21.2, not a ButtonControl.
    """

    buttons = []
    for key, input_link in iter_link_items(_inputs_for(tool)):
        attrs = attrs_for(input_link)
        input_id = str(attrs.get("INPS_ID") or key)
        if attrs.get("INPID_InputControl") == "ButtonControl" or input_id in allow:
            buttons.append({"id": input_id, "name": attrs.get("INPS_Name"), "control": attrs.get("INPID_InputControl")})
    return buttons


def fusion_list_buttons(node_name: str) -> dict[str, Any]:
    operation = "fusion_list_buttons"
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
    tool_type = attrs_for(tool).get("TOOLS_RegID")
    allow = BUTTON_ALLOW_LIST.get(str(tool_type), {})
    buttons = []
    for button in _button_inputs(tool, allow):
        kind, verified = allow.get(button["id"], (None, False))
        buttons.append(
            button
            | {
                "allowed": kind is not None,
                "kind": kind,
                "needs_confirm": kind in {TRACK, DESTRUCTIVE},
                "verified_on_21_2": verified,
            }
        )
    return {
        "success": True,
        "operation": operation,
        "node_name": _tool_name(tool) or node_name,
        "tool_type": tool_type,
        "buttons": buttons,
        "warnings": dialog_warnings + ([] if allow else [f"No buttons of {tool_type!r} are on the allow-list."]),
        "errors": [],
        "summary": f"{sum(b['allowed'] for b in buttons)} of {len(buttons)} buttons on {node_name} can be pressed.",
    }


def _preflight(tool: Any, tool_type: str, button_id: str) -> dict[str, Any] | None:
    """Refuse presses known to hang or open a modal dialog on 21.2."""

    if tool_type == "Dimension.PlanarTracker" and button_id.startswith("Track"):
        if safe_call(tool, "GetInput", "TrackerType") == "Hybrid":
            return {
                "error_code": "RISKY_TRACKER_TYPE",
                "error_message": "Planar Tracker TrackerType 'Hybrid' opened a modal dialog when tracked from a script.",
                "suggested_fix": "Set TrackerType to 'Point' first, or pass allow_risky=true and watch Fusion for a dialog.",
            }
    if tool_type == "Dimension.CameraTracker" and button_id in {"DoSolve", "RefineSolve"}:
        name = attrs_for(tool).get("TOOLS_Name") or ""
        entry = tool_entry(safe_call(tool, "SaveSettings"), name)
        min_length = int(safe_call(tool, "GetInput", "TrackFiltering.MinimumTrackLength") or 6)
        usable = usable_tracks(entry.get("TrackSet"), min_length)
        if usable < MIN_SOLVE_TRACKS:
            return {
                "error_code": "NOT_ENOUGH_TRACKS",
                "error_message": (
                    f"{name} has {usable} track(s) at least {min_length} frames long; a solve needs {MIN_SOLVE_TRACKS}+. "
                    "Solve with no tracks opened a modal dialog that froze the scripting bridge on 21.2."
                ),
                "suggested_fix": "Run AutoTrack first (fusion_camera_tracker_auto_track), or pass allow_risky=true.",
            }
    if tool_type == "SurfaceTracker" and button_id.startswith("Track"):
        stage = safe_call(tool, "GetInput", "ProcessStage")
        ranged = safe_call(tool, "GetInput", "TrackedRange")
        no_mesh = isinstance(ranged, dict) and ranged.get(1) == -1 and ranged.get(2) == -1
        if stage != 2 or no_mesh:
            return {
                "error_code": "SURFACE_TRACKER_NOT_READY",
                "error_message": (
                    "Surface Tracker track buttons track nothing unless the mesh is built and ProcessStage is Track "
                    f"(ProcessStage {stage!r}, TrackedRange {ranged!r})."
                ),
                "suggested_fix": "Use fusion_surface_tracker_track, which builds the mesh and sets the stage first.",
            }
    if tool_type == "Tracker" and button_id.startswith("Track"):
        intelli = []
        for key, input_link in iter_link_items(_inputs_for(tool)):
            input_id = str(attrs_for(input_link).get("INPS_ID") or key)
            if input_id.startswith("IntelliTrack") and input_id[len("IntelliTrack"):].isdigit():
                slot = input_id[len("IntelliTrack"):]
                if safe_call(tool, "GetInput", f"Enabled{slot}") not in (0, 0.0, False):
                    intelli.append(int(slot))
        if intelli:
            return {
                "error_code": "INTELLITRACK_SLOT_ENABLED",
                "error_message": f"IntelliTrack slot(s) {intelli} are enabled; IntelliTrack stalls when tracked from a script on 21.2.",
                "suggested_fix": "Press AddPointTracker, disable the IntelliTrack slot (Enabled<N>=0), or pass allow_risky=true.",
            }
    return None


def _press_in_thread(
    comp: Any, tool: Any, button_id: str, at_time: float, view: bool
) -> tuple[threading.Thread, dict[str, Any]]:
    result: dict[str, Any] = {}
    if view:
        # Only tracking presses view the tool. Viewing a Tracker while pressing
        # AddPointTracker left the new slot unable to track (live 21.2).
        # The comp's current time must be the press time: with CurrentTime at the end
        # of the range, TrackForward started a render that never processed a frame.
        try:
            comp.CurrentTime = at_time
        except Exception:  # noqa: BLE001 - Fusion bridge can raise opaque errors
            pass
        # Viewing must happen on the calling thread, not the worker.
        comp.SetActiveTool(tool)
        frame = getattr(comp, "CurrentFrame", None)
        if frame is not None:
            frame.ViewOn(tool, 1)
            time.sleep(0.5)  # let the view attach before the press (live-tested)

    def _work() -> None:
        started = time.time()
        try:
            result["returned"] = tool.SetInput(button_id, 1, at_time)
        except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
            result["exception"] = f"{type(exc).__name__}: {exc}"
        result["elapsed_s"] = round(time.time() - started, 2)

    thread = threading.Thread(target=_work, name=f"fusion-press-{button_id}", daemon=True)
    thread.start()
    return thread, result


def fusion_press_button(
    node_name: str,
    button_id: str,
    at_time: float | None = None,
    confirm: bool = False,
    wait: bool = False,
    timeout_s: float = 120.0,
    allow_risky: bool = False,
) -> dict[str, Any]:
    operation = "fusion_press_button"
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
    tool_type = str(attrs_for(tool).get("TOOLS_RegID"))
    allow = BUTTON_ALLOW_LIST.get(tool_type, {})
    input_id, input_link, _ = _find_input(tool, button_id)
    requested = {"node_name": node_name, "button_id": button_id, "confirm": confirm, "wait": wait}
    if button_id not in allow:
        return failure(
            operation=operation,
            error_code="BUTTON_NOT_ALLOWED",
            error_message=f"{button_id!r} on {tool_type!r} is not on the allow-list.",
            likely_cause="Only buttons with known, safe behaviour can be pressed from the MCP.",
            suggested_fix="Call fusion_list_buttons to see which buttons are allowed.",
        ) | {"requested_state": requested, "allowed_buttons": sorted(allow)}
    if not input_link:
        return failure(
            operation=operation,
            error_code="BUTTON_NOT_FOUND",
            error_message=f"{node_name} has no {button_id!r} button.",
            likely_cause="This Fusion version names the button differently.",
            suggested_fix="Call fusion_list_buttons.",
        ) | {"requested_state": requested}
    kind, verified = allow[button_id]
    if kind in {TRACK, DESTRUCTIVE} and confirm is not True:
        return failure(
            operation=operation,
            error_code="CONFIRMATION_REQUIRED",
            error_message=f"{button_id} is {'long-running' if kind == TRACK else 'destructive'}; pass confirm=true.",
            likely_cause="Tracking replaces existing track data and can run for minutes; destructive buttons delete data.",
            suggested_fix="Retry with confirm=true.",
        ) | {"requested_state": requested}
    if not allow_risky:
        risk = _preflight(tool, tool_type, button_id)
        if risk:
            return failure(
                operation=operation,
                likely_cause="This configuration hung or opened a dialog in live tests.",
                **risk,
            ) | {"requested_state": requested}

    when = float(at_time) if at_time is not None else float(safe_call(comp, "GetAttrs", "COMPN_CurrentTime") or 0)
    console_start = _console_total(comp)
    thread, result = _press_in_thread(comp, tool, input_id or button_id, when, view=kind == TRACK)
    thread.join(PRESS_TIMEOUT_S)
    if thread.is_alive():
        state = fusion_modal_state()
        response = (
            blocked_by_dialog_failure(operation, state)
            if state.get("modal_open")
            else failure(
                operation=operation,
                error_code="PRESS_TIMEOUT",
                error_message=f"Fusion did not return from pressing {button_id} within {PRESS_TIMEOUT_S:.0f}s.",
                likely_cause="Fusion is busy or waiting on something this server cannot see.",
                suggested_fix="Check Fusion's window; restart Fusion if it stays unresponsive.",
            )
        )
        return response | {"requested_state": requested, "warnings": ["The press may still complete once Fusion responds."]}
    if "exception" in result:
        return failure(
            operation=operation,
            error_code="PRESS_FAILED",
            error_message=result["exception"],
            likely_cause="Fusion rejected the button press.",
            suggested_fix="Check the tool's inputs are connected and valid.",
        ) | {"requested_state": requested}

    warnings = dialog_warnings + (
        [] if verified else [f"{button_id} on {tool_type} has not yet been verified live on Fusion 21.2."]
    )
    if kind != TRACK:
        return {
            "success": True,
            "operation": operation,
            "node_name": node_name,
            "button_id": button_id,
            "kind": kind,
            "fusion_returned": result.get("returned"),
            "console": _console_tail(comp, 3),
            "warnings": warnings,
            "errors": [],
            "summary": f"Pressed {node_name}.{button_id}.",
        }

    job = Job(
        job_id=f"job-{next(_JOB_IDS)}",
        node_name=node_name,
        tool_type=tool_type,
        button_id=button_id,
        started_at=time.time(),
        press_thread=thread,
        comp=comp,
        tool=tool,
        press_result=result,
        console_start=console_start,
    )
    _JOBS[job.job_id] = job
    response = fusion_get_job_status(job.job_id, wait=wait, timeout_s=timeout_s)
    response["operation"] = operation
    response["warnings"] = warnings + response.get("warnings", [])
    return response


def _job_view(job: Job) -> dict[str, Any]:
    end = job.finished_at or time.time()
    return {
        "job_id": job.job_id,
        "node_name": job.node_name,
        "tool_type": job.tool_type,
        "button_id": job.button_id,
        "state": job.state,
        "elapsed_s": round(end - job.started_at, 2),
        "console": job.console,
    }


def _upstream_tool(tool: Any) -> Any | None:
    for _, input_link in iter_link_items(_inputs_for(tool)):
        if attrs_for(input_link).get("INPS_DataType") != "Image":
            continue
        connected = safe_call(input_link, "GetConnectedOutput")
        if connected:
            return safe_call(connected, "GetTool")
    return None


def _release_viewer(job: Job, comp: Any) -> None:
    """Move Viewer 1 off the tracked tool once the job ends.

    Live 21.2: with a freshly tracked Tracker left in the viewer, the next comp edit
    followed by reading tool inputs deadlocked Fusion every time; viewing another
    tool first (its upstream image) avoided it in repeated runs.
    """

    if job.viewer_released or job.tool is None:
        return
    job.viewer_released = True
    upstream = _upstream_tool(job.tool)
    frame = getattr(comp, "CurrentFrame", None)
    if upstream is not None and frame is not None:
        safe_call(frame, "ViewOn", upstream, 1)
        time.sleep(0.5)


def _refresh(job: Job, comp: Any) -> None:
    if job.state != "running":
        return
    if safe_call(comp, "GetAttrs", "COMPB_Rendering"):
        return
    if job.press_thread.is_alive():
        return  # the press itself has not returned yet (e.g. a solve still running)
    job.finished_at = time.time()
    if job.console_start is not None:
        # Judge only lines this job wrote: an earlier run's "ERROR: Render failed" can
        # still sit in the last console lines (a false "failed" seen live on 21.2).
        new_lines = _console_since(comp, job.console_start)
        job.console = new_lines[-6:]
        failed = any("Render failed" in line or line.startswith("ERROR") for line in new_lines)
    else:
        job.console = _console_tail(comp)
        failed = any("Render failed" in line or "ERROR" in line for line in job.console[-2:])
    job.state = "failed" if failed else "finished"
    _release_viewer(job, comp)


def fusion_get_job_status(job_id: str, wait: bool = False, timeout_s: float = 120.0) -> dict[str, Any]:
    operation = "fusion_get_job_status"
    job = _JOBS.get(job_id)
    if not job:
        return failure(
            operation=operation,
            error_code="JOB_NOT_FOUND",
            error_message=f"No job {job_id!r} in this server session.",
            likely_cause="The id is wrong or the MCP server restarted.",
            suggested_fix="Use the job_id returned by fusion_press_button.",
        ) | {"known_jobs": sorted(_JOBS)}
    deadline = time.time() + max(0.0, float(timeout_s)) if wait else time.time()
    warnings: list[str] = []
    while True:
        state = fusion_modal_state()
        if state.get("modal_open") and is_progress(state):
            # A self-closing progress window (Camera Tracker "Solving frames"): still working.
            if job.state == "blocked_by_dialog":
                job.state = "running"
            if time.time() >= deadline:
                break
            time.sleep(0.5)
            continue
        if state.get("modal_open"):
            contents = dialog_contents()
            if not is_informational(contents):
                job.state = "blocked_by_dialog"
                return blocked_by_dialog_failure(operation, state, contents) | {"job": _job_view(job)}
            texts = [text for dialog in contents for text in dialog["text"]]
            if job.state in {"running", "blocked_by_dialog"} and any("did not complete" in text for text in texts):
                job.state = "failed"
                job.finished_at = time.time()
                job.console = texts
            warnings = [f"Fusion shows a message box ({'; '.join(texts)}); click OK in Fusion when convenient."]
        if job.state == "blocked_by_dialog":
            job.state = "running"
        comp = job.comp
        if comp is None:
            comp, error = _active_comp(operation)
            if error:
                return error | {"job": _job_view(job)}
        _refresh(job, comp)
        if job.state != "running" or time.time() >= deadline:
            break
        time.sleep(0.5)
    view = _job_view(job)
    return {
        "success": job.state in {"running", "finished"},
        "operation": operation,
        "job": view,
        "warnings": warnings,
        "errors": ["Fusion's console reports the track render failed."] if job.state == "failed" else [],
        "summary": f"{job.node_name}.{job.button_id} is {job.state} ({view['elapsed_s']}s).",
    }


def fusion_cancel_job(job_id: str) -> dict[str, Any]:
    operation = "fusion_cancel_job"
    job = _JOBS.get(job_id)
    if not job:
        return failure(
            operation=operation,
            error_code="JOB_NOT_FOUND",
            error_message=f"No job {job_id!r} in this server session.",
            likely_cause="The id is wrong or the MCP server restarted.",
            suggested_fix="Use the job_id returned by fusion_press_button.",
        )
    dialog_error, _ = check_dialogs(operation)
    if dialog_error:
        return dialog_error | {"job": _job_view(job)}
    comp = job.comp
    if comp is None:
        comp, error = _active_comp(operation)
        if error:
            return error
    _refresh(job, comp)
    if job.state != "running":
        return {
            "success": True,
            "operation": operation,
            "job": _job_view(job),
            "warnings": ["The job had already ended."],
            "errors": [],
            "summary": f"{job_id} already {job.state}.",
        }
    _, tool = _find_tool(comp, job.node_name)
    method = "AbortRender"
    if tool and "StopTracking" in BUTTON_ALLOW_LIST.get(job.tool_type, {}):
        safe_call(tool, "SetInput", "StopTracking", 1, safe_call(comp, "GetAttrs", "COMPN_CurrentTime") or 0)
        method = "StopTracking"
    else:
        quiet_call(comp, "AbortRender")
    time.sleep(1.0)
    _refresh(job, comp)
    if job.state == "running":
        quiet_call(comp, "AbortRender")
        method += "+AbortRender"
        time.sleep(1.0)
        _refresh(job, comp)
    if job.state != "running":
        job.state = "cancelled"
    return {
        "success": job.state == "cancelled",
        "operation": operation,
        "method": method,
        "job": _job_view(job),
        "warnings": [],
        "errors": [] if job.state == "cancelled" else ["Fusion is still rendering after the stop request."],
        "summary": f"{job_id}: {job.state} via {method}.",
    }
