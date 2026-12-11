# Changelog

## 0.6.0 - 2026-12-11

### Phase 6: workflow macros

Four new tools (111 in total) that build a whole setup in one call, each render-verified against a
known synthetic truth on Fusion Studio 21.2:

- `fusion_setup_roto`: Magic Mask (strokes on a reference frame, tracked forward, backward or both;
  IoU 0.9993-0.9994 vs ground truth), or a polygon / B-spline / ellipse / rectangle on a MatteControl,
  optionally following a point Tracker (tracked ellipse IoU 1.0000 at frames 0/6/12; static polygon
  cut-out centred where asked).
- `fusion_setup_screen_replace`: Planar Tracker on the screen, then Corner Pin of the replacement
  (insert within 0.25-0.58 px of the moving quad at frames 0/10/20).
- `fusion_setup_stabilize`: point Tracker match move (drift 0.0 px) or Planar Tracker Steady (0.28 px).
- `fusion_setup_camera_track_scene`: Camera Tracker auto track, solve and export of camera, point
  cloud, ground plane and renderer (93 tracks, solve error 0.031 px on the synthetic dolly).

Each macro checks its arguments, the node names it will create and `confirm` before changing
anything, then runs the existing tools step by step (own undo group and guards each) and stops at the
first failed step or unfinished tracking job, reporting `failed_step`, `remaining_steps` and the nodes
it built in `partial_changes`.

### Fixes found while building them

- Reading an input driven by an expression could freeze Fusion right after a comp edit. It happened
  on the mask Center that `fusion_attach_mask_to_track` links to a Tracker; Fusion needed a restart.
  Inputs with an expression are now reported by their expression text (`"expression"` in input
  entries) and not evaluated. Node counts before and after an edit no longer read every input of
  every tool.
- A match-moving point Tracker rendered the frame under the playhead unprocessed after a scripted
  playhead move, in preview and Saver renders alike. `fusion_tracker_set_operation` /
  `fusion_tracker_stabilize_setup` in match_move now park the playhead on the reference frame, where
  the result is the same either way (`playhead_frame` in the result, plus a warning).
- `fusion_surface_tracker_create`'s description no longer calls tracking UI-only.

## 0.5.1 - 2026-12-11

### Surface Tracker tracking from a script

- New `fusion_surface_tracker_track(node_name, direction, start_frame, confirm, replace)` (107 tools).
  Phase 4 concluded Surface Tracker tracking was UI-only; it was not. The track buttons only work
  once the tool is viewed, its mesh is built (Mesh stage) and its `ProcessStage` is Track, which is
  what the Inspector does when you click through its stages. The tool does those steps and then runs
  the track as a job. Live: a plate sliding 0.015 of the width per frame was tracked 0-10 in 1.5 s, and
  the warped overlay stayed within 0.47 px of the plate; a reverse re-track matched to 0.0 px.
- Re-tracking a tool that holds a track needs `replace=true`; its settings are saved to a backup
  `.setting` first and the mesh is regenerated.
- The Surface Tracker track buttons are on the `fusion_press_button` allow-list, with a preflight
  that refuses them (`SURFACE_TRACKER_NOT_READY`) until the mesh exists and the Track stage is set.
- `fusion_surface_tracker_create` no longer warns that tracking is UI-only; it names the next step.
- No UI automation was needed (Anj had allowed it for this).

## 0.5.0 - 2026-12-11

### Phase 5: Resolve bridge

New `resolve_*` MCP tools (13, 106 in total), verified on DaVinci Resolve Studio 21.2.1 by exporting
frames from Resolve. They are registered when Resolve is installed (`FUSION_MCP_ENABLE_RESOLVE` overrides):

