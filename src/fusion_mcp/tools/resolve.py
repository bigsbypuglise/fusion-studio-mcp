"""DaVinci Resolve bridge tools (v0.5 Phase 5).

All tools act on the project that is open in Resolve, on its current timeline unless a
``timeline_name`` is given. Timeline items are addressed by ``item_id`` (TimelineItem
``GetUniqueId``), as listed by ``resolve_list_fusion_comps``.

Confirmed on Resolve Studio 21.2.1 (see FUSION_API_NOTES.md):

- ``ImportFusionComp`` replaces the contents of the item's active comp (the one last
  loaded) and only creates a comp when the item has none. It never adds one, whatever the
  API reference says. So ``resolve_import_fusion_comp`` adds a fresh comp first, and only
  replaces an existing comp with ``replace=true``, after exporting a backup.
- A comp built in Fusion Studio has no ``MediaOut``, so the timeline shows black until a
  MediaOut is wired (``media_out_from``).
- A Fusion "Render completed!" box blocks Resolve's whole scripting API until dismissed.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

from fusion_mcp import resolve_bridge as rb
from fusion_mcp.dialogs import RESOLVE_IMAGE, dialog_contents, resolve_modal_state
from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import plain_value, safe_call
from fusion_mcp.png import channel_stats
from fusion_mcp.safety import add_tool_detached, composition_edit_scope

MAGIC_MASK_MODES = {"forward": "F", "backward": "B", "bidirectional": "BI"}
DEFAULT_COMP_TOOL_PREFIXES = ("MediaIn", "MediaOut")
TERMINAL_REFRAME_STATES = {"Complete", "Completed", "Failed", "Cancelled", "Canceled"}


def _bad(operation: str, code: str, message: str, fix: str, cause: str | None = None) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code=code,
        error_message=message,
        likely_cause=cause or "The request did not match what Resolve has.",
        suggested_fix=fix,
    )


def _confirm_required(operation: str, what: str) -> dict[str, Any]:
    return _bad(operation, "CONFIRMATION_REQUIRED", f"{what} Pass confirm=true to run it.",
                "Re-run with confirm=true.", "This changes the Resolve project and cannot be undone by this tool.")


def _resolve(operation: str) -> tuple[Any | None, Any | None, dict[str, Any] | None]:
    """(resolve, current project) or a failure."""

    state = resolve_modal_state()
    if state.get("modal_open"):
        contents = dialog_contents(image=RESOLVE_IMAGE)
        return None, None, failure(
            operation=operation,
            error_code="RESOLVE_BLOCKED_BY_DIALOG",
            error_message=f"Resolve is showing a modal dialog {[d['title'] for d in state.get('dialogs', [])]}; "
                          "Resolve's scripting calls fail until it is closed.",
            likely_cause="A message box (for example Fusion's 'Render completed!') or a prompt is open in Resolve.",
            suggested_fix="Read and close the dialog in Resolve, then retry.",
        ) | {"dialogs": state.get("dialogs", []), "dialog_contents": contents}
    try:
        resolve = rb.connect_to_resolve()
    except Exception as exc:  # noqa: BLE001 - bridge import errors are not standard
        return None, None, _bad(operation, "FUSION_SCRIPT_IMPORT_FAILED", f"{type(exc).__name__}: {exc}",
                                "Set FUSION_SCRIPT_LIB to the folder holding fusionscript.")
    if not resolve:
        return None, None, _bad(
            operation, "RESOLVE_NOT_RUNNING", "Could not connect to DaVinci Resolve.",
            "Start Resolve Studio and set Preferences > System > General > External scripting using to Local.",
            "Resolve is closed, still loading, showing a modal dialog, or external scripting is off "
            "(external scripting needs Resolve Studio).",
        )
    project = rb.current_project(resolve)
    if project is None:
        return resolve, None, _bad(operation, "NO_RESOLVE_PROJECT", "Resolve has no current project.",
                                   "Open a project in Resolve.")
    return resolve, project, None


def _timeline(operation: str, project: Any, timeline_name: str | None) -> tuple[Any | None, dict[str, Any] | None]:
    timeline = rb.find_timeline(project, timeline_name)
    if timeline is None:
        what = f"No timeline named {timeline_name!r}." if timeline_name else "The project has no current timeline."
        return None, _bad(operation, "TIMELINE_NOT_FOUND", what, "Open a timeline or pass timeline_name.")
    return timeline, None


def _item(operation: str, item_id: str, timeline_name: str | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Context dict {resolve, project, timeline, item, track} or a failure."""

    resolve, project, error = _resolve(operation)
    if error:
        return None, error
    timeline, error = _timeline(operation, project, timeline_name)
    if error:
        return None, error
    if not isinstance(item_id, str) or not item_id:
        return None, _bad(operation, "INVALID_ITEM_ID", "item_id must be a timeline item id string.",
                          "List items with resolve_list_fusion_comps.")
    item, track = rb.find_item(timeline, item_id)
    if item is None:
        return None, _bad(operation, "ITEM_NOT_FOUND", f"No video item {item_id!r} on timeline "
                          f"{safe_call(timeline, 'GetName')!r}.", "List items with resolve_list_fusion_comps.")
    return {"resolve": resolve, "project": project, "timeline": timeline, "item": item, "track": track}, None


