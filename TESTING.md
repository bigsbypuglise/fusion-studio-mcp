# Testing

## Unit Tests

Run:

```bash
.venv/bin/python -m pytest
.venv/bin/python -m ruff check src tests scripts
```

Current unit coverage includes:

- Structured error response shape.
- Fusion-shaped mocks for nodes, inputs, outputs, connected links, selected nodes, and FlowView positions.
- Compact agent summary generation.
- Missing-node errors for `fusion_get_node`.
- Safe editing success paths for scalar and point inputs, node rename, FlowView position, and node selection.
- Safe editing failures for missing nodes, invalid inputs, unsupported value types, disconnected Fusion, and no active comp.
- Undo cleanup on a synthetic `SetInput` failure.
- Controlled node creation, registry validation, image connect/disconnect, connection inspection, replace behavior, cycle rejection, deletion confirmation, and confirmed deletion.
- Strict per-input `FuID` validation when Fusion exposes allowed values in input attrs.
- Configurable node creation settings, partial setting failure reports, scalar/point keyframes, expression set/get/remove, confirmation guards, bad expressions, occupied animation states, and non-animatable inputs.
- Composition settings/current-frame/save tools.
- Transactional graph creation, rollback on invalid connections, batch input writes, batch keyframes, and confirmed batch deletion.
- Saver settings, render validation/status/abort guards, render output checks, diagnostics, graph export, and graph-request dry-run validation.

## Manual Integration Test

Use a disposable Fusion composition.

```bash
cd /path/to/fusion-studio-mcp
PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python scripts/test_fusion_connection.py
PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python scripts/inspect_read_only.py
```

Expected failure if Fusion is closed:

```json
{
  "success": false,
  "error_code": "FUSION_NOT_RUNNING"
}
```

Expected success when Fusion is open with a composition:

- Composition name/path when available
- Frame range
- Current frame
- Render dimensions
- Frame rate
- Node list
- Selected node list
- Compact AI-agent summary

Current live `Composition1` inspection result after the safe-editing milestone:

- Connection succeeds.
- Active comp name is `Composition1`.
- Disposable test nodes exist:
  - `FMC_Test_Background`, type `Background`, FlowView position approximately `(-1.999, 0.0)`.
  - `FMC_Test_Transform`, type `Transform`, FlowView position `(0.0, 0.0)`.
- `FMC_Test_Background.Output` connects to `FMC_Test_Transform.Input`.
- Both disposable nodes are selected.
- Summary reports 2 nodes, 2 selected, type counts `Background: 1` and `Transform: 1`, and terminal node `FMC_Test_Transform`.

Standalone Fusion Studio 21.0.2 does not require a terminal node. `MediaOut` is treated as
Resolve-specific and rejected for standalone creation. `Saver` is supported when created with an
explicit placeholder `Clip` setting.

## Live Editing Test

Live pytest coverage is opt-in because it modifies the active Fusion composition:

```bash
cd /path/to/fusion-studio-mcp
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_editing.py -q
```

Confirmed live edit behavior:

- `fusion_get_node_input` reads Transform `Blend` metadata and value without rendering.
- `fusion_set_node_input` successfully writes scalar `Blend`, scalar `Size`, and point `Center`.
- Point writes use dict/list input and Fusion confirms a table with indexed keys, including an observed third `0.0` coordinate.
- `fusion_set_node_name` renames a node and confirms the new name.
- `fusion_set_node_position` moves a node through `FlowView.SetPos`.
- `fusion_select_nodes` selects multiple nodes through `FlowView.Select`.
- Missing nodes return `NODE_NOT_FOUND`.
- Missing inputs return `INPUT_NOT_FOUND`.
- Image inputs passed to `fusion_set_node_input` return `UNSUPPORTED_INPUT_VALUE`.

## Live Connection Test

Run:

```bash
cd /path/to/fusion-studio-mcp
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_connections.py -q
```

Confirmed live connection and creation behavior:

- `fusion_create_node` creates `Background`, `Transform`, `Blur`, and `Saver`.
- `Saver` creation is nonblocking when a placeholder `Clip` path is supplied by the tool layer.
- `fusion_create_node("MediaOut")` returns `TOOL_ID_NOT_CREATABLE` in standalone Fusion.
- Invalid tool IDs return `TOOL_ID_NOT_FOUND`.
- `fusion_connect_nodes` connects Image `Output` sockets to Image `Input` sockets.
- Incompatible sockets, such as `Background.Output -> Transform.Blend`, return `INCOMPATIBLE_SOCKET_TYPES`.
- Occupied target inputs return `TARGET_INPUT_OCCUPIED` unless `replace=true`.
- `replace=true` disconnects the prior source and confirms the new source.
- `fusion_disconnect_input` removes an existing input connection and confirms `null`.
- `fusion_get_connections` reports image-flow links without calling output values.
- `fusion_delete_node` rejects deletion without confirmation and deletes exactly one node with `confirm=true`.
- Built-in Background color controls are separate scalar Number inputs. Live validation set
  `TopLeftRed=0.25`, `TopLeftGreen=0.5`, and `TopLeftBlue=0.75`.