- `resolve_get_status`, `resolve_list_fusion_comps`, `resolve_load_fusion_comp`.
- `resolve_import_fusion_comp` / `resolve_export_fusion_comp`: move comps between Fusion Studio and timeline
  items. Resolve's `ImportFusionComp` replaces the active comp (not what its reference says), so the tool adds
  a comp by default and replaces one only with `replace=true`, after exporting a backup. `media_out_from`
  wires a MediaOut so the timeline shows a comp built in Fusion Studio.
- `resolve_target_fusion_page_comp`: every `fusion_*` tool runs on a Resolve Fusion-page comp until cleared.
- `resolve_insert_fusion_composition`, `resolve_create_fusion_clip`, `resolve_stabilize_clip`,
  `resolve_smart_reframe`, `resolve_export_frame`.
- `resolve_create_magic_mask` / `resolve_regenerate_magic_mask`: Color page analysis. Scripts cannot draw
  strokes, so without strokes drawn in Resolve they report `MAGIC_MASK_FAILED` and say why.

Measured on the live tests: a comp built in Fusion Studio comes back from Resolve with the same nodes, and
Resolve's frame matches Fusion Studio's preview within 0.001 per channel; an edit made with `fusion_*` tools
on a targeted Resolve comp shows on Resolve's timeline (green 0.21 → 0.59, preview 0.59); stabilise cut
frame-to-frame jitter from 6.5 px to 0.7 px on a known shake; Smart Reframe kept the subject within 0.31-0.68
of a vertical frame (0.11-0.84 with a centre crop).

Safety:

- With Fusion Studio closed, Fusion's scripting connection silently reached Resolve's built-in Fusion, so
  `fusion_*` tools would have edited Resolve. They now refuse with `CONNECTED_TO_RESOLVE` unless a Resolve comp
  was targeted on purpose.
- Any Resolve modal blocks Resolve's scripting API; `resolve_*` tools check first and report
  `RESOLVE_BLOCKED_BY_DIALOG` with the dialog's text. Dialog detection follows the Fusion target.

Also: `briefs/native_mcp_diff_2026-12-11.md` compares Resolve 21.2.1's own MCP server (19 tools, none for the
Fusion page) with this one; a `resolve` pytest marker.

## 0.4.0 - 2026-12-10

### Phase 4: Magic Mask, Camera Tracker, Surface Tracker

New MCP tools (10, 93 in total). All three are Fusion Studio tools, and their live tests are marked
`studio_only` (a registered pytest marker):

- `fusion_magic_mask_create`: a Magic Mask from points `[{x, y, positive}]` (one stroke each,
  pasted onto a strokes spline at the reference frame), `faster` / `better` quality, and optional
  matte finesse. Rolls back on failure.
- `fusion_magic_mask_track` (forward, reverse, forward then reverse, one frame either way; a job
  with `confirm=true`), `fusion_magic_mask_status` (strokes, tracked frame range, finesse) and
  `fusion_magic_mask_set_finesse` (no re-track needed).
- `fusion_camera_tracker_create` (focal length, film gate, aperture, track mask),
  `fusion_camera_tracker_auto_track`, `fusion_camera_tracker_solve`,
  `fusion_camera_tracker_get_solve_report` (tracks, average solve error in px, locators, focal
  length, lens, solved camera path) and `fusion_camera_tracker_export_scene` (Fusion's Export
  button: animated Camera3D, PointCloud3D, ground plane, LensDistort, Merge3D, Renderer3D).
- `fusion_surface_tracker_create`: a Surface Tracker with its boundary polygon. Its tracking is
  UI-only on Fusion 21.2 (the track buttons do nothing from a script), so they are off the
  allow-list.

Measured on the live tests: Magic Mask matte IoU 0.9993-0.9995 against the true alpha on every
checked frame, forward and reverse, from one positive point; one-frame steps advance exactly one
frame. Camera Tracker on a synthetic dolly: 142 auto tracks, average solve error 0.031 px, the
solved path straight and evenly paced to 0.04% with under 0.01° of rotation, and solved points
reprojected through the exported camera within 0.04 px of their 2D tracks.

Changes and fixes:

