"""Live Resolve bridge tests (v0.5 Phase 5).

Opt in with RUN_RESOLVE_LIVE_TESTS=1. Needs DaVinci Resolve Studio (external scripting set to
Local) and Fusion Studio, both running. The tests switch Resolve to a disposable project named
``FusionMCP_Live_Test`` (created when missing), add timelines and media there, and create
compositions in Fusion Studio (never closed). Run them on a machine where switching Resolve's
project is fine.

Pass criteria (kickoff brief, test plan): export a comp from Fusion Studio, import it on a
timeline item, load it and read the node list: identical. Every feature is checked by pixels
through Resolve's own frame export.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
import time
import zlib
from pathlib import Path

import pytest

from fusion_mcp import resolve_bridge as rb
from fusion_mcp.dialogs import resolve_modal_state
from fusion_mcp.png import read_png
from fusion_mcp.tools import resolve as rt
from fusion_mcp.tools.comps import fusion_new_comp, fusion_open_comp
from fusion_mcp.tools.composition import fusion_save_comp
from fusion_mcp.tools.connections import fusion_connect_nodes, fusion_create_node
from fusion_mcp.tools.editing import fusion_set_node_input
from fusion_mcp.tools.inspection import fusion_list_nodes
from fusion_mcp.tools.preview import fusion_render_preview_frame

pytestmark = [
    pytest.mark.resolve,
    pytest.mark.skipif(
        os.environ.get("RUN_RESOLVE_LIVE_TESTS") != "1",
        reason="Live Resolve tests switch Resolve to a disposable project and need Fusion Studio running.",
    ),
]

PROJECT = "FusionMCP_Live_Test"
W, H, FRAMES = 640, 360, 16
WORK = Path(tempfile.mkdtemp(prefix="fusion_mcp_resolve_live_"))


def _ok(response: dict) -> dict:
    assert response.get("success") is True, response
    return response


def _stamp() -> str:
    return time.strftime("%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"


@pytest.fixture(scope="module")
def project():
    resolve = rb.connect_to_resolve()
    assert resolve, "Resolve is not reachable (Studio, external scripting Local)."
    manager = resolve.GetProjectManager()
    current = manager.GetCurrentProject()
    if current is None or current.GetName() != PROJECT:
        assert manager.LoadProject(PROJECT) or manager.CreateProject(PROJECT), "could not open the test project"
    rb.set_target(None)
    yield manager.GetCurrentProject()
    rb.set_target(None)
    assert not resolve_modal_state().get("modal_open"), "a Resolve dialog was left open"


def _empty_timeline(project, label: str):
    timeline = project.GetMediaPool().CreateEmptyTimeline(f"FMCP_{label}_{_stamp()}")
    assert timeline and project.SetCurrentTimeline(timeline)
    return timeline


def _shake_clip(project):
    """A 16-frame PNG sequence: a checker background shaken by a known offset and a red
    ellipse moving right. Imported once per module."""

    folder = WORK / "shake"
    if not folder.exists():
        folder.mkdir()
        for k in range(FRAMES):
            sx, sy = _shake(k)
            cx, cy = 200 + 14 * k + sx, 180 + sy
            rows = []
            for y in range(H):
                row = bytearray()
                for x in range(W):
                    v = 60 + 40 * ((((x - int(sx)) // 40) + ((y - int(sy)) // 40)) % 2)
                    inside = ((x - cx) / 70) ** 2 + ((y - cy) / 50) ** 2 <= 1
                    row += bytes((220, 60, 40) if inside else (v, v, v))
                rows.append(row)
            _write_png(folder / f"shake_{k:03d}.png", rows)
    pool = project.GetMediaPool()
    for clip in pool.GetRootFolder().GetClipList() or []:
        if str(clip.GetClipProperty("File Path") or "").startswith(str(folder)):
            return clip
    clips = pool.ImportMedia([{"FilePath": str(folder / "shake_%03d.png"), "StartIndex": 0, "EndIndex": FRAMES - 1}])
    assert clips, "Resolve did not import the PNG sequence"
    return clips[0]


def _shake(k: int) -> tuple[int, int]:
    return round(6 * math.sin(k * 1.3)), round(4 * math.cos(k * 0.9))


def _write_png(path: Path, rows: list[bytearray]) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    header = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _frame(item_id: str, frame: int, label: str, size: int = 0) -> dict:
    path = WORK / f"{label}_{frame:02d}_{_stamp()}.png"
    return _ok(rt.resolve_export_frame(frame, str(path), item_id=item_id, max_dimension=size))


def _gray(path: str) -> list[list[int]]:
    img = read_png(Path(path))
    ch = img["channels"]
    return [[row[x * ch] for x in range(img["width"])] for row in img["rows"]]


def _offset(ref: list[list[int]], cur: list[list[int]]) -> tuple[int, int]:
    """Integer shift of the checker band above the ellipse (rows 14-90) that best matches."""

    best = None
    for dy in range(-10, 11):
        for dx in range(-10, 11):
            total = 0
            for y in range(14, 90, 4):
                a, b = ref[y], cur[y + dy]
                for x in range(40, W - 40, 4):
                    total += abs(a[x] - b[x + dx])
            if best is None or total < best[0]:
                best = (total, dx, dy)
    assert best is not None
    return best[1], best[2]


def _jitter(offsets: list[tuple[int, int]]) -> float:
    """Mean size of the frame-to-frame second difference: shake, not slow drift."""

    steps = [
        math.hypot(offsets[i + 1][0] - 2 * offsets[i][0] + offsets[i - 1][0],
                   offsets[i + 1][1] - 2 * offsets[i][1] + offsets[i - 1][1])
        for i in range(1, len(offsets) - 1)
    ]
    return sum(steps) / len(steps)


def _red_x(path: str) -> float | None:
    img = read_png(Path(path))
    ch, xs = img["channels"], []
    for row in img["rows"]:
        for x in range(img["width"]):
            if row[x * ch] > 180 and row[x * ch + 1] < 110:
                xs.append(x)
    return sum(xs) / len(xs) / img["width"] if xs else None


def _fusion_studio_comp(label: str) -> tuple[str, dict]:
    """Build BG -> Blur -> Transform in Fusion Studio with our tools and save it."""

    _ok(fusion_new_comp(0, 30))
    _ok(fusion_create_node("Background", f"{label}_BG"))
    _ok(fusion_create_node("Blur", f"{label}_Blur"))
    _ok(fusion_create_node("Transform", f"{label}_TX"))
    _ok(fusion_connect_nodes(f"{label}_BG", "Output", f"{label}_Blur", "Input"))
    _ok(fusion_connect_nodes(f"{label}_Blur", "Output", f"{label}_TX", "Input"))
    for node, name, value in ((f"{label}_BG", "TopLeftRed", 0.8), (f"{label}_BG", "TopLeftGreen", 0.25),
                              (f"{label}_Blur", "XBlurSize", 6.0), (f"{label}_TX", "Angle", 20.0)):
        _ok(fusion_set_node_input(node, name, value))
    path = WORK / f"{label}_{_stamp()}.comp"
    _ok(fusion_save_comp(str(path)))
    preview = _ok(fusion_render_preview_frame(f"{label}_TX", frame=0))["stats"]["channels"]
    return str(path), preview


# --------------------------------------------------------------------------- round trip


def test_live_comp_round_trip_fusion_studio_to_resolve_and_back(project) -> None:
    _empty_timeline(project, "RoundTrip")
    path, studio_stats = _fusion_studio_comp("RT")
    studio_nodes = sorted(node["name"] for node in _ok(fusion_list_nodes())["nodes"])

    imported = _ok(rt.resolve_import_fusion_comp(path, new_item=True, media_out_from="RT_TX"))
    item_id, comp_name = imported["item"]["item_id"], imported["comp_name"]
    assert imported["media_out"]["source"] == "RT_TX"
    resolve_nodes = sorted(name for name in imported["tools"] if not name.startswith("MediaOut"))
    print(f"node list: Fusion Studio {studio_nodes} / Resolve {resolve_nodes}")
    assert resolve_nodes == studio_nodes

    # The same pixels: Resolve's timeline frame against Fusion Studio's preview render.
    frame = _frame(item_id, 0, "roundtrip")["stats"]["channels"]
    for channel in ("red", "green", "blue"):
        print(f"{channel}: Fusion Studio {studio_stats[channel]['mean']:.4f} / Resolve {frame[channel]['mean']:.4f}")
        assert abs(frame[channel]["mean"] - studio_stats[channel]["mean"]) < 0.02, channel

    loaded = _ok(rt.resolve_load_fusion_comp(item_id, comp_name))
    assert sorted(n for n in loaded["tools"] if not n.startswith("MediaOut")) == studio_nodes

    back = WORK / f"from_resolve_{_stamp()}.comp"
    _ok(rt.resolve_export_fusion_comp(item_id, comp_name, str(back)))
    _ok(fusion_open_comp(str(back)))
    reopened = sorted(node["name"] for node in _ok(fusion_list_nodes())["nodes"] if node["name"] != "MediaOut1")
    assert reopened == studio_nodes


# --------------------------------------------------------------------------- fusion_* on a Resolve comp


def test_live_fusion_tools_on_a_resolve_comp(project) -> None:
    _empty_timeline(project, "Target")
    path, _ = _fusion_studio_comp("TG")
    imported = _ok(rt.resolve_import_fusion_comp(path, new_item=True, media_out_from="TG_TX"))
    item_id, comp_name = imported["item"]["item_id"], imported["comp_name"]
    before = _frame(item_id, 0, "target_before")["stats"]["channels"]["green"]["mean"]

    try:
        _ok(rt.resolve_target_fusion_page_comp(item_id, comp_name))
        names = sorted(node["name"] for node in _ok(fusion_list_nodes())["nodes"])
        assert "TG_TX" in names and "MediaOut1" in names
        assert fusion_new_comp()["error_code"] == "RESOLVE_TARGET_ACTIVE"
        _ok(fusion_set_node_input("TG_BG", "TopLeftGreen", 0.7))
        _ok(fusion_create_node("Background", "TG_Extra"))
        preview = _ok(fusion_render_preview_frame("TG_TX", frame=0))["stats"]["channels"]["green"]["mean"]
        assert not resolve_modal_state().get("modal_open"), "the preview render left a dialog in Resolve"
    finally:
        _ok(rt.resolve_target_fusion_page_comp(clear=True))

    after = _frame(item_id, 0, "target_after")["stats"]["channels"]["green"]["mean"]
    print(f"green on the Resolve timeline: {before:.4f} -> {after:.4f} (preview {preview:.4f})")
    assert after > before + 0.2 and abs(after - preview) < 0.02
    listed = _ok(rt.resolve_list_fusion_comps(item_id=item_id, include_tools=True))
    assert "TG_Extra" in listed["items"][0]["comp_tools"][comp_name]
    assert "TG_Extra" not in [n["name"] for n in _ok(fusion_list_nodes())["nodes"]]  # back on Fusion Studio


def test_live_import_guards_existing_work(project) -> None:
    _empty_timeline(project, "Guard")
    item_id = _ok(rt.resolve_insert_fusion_composition())["item"]["item_id"]
    path, _ = _fusion_studio_comp("GD")
    first = _ok(rt.resolve_import_fusion_comp(path, item_id=item_id, comp_name="Composition 1"))  # default comp
    assert first["backup_path"]
    refused = rt.resolve_import_fusion_comp(path, item_id=item_id, comp_name="Composition 1")
    assert refused["error_code"] == "COMP_HAS_CONTENT"
    added = _ok(rt.resolve_import_fusion_comp(path, item_id=item_id))
    assert added["comp_name"] == "Composition 2"
    replaced = _ok(rt.resolve_import_fusion_comp(path, item_id=item_id, comp_name="Composition 1", replace=True))
    backup = Path(replaced["backup_path"])
    assert backup.is_file() and "GD_TX" in backup.read_text(encoding="utf-8", errors="replace")
    names = _ok(rt.resolve_list_fusion_comps(item_id=item_id))["items"][0]["fusion_comps"]
    assert names == ["Composition 1", "Composition 2"]


# --------------------------------------------------------------------------- clip operations


def test_live_stabilize_removes_shake(project) -> None:
    clip = _shake_clip(project)
    measured = {}
    for label, stabilize in (("raw", False), ("stab", True)):
        timeline = project.GetMediaPool().CreateTimelineFromClips(f"FMCP_{label}_{_stamp()}", [clip])
        assert timeline and project.SetCurrentTimeline(timeline)
        item_id = timeline.GetItemListInTrack("video", 1)[0].GetUniqueId()
        if stabilize:
            assert rt.resolve_stabilize_clip(item_id)["error_code"] == "CONFIRMATION_REQUIRED"
            _ok(rt.resolve_stabilize_clip(item_id, confirm=True))
        ref = _gray(_frame(item_id, 0, label, W)["path"])
        offsets = [(0, 0)] + [_offset(ref, _gray(_frame(item_id, k, label, W)["path"])) for k in range(1, FRAMES)]
        measured[label] = offsets
    truth = [(sx - _shake(0)[0], sy - _shake(0)[1]) for sx, sy in map(_shake, range(FRAMES))]
    raw_error = max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(measured["raw"], truth))
    raw, stab = _jitter(measured["raw"]), _jitter(measured["stab"])
    print(f"raw offsets match the known shake within {raw_error:.1f} px; jitter raw {raw:.2f} px -> stabilised {stab:.2f} px")
    assert raw_error <= 1.5
    assert stab < 0.35 * raw


def test_live_smart_reframe_follows_the_subject(project) -> None:
    clip = _shake_clip(project)
    spread = {}
    for label, reframe in (("crop", False), ("reframe", True)):
        timeline = project.GetMediaPool().CreateTimelineFromClips(f"FMCP_v{label}_{_stamp()}", [clip])
        assert timeline and project.SetCurrentTimeline(timeline)
        for key, value in (("useCustomSettings", "1"), ("timelineResolutionWidth", "360"),
                           ("timelineResolutionHeight", "640"), ("timelineInputResMismatchBehavior", "scaleToCrop")):
            assert timeline.SetSetting(key, value), key
        item_id = timeline.GetItemListInTrack("video", 1)[0].GetUniqueId()
        if reframe:
            result = _ok(rt.resolve_smart_reframe(item_id, confirm=True))
            assert result["warnings"] == []
        xs = [_red_x(_frame(item_id, k, f"v{label}")["path"]) for k in (0, 5, 10, 15)]
        assert all(x is not None for x in xs), xs
        spread[label] = max(xs) - min(xs)
        print(f"{label}: red centroid x {[round(x, 3) for x in xs]}")
    assert spread["reframe"] < 0.6 * spread["crop"], spread


def test_live_magic_mask_and_fusion_clip(project) -> None:
    clip = _shake_clip(project)
    timeline = project.GetMediaPool().CreateTimelineFromClips(f"FMCP_mm_{_stamp()}", [clip])
    assert timeline and project.SetCurrentTimeline(timeline)
    assert project.GetMediaPool().AppendToTimeline([clip])
    ids = [item.GetUniqueId() for item in timeline.GetItemListInTrack("video", 1)]
    # Scripts cannot draw Color page Magic Mask strokes; without them Resolve returns False.
    failed = rt.resolve_create_magic_mask(ids[0], mode="forward", confirm=True)
    assert failed["error_code"] == "MAGIC_MASK_FAILED"
    assert rt.resolve_regenerate_magic_mask(ids[0], confirm=True)["error_code"] == "MAGIC_MASK_FAILED"

    fused = _ok(rt.resolve_create_fusion_clip(ids, confirm=True))
    assert fused["item"]["duration"] == 2 * FRAMES
    remaining = _ok(rt.resolve_list_fusion_comps())["items"]
    assert [item["item_id"] for item in remaining] == [fused["item"]["item_id"]]
    assert _red_x(_frame(fused["item"]["item_id"], FRAMES + 3, "fusionclip")["path"]) is not None