## Live Animation Test

Run:

```bash
cd /path/to/fusion-studio-mcp
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_animation.py -q
```

Confirmed live animation behavior:

- `fusion_create_node("Saver", settings={"Clip": path})` creates Saver without placeholder warnings.
- Create-node settings are applied after creation; partial failures report successes and failures.
- Grouped RGB/RGBA dictionaries are rejected for Background channel inputs because Fusion exposes those as scalar Number controls.
- Transform `Size` keyframes use `BezierSpline`.
- Transform `Center` keyframes use `Path`.
- Live test animated Size at frames `0`, `10`, and `20`, then deleted frame `10`; remaining Size frames were `0` and `20`.
- Live test animated Center at frames `0` and `20` and read both point values back.
- `fusion_set_expression("Angle", "time/10")` succeeds; `fusion_remove_expression(..., confirm=true)` restores static state.
- Bad expression strings that evaluate to `None` at the current frame return `SET_EXPRESSION_FAILED`.
- Existing keyframed/expression states return `ANIMATION_STATE_OCCUPIED` unless the setter is called with `replace=true`.
- Setting expressions on occupied keyframed inputs returns `ANIMATION_STATE_OCCUPIED`.
- Invalid frames, missing nodes, and image inputs return structured errors.

## Live Batch / Composition Test

Run:

```bash
cd /path/to/fusion-studio-mcp
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_batch_composition.py -q
```

Confirmed live batch behavior:

- `fusion_create_graph` builds `Background -> Transform -> Blur -> Saver` in one request.
- The graph request sets comp range, node positions, Background scalar color channels, Blur `XBlurSize`, and Saver `Clip`.
- `fusion_batch_set_keyframes` keys Transform `Size` and `Center` in one undo group.
- `fusion_get_connections` confirms the three image-flow links.
- `fusion_save_comp` saves a disposable `/tmp/fusionmcp_batch_*.comp` file and `fusion_get_comp_path` reports the saved path.
- An intentionally invalid connection rolls back nodes created by that failed graph request and leaves no matching rollback nodes behind.

## Live Render / Release Test

Run:

```bash
cd /path/to/fusion-studio-mcp
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_render_release.py -q
```

Current live status:

- Graph building, Saver Clip setting, render validation, missing-folder validation, overwrite protection, invalid-range protection, disconnected-Saver validation, abort confirmation, graph export, graph request dry-run validation, and graph rebuild coverage are present.
- `scripts/diagnose_saver_initialization.py` runs Saver initialization experiments in timed subprocesses and now calls the same canonical Saver render transaction used by `fusion_render`.
- The confirmed public sequence is: create an unlocked fresh comp, lock while adding `Background` and `Saver`, set Saver `Clip` after creation, connect while locked, unlock, and render with the original Saver object through `comp.Render({"Start": frame, "End": frame, "Wait": True, "Tool": saver, ...})`.
- The previous live `xfail` was removed after five consecutive public `fusion_create_graph -> fusion_validate_render -> fusion_render` cycles wrote EXR output files under unique `/tmp/fusionmcp_public_canonical_*` folders.

Release-hardening live checks should also cover:

- one-frame EXR, three-frame EXR sequence, PNG sequence, custom ranges, paths containing spaces, and multiple Savers with one explicitly selected Saver
- missing output directory, disconnected Saver, invalid range, and existing-output overwrite protection
- whole-comp `fusion_render(confirm=true)` behavior with one Saver and multiple Savers
- real-world acceptance graph creation/export/rebuild/save/render using `Background -> Transform -> Blur -> ColorCorrector -> Merge -> Saver`

Use unique output directories for every render. Root-level `/tmp/*.exr` paths were less reliable in
Fusion 21.0.2 than per-run folders.

## Fresh Environment Setup Test

To verify installation from scratch:

```bash
cd /path/to/fusion-studio-mcp
PYTHON_BIN=/opt/homebrew/bin/python3.11 VENV_DIR=/tmp/fusionmcp_fresh_venv scripts/setup_local.sh
/tmp/fusionmcp_fresh_venv/bin/python -m pytest -q
/tmp/fusionmcp_fresh_venv/bin/python -m ruff check src tests scripts
```

