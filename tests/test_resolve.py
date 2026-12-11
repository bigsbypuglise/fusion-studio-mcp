"""Unit tests for the Resolve bridge (no Resolve needed).

The fakes copy behaviour probed live on Resolve Studio 21.2.1: ImportFusionComp replaces the
contents of the item's active comp (or creates one when the item has none), AddFusionComp
appends a default comp, and a Fusion Studio comp arrives with no MediaOut.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fusion_mcp import resolve_bridge as rb
from fusion_mcp.tools import resolve as rt


class FakeComp:
    def __init__(self, tools: list[str]) -> None:
        self.tools = list(tools)

    def GetToolList(self, selected: bool = False):  # noqa: N802
        return {i + 1: FakeTool(name) for i, name in enumerate(self.tools)}


class FakeTool:
    def __init__(self, name: str) -> None:
        self.name = name

    def GetAttrs(self, key: str | None = None):  # noqa: N802
        attrs = {"TOOLS_Name": self.name, "TOOLS_RegID": "MediaOut" if self.name.startswith("MediaOut") else "Background"}
        return attrs.get(key) if key else attrs


class FakeItem:
    def __init__(self, uid: str, name: str = "Clip", comps: dict[str, list[str]] | None = None) -> None:
        self.uid, self.name = uid, name
        self.comps: dict[str, FakeComp] = {k: FakeComp(v) for k, v in (comps or {}).items()}
        self.active = next(iter(self.comps), None)
        self.calls: list[tuple] = []
        self.magic_mask_ok = False

    def GetUniqueId(self):  # noqa: N802
        return self.uid

    def GetName(self):  # noqa: N802
        return self.name

    def GetStart(self):  # noqa: N802
        return 86400

    def GetEnd(self):  # noqa: N802
        return 86424

    def GetDuration(self):  # noqa: N802
        return 24

    def GetFusionCompNameList(self):  # noqa: N802
        return list(self.comps)

    def GetFusionCompByName(self, name):  # noqa: N802
        return self.comps.get(name)

    def LoadFusionCompByName(self, name):  # noqa: N802
        self.calls.append(("load", name))
        if name in self.comps:
            self.active = name
            return self.comps[name]
        return None

    def AddFusionComp(self):  # noqa: N802
        name = f"Composition {len(self.comps) + 1}"
        self.comps[name] = FakeComp(["MediaIn1", "MediaOut1"])
        self.calls.append(("add", name))
        return self.comps[name]

    def ImportFusionComp(self, path):  # noqa: N802
        self.calls.append(("import", self.active))
        if self.active is None:
            self.active = "Composition 1"
        self.comps[self.active] = FakeComp(["Imported_BG"])
        return self.comps[self.active]

    def ExportFusionComp(self, path, index):  # noqa: N802
        self.calls.append(("export", index))
        Path(path).write_text("comp", encoding="utf-8")
        return True

    def CreateMagicMask(self, mode):  # noqa: N802
        self.calls.append(("magic", mode))
        return self.magic_mask_ok

    def Stabilize(self):  # noqa: N802
        self.calls.append(("stabilize",))
        return True

    def SmartReframe(self):  # noqa: N802
        self.calls.append(("reframe",))
        return True


class FakeTimeline:
    def __init__(self, name: str, items: list[FakeItem], mismatch: str = "scaleToFit") -> None:
        self.name, self.items, self.mismatch = name, items, mismatch

    def GetName(self):  # noqa: N802
        return self.name

    def GetTrackCount(self, kind):  # noqa: N802
        return 1

    def GetItemListInTrack(self, kind, index):  # noqa: N802
        return list(self.items)

    def GetSetting(self, key):  # noqa: N802
        return self.mismatch if key == "timelineInputResMismatchBehavior" else None

    def InsertFusionCompositionIntoTimeline(self):  # noqa: N802
        item = FakeItem(f"new-{len(self.items)}", "Fusion Composition", {"Composition 1": ["MediaOut1"]})
        self.items.append(item)
        return item

    def GetCurrentTimecode(self):  # noqa: N802
        return "01:00:00:00"


class FakeProject:
    def __init__(self, timeline: FakeTimeline, name: str = "Disposable") -> None:
        self.timeline, self.name = timeline, name

    def GetName(self):  # noqa: N802
        return self.name

    def GetCurrentTimeline(self):  # noqa: N802
        return self.timeline

    def GetTimelineCount(self):  # noqa: N802
        return 1

    def GetTimelineByIndex(self, index):  # noqa: N802
        return self.timeline

    def GetSmartReframeStatus(self):  # noqa: N802
        return {"JobStatus": "Complete"}


class FakeResolve:
    def __init__(self, project: FakeProject) -> None:
        self.project = project

    def GetProjectManager(self):  # noqa: N802
        return self

    def GetCurrentProject(self):  # noqa: N802
        return self.project

    def GetProductName(self):  # noqa: N802
        return "DaVinci Resolve Studio"

    def GetVersionString(self):  # noqa: N802
        return "21.2.1.7"

    def GetCurrentPage(self):  # noqa: N802
        return "edit"

    def Fusion(self):  # noqa: N802
        return object()


@pytest.fixture
def resolve(monkeypatch):
    rb.set_target(None)
    items = [
        FakeItem("media", "shake.png"),
        FakeItem("work", "Fusion Composition", {"Composition 1": ["MediaOut1", "UserWork"]}),
        FakeItem("fresh", "Fusion Composition", {"Composition 1": ["MediaOut1"]}),
    ]
    app = FakeResolve(FakeProject(FakeTimeline("TL", items)))
    monkeypatch.setattr(rb, "connect_to_resolve", lambda: app)
    monkeypatch.setattr(rt, "resolve_modal_state", lambda: {"modal_open": False})
    yield app
    rb.set_target(None)


@pytest.fixture
def comp_file(tmp_path) -> str:
    path = tmp_path / "built.comp"
    path.write_text("Composition {}", encoding="utf-8")
    return str(path)


def _item(app, uid):
    return next(item for item in app.project.timeline.items if item.uid == uid)


# --------------------------------------------------------------------------- connection guard


class FakeFusion:
    def __init__(self, app: str) -> None:
        self.app = app

    def GetVersion(self):  # noqa: N802
        return {1: 21, 2: 2, "App": self.app}


class FakeScript:
    def __init__(self, app: str) -> None:
        self.app = app

    def scriptapp(self, name):
        return FakeFusion(self.app)


def test_connect_refuses_resolve_answering_as_fusion() -> None:
    rb.set_target(None)
    with pytest.raises(rb.FusionTargetError) as raised:
        rb.connect_target_fusion(FakeScript("Resolve"), "Fusion")
    assert raised.value.error_code == "CONNECTED_TO_RESOLVE"
    assert rb.connect_target_fusion(FakeScript("Fusion"), "Fusion").app == "Fusion"


def test_active_comp_reports_connected_to_resolve(monkeypatch) -> None:
    from fusion_mcp.tools import editing

    def raise_target():
        raise rb.FusionTargetError("CONNECTED_TO_RESOLVE", "only Resolve", "closed", "start Fusion")

    monkeypatch.setattr(editing, "connect_to_fusion", raise_target)
    comp, error = editing._active_comp("fusion_list_nodes")
    assert comp is None and error["error_code"] == "CONNECTED_TO_RESOLVE"
    assert error["fusion_target"] == {"kind": "fusion_studio"}


def test_target_pins_current_comp_and_blocks_new_comp(resolve) -> None:
    from fusion_mcp.tools.comps import fusion_new_comp, fusion_open_comp

    result = rt.resolve_target_fusion_page_comp("work", "Composition 1")
    assert result["success"] and result["fusion_target"]["kind"] == "resolve"
    proxy = rb.connect_target_fusion(FakeScript("Fusion"), "Fusion")
    assert proxy.GetCurrentComp() is _item(resolve, "work").comps["Composition 1"]
    assert proxy.NewComp() is None and proxy.LoadComp("x") is None
    assert fusion_new_comp()["error_code"] == "RESOLVE_TARGET_ACTIVE"
    assert fusion_open_comp("x.comp")["error_code"] == "RESOLVE_TARGET_ACTIVE"
    assert rt.resolve_target_fusion_page_comp(clear=True)["fusion_target"] == {"kind": "fusion_studio"}


def test_stale_target_is_reported(resolve) -> None:
    assert rt.resolve_target_fusion_page_comp("work", "Composition 1")["success"]
    resolve.project.name = "Another"
    with pytest.raises(rb.FusionTargetError) as raised:
        rb.resolve_target_comp()
    assert raised.value.error_code == "RESOLVE_TARGET_STALE"
    assert rt.resolve_target_fusion_page_comp("work", "Nope")["error_code"] == "COMP_NOT_FOUND"


def test_target_requires_item_and_comp(resolve) -> None:
    assert rt.resolve_target_fusion_page_comp()["error_code"] == "INVALID_TARGET"
    assert rt.resolve_target_fusion_page_comp("missing", "Composition 1")["error_code"] == "ITEM_NOT_FOUND"


# --------------------------------------------------------------------------- status and listing


def test_status_and_list(resolve) -> None:
    status = rt.resolve_get_status()
    assert status["product"] == "DaVinci Resolve Studio" and status["timeline"]["items_with_fusion_comps"] == 2
    listed = rt.resolve_list_fusion_comps(include_tools=True)
    work = next(item for item in listed["items"] if item["item_id"] == "work")
    assert work["comp_tools"] == {"Composition 1": ["MediaOut1", "UserWork"]}
    assert rt.resolve_list_fusion_comps(item_id="nope")["error_code"] == "ITEM_NOT_FOUND"


def test_modal_dialog_blocks_resolve_tools(resolve, monkeypatch) -> None:
    monkeypatch.setattr(rt, "resolve_modal_state", lambda: {"modal_open": True, "dialogs": [{"title": "Resolve"}]})
    monkeypatch.setattr(rt, "dialog_contents", lambda **_: [{"title": "Resolve", "text": ["Render completed!"], "buttons": ["OK"]}])
    result = rt.resolve_get_status()
    assert result["error_code"] == "RESOLVE_BLOCKED_BY_DIALOG"
    assert result["dialog_contents"][0]["text"] == ["Render completed!"]


def test_resolve_not_running(monkeypatch) -> None:
    monkeypatch.setattr(rb, "connect_to_resolve", lambda: None)
    monkeypatch.setattr(rt, "resolve_modal_state", lambda: {"modal_open": False})
    assert rt.resolve_get_status()["error_code"] == "RESOLVE_NOT_RUNNING"


# --------------------------------------------------------------------------- import / export


def test_import_adds_a_comp_by_default(resolve, comp_file) -> None:
    result = rt.resolve_import_fusion_comp(comp_file, item_id="work")
    item = _item(resolve, "work")
    assert result["success"] and result["comp_name"] == "Composition 2"
    assert item.comps["Composition 1"].tools == ["MediaOut1", "UserWork"]  # untouched
    assert item.calls[-2:] == [("load", "Composition 2"), ("import", "Composition 2")]
    assert any("no MediaOut" in warning for warning in result["warnings"])


def test_import_creates_the_first_comp_on_a_media_item(resolve, comp_file) -> None:
    result = rt.resolve_import_fusion_comp(comp_file, item_id="media")
    assert result["success"] and result["comp_name"] == "Composition 1"
    assert ("add", "Composition 1") not in _item(resolve, "media").calls


def test_import_replace_needs_replace_and_backs_up(resolve, comp_file) -> None:
    refused = rt.resolve_import_fusion_comp(comp_file, item_id="work", comp_name="Composition 1")
    assert refused["error_code"] == "COMP_HAS_CONTENT"
    assert _item(resolve, "work").comps["Composition 1"].tools == ["MediaOut1", "UserWork"]
    replaced = rt.resolve_import_fusion_comp(comp_file, item_id="work", comp_name="Composition 1", replace=True)
    assert replaced["success"] and Path(replaced["backup_path"]).is_file()
    assert replaced["changes"][-1]["replaced_tools"] == ["MediaOut1", "UserWork"]
    Path(replaced["backup_path"]).unlink()


def test_import_over_a_default_comp_needs_no_replace(resolve, comp_file) -> None:
    result = rt.resolve_import_fusion_comp(comp_file, item_id="fresh", comp_name="Composition 1")
    assert result["success"]
    Path(result["backup_path"]).unlink()


def test_import_into_a_new_item(resolve, comp_file) -> None:
    result = rt.resolve_import_fusion_comp(comp_file, new_item=True)
    assert result["success"] and result["item"]["item_id"].startswith("new-")
    assert result["changes"][0]["inserted_item"] == result["item"]["item_id"]


def test_import_refusals(resolve, comp_file, tmp_path) -> None:
    assert rt.resolve_import_fusion_comp(str(tmp_path / "missing.comp"), item_id="work")["error_code"] == "COMP_FILE_NOT_FOUND"
    assert rt.resolve_import_fusion_comp(comp_file)["error_code"] == "INVALID_TARGET"
    assert rt.resolve_import_fusion_comp(comp_file, item_id="work", new_item=True)["error_code"] == "INVALID_TARGET"
    assert rt.resolve_import_fusion_comp(comp_file, item_id="work", comp_name="Nope")["error_code"] == "COMP_NOT_FOUND"


def test_export_comp(resolve, tmp_path) -> None:
    out = tmp_path / "out.comp"
    result = rt.resolve_export_fusion_comp("work", "Composition 1", str(out))
    assert result["success"] and out.is_file() and _item(resolve, "work").calls[-1] == ("export", 1)
    assert rt.resolve_export_fusion_comp("work", "Composition 1", str(out))["error_code"] == "OUTPUT_ALREADY_EXISTS"
    assert rt.resolve_export_fusion_comp("work", "Composition 1", str(tmp_path / "x.txt"))["error_code"] == "INVALID_OUTPUT_PATH"
    assert rt.resolve_export_fusion_comp("work", "Nope", str(tmp_path / "y.comp"))["error_code"] == "COMP_NOT_FOUND"


def test_load_comp(resolve) -> None:
    assert rt.resolve_load_fusion_comp("work", "Composition 1")["tools"] == ["MediaOut1", "UserWork"]
    assert rt.resolve_load_fusion_comp("work", "Nope")["error_code"] == "COMP_NOT_FOUND"


# --------------------------------------------------------------------------- clip operations


def test_magic_mask_is_honest_about_strokes(resolve) -> None:
    assert rt.resolve_create_magic_mask("media", mode="sideways", confirm=True)["error_code"] == "INVALID_MODE"
    assert rt.resolve_create_magic_mask("media")["error_code"] == "CONFIRMATION_REQUIRED"
    failed = rt.resolve_create_magic_mask("media", mode="bidirectional", confirm=True)
    assert failed["error_code"] == "MAGIC_MASK_FAILED" and "strokes" in failed["likely_cause"]
    assert _item(resolve, "media").calls[-1] == ("magic", "BI")
    _item(resolve, "media").magic_mask_ok = True
    assert rt.resolve_create_magic_mask("media", confirm=True)["success"]


def test_stabilize_and_reframe(resolve) -> None:
    assert rt.resolve_stabilize_clip("media")["error_code"] == "CONFIRMATION_REQUIRED"
    assert rt.resolve_stabilize_clip("media", confirm=True)["success"]
    reframed = rt.resolve_smart_reframe("media", confirm=True)
    assert reframed["success"] and reframed["status"] == {"JobStatus": "Complete"}
    assert any("scaleToCrop" in warning for warning in reframed["warnings"])
    resolve.project.timeline.mismatch = "scaleToCrop"
    assert rt.resolve_smart_reframe("media", confirm=True)["warnings"] == []


def test_fusion_clip_and_frame_refusals(resolve, tmp_path) -> None:
    assert rt.resolve_create_fusion_clip([])["error_code"] == "INVALID_ITEM_ID"
    assert rt.resolve_create_fusion_clip(["media"])["error_code"] == "CONFIRMATION_REQUIRED"
    assert rt.resolve_export_frame(0, str(tmp_path / "f.tif"))["error_code"] == "INVALID_OUTPUT_PATH"
    assert rt.resolve_export_frame(-1, str(tmp_path / "f.png"))["error_code"] == "INVALID_FRAME"


def test_resolve_tools_registered_only_when_installed(monkeypatch) -> None:
    monkeypatch.setenv("FUSION_MCP_ENABLE_RESOLVE", "0")
    assert rb.resolve_installed() is False
    monkeypatch.setenv("FUSION_MCP_ENABLE_RESOLVE", "1")
    assert rb.resolve_installed() is True
