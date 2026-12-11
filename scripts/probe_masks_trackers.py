#!/usr/bin/env python3
"""Phase 0 discovery probe: masks, trackers, Magic Mask, Camera/Surface Tracker.

Runs each experiment in its own subprocess against a running Fusion Studio so a
call that blocks the scripting bridge (modal dialog, stalled interactive render)
is timed out instead of hanging the whole run. Every experiment works in a fresh
disposable comp created with ``fusion.NewComp(False, True, False)``.

Results go to ``logs/probe_<date>.json``. The human summary lives in
``FUSION_API_NOTES.md`` ("Confirmed Fusion 21.2 Mask/Tracker Behavior").

Usage (Windows, from the repo root):

    .venv\\Scripts\\python.exe scripts\\probe_masks_trackers.py
    .venv\\Scripts\\python.exe scripts\\probe_masks_trackers.py --case tracker_point_track
    .venv\\Scripts\\python.exe scripts\\probe_masks_trackers.py --include-risky

Cases marked risky are known to wedge Fusion (stalled interactive render or a
modal dialog). They are skipped unless ``--include-risky`` is given; after a
risky case Fusion usually has to be restarted by hand.
"""

from __future__ import annotations

import argparse
import builtins
from collections import OrderedDict
import glob
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable
import zlib

# Fusion's Python bridge builds OrderedDict objects by evaluating code in the
# caller's namespace. Without this, tool.SaveSettings() fails with
# "NameError: name 'OrderedDict' is not defined" and returns {"Tools": None}.
builtins.OrderedDict = OrderedDict  # type: ignore[attr-defined]

REPO = Path(__file__).resolve().parents[1]
DEFAULT_LIB_CANDIDATES = [
    r"C:\Program Files\Blackmagic Design\Fusion 21",
    r"C:\Program Files\Blackmagic Design\Fusion 20",
    "/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries",
    "/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries",
]
DEFAULT_TIMEOUT = 60
FUSION_UNDEFINED_TIME = -2000000000.0

REGISTRY_PATTERN = re.compile(
    r"Mask|Poly|Track|Planar|Camera|Surface|Magic|Wand|Bitmap|Ranges|ofx", re.IGNORECASE
)
SCHEMA_TOOLS = [
    "PolylineMask", "BSplineMask", "EllipseMask", "RectangleMask", "TriangleMask", "MultiPoly",
    "BitmapMask", "WandMask", "RangesMask", "PaintMask", "Tracker", "Dimension.PlanarTracker",
    "Dimension.PlanarTransform", "Dimension.CameraTracker", "SurfaceTracker", "MagicMask",
]
STUDIO_TOOLS = ["MagicMask", "Dimension.CameraTracker", "SurfaceTracker", "Dimension.PlanarTracker"]


# --------------------------------------------------------------------------- bridge


def connect() -> Any:
    lib = os.environ.get("FUSION_SCRIPT_LIB")
    candidates = [lib] if lib else []
    candidates += DEFAULT_LIB_CANDIDATES
    for path in candidates:
        if path and Path(path).exists() and path not in sys.path:
            sys.path.insert(0, path)
    import fusionscript  # type: ignore[import-not-found]

    fusion = fusionscript.scriptapp(os.environ.get("FUSION_APP_NAME", "Fusion"))
    if not fusion:
        raise RuntimeError("Could not connect to a running Fusion Studio.")
    return fusion


def new_comp(fusion: Any, start: int = 0, end: int = 20) -> Any:
    comp = fusion.NewComp(False, True, False)
    comp.SetAttrs(
        {"COMPN_GlobalStart": start, "COMPN_GlobalEnd": end, "COMPN_RenderStart": start, "COMPN_RenderEnd": end}
    )
    return comp


def add(comp: Any, reg_id: str, x: float = 0, y: float = 0, name: str | None = None) -> Any:
    comp.Lock()
    try:
        tool = comp.AddTool(reg_id, x, y)
    finally:
        comp.Unlock()
    if tool and name:
        tool.SetAttrs({"TOOLS_Name": name})
    return tool


def console_tail(comp: Any, count: int = 4) -> list[str]:
    hist = comp.GetConsoleHistory(1) or {}
    lines = [v.get("Text", "").strip() for v in hist.values() if isinstance(v, dict)]
    return lines[-count:]


def wait_not_rendering(comp: Any, timeout_s: float) -> tuple[bool, float]:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(0.25)
        if not comp.GetAttrs("COMPB_Rendering"):
            return True, round(time.time() - t0, 2)
    return False, round(time.time() - t0, 2)


