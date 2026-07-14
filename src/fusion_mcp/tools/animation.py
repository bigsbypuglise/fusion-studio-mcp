"""Fusion animation and expression control tools."""

from __future__ import annotations

from typing import Any

from fusion_mcp.errors import failure
from fusion_mcp.fusion_connection import (
    attrs_for,
    composition_summary,
    current_time_for,
    plain_value,
    safe_call,
)
from fusion_mcp.safety import composition_edit_scope
from fusion_mcp.tools.editing import (
    _active_comp,
    _ambiguous_input,
    _coerce_input_value,
    _find_input,
    _find_tool,
    _finite_number,
    _input_not_found,
    _node_not_found,
)


UNANIMATABLE_DATA_TYPES = {"Image", "Mask", "Particles", "DataType3D", "Text", "FuID"}
NATIVE_ANIMATION_MODIFIERS = {"BezierSpline", "Path"}


def _valid_frame(frame: Any) -> float | None:
    number = _finite_number(frame)
    if number is None:
        return None
    return float(number)


def _input_context(operation: str, node_name: str, input_name: str):
    comp, error = _active_comp(operation)
    if error:
        return None, None, None, None, None, error
    assert comp is not None

    _, tool = _find_tool(comp, node_name)
    if not tool:
        return comp, None, None, None, None, _node_not_found(operation, node_name, comp)

    input_id, input_link, input_attrs = _find_input(tool, input_name)
    if input_attrs.get("ambiguous_matches"):
        return comp, tool, None, None, None, _ambiguous_input(
            operation, node_name, input_name, input_attrs
        )
    if not input_id or not input_link:
        return comp, tool, None, None, None, _input_not_found(operation, node_name, input_name, tool)

    return comp, tool, input_id, input_link, input_attrs, None


def _connected_modifier(input_link: Any) -> tuple[Any | None, str | None]:
    output = safe_call(input_link, "GetConnectedOutput")
    if not output:
        return None, None
    modifier = safe_call(output, "GetTool")
    modifier_type = attrs_for(modifier).get("TOOLS_RegID") if modifier else None
    return modifier, modifier_type


def _keyframe_frames(modifier: Any, modifier_type: str | None) -> list[float]:
    raw = safe_call(modifier, "GetKeyFrames")
    if not isinstance(raw, dict):
        return []
    if modifier_type == "Path":
        return sorted(float(value) for value in raw.values() if isinstance(value, (int, float)))
    return sorted(float(key) for key in raw.keys())


def _keyframes_for(input_link: Any, modifier: Any, modifier_type: str | None) -> list[dict[str, Any]]:
    frames = _keyframe_frames(modifier, modifier_type)
    return [{"frame": frame, "value": plain_value(input_link[frame])} for frame in frames]


def _animation_state(input_link: Any, input_attrs: dict[str, Any]) -> dict[str, Any]:
    expression = safe_call(input_link, "GetExpression")
    modifier, modifier_type = _connected_modifier(input_link)
    data_type = input_attrs.get("INPS_DataType")

    if expression not in {None, ""}:
        state_type = "expression"
    elif modifier_type in NATIVE_ANIMATION_MODIFIERS:
        state_type = "keyframed"
    elif modifier:
        state_type = "modifier"
    else:
        state_type = "static"

    return {
        "state_type": state_type,
        "data_type": data_type,
        "expression": expression,
        "modifier_type": modifier_type,
        "keyframes": _keyframes_for(input_link, modifier, modifier_type)
        if modifier_type in NATIVE_ANIMATION_MODIFIERS
        else [],
    }


def _animatable_error(operation: str, input_id: str, input_attrs: dict[str, Any]) -> dict[str, Any] | None:
    data_type = input_attrs.get("INPS_DataType")
    if data_type in UNANIMATABLE_DATA_TYPES:
        return failure(
            operation=operation,
            error_code="INPUT_NOT_ANIMATABLE",
            error_message=f"Input {input_id!r} with data type {data_type!r} is not animatable here.",
            likely_cause="The input is an image, mask, text, FuID, or other unsupported control.",
            suggested_fix="Use a numeric scalar or point input such as Size or Center.",
        ) | {"input_id": input_id, "input_data_type": data_type}
    if data_type not in {"Number", "Point", "Clip", None}:
        return failure(
            operation=operation,
            error_code="INPUT_NOT_ANIMATABLE",
            error_message=f"Input {input_id!r} has unsupported animation data type {data_type!r}.",
            likely_cause="The current animation tool only supports scalar and point controls.",
            suggested_fix="Use a Number or Point input.",
        ) | {"input_id": input_id, "input_data_type": data_type}
    return None


