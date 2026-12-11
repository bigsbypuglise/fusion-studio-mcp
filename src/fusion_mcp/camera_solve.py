"""Read a Camera Tracker's saved track set and reconstruction (pure functions).

Live 21.2: ``tool.SaveSettings()["Tools"][name]`` carries two tables the inputs do not:

- ``TrackSet``: ``Tracks`` {i: {ID, BaseName, Postfix, EndStatus, Markers {k: {Time,
  Correlation, Center {1: x, 2: y}}}}}; centres in 0..1 image coordinates.
- ``Reconstruction`` (after a Solve): ``SolveCalled``, ``SolveConverged``, ``SolveError``
  (average reprojection error in pixels, the "Solve Error" of the console summary),
  ``SolveNumTracks``, ``Locators`` {i: {TrackID, Position, SolveError {Min, Max, Avg}}},
  ``FocalLength`` (mm), ``PrinciplePoint``, ``Lens``, ``SeedTime1``/``SeedTime2``,
  ``SolveRange`` {Start, End}, ``SolveTime`` (s).
"""

from __future__ import annotations

import math
from typing import Any

# A camera solve needs enough overlapping tracks; with none, Solve opened a modal
# dialog that froze the scripting bridge (live 21.2). Below this, solving is refused.
MIN_SOLVE_TRACKS = 8


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _items(table: Any) -> list[Any]:
    if not isinstance(table, dict):
        return []
    return [value for key, value in sorted(table.items(), key=lambda item: str(item[0]).zfill(8)) if key != "__flags"]


def tool_entry(saved: Any, name: str) -> dict[str, Any]:
    tools = saved.get("Tools") if isinstance(saved, dict) else None
    if not isinstance(tools, dict):
        return {}
    entry = tools.get(name)
    if isinstance(entry, dict):
        return entry
    for value in tools.values():  # the bridge sometimes keys by a different spelling
        if isinstance(value, dict) and value.get("__ctor") == "Dimension.CameraTracker":
            return value
    return {}


def track_lengths(trackset: Any) -> list[int]:
    tracks = trackset.get("Tracks") if isinstance(trackset, dict) else None
    return [len(_items(track.get("Markers"))) for track in _items(tracks) if isinstance(track, dict)]


def usable_tracks(trackset: Any, min_length: int) -> int:
    return sum(1 for length in track_lengths(trackset) if length >= min_length)


def track_summary(trackset: Any, min_length: int) -> dict[str, Any]:
    tracks = [track for track in _items(trackset.get("Tracks") if isinstance(trackset, dict) else None) if isinstance(track, dict)]
    lengths = sorted(len(_items(track.get("Markers"))) for track in tracks)
    per_frame: dict[float, int] = {}
    end_status: dict[str, int] = {}
    for track in tracks:
        status = str(track.get("EndStatus") or "None")
        end_status[status] = end_status.get(status, 0) + 1
        for marker in _items(track.get("Markers")):
            time = _num(marker.get("Time")) if isinstance(marker, dict) else None
            if time is not None:
                per_frame[time] = per_frame.get(time, 0) + 1
    thinnest = min(per_frame.items(), key=lambda item: (item[1], item[0])) if per_frame else None
    return {
        "total": len(tracks),
        "min_track_length": min_length,
        "usable": sum(1 for length in lengths if length >= min_length),
        "length_min": lengths[0] if lengths else 0,
        "length_median": lengths[len(lengths) // 2] if lengths else 0,
        "length_max": lengths[-1] if lengths else 0,
        "frames": [min(per_frame), max(per_frame)] if per_frame else None,
        "fewest_tracks_on_a_frame": {"frame": thinnest[0], "tracks": thinnest[1]} if thinnest else None,
        "end_status": end_status,
        "resolution": trackset.get("Resolution") if isinstance(trackset, dict) else None,
    }


def marker_at(trackset: Any, track_id: int, frame: float) -> tuple[float, float] | None:
    """A track's 2D marker centre (0..1) at ``frame``, looked up by track ID."""

    for track in _items(trackset.get("Tracks") if isinstance(trackset, dict) else None):
        if not isinstance(track, dict) or track.get("ID") != track_id:
            continue
        for marker in _items(track.get("Markers")):
            if isinstance(marker, dict) and _num(marker.get("Time")) == float(frame):
                center = marker.get("Center") or {}
                x, y = _num(center.get(1, center.get("1"))), _num(center.get(2, center.get("2")))
                if x is not None and y is not None:
                    return x, y
    return None


def solve_summary(reconstruction: Any) -> dict[str, Any]:
    rec = reconstruction if isinstance(reconstruction, dict) else {}
    if not rec.get("SolveCalled"):
        return {"solved": False}
    locators = [loc for loc in _items(rec.get("Locators")) if isinstance(loc, dict)]
    averages = sorted(
        value for loc in locators if (value := _num((loc.get("SolveError") or {}).get("Avg"))) is not None
    )
    solve_range = rec.get("SolveRange") or {}
    point = rec.get("PrinciplePoint") or {}
    lens = rec.get("Lens") or {}
    error = _num(rec.get("SolveError"))
    return {
        "solved": True,
        "converged": bool(rec.get("SolveConverged")),
        "average_solve_error_px": error,
        "solve_error_below_1px": error is not None and error < 1.0,
        "tracks_used": rec.get("SolveNumTracks"),
        "locators": len(locators),
        "locator_error_px": {
            "median": averages[len(averages) // 2] if averages else None,
            "max": averages[-1] if averages else None,
        },
        "seed_frames": [_num(rec.get("SeedTime1")), _num(rec.get("SeedTime2"))],
        "solve_range": [_num(solve_range.get("Start")), _num(solve_range.get("End"))],
        "focal_length_mm": _num(rec.get("FocalLength")),
        "focal_length_estimate_mm": _num(rec.get("FocalLengthEstimate")),
        "principal_point": [_num(point.get(1, point.get("1"))), _num(point.get(2, point.get("2")))],
        "lens": {key: _num(lens.get(key)) for key in ("k1", "k2", "k3", "p1", "p2")},
        "variable_focal_length": bool(rec.get("VariableFocalLength")),
        "solve_time_s": _num(rec.get("SolveTime")),
    }