def _context(ctx: dict[str, Any]) -> dict[str, Any]:
    return {
        "project": safe_call(ctx["project"], "GetName"),
        "timeline": safe_call(ctx["timeline"], "GetName"),
        "item": rb.item_summary(ctx["item"], ctx["track"]),
    }


def _is_default_comp(comp: Any) -> bool:
    return all(name.startswith(DEFAULT_COMP_TOOL_PREFIXES) for name in rb.comp_tool_names(comp))


def _backup_path(item_name: str, comp_name: str) -> Path:
    folder = Path(tempfile.gettempdir()) / "fusion_mcp_backups"
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in f"{item_name}_{comp_name}")
    return folder / f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}.comp"


def _wire_media_out(comp: Any, node_name: str) -> tuple[dict[str, Any] | None, str | None]:
    """Connect node_name's Output to the comp's MediaOut, adding one if needed."""

    source = safe_call(comp, "FindTool", node_name)
    output = getattr(source, "Output", None) if source is not None else None
    if output is None:
        return None, f"No node {node_name!r} with an Output in the imported comp."
    tools = (safe_call(comp, "GetToolList", False) or {}).values()
    media_out = next((t for t in tools if safe_call(t, "GetAttrs", "TOOLS_RegID") == "MediaOut"), None)
    with composition_edit_scope(comp, f"Wire {node_name} to MediaOut"):
        added = media_out is None
        if added:
            media_out = add_tool_detached(comp, "MediaOut")
        connected = bool(media_out is not None and media_out.Input.ConnectTo(output))
    if not connected:
        return None, f"Could not connect {node_name} to MediaOut."
    return {"node": safe_call(media_out, "GetAttrs", "TOOLS_Name"), "source": node_name, "added": added}, None


# --------------------------------------------------------------------------- status and listing


def resolve_get_status() -> dict[str, Any]:
    """Resolve's product and version, current page, project and timeline, and which comp the
    fusion_* tools target (Fusion Studio by default)."""

    operation = "resolve_get_status"
    resolve, project, error = _resolve(operation)
    if error and error["error_code"] != "NO_RESOLVE_PROJECT":
        return error | {"fusion_target": rb.target_summary()}
    timeline = safe_call(project, "GetCurrentTimeline") if project is not None else None
    items = rb.timeline_items(timeline) if timeline is not None else []
    return {
        "success": True,
        "operation": operation,
        "product": safe_call(resolve, "GetProductName"),
        "version": safe_call(resolve, "GetVersionString"),
        "page": safe_call(resolve, "GetCurrentPage"),
        "project": safe_call(project, "GetName") if project is not None else None,
        "timeline": {
            "name": safe_call(timeline, "GetName"),
            "video_items": len(items),
            "items_with_fusion_comps": sum(1 for _, _, item in items if rb.comp_names(item)),
            "playhead": safe_call(timeline, "GetCurrentTimecode"),
        } if timeline is not None else None,
        "fusion_target": rb.target_summary(),
        "warnings": [] if project is not None else ["Resolve has no current project."],
    }