def fusion_set_keyframe(
    node_name: str,
    input_name: str,
    frame: Any,
    value: Any,
    replace: bool = False,
) -> dict[str, Any]:
    operation = "fusion_set_keyframe"
    comp, tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and tool is not None and input_id and input_link

    frame_value = _valid_frame(frame)
    if frame_value is None:
        return failure(
            operation=operation,
            error_code="INVALID_FRAME",
            error_message="frame must be a finite number.",
            likely_cause="The requested frame was non-numeric, boolean, NaN, or infinity.",
            suggested_fix="Pass a finite frame number.",
        ) | {"requested_state": {"frame": plain_value(frame), "value": plain_value(value)}}

    animatable = _animatable_error(operation, input_id, input_attrs)
    if animatable:
        return animatable

    coerced, reason = _coerce_input_value(input_attrs, value)
    if reason:
        return failure(
            operation=operation,
            error_code="UNSUPPORTED_INPUT_VALUE",
            error_message=reason,
            likely_cause="The requested value does not match the Fusion input's data type.",
            suggested_fix="Use a scalar, boolean, or point value that matches the input.",
        ) | {"requested_state": {"frame": frame_value, "value": plain_value(value)}}

    previous = _animation_state(input_link, input_attrs)
    if previous["state_type"] in {"expression", "modifier"} and not replace:
        return _occupied_state(operation, previous, previous["state_type"])
    if previous["state_type"] == "modifier" and replace:
        return _occupied_state(operation, previous, "unsupported modifier")
    if previous["state_type"] == "keyframed" and not replace:
        return _occupied_state(operation, previous, "keyframed")
    if any(item["frame"] == frame_value for item in previous["keyframes"]) and not replace:
        return failure(
            operation=operation,
            error_code="KEYFRAME_EXISTS",
            error_message=f"Keyframe already exists at frame {frame_value}.",
            likely_cause="Replacing keyframes is not implicit.",
            suggested_fix="Delete the existing keyframe first, or retry with replace=true.",
        ) | {"previous_state": previous, "requested_state": {"frame": frame_value, "value": plain_value(value)}}

    modifier_name = "Path" if input_attrs.get("INPS_DataType") == "Point" else "BezierSpline"
    try:
        with composition_edit_scope(comp, f"Set keyframe {node_name}.{input_id}"):
            if previous["state_type"] == "expression" and replace:
                safe_call(input_link, "SetExpression", None)
            if previous["state_type"] == "static":
                previous_time = current_time_for(comp)
                _set_comp_time(comp, frame_value)
                try:
                    result = safe_call(tool, "AddModifier", input_id, modifier_name)
                finally:
                    if previous_time is not None and previous_time != frame_value:
                        _set_comp_time(comp, previous_time)
                if result is False:
                    raise RuntimeError(f"Fusion returned false from AddModifier({modifier_name!r}).")
            input_link[frame_value] = coerced
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_KEYFRAME_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the animation write.",
            suggested_fix="Verify the input can be keyframed manually in Fusion.",
        ) | {"previous_state": previous}

    confirmed = _animation_state(input_link, input_attrs)
    return _stateful_success(
        operation,
        comp,
        previous,
        {
            "node_name": node_name,
            "input_id": input_id,
            "frame": frame_value,
            "value": plain_value(value),
            "replace": replace,
        },
        confirmed,
        f"Set keyframe on {node_name}.{input_id} at frame {frame_value}.",
    )


def fusion_get_keyframes(node_name: str, input_name: str) -> dict[str, Any]:
    operation = "fusion_get_keyframes"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link
    state = _animation_state(input_link, input_attrs)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "input_id": input_id,
        "state": state,
        "keyframes": state["keyframes"],
        "warnings": [],
        "errors": [],
        "summary": f"Found {len(state['keyframes'])} keyframe(s) on {node_name}.{input_id}.",
    }


