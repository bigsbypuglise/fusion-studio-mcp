from __future__ import annotations

from pathlib import Path
from typing import Any

from fusion_mcp.tools import batch, diagnostics, graph_schema, render
from tests.test_batch_composition import CompWithSettings, set_active_comp as set_batch_comp


class RenderComp(CompWithSettings):
    def __init__(self) -> None:
        super().__init__()
        self.render_calls: list[Any] = []
        self.abort_count = 0

    def Render(self, *args: Any) -> bool:
        self.render_calls.append(args)
        for tool in self.GetToolList(False, "Saver").values():
            clip = tool.GetInput("Clip")
            if isinstance(clip, str) and clip:
                path = Path(clip)
                path.parent.mkdir(parents=True, exist_ok=True)
                (path.parent / f"{path.stem}0001{path.suffix}").write_text("mock render")
        return True

    def AddTool(self, tool_id: str, *args: Any):
        tool = super().AddTool(tool_id, *args)
        if tool and args and isinstance(args[0], dict):
            for input_id, value in args[0].items():
                tool.SetInput(input_id, value)
        return tool

    def AbortRender(self) -> bool:
        self.abort_count += 1
        return True


def set_active_comp(monkeypatch, comp: RenderComp) -> RenderComp:
    set_batch_comp(monkeypatch, comp)
    monkeypatch.setattr(render, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(diagnostics, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(graph_schema, "_active_comp", lambda operation: (comp, None))
    monkeypatch.setattr(
        diagnostics,
        "_tool_registry",
        lambda tool_id: {"REGS_ID": tool_id, "REGS_Name": tool_id, "REGI_ClassType": 3.0},
    )
    return comp


def build_render_graph(tmp_path: Path) -> str:
    saver_path = tmp_path / "render_test.exr"
    graph = batch.fusion_create_graph(
        nodes=[
            {"id": "bg", "tool_id": "Background", "name": "RenderBG"},
            {"id": "sv", "tool_id": "Saver", "name": "RenderSaver", "settings": {"Clip": str(saver_path)}},
        ],
        connections=[
            {"source": "bg", "target": "sv", "source_output": "Output", "target_input": "Input"},
        ],
        comp_settings={"start_frame": 1, "end_frame": 2},
    )
    assert graph["success"] is True
    return str(saver_path)


def test_saver_settings_validate_and_render_confirm(monkeypatch, tmp_path) -> None:
    comp = set_active_comp(monkeypatch, RenderComp())
    saver_path = build_render_graph(tmp_path)

    settings = render.fusion_get_saver_settings("RenderSaver")
    validation = render.fusion_validate_render("RenderSaver")
    no_confirm = render.fusion_render(1, 2, "RenderSaver")
    saver = next(iter(comp.GetToolList(False, "Saver").values()))
    saver.set_input_calls.clear()
    rendered = render.fusion_render(1, 2, "RenderSaver", confirm=True)

    assert settings["success"] is True
    assert settings["settings"]["Clip"] == saver_path
    assert validation["success"] is True
    assert no_confirm["success"] is False
    assert no_confirm["error_code"] == "RENDER_CONFIRMATION_REQUIRED"
    assert rendered["success"] is True
    assert saver.set_input_calls == []
    assert comp.render_calls


def test_render_rejects_missing_folder(monkeypatch, tmp_path) -> None:
    comp = set_active_comp(monkeypatch, RenderComp())
    saver_path = build_render_graph(tmp_path)

    missing = render.fusion_set_saver_settings(
        "RenderSaver",
        {"Clip": str(tmp_path / "missing" / "out.exr")},
    )
    invalid = render.fusion_validate_render("RenderSaver")
    render.fusion_set_saver_settings("RenderSaver", {"Clip": saver_path})

    assert missing["success"] is True
    assert invalid["success"] is False
    assert invalid["errors"][0]["error_code"] == "OUTPUT_DIRECTORY_MISSING"
    assert comp.render_calls == []


def test_render_rejects_existing_outputs_without_overwrite(monkeypatch, tmp_path) -> None:
    comp = set_active_comp(monkeypatch, RenderComp())
    build_render_graph(tmp_path)

    rendered = render.fusion_render(1, 1, "RenderSaver", confirm=True)
    validation = render.fusion_validate_render("RenderSaver")
    protected = render.fusion_render(1, 1, "RenderSaver", confirm=True)
    overwritten = render.fusion_render(1, 1, "RenderSaver", confirm=True, allow_overwrite=True)

    assert rendered["success"] is True
    assert validation["success"] is False
    assert validation["errors"][0]["error_code"] == "OUTPUT_ALREADY_EXISTS"
    assert protected["success"] is False
    assert protected["error_code"] == "OUTPUT_ALREADY_EXISTS"
    assert overwritten["success"] is True
    assert len(comp.render_calls) == 2


def test_render_status_and_abort_confirmation(monkeypatch, tmp_path) -> None:
    comp = set_active_comp(monkeypatch, RenderComp())
    build_render_graph(tmp_path)

    status = render.fusion_get_render_status()
    no_confirm = render.fusion_abort_render()
    aborted = render.fusion_abort_render(confirm=True)

    assert status["success"] is True
    assert no_confirm["error_code"] == "ABORT_CONFIRMATION_REQUIRED"
    assert aborted["success"] is True
    assert comp.abort_count == 1


def test_diagnostics_and_graph_export(monkeypatch, tmp_path) -> None:
    set_active_comp(monkeypatch, RenderComp())
    build_render_graph(tmp_path)

    comp_validation = diagnostics.fusion_validate_comp()
    broken = diagnostics.fusion_find_broken_connections()
    media = diagnostics.fusion_find_missing_media()
    exported = graph_schema.fusion_export_graph(["RenderBG", "RenderSaver"])
    valid_request = graph_schema.fusion_validate_graph_request(
        exported["graph"]["nodes"],
        exported["graph"]["connections"],
        exported["graph"]["comp_settings"],
    )

    assert comp_validation["success"] is False
    assert any(issue["error_code"] == "REQUIRED_IMAGE_INPUT_DISCONNECTED" for issue in comp_validation["errors"])
    assert broken["success"] is False
    assert media["success"] is True
    assert exported["success"] is True
    assert exported["schema_version"] == "fusionmcp.graph.v1"
    assert len(exported["graph"]["nodes"]) == 2
    assert valid_request["success"] is False
    assert valid_request["error_code"] == "INVALID_BATCH_REQUEST"


def test_graph_request_dry_run_validation_rejects_bad_refs(monkeypatch) -> None:
    set_active_comp(monkeypatch, RenderComp())

    response = graph_schema.fusion_validate_graph_request(
        nodes=[{"id": "bg", "tool_id": "Background", "name": "DryBG"}],
        connections=[{"source": "bg", "target": "missing"}],
    )

    assert response["success"] is False
    assert response["validation_only"] is True


def test_tool_schema_registry_only(monkeypatch) -> None:
    set_active_comp(monkeypatch, RenderComp())

    schema = diagnostics.fusion_get_tool_schema("Background")

    assert schema["success"] is True
    assert schema["registry"]["REGS_ID"] == "Background"