def resolve_list_fusion_comps(timeline_name: str | None = None, item_id: str | None = None,
                              include_tools: bool = False) -> dict[str, Any]:
    """List video items on the timeline with their Fusion comps (names, and node names when
    include_tools=true). Items without comps are listed too; their comps list is empty."""

    operation = "resolve_list_fusion_comps"
    _, project, error = _resolve(operation)
    if error:
        return error
    timeline, error = _timeline(operation, project, timeline_name)
    if error:
        return error
    items = []
    for _, track, item in rb.timeline_items(timeline):
        summary = rb.item_summary(item, track)
        if item_id and summary["item_id"] != item_id:
            continue
        if include_tools:
            summary["comp_tools"] = {
                name: rb.comp_tool_names(safe_call(item, "GetFusionCompByName", name))
                for name in summary["fusion_comps"]
            }
        items.append(summary)
    if item_id and not items:
        return _bad(operation, "ITEM_NOT_FOUND", f"No video item {item_id!r}.", "Omit item_id to list all items.")
    return {
        "success": True,
        "operation": operation,
        "project": safe_call(project, "GetName"),
        "timeline": safe_call(timeline, "GetName"),
        "items": items,
        "fusion_target": rb.target_summary(),
    }


# --------------------------------------------------------------------------- comps


def resolve_load_fusion_comp(item_id: str, comp_name: str, timeline_name: str | None = None) -> dict[str, Any]:
    """Make comp_name the item's active comp (what the Fusion page shows for that item, and
    the comp a plain ImportFusionComp would replace)."""

    operation = "resolve_load_fusion_comp"
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    if comp_name not in rb.comp_names(ctx["item"]):
        return _bad(operation, "COMP_NOT_FOUND", f"No comp {comp_name!r} on this item.",
                    f"Use one of {rb.comp_names(ctx['item'])}.")
    comp = safe_call(ctx["item"], "LoadFusionCompByName", comp_name)
    if comp is None:
        return _bad(operation, "LOAD_FAILED", f"Resolve did not load {comp_name!r}.", "Check Resolve for a dialog.")
    return {"success": True, "operation": operation, **_context(ctx), "comp_name": comp_name,
            "tools": rb.comp_tool_names(comp)}


