"""Tool settings escape hatch: read, apply and paste Fusion settings tables.

Fusion's settings tables (what ``tool.SaveSettings()`` returns and ``.setting``
files contain) are the only scriptable route for several data types confirmed in
Phase 0: B-spline mask points, Magic Mask strokes and imported tracker paths.
JSON cannot carry integer or float table keys, so responses use string keys and
``to_fusion_table`` converts them back before ``LoadSettings`` / ``Paste``.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import attrs_for, composition_summary, plain_value, safe_call
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.editing import _active_comp, _find_tool, _node_not_found, _tool_name

_INT_KEY = re.compile(r"^-?\d+$")
_FLOAT_KEY = re.compile(r"^-?\d+\.\d+$")


def to_json_table(value: Any) -> Any:
    """Fusion settings table -> JSON-safe structure (string keys, plain values)."""

    if isinstance(value, dict):
        return {str(key): to_json_table(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_table(item) for item in value]
    return plain_value(value)


def to_fusion_table(value: Any) -> Any:
    """JSON-safe structure -> Fusion settings table (numeric string keys become numbers)."""

    if isinstance(value, dict):
        result: dict[Any, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and _INT_KEY.match(key):
                new_key: Any = int(key)
            elif isinstance(key, str) and _FLOAT_KEY.match(key):
                new_key = float(key)
            else:
                new_key = key
            result[new_key] = to_fusion_table(item)
        return result
    if isinstance(value, list):
        return [to_fusion_table(item) for item in value]
    return value


def save_settings(tool: Any) -> dict[str, Any] | None:
    saved = safe_call(tool, "SaveSettings")
    if not isinstance(saved, dict) or not isinstance(saved.get("Tools"), dict):
        return None
    return saved


def _input_states(tool_table: dict[str, Any]) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    for input_id, entry in (tool_table.get("Inputs") or {}).items():
        if not isinstance(entry, dict):
            continue
        if entry.get("SourceOp"):
            states[str(input_id)] = {"kind": "linked", "source_op": entry.get("SourceOp"), "source": entry.get("Source")}
        elif entry.get("Expression"):
            states[str(input_id)] = {"kind": "expression", "expression": entry.get("Expression")}
        else:
            states[str(input_id)] = {"kind": "value", "value": to_json_table(entry.get("Value"))}
    return states


def _diff_inputs(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    changes = []
    for input_id in sorted(set(before) | set(after)):
        old, new = before.get(input_id), after.get(input_id)
        if json.dumps(old, sort_keys=True, default=repr) != json.dumps(new, sort_keys=True, default=repr):
            changes.append({"input": input_id, "before": old, "after": new})
    return changes


def _tool_entry(
    table: dict[str, Any], tool_name: str, tool_type: str | None
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Accept {"Tools": {...}} or a bare tool table; return (full table, the tool's entry)."""

    if isinstance(table.get("Tools"), dict):
        tools = table["Tools"]
        if tool_name in tools:
            return table, tools[tool_name]
        same_type = [
            name for name, entry in tools.items() if isinstance(entry, dict) and entry.get("__ctor") == tool_type
        ]
        if len(same_type) == 1:
            # Settings saved from another tool of the same type. Its SourceOp links name
            # the *other* tool's modifiers, so keep only static values; linking this tool to
            # someone else's animation would be a silent, surprising change.
            entry = dict(tools[same_type[0]])
            entry["Inputs"] = {
                key: value
                for key, value in (entry.get("Inputs") or {}).items()
                if not (isinstance(value, dict) and value.get("SourceOp"))
            }
            return {"Tools": {tool_name: entry}}, entry
        return None
    if "Inputs" in table or "__ctor" in table:
        return {"Tools": {tool_name: table}}, table
    return None


def _merged_table(current: dict[str, Any], requested: dict[str, Any], tool_name: str) -> dict[str, Any]:
    """Overlay a (possibly partial) requested table on the tool's current settings.

    ``LoadSettings`` resets every input missing from the table to its default
    (live-confirmed: loading only ``Width`` on a RectangleMask dropped its animated
    ``Center`` link). Merging onto the current table makes a partial table change
    only the inputs it names.
    """

    tools = copy.deepcopy(current.get("Tools") or {})
    for name, entry in (requested.get("Tools") or {}).items():
        base = tools.get(name)
        if not isinstance(base, dict) or not isinstance(entry, dict):
            tools[name] = copy.deepcopy(entry)
            continue
        merged = {**base, **{key: value for key, value in entry.items() if key != "Inputs"}}
        merged["Inputs"] = {**(base.get("Inputs") or {}), **(entry.get("Inputs") or {})}
        tools[name] = merged
    return {**requested, "Tools": tools}


