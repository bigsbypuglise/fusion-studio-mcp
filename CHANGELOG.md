# Changelog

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