def resolve_import_fusion_comp(
    path: str,
    item_id: str | None = None,
    comp_name: str | None = None,
    new_item: bool = False,
    replace: bool = False,
    media_out_from: str | None = None,
    timeline_name: str | None = None,
) -> dict[str, Any]:
    """Import a .comp file (for example one built and saved in Fusion Studio) onto a timeline item.

    new_item=true inserts a Fusion Composition item at the playhead and imports into it.
    Otherwise, on item_id: with no comp_name a new comp is added to the item (nothing is
    replaced); with comp_name that comp's contents are replaced, which needs replace=true
    when it holds more than MediaIn/MediaOut, and is backed up to a .comp first.
    media_out_from wires that node to a MediaOut so the timeline shows the comp (a comp from
    Fusion Studio has none)."""

    operation = "resolve_import_fusion_comp"
    source = Path(str(path)).expanduser()
    if source.suffix.lower() != ".comp" or not source.is_file():
        return _bad(operation, "COMP_FILE_NOT_FOUND", f"{source} is not an existing .comp file.",
                    "Save the comp from Fusion Studio (fusion_save_comp) and pass its absolute path.")
    if new_item == bool(item_id):
        return _bad(operation, "INVALID_TARGET", "Pass item_id, or new_item=true, not both.",
                    "Use new_item=true to insert a Fusion Composition at the playhead.")
    backup = None
    replaced = None
    if new_item:
        resolve, project, error = _resolve(operation)
        if error:
            return error
        timeline, error = _timeline(operation, project, timeline_name)
        if error:
            return error
        if timeline_name and safe_call(project, "GetCurrentTimeline") is not None and \
                safe_call(safe_call(project, "GetCurrentTimeline"), "GetName") != timeline_name:
            safe_call(project, "SetCurrentTimeline", timeline)
        item = safe_call(timeline, "InsertFusionCompositionIntoTimeline")
        if item is None:
            return _bad(operation, "INSERT_FAILED", "Resolve did not insert a Fusion Composition.",
                        "Open the Edit page with a timeline and retry.")
        item_id = safe_call(item, "GetUniqueId")
        target_name = rb.comp_names(item)[0] if rb.comp_names(item) else None
    ctx, error = _item(operation, str(item_id), timeline_name)
    if error:
        return error
    assert ctx is not None
    item = ctx["item"]
    names = rb.comp_names(item)
    changes: list[dict[str, Any]] = []
    if new_item:
        changes.append({"inserted_item": item_id})
    elif comp_name:
        if comp_name not in names:
            return _bad(operation, "COMP_NOT_FOUND", f"No comp {comp_name!r} on this item.", f"Use one of {names}.")
        existing = safe_call(item, "GetFusionCompByName", comp_name)
        if not _is_default_comp(existing) and not replace:
            return _bad(operation, "COMP_HAS_CONTENT",
                        f"{comp_name!r} has nodes ({', '.join(rb.comp_tool_names(existing))}); importing replaces them.",
                        "Pass replace=true (a backup .comp is exported first), or omit comp_name to add a new comp.",
                        "Resolve's ImportFusionComp replaces the active comp's contents.")
        backup = _backup_path(str(safe_call(item, "GetName")), comp_name)
        if not safe_call(item, "ExportFusionComp", str(backup), rb.comp_index(item, comp_name)) or not backup.exists():
            return _bad(operation, "BACKUP_FAILED", f"Could not back up {comp_name!r} before replacing it.",
                        "Nothing was changed. Check Resolve for a dialog and retry.")
        target_name = comp_name
        replaced = rb.comp_tool_names(existing)
    elif names:
        if safe_call(item, "AddFusionComp") is None:
            return _bad(operation, "ADD_COMP_FAILED", "Resolve did not add a comp to the item.", "Retry in Resolve.")
        target_name = rb.comp_names(item)[-1]
        changes.append({"added_comp": target_name})
    else:
        target_name = None  # the item has no comp: import creates one
    if target_name is not None and safe_call(item, "LoadFusionCompByName", target_name) is None:
        return _bad(operation, "LOAD_FAILED", f"Resolve did not load {target_name!r}.", "Retry.") | {"partial_changes": changes}
    comp = safe_call(item, "ImportFusionComp", str(source))
    if comp is None:
        return _bad(operation, "IMPORT_FAILED", f"Resolve did not import {source.name}.",
                    "Open the file in Fusion Studio to check it.") | {"partial_changes": changes}
    target_name = target_name or rb.comp_names(item)[-1]
    comp = safe_call(item, "GetFusionCompByName", target_name) or comp
    changes.append({"imported_into": target_name, "replaced_tools": replaced})
    media_out = None
    warnings = []
    if media_out_from:
        media_out, problem = _wire_media_out(comp, media_out_from)
        if problem:
            warnings.append(problem)
        else:
            changes.append({"media_out": media_out})
    elif not any(name.startswith("MediaOut") for name in rb.comp_tool_names(comp)):
        warnings.append("The comp has no MediaOut, so the timeline shows black for it; pass media_out_from.")
    return {
        "success": True,
        "operation": operation,
        **_context(ctx),
        "comp_name": target_name,
        "tools": rb.comp_tool_names(comp),
        "media_out": media_out,
        "backup_path": str(backup) if backup else None,
        "changes": changes,
        "warnings": warnings,
    }


