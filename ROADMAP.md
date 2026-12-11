# Roadmap

## v0.2: Masks, Tracking, Magic Mask

One PR per phase; nothing merges to `main` without review.

- Phase 0, discovery: done. Capability table in `FUSION_API_NOTES.md`.
- Phase 1, foundations: done. Settings route, mask and link tools, button/job model with dialog
  detection, preview-frame renders, comp and Loader tools.
- Phase 2, masks: done (v0.2.0). Create any mask type, static and keyed shapes, point edits,
  properties, MultiPoly, matte → BitmapMask, masks following a Tracker or Planar Tracker.
  Open: reading B-spline shapes between keys (Fusion hides them from scripts).
- Phase 3, Tracker and Planar Tracker: done (v0.3.0). Pattern-point Trackers (no IntelliTrack)
  tracked forward and reverse, path read/write and import, match move / stabilise / corner
  positioning, output links; Planar Tracker region, track, steady, corner pin, PlanarTransform and
  track data as homographies. Open: Planar Stabilize mode (needs Compute Stabilization), IntelliTrack
  by script (avoided, not fixed).
- Phase 4, Magic Mask, Camera Tracker, Surface Tracker: done (v0.4.0). Magic Mask from points
  (create, track any direction, status, matte finesse); Camera Tracker auto track, solve (refused
  without enough tracks), solve report and scene export; Surface Tracker creation with a boundary.
  Surface Tracker tracking added in v0.5.1 (scriptable after all: view, Mesh stage, Track stage). Open:
  Camera Tracker on real footage; `UpdatePreviousExport` (no effect from scripts).
- Phase 5, Resolve bridge: done (v0.5.0, Resolve Studio 21.2.1). Comp import/export between Fusion Studio
  and timeline items (import adds a comp; replacing needs `replace=true` and backs up), `fusion_*` tools on a
  Resolve Fusion-page comp, stabilise, Smart Reframe, Fusion clips, frame export; `fusion_*` refuse to
  edit Resolve unasked. Native MCP diff in `briefs/`. Open: Color page Magic Mask needs strokes drawn in
  Resolve (analysis only, unverified with strokes); stabiliser settings are not scriptable.
- Phase 6, workflow macros: done (v0.6.0). `fusion_setup_roto` (Magic Mask, or a mask shape on a
  MatteControl that can follow a Tracker), `fusion_setup_screen_replace` (planar track + corner pin),
  `fusion_setup_stabilize` (Tracker match move or Planar steady), `fusion_setup_camera_track_scene`
  (auto track, solve, export). Each checks everything before changing anything and stops at the first
  failed step or unfinished job. Verified on synthetic plates only; real footage is the next test.

## v0.1

## Phase 1: Connection Proof

- Connect to running standalone Fusion Studio.
- Detect active composition.
- Print composition metadata and node list.
- Handle closed Fusion, missing comp, missing module, and incompatible Python cleanly.

## Phase 2: Read-Only MCP Tools

- `fusion_get_status`
- `fusion_list_nodes`
- `fusion_get_node`
- `fusion_get_connections`
- `fusion_get_selected_nodes`
- `fusion_get_comp_attributes`

## Phase 3: Controlled Editing

- Node creation, rename, positioning, selection, and deletion.
- Parameter edits with validation.
- Node connections and disconnections.
- Shared safety wrapper with dry-run, undo group, locking, logging, and summaries.

## Phase 4: Composition, Media, Rendering

- Open, save, save-as, version compositions.
- Loader/Saver management.
- Render range and render execution.
- Image-sequence detection.

## Phase 5: Workflow Templates

- Basic CG integration.
- Multilayer EXR setup.
- Basic keying setup.
- Tracking setup starters.
- C4D render integration.