def fusion_delete_keyframe(node_name: str, input_name: str, frame: Any, confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_delete_keyframe"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link

    frame_value = _valid_frame(frame)
    if frame_value is None:
        return _invalid_frame(operation, frame)
    if confirm is not True:
        return _confirmation_required(operation, "Deleting a keyframe requires confirm=true.")

    previous = _animation_state(input_link, input_attrs)
    modifier, modifier_type = _connected_modifier(input_link)
    if modifier_type != "BezierSpline" or not modifier:
        return failure(
            operation=operation,
            error_code="KEYFRAME_DELETE_UNSUPPORTED",
            error_message="Single-key deletion currently supports BezierSpline scalar animation only.",
            likely_cause="The input is static, expression-driven, point Path animation, or another modifier.",
            suggested_fix="Use clear-keyframes for this input or delete a scalar BezierSpline key.",
        ) | {"previous_state": previous}
    if frame_value not in _keyframe_frames(modifier, modifier_type):
        return failure(
            operation=operation,
            error_code="KEYFRAME_NOT_FOUND",
            error_message=f"No keyframe exists at frame {frame_value}.",
            likely_cause="The requested frame is not keyed.",
            suggested_fix="Call fusion_get_keyframes and retry with an existing frame.",
        ) | {"previous_state": previous}

    try:
        with composition_edit_scope(comp, f"Delete keyframe {node_name}.{input_id}"):
            safe_call(modifier, "DeleteKeyFrames", frame_value)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="DELETE_KEYFRAME_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected DeleteKeyFrames.",
            suggested_fix="Verify the keyframe can be removed manually.",
        ) | {"previous_state": previous}

    confirmed = _animation_state(input_link, input_attrs)
    return _stateful_success(
        operation,
        comp,
        previous,
        {"node_name": node_name, "input_id": input_id, "frame": frame_value, "confirm": confirm},
        confirmed,
        f"Deleted keyframe on {node_name}.{input_id} at frame {frame_value}.",
    )


def fusion_clear_keyframes(node_name: str, input_name: str, confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_clear_keyframes"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link
    if confirm is not True:
        return _confirmation_required(operation, "Clearing keyframes requires confirm=true.")

    previous = _animation_state(input_link, input_attrs)
    modifier, modifier_type = _connected_modifier(input_link)
    if modifier_type not in NATIVE_ANIMATION_MODIFIERS or not modifier:
        return failure(
            operation=operation,
            error_code="NO_KEYFRAMES",
            error_message=f"{node_name}.{input_id} is not keyframed.",
            likely_cause="The input is static, expression-driven, or connected to another modifier.",
            suggested_fix="Call fusion_get_keyframes to inspect the current state.",
        ) | {"previous_state": previous}

    try:
        with composition_edit_scope(comp, f"Clear keyframes {node_name}.{input_id}"):
            safe_call(input_link, "ConnectTo")
            safe_call(modifier, "Delete")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="CLEAR_KEYFRAMES_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected clearing the animation modifier.",
            suggested_fix="Verify the modifier can be removed manually.",
        ) | {"previous_state": previous}

    confirmed = _animation_state(input_link, input_attrs)
    return _stateful_success(
        operation,
        comp,
        previous,
        {"node_name": node_name, "input_id": input_id, "confirm": confirm},
        confirmed,
        f"Cleared keyframes on {node_name}.{input_id}.",
    )


def fusion_set_expression(
    node_name: str,
    input_name: str,
    expression: str,
    replace: bool = False,
) -> dict[str, Any]:
    operation = "fusion_set_expression"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link

    if not isinstance(expression, str) or not expression.strip():
        return failure(
            operation=operation,
            error_code="INVALID_EXPRESSION",
            error_message="expression must be a non-empty string.",
            likely_cause="The requested expression was empty or not a string.",
            suggested_fix="Pass a Fusion expression string such as time/100.",
        ) | {"requested_state": {"expression": plain_value(expression)}}

    animatable = _animatable_error(operation, input_id, input_attrs)
    if animatable:
        return animatable

    previous = _animation_state(input_link, input_attrs)
    if previous["state_type"] in {"expression", "keyframed", "modifier"} and not replace:
        return _occupied_state(operation, previous, previous["state_type"])
    if previous["state_type"] == "modifier" and replace:
        return _occupied_state(operation, previous, "unsupported modifier")

    try:
        with composition_edit_scope(comp, f"Set expression {node_name}.{input_id}"):
            if previous["state_type"] == "keyframed" and replace:
                modifier, _modifier_type = _connected_modifier(input_link)
                safe_call(input_link, "ConnectTo")
                if modifier:
                    safe_call(modifier, "Delete")
            safe_call(input_link, "SetExpression", expression)
            probe_value = input_link[current_time_for(comp) or 0]
            if probe_value is None:
                safe_call(input_link, "SetExpression", None)
                raise ValueError("Expression evaluated to None at the current frame.")
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="SET_EXPRESSION_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected the expression or it evaluated to nil.",
            suggested_fix="Check the expression syntax and referenced variables.",
        ) | {"previous_state": previous, "requested_state": {"expression": expression}}

    confirmed = _animation_state(input_link, input_attrs)
    return _stateful_success(
        operation,
        comp,
        previous,
        {"node_name": node_name, "input_id": input_id, "expression": expression, "replace": replace},
        confirmed,
        f"Set expression on {node_name}.{input_id}.",
    )