def resolve_export_fusion_comp(item_id: str, comp_name: str, path: str, allow_overwrite: bool = False,
                               timeline_name: str | None = None) -> dict[str, Any]:
    """Export one of an item's comps to a .comp file, for example to open it in Fusion Studio."""

    operation = "resolve_export_fusion_comp"
    target = Path(str(path)).expanduser()
    if target.suffix.lower() != ".comp" or not target.parent.is_dir():
        return _bad(operation, "INVALID_OUTPUT_PATH", f"{target} must be a .comp path in an existing folder.",
                    "Pass an absolute .comp path whose folder exists.")
    if target.exists() and not allow_overwrite:
        return _bad(operation, "OUTPUT_ALREADY_EXISTS", f"{target} exists.", "Pass allow_overwrite=true or a new path.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    index = rb.comp_index(ctx["item"], comp_name)
    if index is None:
        return _bad(operation, "COMP_NOT_FOUND", f"No comp {comp_name!r} on this item.",
                    f"Use one of {rb.comp_names(ctx['item'])}.")
    ok = safe_call(ctx["item"], "ExportFusionComp", str(target), index)
    if not ok or not target.is_file():
        return _bad(operation, "EXPORT_FAILED", f"Resolve did not write {target.name}.", "Check the folder is writable.")
    return {"success": True, "operation": operation, **_context(ctx), "comp_name": comp_name, "path": str(target),
            "bytes": target.stat().st_size,
            "tools": rb.comp_tool_names(safe_call(ctx["item"], "GetFusionCompByName", comp_name))}


def resolve_target_fusion_page_comp(item_id: str | None = None, comp_name: str | None = None,
                                    timeline_name: str | None = None, clear: bool = False,
                                    load: bool = True) -> dict[str, Any]:
    """Point every fusion_* tool at one comp on a Resolve timeline item, or back at Fusion
    Studio with clear=true. While set, fusion_new_comp / fusion_open_comp refuse."""

    operation = "resolve_target_fusion_page_comp"
    previous = rb.target_summary()
    if clear:
        rb.set_target(None)
        return {"success": True, "operation": operation, "fusion_target": rb.target_summary(), "previous": previous}
    if not item_id or not comp_name:
        return _bad(operation, "INVALID_TARGET", "Pass item_id and comp_name, or clear=true.",
                    "List them with resolve_list_fusion_comps.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    comp = safe_call(ctx["item"], "GetFusionCompByName", comp_name)
    if comp is None:
        return _bad(operation, "COMP_NOT_FOUND", f"No comp {comp_name!r} on this item.",
                    f"Use one of {rb.comp_names(ctx['item'])}.")
    if load:
        safe_call(ctx["item"], "LoadFusionCompByName", comp_name)
    rb.set_target(rb.ResolveTarget(
        project_name=str(safe_call(ctx["project"], "GetName")),
        timeline_name=str(safe_call(ctx["timeline"], "GetName")),
        item_id=item_id,
        item_name=str(safe_call(ctx["item"], "GetName")),
        comp_name=comp_name,
    ))
    try:
        rb.resolve_target_comp()
    except rb.FusionTargetError as exc:
        rb.set_target(None)
        return exc.as_failure(operation)
    return {
        "success": True,
        "operation": operation,
        **_context(ctx),
        "comp_name": comp_name,
        "tools": rb.comp_tool_names(comp),
        "fusion_target": rb.target_summary(),
        "previous": previous,
        "warnings": ["fusion_* tools now edit this Resolve comp until resolve_target_fusion_page_comp(clear=true)."],
    }


def resolve_insert_fusion_composition(timeline_name: str | None = None) -> dict[str, Any]:
    """Insert an empty Fusion Composition item at the playhead (track 1 of the timeline)."""

    operation = "resolve_insert_fusion_composition"
    _, project, error = _resolve(operation)
    if error:
        return error
    timeline, error = _timeline(operation, project, timeline_name)
    if error:
        return error
    item = safe_call(timeline, "InsertFusionCompositionIntoTimeline")
    if item is None:
        return _bad(operation, "INSERT_FAILED", "Resolve did not insert a Fusion Composition.",
                    "Make the timeline current in Resolve (Edit page) and retry.")
    item_id = safe_call(item, "GetUniqueId")
    _, track = rb.find_item(timeline, item_id)
    return {"success": True, "operation": operation, "timeline": safe_call(timeline, "GetName"),
            "item": rb.item_summary(item, track), "changes": [{"inserted_item": item_id}]}


def resolve_create_fusion_clip(item_ids: list[str], confirm: bool = False,
                               timeline_name: str | None = None) -> dict[str, Any]:
    """Combine timeline items into one Fusion clip (Resolve's New Fusion Clip). The clip's comp
    lives in the media pool, so the new item lists no comps of its own."""

    operation = "resolve_create_fusion_clip"
    if not isinstance(item_ids, list) or not item_ids or not all(isinstance(i, str) for i in item_ids):
        return _bad(operation, "INVALID_ITEM_ID", "item_ids must be a non-empty list of item ids.",
                    "List items with resolve_list_fusion_comps.")
    if not confirm:
        return _confirm_required(operation, f"This replaces {len(item_ids)} timeline item(s) with one Fusion clip.")
    _, project, error = _resolve(operation)
    if error:
        return error
    timeline, error = _timeline(operation, project, timeline_name)
    if error:
        return error
    items = []
    for item_id in item_ids:
        item, _ = rb.find_item(timeline, item_id)
        if item is None:
            return _bad(operation, "ITEM_NOT_FOUND", f"No video item {item_id!r}.", "List items with resolve_list_fusion_comps.")
        items.append(item)
    clip = safe_call(timeline, "CreateFusionClip", items)
    if clip is None:
        return _bad(operation, "FUSION_CLIP_FAILED", "Resolve did not create a Fusion clip.",
                    "Pick adjacent clips on one track and retry.")
    clip_id = safe_call(clip, "GetUniqueId")
    _, track = rb.find_item(timeline, clip_id)
    return {"success": True, "operation": operation, "timeline": safe_call(timeline, "GetName"),
            "item": rb.item_summary(clip, track), "replaced_items": item_ids,
            "changes": [{"fusion_clip": clip_id, "replaced_items": item_ids}]}


# --------------------------------------------------------------------------- clip operations


def resolve_create_magic_mask(item_id: str, mode: str = "forward", confirm: bool = False,
                              timeline_name: str | None = None) -> dict[str, Any]:
    """Run the Color page Magic Mask analysis on an item (forward, backward or bidirectional).
    The scripting API cannot place Magic Mask strokes: draw them on the item's Color page node
    first. Without strokes Resolve returns False and this reports MAGIC_MASK_FAILED."""

    operation = "resolve_create_magic_mask"
    code = MAGIC_MASK_MODES.get(mode)
    if code is None:
        return _bad(operation, "INVALID_MODE", f"Unknown mode {mode!r}.", f"Use one of {sorted(MAGIC_MASK_MODES)}.")
    if not confirm:
        return _confirm_required(operation, "Magic Mask analysis replaces the tracked mask on this item.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    if not safe_call(ctx["item"], "CreateMagicMask", code):
        return _bad(operation, "MAGIC_MASK_FAILED", "Resolve's CreateMagicMask returned False.",
                    "Draw Magic Mask strokes on the item's Color page node, then retry.",
                    "No Magic Mask strokes exist on the item (scripts cannot draw them), or the Neural Engine "
                    "is unavailable.") | {"context": _context(ctx)}
    return {"success": True, "operation": operation, **_context(ctx), "mode": mode, "changes": [{"magic_mask": mode}]}


def resolve_regenerate_magic_mask(item_id: str, confirm: bool = False, timeline_name: str | None = None) -> dict[str, Any]:
    """Re-run the Color page Magic Mask on an item that already has one (strokes drawn in Resolve)."""

    operation = "resolve_regenerate_magic_mask"
    if not confirm:
        return _confirm_required(operation, "Regenerating replaces the tracked Magic Mask on this item.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    if not safe_call(ctx["item"], "RegenerateMagicMask"):
        return _bad(operation, "MAGIC_MASK_FAILED", "Resolve's RegenerateMagicMask returned False.",
                    "Create the Magic Mask on the Color page first.",
                    "The item has no Magic Mask with strokes.") | {"context": _context(ctx)}
    return {"success": True, "operation": operation, **_context(ctx), "changes": [{"magic_mask": "regenerated"}]}


def resolve_stabilize_clip(item_id: str, confirm: bool = False, timeline_name: str | None = None) -> dict[str, Any]:
    """Stabilise a clip with the Inspector's stabiliser at its current settings (Resolve's
    defaults smooth the camera rather than lock it; the settings are not scriptable)."""

    operation = "resolve_stabilize_clip"
    if not confirm:
        return _confirm_required(operation, "Stabilising changes how this clip is framed.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    if not safe_call(ctx["item"], "Stabilize"):
        return _bad(operation, "STABILIZE_FAILED", "Resolve's Stabilize returned False.",
                    "Stabilise a media clip (not a generator or Fusion composition).") | {"context": _context(ctx)}
    return {"success": True, "operation": operation, **_context(ctx), "changes": [{"stabilized": True}],
            "warnings": ["Stabiliser settings (mode, smoothing, zoom) are not scriptable; Resolve's current settings were used."]}


def resolve_smart_reframe(item_id: str, confirm: bool = False, wait: bool = True, timeout_s: float = 120.0,
                          timeline_name: str | None = None) -> dict[str, Any]:
    """Smart Reframe a clip so its subject stays in frame on a timeline of another aspect ratio
    (for example a vertical timeline). It needs the timeline's mismatched-resolution setting to
    crop (scaleToCrop); with scale-to-fit the whole clip is shown and nothing moves."""

    operation = "resolve_smart_reframe"
    if not confirm:
        return _confirm_required(operation, "Smart Reframe changes how this clip is framed.")
    ctx, error = _item(operation, item_id, timeline_name)
    if error:
        return error
    assert ctx is not None
    warnings = []
    mismatch = safe_call(ctx["timeline"], "GetSetting", "timelineInputResMismatchBehavior")
    if mismatch and mismatch != "scaleToCrop":
        warnings.append(f"The timeline's mismatched-resolution setting is {mismatch!r}; Smart Reframe only "
                        "moves the frame when it is 'scaleToCrop'.")
    if not safe_call(ctx["item"], "SmartReframe"):
        return _bad(operation, "SMART_REFRAME_FAILED", "Resolve's SmartReframe returned False.",
                    "Use a media clip on a timeline whose aspect ratio differs from the clip's.") | {"context": _context(ctx)}
    status: Any = None
    if wait:
        deadline = time.time() + float(timeout_s)
        while time.time() < deadline:
            status = plain_value(safe_call(ctx["project"], "GetSmartReframeStatus"))
            if not isinstance(status, dict) or status.get("JobStatus") in TERMINAL_REFRAME_STATES:
                break
            time.sleep(0.5)
    state = status.get("JobStatus") if isinstance(status, dict) else None
    if wait and state not in TERMINAL_REFRAME_STATES:
        warnings.append(f"Smart Reframe was still running after {timeout_s} s.")
    if state in {"Failed", "Cancelled", "Canceled"}:
        return _bad(operation, "SMART_REFRAME_FAILED", f"Smart Reframe ended as {state}.", "Retry in Resolve.") | {"status": status}
    return {"success": True, "operation": operation, **_context(ctx), "status": status,
            "changes": [{"smart_reframe": state or "started"}], "warnings": warnings}


def resolve_export_frame(frame: int, path: str, item_id: str | None = None, max_dimension: int = 0,
                         allow_overwrite: bool = False, timeline_name: str | None = None) -> dict[str, Any]:
    """Render one frame of the timeline (frame offset from the timeline start) or of an item
    (offset from the item start) to a .png or .jpg file, and return per-channel stats for PNGs.
    Use it to check a Resolve edit by its rendered pixels."""

    operation = "resolve_export_frame"
    target = Path(str(path)).expanduser()
    if target.suffix.lower() not in {".png", ".jpg", ".jpeg"} or not target.parent.is_dir():
        return _bad(operation, "INVALID_OUTPUT_PATH", f"{target} must be a .png/.jpg path in an existing folder.",
                    "Pass an absolute image path whose folder exists.")
    if target.exists() and not allow_overwrite:
        return _bad(operation, "OUTPUT_ALREADY_EXISTS", f"{target} exists.", "Pass allow_overwrite=true or a new path.")
    if not isinstance(frame, int) or frame < 0:
        return _bad(operation, "INVALID_FRAME", "frame must be a whole number >= 0 (an offset).", "Pass e.g. frame=0.")
    options: dict[str, Any] = {"outputType": "file", "filePath": str(target)}
    if max_dimension:
        options["maxDimension"] = int(max_dimension)
    if item_id:
        ctx, error = _item(operation, item_id, timeline_name)
        if error:
            return error
        assert ctx is not None
        source, where = ctx["item"], _context(ctx)
    else:
        _, project, error = _resolve(operation)
        if error:
            return error
        timeline, error = _timeline(operation, project, timeline_name)
        if error:
            return error
        source, where = timeline, {"project": safe_call(project, "GetName"), "timeline": safe_call(timeline, "GetName")}
    result = plain_value(safe_call(source, "ExportFrame", frame, options))
    if not (isinstance(result, dict) and result.get("success")) or not target.is_file():
        return _bad(operation, "EXPORT_FRAME_FAILED", f"Resolve did not write frame {frame}.",
                    "Check the frame is inside the item or timeline.") | {"result": result}
    stats = channel_stats(target) if target.suffix.lower() == ".png" else None
    return {"success": True, "operation": operation, **where, "frame": frame, "path": str(target),
            "width": result.get("width"), "height": result.get("height"), "stats": stats}