def fusion_get_tool_settings(node_name: str, include_animation: bool = True) -> dict[str, Any]:
    operation = "fusion_get_tool_settings"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)

    saved = save_settings(tool)
    if saved is None:
        return failure(
            operation=operation,
            error_code="SAVE_SETTINGS_FAILED",
            error_message="tool.SaveSettings() did not return a settings table.",
            likely_cause="The Fusion Python bridge could not convert the table.",
            suggested_fix="Check that fusion_mcp.fusion_connection was imported (it installs the OrderedDict bridge fix).",
        )
    name = _tool_name(tool) or node_name
    tools = saved["Tools"]
    if not include_animation:
        tools = {name: tools.get(name)}
    tool_entry = tools.get(name) or {}
    return {
        "success": True,
        "operation": operation,
        "node_name": name,
        "tool_type": attrs_for(tool).get("TOOLS_RegID"),
        "settings": {"Tools": to_json_table(tools)},
        "included_tools": sorted(tools),
        "linked_inputs": {
            key: value for key, value in _input_states(tool_entry).items() if value["kind"] == "linked"
        },
        "warnings": [],
        "errors": [],
        "summary": f"Read settings for {name} ({len(tools)} table entries incl. modifiers).",
    }


def fusion_apply_tool_settings(
    node_name: str,
    settings: dict[str, Any],
    replace: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Apply a settings table to an existing tool with tool.LoadSettings().

    LoadSettings updates the tool and any modifiers in the table that already
    exist; it does not create new modifiers (use fusion_paste_settings for that).
    Changing an input that is currently animated or linked needs replace=true.
    """

    operation = "fusion_apply_tool_settings"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    _, tool = _find_tool(comp, node_name)
    if not tool:
        return _node_not_found(operation, node_name, comp)
    if not isinstance(settings, dict) or not settings:
        return failure(
            operation=operation,
            error_code="INVALID_SETTINGS",
            error_message="settings must be a non-empty object.",
            likely_cause="The settings argument was empty or not an object.",
            suggested_fix="Pass the 'settings' object returned by fusion_get_tool_settings, edited as needed.",
        )

    name = _tool_name(tool) or node_name
    resolved = _tool_entry(to_fusion_table(copy.deepcopy(settings)), name, attrs_for(tool).get("TOOLS_RegID"))
    if resolved is None:
        return failure(
            operation=operation,
            error_code="SETTINGS_TOOL_NOT_FOUND",
            error_message=f"The settings table has no entry for {name!r} and no single tool entry to apply.",
            likely_cause="The table belongs to several unrelated tools.",
            suggested_fix="Pass {'Tools': {'<node_name>': {...}}} or the output of fusion_get_tool_settings.",
        )
    table, entry = resolved
    current = save_settings(tool)
    if current is None:
        return failure(
            operation=operation,
            error_code="SAVE_SETTINGS_FAILED",
            error_message="Could not read the tool's current settings for the before/after diff.",
            likely_cause="The Fusion Python bridge could not convert the table.",
            suggested_fix="Retry; if it persists, restart Fusion.",
        )
    current_entry = current["Tools"].get(name) or {}
    before = _input_states(current_entry)
    requested_inputs = _input_states(entry)
    planned = [change for change in _diff_inputs(before, {**before, **requested_inputs}) if change["input"] in requested_inputs]
    animated_hits = [
        change["input"]
        for change in planned
        if (change["before"] or {}).get("kind") in {"linked", "expression"}
    ]
    requested_ctor = entry.get("__ctor")
    current_ctor = current_entry.get("__ctor")
    if requested_ctor and current_ctor and requested_ctor != current_ctor:
        return failure(
            operation=operation,
            error_code="SETTINGS_TOOL_TYPE_MISMATCH",
            error_message=f"Settings are for {requested_ctor!r} but {name} is {current_ctor!r}.",
            likely_cause="The table was saved from a different tool type.",
            suggested_fix="Apply settings saved from the same tool type, or use fusion_paste_settings to create a new tool.",
        )
    if animated_hits and not replace:
        return failure(
            operation=operation,
            error_code="ANIMATED_INPUT_REPLACE_REQUIRED",
            error_message=f"These inputs are animated, linked or expression-driven: {animated_hits}.",
            likely_cause="Applying the settings would replace existing animation or links.",
            suggested_fix="Pass replace=true if replacing them is intended.",
        ) | {"planned_changes": planned}

    if dry_run:
        return {
            "success": True,
            "operation": operation,
            "dry_run": True,
            "node_name": name,
            "planned_changes": planned,
            "warnings": [],
            "errors": [],
            "summary": f"Dry run: {len(planned)} input change(s) planned for {name}.",
        }

    try:
        with composition_edit_scope(comp, f"Apply settings to {name}"):
            result = safe_call(tool, "LoadSettings", _merged_table(current, table, name))
            if result is False:
                raise RuntimeError("Fusion returned false from tool.LoadSettings(settings).")
    except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
        return failure(
            operation=operation,
            error_code="APPLY_SETTINGS_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the settings table.",
            suggested_fix="Start from fusion_get_tool_settings output and change only the inputs you need.",
        ) | {"planned_changes": planned}

    after_saved = save_settings(tool)
    after = _input_states((after_saved or {}).get("Tools", {}).get(name) or {})
    applied, renamed = [], []
    for change in _diff_inputs(before, after):
        old, new = change["before"] or {}, change["after"] or {}
        if (
            change["input"] not in requested_inputs
            and old.get("kind") == new.get("kind") == "linked"
            and old.get("source") == new.get("source")
        ):
            # LoadSettings re-creates modifiers under a new name; the animation is kept.
            renamed.append({"input": change["input"], "from": old.get("source_op"), "to": new.get("source_op")})
        else:
            applied.append(change)
    not_applied = [
        change["input"] for change in planned if change["input"] not in {item["input"] for item in applied}
    ]
    warnings = []
    if not_applied:
        warnings.append(
            f"Fusion accepted the table but these inputs did not change: {not_applied}. "
            "Some data types (e.g. new modifiers) need fusion_paste_settings."
        )
    if renamed:
        warnings.append("Fusion re-created these input modifiers under new names (animation kept): "
                        + ", ".join(f"{item['input']}: {item['from']} -> {item['to']}" for item in renamed))
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": name,
        "planned_changes": planned,
        "confirmed_changes": applied,
        "renamed_modifiers": renamed,
        "warnings": warnings,
        "errors": [],
        "summary": f"Applied settings to {name}: {len(applied)} input(s) changed.",
    }


def fusion_paste_settings(settings: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    """Create new tools (and their modifiers) from a settings table with comp.Paste().

    This is the confirmed route for data LoadSettings cannot create: imported
    tracker paths and Magic Mask strokes. Existing tools are never modified;
    Fusion renames pasted tools that clash with existing names.
    """

    operation = "fusion_paste_settings"
    comp, error = _active_comp(operation)
    if error:
        return error
    assert comp is not None
    if not isinstance(settings, dict) or not isinstance(settings.get("Tools"), dict) or not settings["Tools"]:
        return failure(
            operation=operation,
            error_code="INVALID_SETTINGS",
            error_message="settings must be an object with a non-empty 'Tools' table.",
            likely_cause="The settings argument was not a Fusion settings table.",
            suggested_fix="Pass {'Tools': {'Name': {'__ctor': 'ToolID', 'Inputs': {...}}, ...}}.",
        )
    table = to_fusion_table(copy.deepcopy(settings))
    requested = sorted(str(name) for name in table["Tools"])
    if dry_run:
        return {
            "success": True,
            "operation": operation,
            "dry_run": True,
            "requested_tools": requested,
            "warnings": [],
            "errors": [],
            "summary": f"Dry run: would paste {len(requested)} table entr(ies).",
        }

    before = {_tool_name(tool) for tool in (safe_call(comp, "GetToolList", False) or {}).values()}
    try:
        with composition_edit_scope(comp, "Paste settings"):
            # comp.Paste wires the first pasted tool's main input to the active tool
            # (live 21.2), a silent extra connection; clear the active tool first.
            active = getattr(comp, "ActiveTool", None)
            safe_call(comp, "SetActiveTool", None)
            result = safe_call(comp, "Paste", table)
            if active is not None:
                safe_call(comp, "SetActiveTool", active)
            if result is False:
                raise RuntimeError("Fusion returned false from comp.Paste(settings).")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="PASTE_SETTINGS_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the settings table.",
            suggested_fix="Check each entry has a valid '__ctor' tool id and that SourceOp links name entries in the table.",
        )
    created = []
    for tool in (safe_call(comp, "GetToolList", False) or {}).values():
        tool_name = _tool_name(tool)
        if tool_name not in before:
            created.append({"name": tool_name, "tool_type": attrs_for(tool).get("TOOLS_RegID")})
    return {
        "success": bool(created),
        "operation": operation,
        "composition": composition_summary(comp),
        "requested_tools": requested,
        "created_tools": created,
        "warnings": [] if created else ["Fusion reported success but no new tools appeared."],
        "errors": [],
        "summary": f"Pasted {len(created)} new tool(s).",
    }