macOS setup is live-tested with Fusion Studio 21.0.2 at
`/Applications/Blackmagic Fusion 21/Fusion.app`. Windows setup is documented in `README.md` and
`scripts/setup_local.ps1`, but still requires clean-machine Windows validation before it should be
described as live-tested.

## Mask / Tracker Discovery Probe (v0.2 Phase 0)

Needs a running Fusion Studio. Creates a few disposable comps and renders single PNG frames to a
temporary folder.

```powershell
$env:FUSION_SCRIPT_LIB = "C:\Program Files\Blackmagic Design\Fusion 21"
.venv\Scripts\python.exe scripts\probe_masks_trackers.py
```

- `--case <name>` runs one case; `--include-risky` adds the IntelliTrack and Camera Tracker Solve
  cases, which are known to wedge Fusion until it is restarted.
- The report goes to `logs/probe_<date>.json`. A case that times out is reported as `timeout`, or
  `blocked_by_dialog` with the dialog window titles, and the run stops there.

## Phase 1 Foundations (v0.2)

Unit tests (no Fusion): `tests/test_phase1_foundations.py` covers settings tables, dialog
classification, locked renders, button guards, mask and link rules and PNG stats.

Live tests (Windows, Fusion Studio 21.2 running):

```powershell
$env:RUN_FUSION_LIVE_TESTS = "1"
.venv\Scripts\python.exe -m pytest -v -o faulthandler_timeout=150 tests\test_live_phase1.py
```