def fusion_get_expression(node_name: str, input_name: str) -> dict[str, Any]:
    operation = "fusion_get_expression"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link
    state = _animation_state(input_link, input_attrs)
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "node_name": node_name,
        "input_id": input_id,
        "state": state,
        "expression": state["expression"],
        "warnings": [],
        "errors": [],
        "summary": f"{node_name}.{input_id} expression state is {state['state_type']}.",
    }


def fusion_remove_expression(node_name: str, input_name: str, confirm: bool = False) -> dict[str, Any]:
    operation = "fusion_remove_expression"
    comp, _tool, input_id, input_link, input_attrs, error = _input_context(
        operation, node_name, input_name
    )
    if error:
        return error
    assert comp is not None and input_id and input_link
    if confirm is not True:
        return _confirmation_required(operation, "Removing an expression requires confirm=true.")

    previous = _animation_state(input_link, input_attrs)
    if previous["state_type"] != "expression":
        return failure(
            operation=operation,
            error_code="NO_EXPRESSION",
            error_message=f"{node_name}.{input_id} does not have an expression.",
            likely_cause="The input is static, keyframed, or modifier-driven.",
            suggested_fix="Call fusion_get_expression to inspect the current state.",
        ) | {"previous_state": previous}

    try:
        with composition_edit_scope(comp, f"Remove expression {node_name}.{input_id}"):
            safe_call(input_link, "SetExpression", None)
    except Exception as exc:  # noqa: BLE001
        return failure(
            operation=operation,
            error_code="REMOVE_EXPRESSION_FAILED",
            error_message=f"{type(exc).__name__}: {exc}",
            likely_cause="Fusion rejected SetExpression(None).",
            suggested_fix="Verify the expression can be removed manually.",
        ) | {"previous_state": previous}

    confirmed = _animation_state(input_link, input_attrs)
    return _stateful_success(
        operation,
        comp,
        previous,
        {"node_name": node_name, "input_id": input_id, "confirm": confirm},
        confirmed,
        f"Removed expression on {node_name}.{input_id}.",
    )


def _occupied_state(operation: str, previous: dict[str, Any], state_type: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="ANIMATION_STATE_OCCUPIED",
        error_message=f"Input already has {state_type} state.",
        likely_cause="The tool will not silently replace existing animation, expressions, or modifiers.",
        suggested_fix="Remove the existing state first, then retry.",
    ) | {"previous_state": previous}


def _invalid_frame(operation: str, frame: Any) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="INVALID_FRAME",
        error_message="frame must be a finite number.",
        likely_cause="The requested frame was non-numeric, boolean, NaN, or infinity.",
        suggested_fix="Pass a finite frame number.",
    ) | {"requested_state": {"frame": plain_value(frame)}}


def _confirmation_required(operation: str, message: str) -> dict[str, Any]:
    return failure(
        operation=operation,
        error_code="CONFIRMATION_REQUIRED",
        error_message=message,
        likely_cause="The request would remove animation or expression data.",
        suggested_fix="Retry with confirm=true.",
    )


def _set_comp_time(comp: Any, frame: Any) -> None:
    try:
        setattr(comp, "CurrentTime", frame)
    except Exception:  # noqa: BLE001 - Fusion bridge may reject direct assignment
        pass
    safe_call(comp, "SetAttrs", {"COMPN_CurrentTime": frame})


def _stateful_success(
    operation: str,
    comp: Any,
    previous_state: Any,
    requested_state: Any,
    confirmed_state: Any,
    summary: str,
) -> dict[str, Any]:
    return {
        "success": True,
        "operation": operation,
        "composition": composition_summary(comp),
        "previous_state": plain_value(previous_state),
        "requested_state": plain_value(requested_state),
        "confirmed_state": plain_value(confirmed_state),
        "warnings": [],
        "errors": [],
        "summary": summary,
    }