def press(comp: Any, tool: Any, button_id: str, time_arg: float = 0) -> Any:
    """The route that works: view the tool, then SetInput(button, 1, time)."""
    comp.SetActiveTool(tool)
    comp.CurrentFrame.ViewOn(tool, 1)
    time.sleep(0.5)
    return tool.SetInput(button_id, 1, time_arg)


# --------------------------------------------------------------------------- rendering


def render_frame(comp: Any, source: Any, frame: int, out_dir: Path, name: str) -> Path | None:
    """Canonical Saver transaction from render.py, for one frame to PNG."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clip = out_dir / f"{name}_.png"
    comp.Lock()
    try:
        saver = comp.AddTool("Saver", -5, -5)
        saver.SetInput("Clip", str(clip))
        saver.Input.ConnectTo(source.Output)
    finally:
        comp.Unlock()
    comp.Render({"Start": frame, "End": frame, "Tool": saver, "Wait": True, "HiQ": True, "Force": True})
    saver.Delete()
    files = sorted(glob.glob(str(out_dir / f"{name}_*.png")))
    return Path(files[-1]) if files else None


def read_png(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    pos, idat = 8, b""
    width = height = depth = color = 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if interlace:
                raise ValueError("interlaced PNG not supported")
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    bpp = channels * depth // 8
    stride = width * bpp
    raw = zlib.decompress(idat)
    rows: list[bytes] = []
    prev = bytearray(stride)
    i = 0
    for _ in range(height):
        filt = raw[i]
        line = bytearray(raw[i + 1 : i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if filt == 1:
                line[x] = (line[x] + a) & 255
            elif filt == 2:
                line[x] = (line[x] + b) & 255
            elif filt == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 255
            elif filt == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line))
        prev = line
    return {"width": width, "height": height, "depth": depth, "channels": channels, "rows": rows}


def channel_mean(path: Path, channel: int = 3) -> float:
    img = read_png(path)
    ch = min(channel, img["channels"] - 1)
    total, count = 0.0, 0
    for row in img["rows"]:
        if img["depth"] == 8:
            vals = row[ch :: img["channels"]]
            total += sum(vals) / 255
        else:
            vals = struct.unpack(f">{len(row) // 2}H", row)[ch :: img["channels"]]
            total += sum(vals) / 65535
        count += len(vals)
    return total / count


def alpha_test_rig(comp: Any, mask: Any) -> Any:
    """Opaque white Background whose EffectMask is the mask: alpha == mask."""
    bg = add(comp, "Background", 0, 3)
    for ch in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha"):
        bg.SetInput(ch, 1.0)
    bg.EffectMask.ConnectTo(mask.Mask)
    return bg


def polyline(points: list[tuple[float, float]], closed: bool = True) -> dict[str, Any]:
    return {
        "Closed": closed,
        "Points": {
            i + 1: {"X": x, "Y": y, "LX": 0.0, "LY": 0.0, "RX": 0.0, "RY": 0.0}
            for i, (x, y) in enumerate(points)
        },
    }


def square(half: float) -> list[tuple[float, float]]:
    return [(-half, -half), (half, -half), (half, half), (-half, half)]


def synthetic_clip(comp: Any, prefix: str = "Syn") -> tuple[Any, Any]:
    """White square (8% of width) moving (0.3,0.4) -> (0.7,0.6) over frames 0..20 on black."""
    black = add(comp, "Background", 10, 0, f"{prefix}_Black")
    for ch in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue"):
        black.SetInput(ch, 0.0)
    black.SetInput("TopLeftAlpha", 1.0)
    white = add(comp, "Background", 11, 0, f"{prefix}_White")
    for ch in ("TopLeftRed", "TopLeftGreen", "TopLeftBlue", "TopLeftAlpha"):
        white.SetInput(ch, 1.0)
    rect = add(comp, "RectangleMask", 11, -1, f"{prefix}_Rect")
    rect.SetInput("Width", 0.08)
    rect.SetInput("Height", 0.08 * 16 / 9)
    merge = add(comp, "Merge", 10, 1, f"{prefix}_Merge")
    white.EffectMask.ConnectTo(rect.Mask)
    merge.Background.ConnectTo(black.Output)
    merge.Foreground.ConnectTo(white.Output)
    comp.CurrentTime = 0
    rect.AddModifier("Center", "Path")
    rect.Center[0] = {1: 0.3, 2: 0.4}
    rect.Center[20] = {1: 0.7, 2: 0.6}
    return merge, rect


def _str_keys(obj: Any) -> Any:
    """Settings tables mix int and str keys; make them comparable via JSON."""
    if isinstance(obj, dict):
        return {str(k): _str_keys(v) for k, v in obj.items()}
    return obj


# --------------------------------------------------------------------------- cases


def case_environment(fusion: Any, out: Path) -> dict[str, Any]:
    attrs = fusion.GetAttrs()
    comp = new_comp(fusion)
    available = {}
    for reg_id in STUDIO_TOOLS:
        tool = add(comp, reg_id)
        available[reg_id] = tool is not None
    return {
        "version": attrs.get("FUSIONS_Version"),
        "is_resolve": attrs.get("FUSIONB_IsResolve"),
        "is_render_node": attrs.get("FUSIONB_IsRenderNode"),
        "machine": attrs.get("FUSIONS_MachineType"),
        "studio_tools_instantiate": available,
        "note": "Free Fusion returns None from AddTool for Studio-only tools; all instantiating implies a Studio licence.",
    }


def case_registry(fusion: Any, out: Path) -> dict[str, Any]:
    matches, errors = [], 0
    for reg in (fusion.GetRegList() or {}).values():
        try:
            a = reg.GetAttrs()
        except Exception:  # noqa: BLE001 - some entries carry non-UTF-8 names
            errors += 1
            continue
        text = f"{a.get('REGS_ID')} {a.get('REGS_Name')}"
        if REGISTRY_PATTERN.search(text):
            matches.append(
                {
                    "id": a.get("REGS_ID"),
                    "name": a.get("REGS_Name"),
                    "class_type": a.get("REGI_ClassType"),
                    "unpredictable": a.get("REGB_Unpredictable"),
                    "category": a.get("REGS_Category"),
                }
            )
    flow_tools = [m for m in matches if m["category"]]
    return {"match_count": len(matches), "flow_tools": flow_tools, "unreadable_entries": errors}


def case_schemas(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    result = {}
    for i, reg_id in enumerate(SCHEMA_TOOLS):
        tool = add(comp, reg_id, i, 0)
        if tool is None:
            result[reg_id] = None
            continue
        inputs = []
        for inp in (tool.GetInputList() or {}).values():
            a = inp.GetAttrs()
            inputs.append(
                {
                    "id": a.get("INPS_ID"),
                    "name": a.get("INPS_Name"),
                    "data_type": a.get("INPS_DataType"),
                    "control": a.get("INPID_InputControl"),
                    "page": a.get("INPI_IC_ControlPage"),
                    "choices": a.get("INPIDT_MultiButtonControl_ID") or a.get("INPIDT_ComboControl_ID"),
                }
            )
        outputs = [
            {"id": o.GetAttrs("OUTS_ID"), "data_type": o.GetAttrs("OUTS_DataType")}
            for o in (tool.GetOutputList() or {}).values()
        ]
        action_inputs = [
            i["id"]
            for i in inputs
            if i["control"] == "ButtonControl"
            or (i["control"] == "MultiButtonControl" and re.match(r"(Track|Stop|Trim|Delete|Clear|Cache|GoTo|Add|Seek|Remove|Boundary)", str(i["id"])))
        ]
        result[reg_id] = {
            "input_count": len(inputs),
            "data_types": sorted({str(i["data_type"]) for i in inputs}),
            "outputs": outputs,
            "action_inputs": action_inputs,
            "inputs": inputs,
        }
    return result


def case_settings_roundtrip(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    result = {}
    for i, reg_id in enumerate(["PolylineMask", "BSplineMask", "EllipseMask", "RectangleMask", "MultiPoly",
                                "Tracker", "Dimension.PlanarTracker", "MagicMask", "Dimension.CameraTracker", "Blur"]):
        src = add(comp, reg_id, i, 0)
        if src is None:
            result[reg_id] = {"available": False}
            continue
        saved = src.SaveSettings()
        dst = add(comp, reg_id, i, 2)
        loaded = dst.LoadSettings(saved)
        a = json.dumps(_str_keys(saved["Tools"][src.Name].get("Inputs", {})), sort_keys=True, default=repr)
        b = json.dumps(_str_keys(dst.SaveSettings()["Tools"][dst.Name].get("Inputs", {})), sort_keys=True, default=repr)
        # Linked modifiers are renamed per tool (Polygon1Polyline vs Polygon2Polyline); compare shape only.
        a_norm = re.sub(r'"SourceOp": "[^"]+"', '"SourceOp": "*"', a)
        b_norm = re.sub(r'"SourceOp": "[^"]+"', '"SourceOp": "*"', b)
        result[reg_id] = {"save_ok": saved.get("Tools") is not None, "load_returned": loaded, "inputs_equal": a_norm == b_norm}
    return result


def case_polyline_static(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    mask = add(comp, "PolylineMask", 0, 0)
    auto_mod = mask.Polyline.GetConnectedOutput()
    auto_mod_type = auto_mod.GetTool().GetAttrs("TOOLS_RegID") if auto_mod else None
    mask.Polyline.ConnectTo()  # drop the auto-created BezierSpline so the shape is static
    set_ok = mask.SetInput("Polyline", polyline(square(0.25)))
    readback = mask.GetInput("Polyline")
    rig = alpha_test_rig(comp, mask)
    png = render_frame(comp, rig, 0, out, "poly_static")
    coverage = channel_mean(png) if png else None
    return {
        "auto_modifier_on_add": auto_mod_type,
        "set_input_returned": set_ok,
        "readback_points": len([k for k in readback if k != "Closed"]) if isinstance(readback, dict) else None,
        "rendered_alpha_coverage": coverage,
        "expected_coverage": 0.25,
        "render_verified": coverage is not None and abs(coverage - 0.25) < 0.005,
        "coordinate_note": "points are centre-relative; X normalised to width, Y normalised to height",
    }


def case_polyline_keyed(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    mask = add(comp, "PolylineMask", 0, 0)  # comes with a BezierSpline on Polyline
    mask.Polyline[0] = polyline(square(0.1))
    mask.Polyline[20] = polyline(square(0.3))
    mid = mask.Polyline[10]
    rig = alpha_test_rig(comp, mask)
    coverage = {}
    for f, expected in ((0, 0.04), (10, 0.16), (20, 0.36)):
        png = render_frame(comp, rig, f, out, f"poly_key{f}")
        coverage[f] = {"rendered": channel_mean(png) if png else None, "expected": expected}
    return {
        "frame10_interpolated_x": mid[1]["X"] if isinstance(mid, dict) else None,
        "coverage": coverage,
        "render_verified": all(c["rendered"] is not None and abs(c["rendered"] - c["expected"]) < 0.005 for c in coverage.values()),
    }


def case_bspline(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    mask = add(comp, "BSplineMask", 0, 0)
    mask.Polyline.ConnectTo()
    pts = {i + 1: {"X": x, "Y": y} for i, (x, y) in enumerate(square(0.25))}
    direct = mask.SetInput("Polyline", {"Closed": True, "Points": pts})
    rig = alpha_test_rig(comp, mask)
    png = render_frame(comp, rig, 0, out, "bspline_direct")
    direct_cov = channel_mean(png) if png else None
    settings = mask.SaveSettings()
    settings["Tools"][mask.Name]["Inputs"]["Polyline"] = {
        "__ctor": "Input",
        "Value": {"__ctor": "BSplinePolyline", "Closed": True, "Points": pts},
    }
    loaded = mask.LoadSettings(settings)
    png = render_frame(comp, rig, 0, out, "bspline_settings")
    settings_cov = channel_mean(png) if png else None
    return {
        "direct_set_input_returned": direct,
        "direct_coverage": direct_cov,
        "settings_load_returned": loaded,
        "settings_coverage": settings_cov,
        "render_verified_route": "settings" if settings_cov and settings_cov > 0.1 else None,
        "note": "B-spline control points round the corners, so coverage is below the 0.25 control-hull area.",
    }


def case_mask_chain(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    rect = add(comp, "RectangleMask", 0, 0)
    rect.SetInput("Width", 0.5)
    rect.SetInput("Height", 0.5)
    ell = add(comp, "EllipseMask", 1, 0)
    ell.SetInput("Width", 0.2)
    ell.SetInput("Height", 0.2)
    ell.SetInput("PaintMode", "Subtract")
    chain = ell.EffectMask.ConnectTo(rect.Mask)
    rig = alpha_test_rig(comp, ell)
    png = render_frame(comp, rig, 0, out, "mask_chain")
    cov = channel_mean(png) if png else None
    expected = 0.25 - 3.14159265 * 0.1 * 0.1 * 1920 / 1080
    return {
        "mask_to_mask_connect": chain,
        "rendered_coverage": cov,
        "expected_coverage": expected,
        "render_verified": cov is not None and abs(cov - expected) < 0.005,
        "note": "Ellipse Height is width-relative (aspect-corrected); rectangle Height is height-relative.",
    }


def case_link_outputs(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, _ = synthetic_clip(comp)
    tracker = add(comp, "Tracker", 12, 1)
    tracker.Input.ConnectTo(merge.Output)
    xf = add(comp, "Transform", 13, 1)
    return {
        "point_output_to_point_input": xf.Center.ConnectTo(tracker.SteadyPosition),
        "number_output_to_number_input": xf.Angle.ConnectTo(tracker.SteadyAngle),
        "readback_connected": xf.Center.GetConnectedOutput() is not None,
        "tracker_outputs": [o.GetAttrs("OUTS_ID") for o in tracker.GetOutputList().values()],
    }


def _track_error(tracker: Any, slot: int, rect: Any) -> dict[str, Any]:
    errs = []
    for f in range(21):
        v = getattr(tracker, f"TrackedCenter{slot}")[f]
        t = rect.Center[f]
        errs.append((((v[1] - t[1]) * 1920) ** 2 + ((v[2] - t[2]) * 1080) ** 2) ** 0.5)
    return {"mean_px": round(sum(errs) / len(errs), 4), "max_px": round(max(errs), 4)}


def case_tracker_point_track(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, rect = synthetic_clip(comp)
    tracker = add(comp, "Tracker", 12, 1)
    tracker.Input.ConnectTo(merge.Output)
    tracker.SetInput("AddPointTracker", 1, 0)  # slot 2 = classic pattern tracker
    tracker.SetInput("Enabled1", 0, 0)  # slot 1 is IntelliTrack by default in 21.2
    tracker.SetInput("PatternCenter2", {1: 0.3, 2: 0.4}, 0)
    tracker.SetInput("PatternWidth2", 0.14, 0)
    tracker.SetInput("PatternHeight2", 0.25, 0)
    tracker.SetInput("SearchWidth2", 0.3, 0)
    tracker.SetInput("SearchHeight2", 0.5, 0)
    comp.CurrentTime = 0
    press(comp, tracker, "TrackForward", 0)
    finished, elapsed = wait_not_rendering(comp, 40)
    path = tracker.TrackedCenter2.GetConnectedOutput()
    return {
        "slot_names": [tracker.GetInput("Name1"), tracker.GetInput("Name2")],
        "finished": finished,
        "elapsed_s": elapsed,
        "path_modifier": path.GetTool().GetAttrs("TOOLS_RegID") if path else None,
        "error_vs_truth": _track_error(tracker, 2, rect) if path else None,
        "console": console_tail(comp),
        "route": "SetActiveTool + CurrentFrame.ViewOn(tool) + SetInput('TrackForward', 1, time)",
    }


def case_tracker_path_import(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, rect = synthetic_clip(comp)
    tracker = add(comp, "Tracker", 12, 1)
    tracker.Input.ConnectTo(merge.Output)
    added = tracker.AddModifier("TrackedCenter1", "PolyPath")
    direct = tracker.TrackedCenter1.GetConnectedOutput() is not None
    # Settings route: PolyPath (PolyLine of per-frame points, centre-relative) +
    # BezierSpline displacement (0..1 along the path), linked via Source "Position".
    samples = [(f, 0.3 + 0.02 * f, 0.4 + 0.01 * f) for f in range(21)]
    name = tracker.Name
    path_name, disp_name = f"{name}Point1Path", f"{name}Point1PathDisplacement"
    pts = {
        i + 1: {"Linear": True, "LockY": True, "X": x - 0.5, "Y": y - 0.5, "LX": 0.0, "LY": 0.0, "RX": 0.0, "RY": 0.0}
        for i, (_, x, y) in enumerate(samples)
    }
    seg = [0.0]
    for (_, x0, y0), (_, x1, y1) in zip(samples, samples[1:]):
        seg.append(seg[-1] + ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)
    keys = {
        float(f): {1: seg[i] / seg[-1], "Flags": {"Linear": True, "LockedY": True}}
        for i, (f, _, _) in enumerate(samples)
    }
    saved = tracker.SaveSettings()
    saved["Tools"][name]["Inputs"]["TrackedCenter1"] = {"__ctor": "Input", "SourceOp": path_name, "Source": "Position"}
    saved["Tools"][path_name] = {
        "__ctor": "PolyPath",
        "DrawMode": "ModifyOnly",
        "Inputs": {
            "Displacement": {"__ctor": "Input", "SourceOp": disp_name, "Source": "Value"},
            "PolyLine": {"__ctor": "Input", "Value": {"__ctor": "Polyline", "Points": pts}},
        },
    }
    saved["Tools"][disp_name] = {"__ctor": "BezierSpline", "KeyFrames": keys}

    def check(tool: Any = tracker) -> tuple[dict[int, Any], float]:
        rb = {f: tool.TrackedCenter1[f] for f in (0, 10, 20)}
        return rb, max(abs(rb[f][1] - (0.3 + 0.02 * f)) + abs(rb[f][2] - (0.4 + 0.01 * f)) for f in rb)

    # Route A: tool.LoadSettings with the modifiers in the same table. Only updates
    # modifiers that already exist; does not create new ones.
    loaded = tracker.LoadSettings(saved)
    readback_a, err_a = check()
    # Route B: comp.Paste the two modifiers, then connect TrackedCenter1 to the pasted PolyPath.
    before = {t.Name for t in comp.GetToolList(False).values()}
    pasted = comp.Paste({"Tools": {path_name: saved["Tools"][path_name], disp_name: saved["Tools"][disp_name]}})
    new_tools = {t.Name: t for t in comp.GetToolList(False).values() if t.Name not in before}
    path_tool = next((t for t in new_tools.values() if t.GetAttrs("TOOLS_RegID") == "PolyPath"), None)
    connected = tracker.TrackedCenter1.ConnectTo(path_tool.Position) if path_tool else None
    readback_b, err_b = check()
    # Route C: comp.Paste the whole tracker table (tracker + modifiers). Creates a new
    # Tracker whose TrackedCenter1 is driven by the imported path; rewire it afterwards.
    before = {t.Name for t in comp.GetToolList(False).values()}
    pasted_full = comp.Paste(saved)
    new_full = {t.Name: t for t in comp.GetToolList(False).values() if t.Name not in before}
    new_tracker = next((t for t in new_full.values() if t.GetAttrs("TOOLS_RegID") == "Tracker"), None)
    readback, err = check(new_tracker) if new_tracker else ({}, 1.0)
    return {
        "paste_modifiers_then_connect_error": err_b,
        "paste_full_returned": pasted_full,
        "paste_full_new_tools": sorted(new_full),
        "route": "comp.Paste(full tracker settings) -> new Tracker with imported path",
        "add_modifier_polypath_returned": added,
        "direct_modifier_connected": direct,
        "load_settings_returned": loaded,
        "load_settings_max_abs_error": err_a,
        "paste_returned": pasted,
        "pasted_tools": sorted(new_tools),
        "connect_to_pasted_path": connected,
        "readback": readback,
        "max_abs_error": err,
        "verified": err < 1e-4,
    }


def case_planar_track(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, _ = synthetic_clip(comp)
    planar = add(comp, "Dimension.PlanarTracker", 12, 1)
    planar.Background.ConnectTo(merge.Output)
    poly_ok = planar.SetInput("Pattern.Polygon", polyline([(-0.25, -0.2), (-0.1, -0.2), (-0.1, 0.0), (-0.25, 0.0)]), 0)
    planar.SetInput("TrackerType", "Point", 0)
    comp.CurrentTime = 0
    press(comp, planar, "TrackToEnd", 0)
    finished, elapsed = wait_not_rendering(comp, 40)
    saved = planar.SaveSettings()["Tools"]
    return {
        "pattern_polygon_set": poly_ok,
        "pattern_polygon_readback_points": len([k for k in (planar.GetInput("Pattern.Polygon", 0) or {}) if k != "Closed"]),
        "finished": finished,
        "elapsed_s": elapsed,
        "track_modifier": [k for k in saved if k != planar.Name],
        "console": console_tail(comp),
        "note": "Accuracy is not judged here (Phase 3 needs textured footage). Default TrackerType (Hybrid) "
        "opened a modal 'PlanarTracker1' dialog in one run and froze the bridge; use 'Point' for scripted runs.",
    }


def case_magic_mask_inspect(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    mm = add(comp, "MagicMask", 0, 0)
    if mm is None:
        return {"available": False}
    saved = mm.SaveSettings()["Tools"][mm.Name]
    return {
        "available": True,
        "strokes_get_input_type": type(mm.GetInput("Strokes")).__name__,
        "saved_inputs": saved.get("Inputs"),
        "modes": mm.Mode.GetAttrs().get("INPIDT_MultiButtonControl_ID"),
        "stroke_modes": mm.StrokeMode.GetAttrs().get("INPIDT_MultiButtonControl_ID"),
        "note": "Strokes is opaque to GetInput/SetInput; see magic_mask_track for the settings form "
        "(learned from tests/fixtures/Composition28MAGICKMASK.comp).",
    }


def _square_iou(png: Path, cx: float, cy: float, half_w: float) -> float:
    """IoU of rendered alpha (>0.5) against the synthetic square, sampled every 2nd pixel."""
    img = read_png(png)
    w, h, ch = img["width"], img["height"], img["channels"]
    inter = union = 0
    for y in range(0, h, 2):
        row = img["rows"][y]
        for x in range(0, w, 2):
            if img["depth"] == 8:
                a = row[x * ch + ch - 1] / 255
            else:
                a = struct.unpack(">H", row[(x * ch + ch - 1) * 2 : (x * ch + ch) * 2])[0] / 65535
            v = a > 0.5
            t = abs(x + 0.5 - cx * w) < half_w * w and abs((h - y - 0.5) - cy * h) < half_w * w
            inter += v and t
            union += v or t
    return inter / union if union else 0.0


def case_magic_mask_track(fusion: Any, out: Path) -> dict[str, Any]:
    """Strokes are written through the settings route (Paste), then tracked with the button recipe.

    Stored form (from the fixture): Strokes input -> BezierSpline '<name>Strokes'; each keyframe's
    Value = MagicMaskStrokes { PosStrokes = {{x, y}, ...}, NegStrokes = {{x, y}, ...} }, one key per
    reference frame. Coordinates are 0..1 with a bottom-left origin, like Center inputs.
    """
    comp = new_comp(fusion)
    merge, rect = synthetic_clip(comp)
    probe = add(comp, "MagicMask", 12, 1)
    if probe is None:
        return {"available": False}
    direct_mod = probe.AddModifier("Strokes", "BezierSpline")
    probe.Strokes[0] = {"PosStrokes": {1: {1: 0.3, 2: 0.4}}}
    direct_saved = probe.SaveSettings()["Tools"].get(f"{probe.Name}Strokes", {})
    direct_value = next(iter(direct_saved.get("KeyFrames", {}).values()), {}).get("Value")
    probe.Delete()

    name = "FMC_MagicMask"
    table = {
        "Tools": {
            name: {
                "__ctor": "MagicMask",
                "Inputs": {
                    "Mode": {"__ctor": "Input", "Value": {"__ctor": "FuID", 1: "Better"}},
                    "ReferenceTime": {"__ctor": "Input", "Value": 0},
                    # A fresh AddTool saves UseLegacyMagicMask = 0; a pasted table without it
                    # renders an empty matte.
                    "UseLegacyMagicMask": {"__ctor": "Input", "Value": 0},
                    "Strokes": {"__ctor": "Input", "SourceOp": f"{name}Strokes", "Source": "Value"},
                },
            },
            f"{name}Strokes": {
                "__ctor": "BezierSpline",
                "KeyFrames": {
                    0.0: {
                        1: 0,
                        "Flags": {"Linear": True, "LockedY": True},
                        "Value": {
                            "__ctor": "MagicMaskStrokes",
                            "PosStrokes": {1: {1: 0.3, 2: 0.4}},
                            "NegStrokes": {1: {1: 0.9, 2: 0.9}},
                        },
                    }
                },
            },
        }
    }
    before = {t.Name for t in comp.GetToolList(False).values()}
    pasted = comp.Paste(table)
    mm = next(t for t in comp.GetToolList(False).values() if t.Name not in before and t.GetAttrs("TOOLS_RegID") == "MagicMask")
    mm.Input.ConnectTo(merge.Output)
    comp.CurrentTime = 0
    press(comp, mm, "TrackForward", 0)
    finished, elapsed = wait_not_rendering(comp, 120)
    iou = {}
    for f in (0, 10, 20):
        png = render_frame(comp, mm, f, out, f"magicmask_{f}")
        cx, cy = rect.Center[f][1], rect.Center[f][2]
        iou[f] = round(_square_iou(png, cx, cy, 0.04), 4) if png else None
    return {
        "direct_item_assignment_value": direct_value,
        "direct_add_modifier_returned": direct_mod,
        "paste_returned": pasted,
        "track_finished": finished,
        "track_elapsed_s": elapsed,
        "iou_vs_truth": iou,
        "render_verified": all(v is not None and v > 0.9 for v in iou.values()),
        "console": console_tail(comp),
    }


def case_risky_intellitrack(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, rect = synthetic_clip(comp)
    tracker = add(comp, "Tracker", 12, 1)
    tracker.Input.ConnectTo(merge.Output)
    tracker.SetInput("PatternCenter1", {1: 0.3, 2: 0.4}, 0)
    tracker.SetInput("PatternWidth1", 0.14, 0)
    tracker.SetInput("PatternHeight1", 0.25, 0)
    press(comp, tracker, "TrackForward", 0)
    finished, elapsed = wait_not_rendering(comp, 30)
    if not finished:
        tracker.SetInput("StopTracking", 1, 0)
    return {"finished": finished, "elapsed_s": elapsed, "console": console_tail(comp)}


def case_risky_camera_tracker(fusion: Any, out: Path) -> dict[str, Any]:
    comp = new_comp(fusion)
    merge, _ = synthetic_clip(comp)
    ct = add(comp, "Dimension.CameraTracker", 12, 1)
    connected = ct.ImageToTrack.ConnectTo(merge.Output)
    press(comp, ct, "AutoTrack", 0)
    finished, elapsed = wait_not_rendering(comp, 30)
    result = {"image_input": "ImageToTrack", "connected": connected, "autotrack_finished": finished,
              "elapsed_s": elapsed, "console": console_tail(comp)}
    ct.SetInput("DoSolve", 1, 0)  # opened a modal 'CameraTracker1' dialog when no tracks existed
    result["solve_finished"], result["solve_elapsed_s"] = wait_not_rendering(comp, 30)
    return result


CASES: dict[str, tuple[Callable[[Any, Path], dict[str, Any]], bool]] = {
    "environment": (case_environment, False),
    "registry": (case_registry, False),
    "schemas": (case_schemas, False),
    "settings_roundtrip": (case_settings_roundtrip, False),
    "polyline_static": (case_polyline_static, False),
    "polyline_keyed": (case_polyline_keyed, False),
    "bspline": (case_bspline, False),
    "mask_chain": (case_mask_chain, False),
    "link_outputs": (case_link_outputs, False),
    "tracker_point_track": (case_tracker_point_track, False),
    "tracker_path_import": (case_tracker_path_import, False),
    "planar_track": (case_planar_track, False),
    "magic_mask_inspect": (case_magic_mask_inspect, False),
    "magic_mask_track": (case_magic_mask_track, False),
    "risky_intellitrack": (case_risky_intellitrack, True),
    "risky_camera_tracker": (case_risky_camera_tracker, True),
}


# --------------------------------------------------------------------------- dialog detection


def fusion_dialog_windows() -> list[str]:
    """Windows only: visible top-level Fusion windows other than comps and the main window.

    A modal dialog from a tool shows up as a top-level window titled with the
    tool's name (seen: 'PlanarTracker1', 'CameraTracker1'). While it is open
    every scripting call blocks.
    """
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    pids = set()
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Fusion.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, check=False).stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _: int) -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            titles.append(buf.value)
        return True

    user32.EnumWindows(callback, 0)
    return [t for t in titles if t and not t.startswith("Fusion Studio") and not re.match(r"Composition\d+", t)]


# --------------------------------------------------------------------------- runner


def run_child(case: str, out_dir: Path) -> int:
    fusion = connect()
    func, _ = CASES[case]
    try:
        result = {"case": case, "status": "ok", "result": func(fusion, out_dir / case)}
    except Exception as exc:  # noqa: BLE001 - report, never crash the parent
        result = {"case": case, "status": "error", "error": f"{type(exc).__name__}: {exc}"}
    print("@@RESULT@@" + json.dumps(result, default=repr))
    return 0


def run_case(case: str, out_dir: Path, timeout: int) -> dict[str, Any]:
    started = time.monotonic()
    cmd = [sys.executable, __file__, "--child", case, "--out-dir", str(out_dir)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        dialogs = fusion_dialog_windows()
        return {
            "case": case,
            "status": "blocked_by_dialog" if dialogs else "timeout",
            "dialog_windows": dialogs,
            "elapsed_s": round(time.monotonic() - started, 1),
        }
    for line in proc.stdout.splitlines():
        if line.startswith("@@RESULT@@"):
            result = json.loads(line[len("@@RESULT@@") :])
            result["elapsed_s"] = round(time.monotonic() - started, 1)
            return result
    return {"case": case, "status": "no_result", "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", choices=sorted(CASES), help="Run only these cases.")
    parser.add_argument("--include-risky", action="store_true", help="Also run cases known to wedge Fusion.")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--report", default="", help="JSON report path (default logs/probe_<date>.json).")
    parser.add_argument("--child", choices=sorted(CASES), help=argparse.SUPPRESS)
    args = parser.parse_args()

    out_dir = Path(args.out_dir or tempfile.mkdtemp(prefix="fusionmcp_probe_"))
    if args.child:
        return run_child(args.child, out_dir)

    cases = args.case or [c for c, (_, risky) in CASES.items() if args.include_risky or not risky]
    report: dict[str, Any] = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": sys.platform,
        "render_dir_name": out_dir.name,  # full temp path omitted to keep user paths out of the repo
        "cases": {},
    }
    for case in cases:
        print(f"[probe] {case} ...", flush=True)
        result = run_case(case, out_dir, args.timeout)
        report["cases"][case] = result
        print(f"[probe] {case}: {result['status']} ({result.get('elapsed_s')}s)", flush=True)
        if result["status"] in ("timeout", "blocked_by_dialog"):
            print("[probe] Fusion is not answering; stopping. Close the dialog or restart Fusion.", flush=True)
            break

    report_path = Path(args.report) if args.report else REPO / "logs" / f"probe_{time.strftime('%Y-%m-%d')}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, default=repr))
    print(f"[probe] report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
