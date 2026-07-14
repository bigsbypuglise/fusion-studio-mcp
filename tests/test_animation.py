from __future__ import annotations

from typing import Any

from fusion_mcp.tools import animation, batch


class FakeOutput:
    def __init__(self, tool: Any, output_id: str, data_type: str) -> None:
        self.tool = tool
        self._attrs = {"OUTS_ID": output_id, "OUTS_Name": output_id, "OUTS_DataType": data_type}

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetTool(self) -> Any:
        return self.tool


class FakeInput:
    def __init__(self, input_id: str, data_type: str, value: Any = None) -> None:
        self.connected_output: FakeOutput | None = None
        self.expression: str | None = None
        self.values: dict[float, Any] = {0.0: value}
        self._attrs = {
            "INPS_ID": input_id,
            "INPS_Name": input_id,
            "INPS_DataType": data_type,
        }

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        attrs = dict(self._attrs)
        attrs["INPB_Connected"] = self.connected_output is not None
        return attrs

    def GetConnectedOutput(self) -> Any:
        return self.connected_output

    def ConnectTo(self, output: FakeOutput | None = None) -> bool:
        self.connected_output = output
        return True

    def GetExpression(self) -> str | None:
        return self.expression

    def SetExpression(self, expression: str | None) -> None:
        self.expression = expression

    def __getitem__(self, frame: float) -> Any:
        if self.expression:
            return None if "bad" in self.expression else float(frame) / 100.0
        frame = float(frame)
        if frame in self.values:
            return self.values[frame]
        keyed = sorted(self.values)
        return self.values[keyed[-1]]

    def __setitem__(self, frame: float, value: Any) -> None:
        self.values[float(frame)] = value


class FakeModifier:
    def __init__(self, modifier_type: str, input_link: FakeInput) -> None:
        self.deleted = False
        self.modifier_type = modifier_type
        self.input_link = input_link
        output_id = "Position" if modifier_type == "Path" else "Value"
        data_type = "Point" if modifier_type == "Path" else "Number"
        self.output = FakeOutput(self, output_id, data_type)

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {"TOOLS_Name": self.modifier_type, "TOOLS_RegID": self.modifier_type}
        if attr_name:
            return attrs.get(attr_name)
        return attrs

    def GetKeyFrames(self) -> dict[Any, Any]:
        frames = sorted(self.input_link.values)
        if self.modifier_type == "Path":
            return {str(index + 1): frame for index, frame in enumerate(frames)}
        return {str(frame): {"1": self.input_link.values[frame]} for frame in frames}

    def DeleteKeyFrames(self, frame: float) -> None:
        self.input_link.values.pop(float(frame), None)

    def Delete(self) -> None:
        self.deleted = True


class FakeTool:
    def __init__(self, name: str) -> None:
        self.modifiers: list[FakeModifier] = []
        self._attrs = {
            "TOOLS_Name": name,
            "TOOLS_RegID": "Transform",
            "TOOLB_Selected": False,
            "TOOLB_PassThrough": False,
            "TOOLB_Locked": False,
        }
        self._inputs = {
            "Size": FakeInput("Size", "Number", 1.0),
            "Center": FakeInput("Center", "Point", {1: 0.5, 2: 0.5}),
            "Input": FakeInput("Input", "Image", None),
        }

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        if attr_name:
            return self._attrs.get(attr_name)
        return self._attrs

    def GetInputList(self) -> dict[str, Any]:
        return self._inputs

    def GetOutputList(self) -> dict[str, Any]:
        return {}

    def GetInput(self, input_id: str, time: Any = None) -> Any:
        return self._inputs[input_id][time or 0]

    def AddModifier(self, input_id: str, modifier_type: str) -> bool:
        modifier = FakeModifier(modifier_type, self._inputs[input_id])
        self.modifiers.append(modifier)
        self._inputs[input_id].ConnectTo(modifier.output)
        return True


class FakeComp:
    def __init__(self) -> None:
        self.tool = FakeTool("Transform1")
        self.lock_count = 0
        self.unlock_count = 0
        self.start_undo_count = 0
        self.end_undo_count = 0

    def GetAttrs(self, attr_name: str | None = None) -> Any:
        attrs = {"COMPS_Name": "MockComp", "COMPN_CurrentTime": 0}
        if attr_name:
            return attrs.get(attr_name)
        return attrs

    def GetToolList(self, selected: bool = False, tool_type: str | None = None) -> dict[str, Any]:
        return {"1": self.tool}

    def Lock(self) -> None:
        self.lock_count += 1

    def Unlock(self) -> None:
        self.unlock_count += 1

    def StartUndo(self, label: str) -> None:
        self.start_undo_count += 1

    def EndUndo(self, keep: bool) -> None:
        self.end_undo_count += 1