- Jobs wait through Fusion's self-closing "Solving frames" progress window instead of reporting
  `BLOCKED_BY_DIALOG`, and a job is not finished while its button press has not returned.
- Camera Tracker `DoSolve` is refused below 8 usable tracks (`NOT_ENOUGH_TRACKS`), also through
  `fusion_press_button`: a solve with no tracks opened a modal dialog that froze the bridge.
  `AutoTrack` and `DoSolve` are now marked live-verified; `RunExporter` is allow-listed.
- Scene export waits for all exported nodes (the press returns before they all exist) and
  disconnects the camera's image plane when `image_plane=false` (Fusion wires it regardless).
- Magic Mask track results include `rendered_range` (from Fusion's console), because Fusion does
  not save the start of the tracked range after a reverse track.
- All five Magic Mask track buttons are marked live-verified.
- `fusion_create_node` creates the 3D nodes (Shape3D, ImagePlane3D, Cube3D, PointCloud3D,
  Text3D, Merge3D, Camera3D, Renderer3D, Transform3D, ...). `fusion_connect_nodes` edits 3D scene
  links and connects an image to a 3D material input (Fusion uses it as the texture).

## 0.3.0 - 2026-12-10

### Phase 3: Tracker and Planar Tracker

New MCP tools (15, 83 in total), all render-verified on Fusion Studio 21.2 against synthetic
clips with known motion:

- `fusion_tracker_create`: a Tracker with classic pattern points only. It is pasted with
  `IsAI = False` slots, so there is no IntelliTrack slot and none of its freezes. Per-point pattern
  and search sizes, pattern frame, and an optional imported `path` (external tracks).
  Rolls back on failure.
- `fusion_tracker_add_point`, `fusion_tracker_run` (forward / reverse / bidirectional as a job,
  `confirm=true`), `fusion_tracker_get_path`, `fusion_tracker_set_path` (`replace=true`).
- `fusion_tracker_set_operation` (match move, corner positioning, perspective positioning;
  merge, corners, mapping, reference), `fusion_tracker_stabilize_setup`,
  `fusion_tracker_link_output` (steady / unsteady / per-point outputs).
- `fusion_planar_tracker_create`, `_set_region`, `_run` (refuses a missing region or the wrong
  mode before Fusion can open its modal "Track failed" dialog), `_set_mode` (track / steady /
  corner pin), `_create_planar_transform`, `_get_track_data` / `_set_track_data` (per-frame 3x3
  homographies).

Measured on the live tests: point tracks 0.01 px forward and reverse; steady link and stabilise
drift 0 px; 4-point corner positioning within 0.6 px; planar region corners, steady and corner
pin within 0.6 px; imported tracks behave like native ones.

The IntelliTrack freeze from Phase 1 is avoided rather than fixed: it is tied to the
IntelliTrack slot, and the new tools never create one. `fusion_link_input` still refuses
Trackers that have a tracked IntelliTrack slot.

Fixes:

- `fusion_render_preview_frame` left the comp's render range and current frame at the
  previewed frame. It now restores both.
- Track jobs read only the console lines written during the job, so an old "Render failed" line
  no longer marks a new job as failed.
- `TrackReverse` is allow-listed as a track press. The Planar Tracker's `CreatePlanarTransform`
  button is no longer allow-listed: from a script it returns success but creates nothing.

## 0.2.0 - 2026-12-10

### Phase 2: masks

New MCP tools (9, 68 in total), all render-verified on Fusion Studio 21.2:

- `fusion_create_mask`: polygon, B-spline, ellipse, rectangle, triangle, MultiPoly, bitmap, wand
  and ranges masks with shape, properties and wiring in one undo step; rolls back on failure.
- `fusion_get_mask_shape`, `fusion_set_mask_shape`: static or keyed points, in Fusion's shape
  space or 0..1 image space; ellipse/rectangle/triangle report their parameters.
- `fusion_animate_mask`: several shape keys in one step; refuses mixed point counts.
- `fusion_edit_mask_points`: move / insert / delete / set_handles; structural edits on an animated
  shape apply to every key.
- `fusion_set_mask_properties`: validated all-or-nothing property edits; animated inputs refused.
- `fusion_multipoly_add_shape`: MultiPoly sub-shapes with their own paint mode.
- `fusion_attach_mask_to_track`: Tracker (`UnsteadyPosition`, offset kept by expression, optional
  angle/size) or Planar Tracker (PlanarTransform inserted after the mask).
- `fusion_mask_from_matte_sequence`: matte file or image node into a BitmapMask.

Error codes include `SHAPE_REPLACE_REQUIRED`, `KEYFRAME_EXISTS`, `POINT_COUNT_MISMATCH`,
`IMAGE_SPACE_UNSUPPORTED`, `INPUT_ANIMATED` and `TRACKER_LINK_FREEZE_RISK`.

Fixes:

- `fusion_render_preview_frame` could wire its temporary rig into the user's graph: Fusion's
  auto-placed `AddTool` connects new tools to the active tool. The rig is now added with no active
  tool at a fixed far position, its connections are verified, and it is removed on failure
  (`PREVIEW_RIG_FAILED`). `fusion_add_loader` no longer auto-wires either.
- Preview stats now include the alpha centroid and bounding box.

### Phase 1: foundations

New MCP tools (16, 59 in total):

- `fusion_probe_capabilities`: Fusion version, Studio-only tools present, modal dialog state and
  the verified capability table, read-only.
- `fusion_new_comp`, `fusion_open_comp` (reports Loaders whose media is missing),
  `fusion_add_loader`.
- `fusion_get_tool_settings`, `fusion_apply_tool_settings`, `fusion_paste_settings`: the
  SaveSettings/LoadSettings route that reaches inputs `SetInput` cannot (polygon points, Magic Mask
  strokes). A partial settings table is merged onto the tool's current settings so the other inputs
  are not reset; animated or linked inputs need `replace=true`; modifiers Fusion renames on load are
  reported. Paste no longer wires the pasted tool to the active tool.
- `fusion_connect_mask` (mask chains, `paint_mode` set on the receiving mask) and
  `fusion_link_input` (Point/Number outputs such as `Tracker.SteadyPosition` into a
  `Transform.Center`), both refusing occupied inputs without `replace=true` and rejecting cycles.
- `fusion_list_buttons`, `fusion_press_button`, `fusion_get_job_status`, `fusion_cancel_job`:
  allow-listed tool buttons. Track buttons need `confirm=true`, run as jobs and are watched through
  the comp console. Known-risky setups (Planar Hybrid, an enabled IntelliTrack slot) are refused
  unless `allow_risky=true`.
- `fusion_render_preview_frame`: renders one frame of any node (Mask outputs through a temporary
  white-plate rig) to PNG and returns per-channel stats and alpha coverage, optionally the image.

Fixes and safety:

- Windows: Fusion 21/20 install folders are searched for `fusionscript.pyd`; `OrderedDict` is
  provided to the bridge so `SaveSettings()` works.
- Renders run with the comp locked, so Fusion no longer leaves a "Render completed!" box open.
- Every new write tool first checks for an open Fusion dialog and reports its text
  (`BLOCKED_BY_DIALOG`); render result boxes are reported as warnings instead of errors.
- `fusion_save_comp` refuses a path whose folder does not exist (`SAVE_FOLDER_NOT_FOUND`): Fusion's
  "could not be saved" box blocks all scripting until someone clicks OK.
- `fusion_create_node` accepts mask tools; inputs and outputs whose display name is shared by
  several controls resolve to the exact id first (mask `Width`).
- `fusion_link_input` refuses to link from a tracked Tracker that still has an IntelliTrack slot
  (`TRACKER_LINK_FREEZE_RISK`): this froze Fusion 21.2 in live tests.
- Live tests use the real temp folder instead of `/tmp`, so they pass on Windows.

## Unreleased - v0.2 Phase 0 (masks, trackers, Magic Mask discovery) - 2026-12-10

- Added `scripts/probe_masks_trackers.py`, a subprocess-isolated live probe for masks, Tracker,
  Planar Tracker, Camera Tracker, Surface Tracker and Magic Mask in Fusion Studio 21.2. Each case
  runs in a fresh disposable comp, times out instead of hanging, and on Windows reports modal
  Fusion dialogs that block the scripting bridge.
- Recorded the Phase 0 capability table in `FUSION_API_NOTES.md` and the raw probe report in
  `logs/probe_2026-12-10.json`. Polygon masks (static and keyed), B-spline masks (settings route),
  mask chains, Point/Number output links, scripted point tracking and Magic Mask (strokes written
  through the settings route, then tracked) are render-verified.
- Added `tests/fixtures/Composition28MAGICKMASK.comp`, Anj's hand-built Magic Mask reference
  (footage path replaced with a placeholder).
- Committed `AGENTS.md`.
- No MCP tools changed in this phase.

## Unreleased - 2026-07-15

- Added a prominent Claude Desktop macOS installation path for artists and non-developers.
- Added `docs/INSTALL_CLAUDE_DESKTOP_MACOS.md` with the two-copy-pastes, one-restart setup flow.
- Documented that the public novice installer tracks latest public `main`, with a tagged-release
  alternative for users who prefer pinned stable installs.
- Documented that the Claude Desktop config updater preserves existing MCP servers and stops on
  invalid existing JSON instead of overwriting it.

## 0.1.1 - 2026-07-14

- Bumped package metadata to `0.1.1` for the clean-machine acceptance patch release.
- Added `v0.1.1` release notes documenting live macOS clean-machine validation, Fusion Studio
  21.0.2 graph/editing/animation/export/rebuild/render validation, Windows live-validation status,
  and stdio server launch behavior.
- Clarified README versioning for the `0.1.1` patch release.

## Unreleased - 2026-07-14

- Added read-only node inspection with inputs, outputs, flow position, key settings, and selected-node reads.
- Added compact active-comp summaries for AI agents.
- Added MCP tools for single-node lookup, selected-node inspection, and comp summaries.
- Added mock-based automated tests for Fusion graph inspection.
- Added `scripts/inspect_read_only.py` for live read-only probes.
- Documented confirmed Fusion Studio 21.0.2 read behavior and current API limits.
- Added guarded editing tools for selecting nodes, reading one input, setting one input, renaming nodes, and moving nodes in FlowView.
- Added undo-protected write scaffolding that closes undo groups and unlocks comps on failed operations.
- Added mock tests for successful edits, missing nodes, invalid inputs, unsupported values, renaming, FlowView positioning, undo cleanup, disconnected Fusion, and no active comp.
- Added opt-in live pytest coverage for disposable Fusion edit validation.
- Live-validated `Composition1` with a `Background -> Transform` chain, input/output inspection, connection inspection, selected nodes, FlowView positions, comp summary, scalar/point writes, rename, position, and selection.
- Documented that standalone Fusion Studio 21.0.2 does not create `MediaOut` via `comp.AddTool("MediaOut", ...)`.
- Added controlled node creation, image connection editing, input disconnect, connection inspection, and confirmed single-node deletion tools.
- Added registry-backed create-node validation and standalone `MediaOut` rejection.
- Added nonblocking `Saver` creation with a placeholder Clip setting.
- Added strict per-input FuID validation when Fusion exposes allowed values.
- Added mock and opt-in live tests for create/connect/disconnect/reconnect/replace/delete/error flows.
- Live-confirmed built-in Background color controls as separate scalar Number inputs using `ColorControl`.
- Added configurable node creation settings with partial-result reporting.
- Added native keyframe tools for setting, reading, deleting scalar keys, and clearing native animation.
- Added native expression tools for setting, reading, and confirmed removal.
- Added mock and opt-in live tests for Transform Size/Center animation, expression behavior, Saver Clip settings, bad expressions, occupied animation states, and unsupported values.
- Documented Fusion's BezierSpline and Path keyframe behavior, including the unsafe Python item-deletion path that is intentionally avoided.
- Added composition tools for reading settings/path, setting frame range/current frame, and saving the active comp.
- Added transactional graph creation plus batch input, keyframe, and confirmed node-deletion tools.
- Added rollback reporting for failed graph creation; failed graph requests delete only nodes created by that request.
- Added `replace=False`/`replace=True` semantics to keyframe and expression setters.
- Live-confirmed batch graph creation for `Background -> Transform -> Blur -> Saver`, disposable `.comp` saving, and rollback after an intentionally invalid connection.
- Avoided Fusion's current-frame animation seed by creating new native animation modifiers at the requested keyframe frame.
- Added Saver settings, render validation, render status, render abort, diagnostics, tool catalog/schema, graph export, and graph-request dry-run validation tools.
- Added render safety checks for confirmation, frame range, Saver path, supported extensions, missing output directories, overwrite risk, missing Saver nodes, and disconnected Saver image flow.
- Added mocked tests for render controls, diagnostics, graph export, graph dry-run validation, and catalog/schema metadata.
- Added live render-release coverage as an expected failure documenting the current blocker: Fusion reports render completion through the wrapper but can skip writing the target Saver output after preflight reads.
- Isolated the render-output blocker further: fresh Saver filename assignment can create a readable but zero-span internal `Clip` object, and refreshing `Clip` immediately before render is unsafe. `fusion_render` no longer mutates Saver `Clip` before rendering and now reports Saver state before/after missing-output failures.
- Added `scripts/diagnose_saver_initialization.py` to compare Saver initialization paths in timed subprocesses. Live diagnosis found the raw reliable sequence is: create an unlocked fresh comp, lock during `AddTool("Saver")`, set `Clip` after creation, unlock, then render with `Tool=saver`. Passing `Clip` in `AddTool` settings remains unreliable.
- Updated Saver creation and graph creation to avoid Saver `AddTool` defsettings and apply `Clip` after node creation while the comp is locked.
- Replaced the Saver-targeted render wrapper with the same canonical transaction used by the live diagnostic harness: keep the original Saver object, avoid pre-render status polling and Saver `Clip` rewrites, call one exact `comp.Render` dictionary, and confirm outputs from the Clip path on disk.
- Removed the live render `xfail` after five consecutive public `fusion_create_graph -> fusion_validate_render -> fusion_render` cycles wrote EXR files in fresh disposable comps.
- Added explicit overwrite protection for render validation and execution with `allow_overwrite=false` by default.
- Expanded creatable tool validation to include Fusion's native composite operator class, live-confirming `Merge` graph creation for acceptance testing.
- Added `scripts/setup_local.sh`, quick-start, MCP client configuration, troubleshooting notes, and semantic-versioning guidance for the proposed `0.1.0` release.
- Live release-hardening checks confirmed one-frame EXR, three-frame EXR, PNG sequence, custom frame ranges, paths containing spaces, selected Saver rendering in a multi-Saver comp, whole-comp rendering with one and multiple Savers, and practical graph export/rebuild/render.
- Added `RELEASE_NOTES.md` for `v0.1.0` and completed post-restart validation after a manual Fusion Studio restart.
- Split installation docs into macOS and Windows sections and added `scripts/setup_local.ps1` for documented Windows setup.
- Clarified that the MCP server command is a stdio entrypoint intended for MCP clients and may exit when run directly without a client attached.

## 0.1.0 - 2026-07-13

- Created project scaffold.
- Added local discovery notes.
- Added minimal Fusion connection wrapper.
- Added standalone connection test script.
- Added initial read-only MCP server shell.
