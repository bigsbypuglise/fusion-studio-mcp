"""Live diagnostic harness for Fusion Saver initialization.

This script intentionally stays outside the MCP server. It runs each Saver
initialization experiment in a separate subprocess so known-blocking Fusion API
calls can be timed out without hanging the whole diagnostic run.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any


FUSION_LIB = "/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries"
DEFAULT_TIMEOUT = 15


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=sorted(CASES), help="Internal: run one experiment case.")
    parser.add_argument("--out-dir", default="", help="Directory for report files.")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--reference-name", default="", help="Optional manually configured Saver name.")
    args = parser.parse_args()

    if args.case:
        return run_child_case(args.case, Path(args.out_dir), args.reference_name)

    out_dir = Path(args.out_dir or f"/tmp/fusionmcp_saver_diag_{int(time.time())}")
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "out_dir": str(out_dir),
        "timeout_seconds": args.timeout,
        "reference_name": args.reference_name or None,
        "cases": [],
    }

    for case_name in CASES:
        report["cases"].append(run_case_subprocess(case_name, out_dir, args.timeout, args.reference_name))

    report_path = out_dir / "saver_initialization_report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps({"report": str(report_path), "cases": report["cases"]}, indent=2))
    return 0


def run_case_subprocess(case_name: str, out_dir: Path, timeout: int, reference_name: str) -> dict[str, Any]:
    env = os.environ.copy()
    env["FUSION_SCRIPT_LIB"] = env.get("FUSION_SCRIPT_LIB", FUSION_LIB)
    cmd = [
        sys.executable,
        __file__,
        "--case",
        case_name,
        "--out-dir",
        str(out_dir),
    ]
    if reference_name:
        cmd += ["--reference-name", reference_name]
    started = time.monotonic()
    try:
        result = subprocess.run(cmd, env=env, text=True, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        return {
            "case": case_name,
            "status": "timeout",
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "stdout": exc.stdout or "",
            "stderr": exc.stderr or "",
        }
    parsed: dict[str, Any]
    try:
        parsed = json.loads(result.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        parsed = {
            "case": case_name,
            "status": "parse_failed",
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    parsed["elapsed_seconds"] = round(time.monotonic() - started, 3)
    parsed["return_code"] = result.returncode
    if result.stderr:
        parsed["stderr"] = result.stderr
    return parsed


def run_child_case(case_name: str, out_dir: Path, reference_name: str) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        result = CASES[case_name](out_dir, reference_name)
    except Exception as exc:  # noqa: BLE001
        result = {
            "case": case_name,
            "status": "exception",
            "error": f"{type(exc).__name__}: {exc}",
        }
    print(json.dumps(result, sort_keys=True))
    return 0


def fusion_app() -> Any:
    lib = os.environ.get("FUSION_SCRIPT_LIB", FUSION_LIB)
    if lib not in sys.path:
        sys.path.append(lib)
    import fusionscript as bmd  # type: ignore[import-not-found]

    fusion = bmd.scriptapp("Fusion")
    if not fusion:
        raise RuntimeError("Could not connect to Fusion.")
    return fusion


def new_comp() -> Any:
    fusion = fusion_app()
    comp = fusion.NewComp(False, True, False) or fusion.GetCurrentComp()
    if not comp:
        raise RuntimeError("Could not create or access a Fusion composition.")
    return comp


def find_input(tool: Any, name: str) -> Any:
    for key, input_link in (tool.GetInputList() or {}).items():
        attrs = input_link.GetAttrs() or {}
        if name in {key, attrs.get("INPS_ID"), attrs.get("INPS_Name"), attrs.get("LINKS_Name")}:
            return input_link
    raise RuntimeError(f"Input {name!r} not found.")


def find_output(tool: Any, name: str) -> Any:
    for key, output_link in (tool.GetOutputList() or {}).items():
        attrs = output_link.GetAttrs() or {}
        if name in {key, attrs.get("OUTS_ID"), attrs.get("OUTS_Name"), attrs.get("LINKS_Name")}:
            return output_link
    raise RuntimeError(f"Output {name!r} not found.")


def create_bg_saver(comp: Any, clip: str, *, mode: str) -> tuple[Any, Any]:
    comp.Lock()
    try:
        comp.SetAttrs({"COMPN_RenderStart": 1, "COMPN_RenderEnd": 3, "COMPN_GlobalStart": 1, "COMPN_GlobalEnd": 3})
        bg = comp.AddTool("Background", -2, 0)
        if mode == "addtool_settings":
            saver = comp.AddTool("Saver", {"Clip": clip}, 0, 0)
        else:
            saver = comp.AddTool("Saver", 0, 0)
        if not bg or not saver:
            raise RuntimeError("AddTool returned no Background or Saver.")
        if mode == "setinput":
            saver.SetInput("Clip", clip)
        elif mode == "indexed":
            saver.Clip[0] = clip
        elif mode == "format_then_indexed":
            saver.SetInput("OutputFormat", "OpenEXRFormat")
            saver.Clip[0] = clip
        find_input(saver, "Input").ConnectTo(find_output(bg, "Output"))
    finally:
        comp.Unlock()
    return bg, saver


def render_and_capture(comp: Any, saver: Any, out_dir: Path, label: str, clip: str) -> dict[str, Any]:
    from fusion_mcp.tools.render import _canonical_saver_render_transaction

    comp_path = out_dir / f"{label}.comp"
    transaction = _canonical_saver_render_transaction(comp, saver, 1, 3)
    render_result = transaction["render_result"]
    files = transaction["generated_outputs"]
    save_result = comp.Save(str(comp_path))
    serialized = comp_path.read_text(errors="replace") if comp_path.exists() else ""
    return {
        "render_result": render_result,
        "generated_files": files,
        "comp_save_result": save_result,
        "comp_path": str(comp_path),
        "serialized_clip": parse_serialized_clip(serialized),
        "saver_state": saver_state(saver),
        "transaction": transaction,
    }


def saver_state(saver: Any) -> dict[str, Any]:
    clip_input = find_input(saver, "Clip")
    clip_attrs = clip_input.GetAttrs() or {}
    return {
        "name": saver.GetAttrs("TOOLS_Name"),
        "tool_attrs": compact(saver.GetAttrs() or {}),
        "clip_readable": saver.GetInput("Clip"),
        "clip_index_0": safe(lambda: saver.Clip[0]),
        "clip_input_attrs": compact(clip_attrs),
        "pass_through": saver.GetAttrs("TOOLB_PassThrough"),
        "locked": saver.GetAttrs("TOOLB_Locked"),
        "output_format": saver.GetInput("OutputFormat"),
        "create_dir": saver.GetInput("CreateDir"),
        "set_sequence_start": saver.GetInput("SetSequenceStart"),
        "sequence_start_frame": saver.GetInput("SequenceStartFrame"),
    }


def compact(attrs: dict[str, Any]) -> dict[str, Any]:
    keep = {}
    for key, value in attrs.items():
        if key.startswith(("TOOLS_", "TOOLB_", "INPS_", "INPB_", "INPI_ClipControl", "INPID_")):
            keep[key] = repr(value) if not isinstance(value, (str, int, float, bool, type(None))) else value
    return keep


def parse_serialized_clip(text: str) -> dict[str, Any]:
    fields = {}
    for key in ("Filename", "FormatID", "Length", "Saving", "LengthSetManually", "TrimIn", "TrimOut", "GlobalStart", "GlobalEnd"):
        match = re.search(rf"{key}\\s*=\\s*([^,\\n}}]+)", text)
        if match:
            fields[key] = match.group(1).strip().strip('"')
    return fields


def safe(fn: Any) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"


def case_reference_selected(out_dir: Path, reference_name: str) -> dict[str, Any]:
    fusion = fusion_app()
    comp = fusion.GetCurrentComp()
    if not comp:
        return {"case": "reference_selected", "status": "no_active_comp"}
    savers = comp.GetToolList(False, "Saver") or {}
    candidates = []
    for saver in savers.values():
        name = saver.GetAttrs("TOOLS_Name")
        selected = bool(saver.GetAttrs("TOOLB_Selected"))
        if (reference_name and name == reference_name) or (not reference_name and selected):
            candidates.append(saver)
    if not candidates:
        return {"case": "reference_selected", "status": "needs_manual_reference", "available_savers": [s.GetAttrs("TOOLS_Name") for s in savers.values()]}
    saver = candidates[0]
    path = out_dir / "reference_selected.comp"
    comp.Save(str(path))
    return {
        "case": "reference_selected",
        "status": "captured",
        "comp_path": str(path),
        "saver_state": saver_state(saver),
        "serialized_clip": parse_serialized_clip(path.read_text(errors="replace")),
    }


def case_setinput_locked(out_dir: Path, _reference_name: str) -> dict[str, Any]:
    return standard_case(out_dir, "setinput_locked", "setinput")


def case_addtool_settings_locked(out_dir: Path, _reference_name: str) -> dict[str, Any]:
    return standard_case(out_dir, "addtool_settings_locked", "addtool_settings")


def case_indexed_clip_locked(out_dir: Path, _reference_name: str) -> dict[str, Any]:
    return standard_case(out_dir, "indexed_clip_locked", "indexed")


def case_format_then_indexed(out_dir: Path, _reference_name: str) -> dict[str, Any]:
    return standard_case(out_dir, "format_then_indexed", "format_then_indexed")


def case_clip_save_reload_render(out_dir: Path, _reference_name: str) -> dict[str, Any]:
    label = "clip_save_reload_render"
    clip = str(out_dir / f"{label}.exr")
    comp = new_comp()
    _bg, saver = create_bg_saver(comp, clip, mode="indexed")
    initial_path = out_dir / f"{label}_before_reload.comp"
    comp.Save(str(initial_path))
    fusion = fusion_app()
    reloaded = fusion.LoadComp(str(initial_path), True, True, False)
    if not reloaded:
        return {"case": label, "status": "load_failed", "initial_comp_path": str(initial_path)}
    saver = next(iter((reloaded.GetToolList(False, "Saver") or {}).values()))
    return {"case": label, "status": "completed", **render_and_capture(reloaded, saver, out_dir, label, clip)}


def standard_case(out_dir: Path, label: str, mode: str) -> dict[str, Any]:
    clip = str(out_dir / f"{label}.exr")
    comp = new_comp()
    _bg, saver = create_bg_saver(comp, clip, mode=mode)
    return {"case": label, "status": "completed", **render_and_capture(comp, saver, out_dir, label, clip)}


CASES = {
    "reference_selected": case_reference_selected,
    "setinput_locked": case_setinput_locked,
    "addtool_settings_locked": case_addtool_settings_locked,
    "indexed_clip_locked": case_indexed_clip_locked,
    "format_then_indexed": case_format_then_indexed,
    "clip_save_reload_render": case_clip_save_reload_render,
}


if __name__ == "__main__":
    raise SystemExit(main())