- Each test builds a new comp from `tests/fixtures/synthetic_square_clip.json` (a white square
  moving across black over frames 0..20) and checks results by rendering, not by return values:
  mask coverage, a subtracted ellipse half, a point track and a Magic Mask matte that follows the
  square (alpha mean within 15% of the square's area at frames 0, 10 and 20).
- Comps are left open: closing a modified comp opens a save prompt that blocks scripting.
- If Fusion shows a dialog, the tools say so with its text. If Fusion stops responding, restart it;
  the tracked-Tracker link case is guarded for that reason.

Last run, 2026-12-10, Windows 11, Fusion Studio 21.2: 5/5 Phase 1 live tests and the 5 existing live
tests passed; 73 unit tests passed.

## Phase 2 Masks (v0.2)

Unit tests (no Fusion): `tests/test_masks.py` models Fusion's polygon keys with fakes and covers point
parsing, shape/image space, point edits, the replace / key-exists / point-count rules, B-spline key
tables, property validation, the detached `AddTool` helper and the alpha centroid.

Live tests (Windows, Fusion Studio 21.2 running):

```powershell
$env:RUN_FUSION_LIVE_TESTS = "1"
.venv\Scripts\python.exe -m pytest -v -o faulthandler_timeout=150 tests\test_live_masks.py
```

Every shape is checked by rendering: alpha coverage within 2% of the analytic area (shoelace area
in shape units; ellipse areas aspect-corrected), centroids within 0.005 for tracked masks.

- Polygon: 6-point static shape read back below 1e-6; keys at 0/10/20 with an interpolated frame 5
  whose rendered area matches its read-back; point 3 moved at frame 10; a point inserted on every
  key; an image-space shape; invert; a mask on a Blur's `EffectMask`; error codes for overwriting
  without `replace`, an existing key and a changed point count.
- Ellipse, rectangle, triangle, static and keyed B-spline, a three-shape MultiPoly with a subtracted
  shape, and a rectangle minus an ellipse through `combine_with`.
- A pasted path Tracker (0.3, 0.4) → (0.7, 0.6) drives one mask by link and an offset mask by
  expression; a Planar Tracker with a crafted `Track` matrix moves a mask through a PlanarTransform.
- A rendered matte PNG loaded into a BitmapMask on a clean comp, and its inverse.

Last run, 2026-12-10, Windows 11, Fusion Studio 21.2: 5/5 mask live tests, 15/15 live tests across all
`tests/test_live_*.py` files, 91 unit tests passed; ruff clean.

## Phase 3 Tracker and Planar Tracker (v0.3)

Unit tests (no Fusion): `tests/test_trackers.py` covers the ToRef matrix conversion and inverse,
path and region parsing, the pasted Tracker table (IsAI = False slots, imported paths, rollback),
run guards (no image, no region, wrong mode), corner/merge/reference validation, output names,
the placeholder track key, track-data writes, the job console window and the preview time restore.

Live tests (Windows, Fusion Studio 21.2 running):

```powershell
$env:RUN_FUSION_LIVE_TESTS = "1"
.venv\Scripts\python.exe -m pytest -v -s -o faulthandler_timeout=400 tests\test_live_trackers.py
```

`-s` prints the measured errors (pixels of a 1920x1080 frame). Pass criteria from the brief:
point tracks mean < 0.5 px and max < 2 px; steady drift < 1 px; corner positioning and planar
corners within 2 px; imported tracks to the same thresholds. Last run:

| Check | Result |
|---|---|
| Square, forward track | mean 0.008 px, max 0.011 px |
| Square, reverse track (pattern at frame 20) | mean 0.008 px, max 0.011 px |
| Steady link (`Transform.Center` ← `SteadyPosition`) | drift 0.000 px |
| `fusion_tracker_stabilize_setup` output | drift 0.000 px |
| Point added with `fusion_tracker_add_point` | mean 0.008 px, max 0.011 px |
| Imported path read back / steady link from it | 0.000 px / drift 0.000 px |
| Corner positioning, 4 points on a perspective-warped plate (every-frame adaptive) | tracks max 0.44 px; rendered insert centroid ≤ 0.34 px, coverage within 0.2% |
| Planar region corners (homography vs truth, 21 frames) | max 0.30 px |
| Planar steady (red dot) | drift 0.28 px |
| Planar corner pin (insert centroid) | ≤ 0.58 px |
| PlanarTransform (dot drawn at the reference frame) | ≤ 0.24 px |
| Track data copied to a second Planar Tracker | steady drift 0.28 px (identical) |

Last run, 2026-12-10, Windows 11, Fusion Studio 21.2: 4/4 tracker live tests, 19/19 live tests across
all `tests/test_live_*.py` files, 106 unit tests passed; ruff clean.

## Phase 4 Magic Mask, Camera Tracker, Surface Tracker (v0.4)

Unit tests (no Fusion): `tests/test_phase4.py` covers the track-set and reconstruction readers,
the solve preflight (refused below 8 usable tracks), the progress-dialog job wait, the allow-list,
Magic Mask point and finesse validation, the pasted strokes table and direction mapping, Camera
Tracker refusals, solve report, export flags and new-node report, the Surface Tracker's flat
boundary, and 3D node / 3D link creation.

Live tests (Windows, Fusion Studio 21.2 running). They are marked `studio_only` (registered in
`pyproject.toml`), so `-m "not studio_only"` skips them on free Fusion:

```powershell
$env:RUN_FUSION_LIVE_TESTS = "1"
.venv\Scripts\python.exe -m pytest -v -s -o faulthandler_timeout=600 tests\test_live_phase4.py
```

Pass criteria from the brief: Magic Mask matte IoU > 0.9 against the ground-truth alpha after one
positive point and 10+ tracked frames; Camera Tracker average solve error < 1.0 px on a synthetic
dolly and the camera path within tolerance. The scene is noise-textured planes at five depths, with
a Camera3D trucking 3 units along X over 31 frames. The solve's scale is free, so the path is checked
for straightness, even pacing and no rotation; the exported camera is checked by reprojection (a
small sphere at a solved point, rendered through the exported Camera3D, must land on that point's 2D
track). Last run:

| Check | Result |
|---|---|
| Magic Mask forward, one positive + one negative point (frames 0/4/8/12) | IoU 0.9994 / 0.9995 / 0.9993 / 0.9993 |
| Magic Mask reverse from frame 12 (frames 0/6) | IoU 0.9994 / 0.9994 |
| Matte finesse erode, no re-track | coverage 0.0636 → 0.0404 |
| One-frame steps from frame 6 | tracked range end 7, then 8; rendered 8..8 |
| Camera Tracker auto track | 142 tracks, 93 usable (≥ 6 frames), median length 12 |
| Camera Tracker solve | average solve error 0.031 px (locators median 0.027, max 0.076), converged |
| Solved camera path | off-line 0.03%, pacing 0.04% of travel, max rotation 0.008° |
| Export | Camera3D, PointCloud3D, ground plane, Merge3D, Renderer3D; a second export refused |
| Reprojection through the exported camera (4 points × 3 frames) | max 0.039 px |
| Surface Tracker create + boundary; bare track press | boundary read back; press refused (`SURFACE_TRACKER_NOT_READY`) |
| Surface Tracker track (v0.5.1): overlay vs plate sliding 0.015 width/frame | forward 0-10 in 1.5 s, error ≤ 0.47 px; reverse re-track (`replace=true`, backup) 0.0 px |

Last run, 2026-12-10, Windows 11, Fusion Studio 21.2: 3/3 Phase 4 live tests. Across all
`tests/test_live_*.py` files 21/22 passed in one full run; the one failure was this file's
Camera Tracker test (an over-strict check on the exported render, since fixed), and the Phase 4
file then passed 3/3. 131 unit tests passed; ruff clean.

## Phase 5 Resolve Bridge (v0.5)

Unit tests (no Resolve): `tests/test_resolve.py` uses fake Resolve objects that copy the probed behaviour
(import replaces the active comp, AddFusionComp appends a default one). It covers the `CONNECTED_TO_RESOLVE`
guard, the target proxy and stale targets, `fusion_new_comp` / `fusion_open_comp` refusals while targeting,
import modes (add, first comp, replace with backup, new item), export path checks, Magic Mask / stabilise /
reframe confirmations and warnings, and the Resolve dialog check.

Live tests (Windows; Resolve Studio with external scripting Local, and Fusion Studio, both running). They are
marked `resolve` and switch Resolve to a disposable project named `FusionMCP_Live_Test`:

```powershell
$env:RUN_RESOLVE_LIVE_TESTS = "1"
.venv\Scripts\python.exe -m pytest -v -s tests\test_live_resolve.py
```

Pass criterion from the brief: export a comp from Fusion Studio, import it on a timeline item, load it, read
the node list: identical. Everything else is checked by frames exported from Resolve. Last run:

| Check | Result |
|---|---|
| Fusion Studio → Resolve node list (BG → Blur → Transform) | identical; back to Fusion Studio identical |
| Resolve timeline frame vs Fusion Studio preview (R / G / B means) | 0.6757 / 0.2120 / 0 vs 0.6762 / 0.2113 / 0 |
| `fusion_*` edit on a targeted Resolve comp, seen on Resolve's timeline | green 0.212 → 0.593 (preview 0.592); no dialog left |
| Import guard: replacing user nodes without `replace=true` | refused; with it, backup .comp holds the old nodes |
| Stabilise on a known shake (±6 / ±4 px) | jitter 6.46 px → 0.66 px (raw offsets matched the truth exactly) |
| Smart Reframe on a 360x640 timeline, subject centroid x | 0.31-0.68 vs 0.11-0.84 with a centre crop |
| Magic Mask without strokes | `MAGIC_MASK_FAILED`, as documented |
| Fusion clip from two 16-frame items | one 32-frame item, renders |

Last run, 2026-12-11, Windows 11, Resolve Studio 21.2.1.7 and Fusion Studio 21.2: 6/6 Resolve live tests.
All 22 Fusion live tests across the other `tests/test_live_*.py` files passed afterwards (23 in v0.5.1, with the Surface Tracker track test), through the new
connection guard. 151 unit tests passed; ruff clean.

## Phase 6 Workflow Macros (v0.6)

Unit tests: `tests/test_workflows.py` stubs the tools each macro calls. They cover refusals before any
change (confirm, bad points or corners, names in use, missing nodes, export roles), the step order for
every method, stopping at a failed step or an unfinished job with `partial_changes`, and that
expression-driven inputs are reported and not evaluated.

Live tests: `tests/test_live_phase6.py` (Fusion Studio; Magic Mask and Camera Tracker are `studio_only`).

| Macro | Check | Result |
|---|---|---|
| `fusion_setup_roto` magic_mask | matte IoU vs ground-truth ellipse, frames 0 / 6 / 12 | 0.9994 / 0.9994 / 0.9993 |
| `fusion_setup_roto` ellipse + track | cut-out IoU, frames 0 / 6 / 12 | 1.0000 / 1.0000 / 1.0000 |
| `fusion_setup_roto` polygon, build only | alpha centroid vs requested square | (0.7, 0.7) exactly |
| `fusion_setup_screen_replace` | insert centroid vs moving quad, frames 0 / 10 / 20 | 0.25 / 0.52 / 0.58 px |
| `fusion_setup_stabilize` tracker | square drift over 0-20 | 0.0 px |
| `fusion_setup_stabilize` planar | red dot drift over 0-20 | 0.28 px |
| `fusion_setup_camera_track_scene` | usable tracks, solve error, exported renderer | 93, 0.031 px, point cloud renders |

All inputs are synthetic plates with a known truth; none of this has met real footage yet.

Last run, 2026-12-11, Windows 11, Fusion Studio 21.2: all 28 Fusion live tests (`tests/test_live_*.py` except Resolve) passed in 19.5 min; 168 unit tests passed; ruff clean.

## Production Safety

Do not run future write-operation tests on an important comp. Use a new disposable composition and save test outputs under `examples/` or `deliverables/test-renders/`.