def set_active_comp(monkeypatch, comp: FakeComp) -> FakeComp:
    monkeypatch.setattr(animation, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(batch, "_active_comp", lambda operation: (comp, None))
    return comp


def test_set_and_get_scalar_keyframes(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    first = animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)
    second = animation.fusion_set_keyframe("Transform1", "Size", 10, 2.0, replace=True)
    keys = animation.fusion_get_keyframes("Transform1", "Size")

    assert first["success"] is True
    assert second["success"] is True
    assert keys["state"]["state_type"] == "keyframed"
    assert [item["frame"] for item in keys["keyframes"]] == [0.0, 10.0]


def test_set_point_keyframe(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = animation.fusion_set_keyframe("Transform1", "Center", 5, {"x": 0.2, "y": 0.8})

    assert response["success"] is True
    assert response["confirmed_state"]["modifier_type"] == "Path"


def test_delete_keyframe_requires_confirmation(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)

    response = animation.fusion_delete_keyframe("Transform1", "Size", 0)

    assert response["success"] is False
    assert response["error_code"] == "CONFIRMATION_REQUIRED"


def test_delete_keyframe_success(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)
    animation.fusion_set_keyframe("Transform1", "Size", 10, 2.0, replace=True)

    response = animation.fusion_delete_keyframe("Transform1", "Size", 10, confirm=True)

    assert response["success"] is True
    assert [item["frame"] for item in response["confirmed_state"]["keyframes"]] == [0.0]


def test_clear_keyframes_success(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)
    animation.fusion_set_keyframe("Transform1", "Size", 10, 2.0, replace=True)

    response = animation.fusion_clear_keyframes("Transform1", "Size", confirm=True)

    assert response["success"] is True
    assert response["confirmed_state"]["state_type"] == "static"


def test_expression_set_get_and_remove(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    set_response = animation.fusion_set_expression("Transform1", "Size", "time/100")
    get_response = animation.fusion_get_expression("Transform1", "Size")
    remove_response = animation.fusion_remove_expression("Transform1", "Size", confirm=True)

    assert set_response["success"] is True
    assert get_response["expression"] == "time/100"
    assert remove_response["confirmed_state"]["state_type"] == "static"


def test_expression_rejects_bad_expression(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = animation.fusion_set_expression("Transform1", "Size", "bad +++ expr")

    assert response["success"] is False
    assert response["error_code"] == "SET_EXPRESSION_FAILED"


def test_occupied_animation_state_rejected(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)

    response = animation.fusion_set_expression("Transform1", "Size", "time/100")

    assert response["success"] is False
    assert response["error_code"] == "ANIMATION_STATE_OCCUPIED"


def test_set_keyframe_replace_existing_animation(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)

    rejected = animation.fusion_set_keyframe("Transform1", "Size", 10, 2.0)
    replaced = animation.fusion_set_keyframe("Transform1", "Size", 10, 2.0, replace=True)

    assert rejected["success"] is False
    assert rejected["error_code"] == "ANIMATION_STATE_OCCUPIED"
    assert replaced["success"] is True
    assert replaced["requested_state"]["replace"] is True
    assert [item["frame"] for item in replaced["confirmed_state"]["keyframes"]] == [0.0, 10.0]


def test_set_expression_replace_keyframes(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())
    animation.fusion_set_keyframe("Transform1", "Size", 0, 1.0)

    rejected = animation.fusion_set_expression("Transform1", "Size", "time/100")
    replaced = animation.fusion_set_expression("Transform1", "Size", "time/100", replace=True)

    assert rejected["success"] is False
    assert rejected["error_code"] == "ANIMATION_STATE_OCCUPIED"
    assert replaced["success"] is True
    assert replaced["confirmed_state"]["state_type"] == "expression"


def test_batch_set_keyframes(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    response = batch.fusion_batch_set_keyframes(
        [
            {"node_name": "Transform1", "input_name": "Size", "frame": 0, "value": 1.0},
            {
                "node_name": "Transform1",
                "input_name": "Center",
                "frame": 5,
                "value": {"x": 0.2, "y": 0.8},
            },
        ]
    )

    assert response["success"] is True
    assert response["status"] == "success"
    assert len(response["item_results"]) == 2


def test_invalid_frame_and_non_animatable_input(monkeypatch) -> None:
    set_active_comp(monkeypatch, FakeComp())

    invalid_frame = animation.fusion_set_keyframe("Transform1", "Size", "nope", 1.0)
    non_animatable = animation.fusion_set_keyframe("Transform1", "Input", 0, 1.0)

    assert invalid_frame["error_code"] == "INVALID_FRAME"
    assert non_animatable["error_code"] == "INPUT_NOT_ANIMATABLE"
