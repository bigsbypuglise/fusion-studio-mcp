# Fusion API Notes

## Current Setup: 2026-07-13

- Standalone Fusion: `/Applications/Blackmagic Fusion 21/Fusion.app`
- Fusion version: 21.0.2.
- Fusion scripting library found at:
  `/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries/fusionscript.so`
- Fusion script interpreter found at:
  `/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries/fuscript`
- Current local manual PDF saved at:
  `assets/Fusion 20.3 Manual.pdf`
- Live connection verified against active composition `Composition1` using:
  `PYTHONPATH=/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src`
- `Composition1` is currently an unsaved empty comp. Live read tests confirm connection and comp metadata, but do not yet confirm real-node input/output edge cases.

## Confirmed Fusion 21 Read Behavior: 2026-07-14

- `fusionscript.scriptapp("Fusion")` connects to running standalone Fusion Studio 21.0.2 from Python 3.14.3 when Fusion's library path is on `PYTHONPATH`.
- `fusion.GetCurrentComp()` returns the active `Composition1` object when the comp is open.
- `composition.GetAttrs()` returns comp attrs including `COMPS_Name`, `COMPS_FileName`, `COMPN_CurrentTime`, `COMPN_GlobalStart`, `COMPN_GlobalEnd`, `COMPN_RenderStart`, and `COMPN_RenderEnd`.
- Empty `Composition1` returns an empty dict from `composition.GetToolList(false)` and `composition.GetToolList(true)`.
- Flow positions should be read from `composition.CurrentFrame.FlowView.GetPosTable(tool)` when a node is present. This is documented in the Fusion manual but still needs live confirmation with a real node in Fusion 21.
- Tool inputs should be listed with `tool.GetInputList()` and outputs with `tool.GetOutputList()`. This is documented and covered by mocks, but live Fusion 21 node IO still needs confirmation with a disposable node.
- Input connections should be read with `input.GetConnectedOutput()`.
- Output fan-out should be read with `output.GetConnectedInputs()`.
- Non-image input values are read with `tool.GetInput(input_id, current_time)` and fall back to `tool.GetInput(input_id)` if needed.
- Output values are not read during inspection. `PlainOutput.GetValue()` can trigger rendering upstream and is intentionally avoided in read-only graph inspection.

## Confirmed Fusion 21 Edit Behavior: 2026-07-14

- Live disposable comp `Composition1` was prepared through the Fusion scripting API.
- `composition.AddTool("Background", x, y)` creates a Background tool.
- `composition.AddTool("Transform", x, y)` creates a Transform tool.
- `composition.AddTool("MediaOut", x, y)` returns `None` in standalone Fusion Studio 21.0.2. This appears to be a Resolve Fusion-page node, not a standalone Fusion Studio tool registration.
- `Background.Output` can be connected to `Transform.Input` by calling `TransformInput.ConnectTo(BackgroundOutput)`.
- `PlainOutput.ConnectTo(PlainInput)` returned `None` and did not establish the connection in the live test; the input-side `ConnectTo(output)` call succeeded.
- `tool.SetAttrs({"TOOLS_Name": "NewName"})` renames a tool and `TOOLS_Name` confirms the result.
- `composition.SetActiveTool(tool)` selects a single active tool.
- `composition.CurrentFrame.FlowView.Select(tool, true_or_false)` selects and deselects tools in the Flow view and supports multi-selection.
- `composition.CurrentFrame.FlowView.SetPos(tool, x, y)` moves a tool in FlowView. Fusion confirmed positions through `GetPosTable(tool)`.
- `tool.SetInput(input_id, value)` writes scalar number inputs such as Transform `Blend` and `Size`.
- Transform `Center` accepts a Python dict with integer keys `{1: x, 2: y}`. Fusion confirms it as an indexed table and includes a third `0.0` coordinate.
- Image inputs are connection inputs and should not be set through scalar `SetInput` tools.
- Write operations were wrapped with `composition.Lock()`, `composition.StartUndo(label)`, `composition.EndUndo(True)`, and `composition.Unlock()`.
- The safety wrapper closes `EndUndo` and `Unlock` in `finally`, so synthetic failed operations in mocks do not leave an undo group open.

Live final disposable comp state:

- `FMC_Test_Background`, type `Background`, selected, FlowView position approximately `(-1.999, 0.0)`.
- `FMC_Test_Transform`, type `Transform`, selected, FlowView position `(0.0, 0.0)`.
- `FMC_Test_Background.Output -> FMC_Test_Transform.Input`.
- `FMC_Test_Transform.Blend` confirmed at `0.42`.
- Compact summary reports `node_count: 2`, `selected_nodes: ["FMC_Test_Background", "FMC_Test_Transform"]`, `tool_type_counts: {"Background": 1, "Transform": 1}`, and terminal node `FMC_Test_Transform`.

## Confirmed Fusion 21 Connection/Create/Delete Behavior: 2026-07-14

- Fusion's `fusion.GetRegList()` returns registry objects whose attrs include `REGS_ID`, `REGS_Name`, `REGS_UIName`, `REGI_ClassType`, and `REGB_Unpredictable`.
- Creatable standalone flow tools confirmed in this milestone:
  - `Background`, class type `11.0`.
  - `Transform`, class type `3.0`.
  - `Blur`, class type `3.0`.
  - `Saver`, class type `19.0`.
- `MediaOut` appears in the registry, but with class type `0.0`; it is treated as non-creatable/Resolve-specific in standalone Fusion.
- `Saver` is registered with `REGB_Unpredictable: true`. Creating it without settings can trigger blocking file-dialog behavior. Creating it with defsettings `{"Clip": "/tmp/fusionmcp_saver_placeholder.exr"}` is live-confirmed nonblocking.
- Input-side connection is the reliable path: `target_input.ConnectTo(source_output)` returns `True` and creates the image-flow link.
- Disconnect is live-confirmed with `target_input.ConnectTo()` and returns `True`.
- Deletion is live-confirmed with `tool.Delete()`. The MCP layer requires `confirm=true` and only accepts one node name per call.
- Existing input connections are detected with `input.GetConnectedOutput()`.
- Output fanout is inspected with `output.GetConnectedInputs()`.
- The connection editor currently supports Image-to-Image flow connections only. Non-image/modifier/expression/mask/scalar links are reported distinctly and rejected for editing.
- Obvious cycles are rejected by walking existing image-flow edges from the target back toward the source before connecting.
- Built-in Background color controls are not exposed as a single `Color` data type. Fusion exposes them as separate Number inputs with `INPID_InputControl == "ColorControl"`, e.g. `TopLeftRed`, `TopLeftGreen`, `TopLeftBlue`, and `TopLeftAlpha`.
- Live color write format confirmed: set each channel as a scalar float, e.g. `tool.SetInput("TopLeftRed", 0.25)`, `TopLeftGreen = 0.5`, `TopLeftBlue = 0.75`.
- Per-input FuID choices can be discovered from attrs such as `INPIDT_MultiButtonControl_ID`; the tool layer now validates requested FuID strings against discovered values when available.

Live connection-test graph:

- Created `Background`, second `Background`, `Transform`, `Blur`, and `Saver`.
- Connected first background to transform, transform to blur, disconnected and reconnected blur.
- Replaced transform's input with the second background using `replace=true`.
- Renamed/repositioned the Blur, then deleted it with `confirm=true`.
- Final surviving connection from that live test: `FMC_Conn_BG2_*.Output -> FMC_Conn_TX_*.Input`.
- Final Saver node survived as an unconnected standalone output-capable tool with placeholder Clip.

## Confirmed Fusion 21 Animation/Expression Behavior: 2026-07-14

- Native Fusion keyframe creation from Python matches the bundled `Bake Animation.lua` pattern.
- For scalar inputs, call `tool.AddModifier(input_id, "BezierSpline")`, then assign keyframes with `input_link[frame] = value`.
- For Point inputs, call `tool.AddModifier(input_id, "Path")`, then assign point keyframes with indexed point tables such as `{1: x, 2: y}`.
- Python item access reads animated values at frames: `input_link[frame]`.
- `BezierSpline.GetKeyFrames()` returns a dict keyed by frame strings such as `"0.0"` and `"20.0"`; values include spline handle metadata and the scalar value at key `"1"`.
- `Path.GetKeyFrames()` returns index-to-frame mappings such as `{"1": 0.0, "2": 20.0}`; point values are read back from `input_link[frame]`.
- `BezierSpline.DeleteKeyFrames(frame)` safely deletes one scalar keyframe.
- Python item deletion such as `del input_link[frame]` is unsafe; a live probe crashed the Python bridge, so the MCP tools do not use it.
- Single-key deletion for Point `Path` animation is not implemented because Path did not expose `DeleteKeyFrames` in the live probe.
- Clearing native animation is implemented by disconnecting the input and deleting the native modifier.
- Expressions use `input_link.SetExpression(expression)` and `input_link.GetExpression()`.
- Removing expressions uses `input_link.SetExpression(None)`.
- Fusion may accept syntactically bad expression strings; the MCP tool probes the value at current time and rejects expressions that evaluate to `None`, then removes the expression.
- The tool layer distinguishes:
  - `static`: no expression and no connected modifier/output.
  - `keyframed`: connected to `BezierSpline` or `Path`.
  - `expression`: `GetExpression()` returns a non-empty expression string.
  - `modifier`: connected to another modifier/output type.
- The tool layer does not silently replace keyframes, expressions, or modifiers. Existing occupied states require `replace=true` when native replacement is supported; arbitrary modifier states remain rejected.
- `replace=true` is supported for keyframe and expression setters when replacing native keyframed/expression states is intentional. Unsupported modifier states remain rejected.
- When `AddModifier` is called on a static input, Fusion can seed the native animation modifier at the comp's current frame. The tool layer temporarily sets current time to the requested keyframe frame during modifier creation to avoid stray seed keys.

Live animation-test findings:

- Transform `Size` was keyed at frames `0`, `10`, and `20`; deleting frame `10` left frames `0` and `20`.
- Transform `Center` was keyed at frames `0` and `20` through a `Path` modifier.
- Transform `Angle` accepted expression `time/10`, then returned to static state after confirmed removal.
- `Saver` creation with `settings={"Clip": "/tmp/fusionmcp_live_*.exr"}` succeeded without placeholder warnings.
- Grouped RGB dict settings were rejected for Background scalar channel inputs, while scalar channel settings succeeded.

## Confirmed Fusion 21 Composition/Batch Behavior: 2026-07-14

- Composition range updates are live-confirmed with `composition.SetAttrs({"COMPN_GlobalStart": start, "COMPN_GlobalEnd": end, "COMPN_RenderStart": start, "COMPN_RenderEnd": end})`.
- Current frame updates are live-confirmed by assigning `composition.CurrentTime` and setting `COMPN_CurrentTime`.
- Composition saves are live-confirmed with `composition.Save("/tmp/fusionmcp_batch_*.comp")`; after save, `COMPS_FileName` reports the saved path.
- `fusion_create_graph` live-created `Background -> Transform -> Blur -> Saver` in one request.
- Graph node settings live-confirmed:
  - Background color channels: scalar `TopLeftRed`, `TopLeftGreen`, `TopLeftBlue`, `TopLeftAlpha`.
  - Blur size: exact input id `XBlurSize`; display name `Blend` is ambiguous on Blur and is rejected.
  - Saver Clip: must be passed during `AddTool("Saver", {"Clip": path}, x, y)` and is reported as `applied_during_add_tool`.
- Graph connections use the same input-side `target_input.ConnectTo(source_output)` path as single connection editing.
- Transaction rollback was live-confirmed with an intentionally invalid `Background.Output -> Transform.Blend` connection. The tool returned `status: "rolled_back"` and deleted only nodes created by that failed graph request.
- Batch keyframes are live-confirmed for Transform `Size` (`BezierSpline`) and `Center` (`Path`).

## Render/Diagnostics Findings: 2026-07-14

- Saver `Clip` is a `Clip` input named `Filename`. It can read back as a string after `tool.SetInput("Clip", path)`.
- `composition.Render({"Start": 1, "End": 1, "HiQ": true, "MotionBlur": true, "Proxy": false, "Force": true})` returns `True`.
- Fusion exposes render status attrs including `COMPB_Rendering`, `COMPN_LastFrameRendered`, `COMPN_LastFrameTime`, `COMPN_AverageFrameTime`, and `COMPN_TimeRemaining`.
- Raw `comp.Render(...)` immediately after `fusion_set_saver_settings` has live-written EXR files such as `/tmp/fusionmcp_variant_dict_caps0001.exr`.
- Earlier guarded `fusion_render` wrappers could hit `RENDER_OUTPUT_MISSING`: Fusion reported render completion, but no expected target Saver file appeared. Fresh isolation showed `AddTool("Saver", {"Clip": path}, ...)` and some direct Saver filename writes can block the bridge, and string `SetInput("Clip", path)` can save a readable but zero-span internal `Clip` object (`Length = 0`, `GlobalStart/GlobalEnd = -2000000000`) that renders no files.
- `fusion_render` no longer refreshes Saver `Clip` immediately before `comp.Render(...)`; validation and render preflight are side-effect-free with respect to Saver filename state.
- The raw reliable Saver sequence live-confirmed by `scripts/diagnose_saver_initialization.py` is: `fusion.NewComp(False, True, False)`, `comp.Lock()`, `comp.AddTool("Saver", x, y)`, set `Clip` after creation, connect image input, `comp.Unlock()`, then `comp.Render({"Start": 1, "End": 3, "Wait": True, "Tool": saver, ...})`.
- The public `fusion_render` path now uses the same canonical Saver transaction as the diagnostic harness. It keeps the original Saver object through validation/render, calls one exact `comp.Render` dictionary, and discovers outputs from the unchanged Clip path on disk. A five-cycle public `fusion_create_graph -> fusion_validate_render -> fusion_render` regression wrote EXR files in all five fresh comps.
- Release-hardening live checks confirmed Saver-targeted one-frame EXR, three-frame EXR, PNG sequence, custom ranges, and paths containing spaces when unique output folders are used.
- Whole-comp `fusion_render(confirm=true)` renders all enabled connected Savers observed in the active comp. With multiple Savers, generated output reporting includes files from both Saver Clip paths. The Saver-targeted path remains the recommended default for agent workflows because it returns the canonical transaction trace and avoids ambiguity.
- Existing output files now return `OUTPUT_ALREADY_EXISTS` from validation and render unless `allow_overwrite=true` is passed explicitly.
- Fusion's standard `Merge` registration reports class type `131.0`, not `3.0`; this class is accepted as a creatable native composite operator. The acceptance graph uses `Merge.Background` and `Merge.Foreground` image inputs.
- `AddTool("Saver", {"Clip": path}, x, y)` is not reliable in this environment; one diagnostic run produced an empty Clip and no output.
- Render validation avoids `Output.GetValue()` and does not intentionally render.
- Direct Saver input connection validation uses `Saver.Input.GetConnectedOutput()` to avoid broad graph inspection before render.
- `fusion_export_graph_tool` exports `fusionmcp.graph.v1` with exact tool IDs, exact input IDs, FlowView positions, Image connections, safe scalar/string/FuID/Clip settings, and native keyframes where safely readable.

## Confirmed Fusion 21.2 Mask/Tracker Behavior (Phase 0 probe): 2026-12-10

Machine: Windows 11 x64, standalone Fusion Studio **21.2** (`FUSIONS_Version`), Python 3.12 from the repo venv, `FUSION_SCRIPT_LIB=C:\Program Files\Blackmagic Design\Fusion 21` (contains `fusionscript.pyd`). Reproduce with `scripts/probe_masks_trackers.py`; raw results in `logs/probe_2026-12-10.json`. Every claim marked render-verified was checked by rendering a PNG through the canonical Saver transaction and measuring pixels, not by read-back alone.

### Capability table

| Capability | Status | Route that works | Evidence |
|---|---|---|---|
| Studio-only tools instantiate (Magic Mask, Camera Tracker, Surface Tracker, Planar Tracker) | scriptable | `AddTool(id)` returns a tool for all four, so this is a Studio licence | `environment` case |
| Shape masks with scalar params (Ellipse, Rectangle, Triangle) | scriptable | `AddTool` + `SetInput` (Width, Height, Center, SoftEdge, PaintMode FuID, Invert…) | `mask_chain` render-verified |
| Polygon mask points, static | scriptable | drop the auto `BezierSpline` (`Polyline.ConnectTo()`), then `SetInput("Polyline", {"Closed": True, "Points": {1: {"X","Y","LX","LY","RX","RY"}, …}})` | alpha coverage 0.2500 vs 0.25 |
| Polygon mask points, animated | scriptable | `PolylineMask` arrives with a `BezierSpline` on `Polyline`; `tool.Polyline[frame] = {...}` keys a shape; `tool.Polyline[f]` reads the interpolated shape | coverage 0.04 / 0.16 / 0.36 at frames 0/10/20, exact |
| B-spline mask points | settings-only | direct `SetInput` returns True but renders nothing (read-back is an opaque object); `tool.LoadSettings()` with `{"__ctor": "BSplinePolyline", "Closed": True, "Points": {i: {"X","Y"}}}` works | coverage 0.0 direct vs 0.169 via settings |
| Mask → image `EffectMask` and mask → mask chaining | scriptable | `target.EffectMask.ConnectTo(mask.Mask)`; `PaintMode` FuID (`Subtract`, …) applies | rect minus ellipse coverage 0.19415 vs 0.19415 analytic |
| Point / Number output links (Connect To → Tracker Steady Position etc.) | scriptable | `xf.Center.ConnectTo(tracker.SteadyPosition)`, `xf.Angle.ConnectTo(tracker.SteadyAngle)` | `link_outputs` case |
| Settings round-trip (`SaveSettings` → `LoadSettings`) | scriptable, **needs bridge fix** | `SaveSettings()` from Python fails with `NameError: OrderedDict` and returns `{"Tools": None}` unless `builtins.OrderedDict = collections.OrderedDict` is set first | 9 of 10 tool types identical after round-trip; MultiPoly differs (renamed sub-shape modifiers), needs a closer look in Phase 2 |
| Action buttons (Track Forward, Track To End, Auto Track, Solve…) | scriptable with a specific recipe | `comp.SetActiveTool(tool)`, `comp.CurrentFrame.ViewOn(tool, 1)`, then `tool.SetInput(button_id, 1, time)`. Poll `COMPB_Rendering` until False. The fusion action system (`fusion.ActionManager.GetActions()`, 1121 actions) has no tracking actions | see notes below |
| Point Tracker (classic pattern) tracking | scriptable | `SetInput("AddPointTracker", 1, 0)`, disable slot 1, set `PatternCenter2/PatternWidth2/PatternHeight2/SearchWidth2/SearchHeight2` with a time arg, recipe above with `TrackForward` | mean error **0.008 px**, max 0.011 px vs ground truth over 21 frames |
| Point Tracker IntelliTrack slot (default slot 1 in 21.2) | UI-only for now | the same recipe starts a render that never completes and wedges Fusion's render queue until restart | `risky_intellitrack` case (opt-in) |
| Reading tracked paths | scriptable | `TrackedCenterN` is driven by a `PolyPath` (`<Tracker>Point<N>Path`, Source `Position`) whose `Displacement` is a `BezierSpline`; `tool.TrackedCenterN[frame]` returns `{1: x, 2: y, 3: 0}` | `tracker_point_track` case |
| Writing tracked paths (external tracker import) | settings-only | `AddModifier("TrackedCenter1", "PolyPath")` returns False; `LoadSettings` only updates path modifiers that already exist; `comp.Paste()` of the whole tracker table (Tracker + PolyPath with per-frame `PolyLine` points, centre-relative, + displacement spline 0→1) creates a new Tracker whose path reads back exactly | max error 1e-16 |
| Planar Tracker track region | scriptable | `SetInput("Pattern.Polygon", polyline, 0)` (same dict as masks) | read-back 4 points |
| Planar Tracker tracking | scriptable with recipe | `TrackerType = "Point"`, recipe above with `TrackToEnd`; track data lands in a `<name>Track` modifier on the `Track` (Matrix) input | 21 frames in 0.7 s; accuracy not yet measured (needs textured footage, Phase 3) |
| Camera Tracker Auto Track | scriptable with recipe | image input is `ImageToTrack` (not `Input`); recipe with `AutoTrack` runs | console: tracking ran; synthetic square gave no usable features |
| Camera Tracker Solve | blocked by dialog when no tracks | `DoSolve` with no tracks opened a modal window titled `CameraTracker1` and froze the bridge | needs real footage before judging |
| Magic Mask node + settings | scriptable | `AddTool("MagicMask")`; `Mode` (Faster/Better), `StrokeMode` (Add/Sub/Select), matte finesse sliders, track/cache buttons all exposed | `magic_mask_inspect` case |
| Magic Mask point/stroke placement | settings-only | `Strokes` is driven by a `BezierSpline` `<name>Strokes`; each key's `Value = MagicMaskStrokes { PosStrokes = {{x, y}, ...}, NegStrokes = {{x, y}, ...} }`, one key per reference frame, points 0..1 with a bottom-left origin (like `Center`). `tool.Strokes[frame] = {...}` creates the key but stores empty strokes; `comp.Paste()` of a MagicMask + strokes table works. The pasted table must include `UseLegacyMagicMask = 0` and `ReferenceTime`, or the matte renders empty | learned from Anj's fixture `tests/fixtures/Composition28MAGICKMASK.comp` |
| Magic Mask tracking | scriptable with recipe | button recipe with `TrackForward` (Magic Mask v2, `Mode = Better`) | IoU vs ground truth **0.9998 / 1.0 / 1.0** at frames 0 / 10 / 20 on the synthetic clip (brief target > 0.9) |
| Surface Tracker | instantiates, run untested | native `SurfaceTracker` (not an OFX ID); data inputs `BoundaryCollection`, `FuTriMesh`, `WarpableCanvas`, `PinnableCanvas` | `schemas` case |
| Mocha Pro OFX | present | `ofx.com.borisfx.ofx.mochaPro` is installed here; a possible planar fallback, not probed | `registry` case |

### Exact registry IDs (Fusion 21.2)

`PolylineMask` (Polygon), `BSplineMask`, `EllipseMask`, `RectangleMask`, `TriangleMask`, `MultiPoly`, `BitmapMask`, `WandMask`, `RangesMask`, `PaintMask`, `Tracker`, `Dimension.PlanarTracker`, `Dimension.PlanarTransform`, `Dimension.CameraTracker`, `SurfaceTracker`, `MagicMask`. Modifiers: `BezierSpline`, `PolyPath`, `XYPath`, `Path`. Two registry entries have non-UTF-8 names (one is `TrackImport`, shown as "Tracks…") and raise `UnicodeDecodeError` from `GetAttrs()`; registry walkers must catch that.

### Coordinate conventions confirmed by rendering

- Polygon/B-spline points are centre-relative: X is a fraction of image width, Y a fraction of image height (a ±0.25 square covers exactly 25% of a 16:9 frame).
- `RectangleMask.Height` is height-relative; `EllipseMask.Height` is width-relative (aspect-corrected). Probe tests that use both must account for it.
- Tracker `PatternCenterN`/`TrackedCenterN` use 0..1 image coordinates; the `PolyPath` points behind them are centre-relative (`x - 0.5`).

### Button-trigger notes (important for the job model)

- Without the time argument, `SetInput("TrackForward", 1)` starts a render with range `(-2000000000 .. end)`: Fusion reads the button's notify time as the start frame and it is undefined. Fusion then shows `COMPB_Rendering = True` forever; `StopTracking`, `AbortRender()` and new renders all queue behind it until Fusion is restarted.
- With the time argument but without `ViewOn(tool)`, the range is right (`0 .. 20`) but no frame is ever processed. Viewing the tool in a viewer is what lets the interactive track run.
- `comp.Execute(lua)` setting `tool.TrackForward = 1` behaves exactly like the Python call; Lua gives no extra reach here.
- Modal dialogs raised by a tool (seen: `PlanarTracker1` with the default Hybrid tracker type, `CameraTracker1` on Solve with no tracks) block every scripting call. They show up as top-level Fusion windows titled with the tool name, so on Windows the MCP can detect them with `EnumWindows` and report a `BLOCKED_BY_DIALOG` error instead of hanging. The probe does this in `fusion_dialog_windows()`.
- Comp console text is readable from script with `comp.GetConsoleHistory(1)`; "Render completed successfully" / "ERROR: Render failed" lines are the best completion signal for track jobs.

## Confirmed Fusion 21.2 Behavior (v0.2 Phase 1): 2026-12-10

- `tool.SaveSettings()` through the Python bridge raises `NameError: OrderedDict`. Putting
  `OrderedDict` in `builtins` before the call fixes it.
- `tool.LoadSettings(table)` resets every input the table does not name to its default and drops
  links (a keyed `Center` lost its Path). It also re-creates modifiers under new names
  (`Path1` becomes `Path1_1`) while keeping their data. The MCP merges partial tables onto the
  current settings first.
- `comp.Paste(table)` connects the first pasted tool's main input to the active tool. Clearing the
  active tool first avoids the extra link.
- An unlocked `comp.Render(...)` ends with a "Render completed!" box that waits for a click. With
  `comp.Lock()` held, the render runs and no box appears. `AbortRender()` still shows
  "WARNING! Render did not complete!" while locked. While these render-result boxes are open,
  scripting calls kept working.
- `comp.Save(path)` into a missing folder shows "The composition could not be saved", which blocks
  every scripting call until OK is clicked. `comp.Close()` on a modified comp shows a save prompt.
- A modal Fusion dialog disables the main window (`IsWindowEnabled` = 0); the dialog is an owned
  window, usually with a blank title. Its text and buttons can be read with Windows UI Automation
  (class `Fusion::AppMsgDialog`).
- `PaintMode` belongs to the mask that receives the chain on its `EffectMask`: an Ellipse with
  `PaintMode = Subtract` fed by a Rectangle renders the Rectangle minus the Ellipse.
- Mask tools have `REGI_ClassType` 35. Several mask controls share a display name (`Width`), so
  lookups must try the exact input id first.
- Tracker `TrackForward` and the other transport buttons are `MultiButtonControl`, not
  `ButtonControl`. A track press needs `comp.CurrentTime` set to the start frame, the tool active
  and viewed (`SetActiveTool`, `CurrentFrame.ViewOn(tool, 1)`), all on the calling thread, then
  `SetInput(button, 1, time)`. `AddPointTracker` must be pressed without viewing the tool, or the
  new slot never tracks.
- After a scripted track, editing the comp and then reading inputs could deadlock Fusion while the
  Tracker stayed in the viewer. Viewing the upstream tool once the job ends avoided it.
- Linking an input to `SteadyPosition` of a tracked Tracker that still has its default
  IntelliTrack slot froze Fusion (Not Responding, CPU flat). A Tracker pasted without the
  IntelliTrack slot tracks only after a viewer has shown it, and its track job ended with
  "Render did not complete"; Phase 3 looks into both. `fusion_link_input` refuses this case.
  Phase 3: both come from the IntelliTrack slot; a Tracker pasted with `IsAI = false` slots
  tracks and links cleanly (see the Phase 3 section).

## Confirmed Fusion 21.2 Behavior (v0.2 Phase 2, masks): 2026-12-10

All checked by rendering (`fusion_render_preview_frame` alpha coverage and centroid), not by
read-back alone. Live tests: `tests/test_live_masks.py`.

Polygon (`PolylineMask`) and MultiPoly shapes:

- A static shape's `GetInput("Polyline")` is a plain dict: `{1: {X, Y, LX, LY, RX, RY}, ...,
  "Closed": True}`. `tool.Polyline[f]` returns the shape at any frame, interpolated between keys.
- Handles (`LX/LY/RX/RY`) are offsets from their point. A 4-point circle with r = 0.2 and handle
  length 0.5523·r covered 0.125669 vs πr² = 0.125664.
- Points are relative to `Center` and scaled by `Size` (Center 0.95 clipped the shape as expected;
  Size 2 gave 4x the area). An open shape (`Closed = False`) renders nothing unless `BorderWidth > 0`.
- `GetKeyFrames()` on the polyline's BezierSpline returns a garbled table (frames plus a leaked
  `Value`). Read keys from `SaveSettings` instead: the modifier's `KeyFrames` is
  `{frame: {1: key ordinal, Flags: {Linear, LockedY}, Value: {__ctor: "Polyline", Closed, Points}}}`.
- `AddModifier("Polyline", "BezierSpline")` on a static shape seeds a key at the comp's current
  time with the static shape. The MCP sets the current time to the first requested frame first and
  deletes the seed key when it is not wanted (`modifier.DeleteKeyFrames(frame)` works).
- Disconnecting the spline (`Polyline.ConnectTo()`) keeps the current shape as the static value.
- Fusion accepts a key with a different point count and then interpolates garbage; the MCP refuses
  it (`POINT_COUNT_MISMATCH`).
- Polygon inputs: `Center`, `Size`, `X/Y/ZRotation` (no `Angle`). The display name `Width` belongs to
  `MaskWidth`, so property lookups match input ids only.
- MultiPoly: `SetInput("PolyMask1.Polyline", dict)` sets the first shape; `SetInput("AddPolygon", 1, t)`
  adds `PolyMask2.*` inputs; per-shape `PolyMaskN.PaintMode = "Subtract"` cuts the earlier shapes
  (0.08 → 0.07). Keyed sub-shapes work through `AddModifier("PolyMask1.Polyline", "BezierSpline")`
  and item assignment, and now survive a settings round trip (only the modifier is renamed). This
  resolves the Phase 0 MultiPoly round-trip question.

B-spline (`BSplineMask`):

- Arrives with a BezierSpline and one empty `BSplinePolyline` key at frame 0. Shape values read
  back as opaque objects through both `GetInput` and item access, and `b.Polyline[0] = dict`
  stores an empty shape.
- Keyed shapes work by editing the existing modifier's `KeyFrames` in `SaveSettings` and loading
  them back: `Value = {__ctor: "BSplinePolyline", Closed, Order: 4, Type: "Tensioned", Points:
  {i: {X, Y}}}`, key ordinals 0..n-1 in time order. `LoadSettings` renames the modifier.
- Static shapes: disconnect the spline, then `LoadSettings` with the `Value` on the input.
  Control points of a ±0.2 square cover 0.108461 (the curve stays inside its control polygon).
- Shapes between B-spline keys cannot be read from script; `fusion_get_mask_shape` returns a
  linear estimate and says so.

Other masks:

- Ellipse/Rectangle: `Center`, `Width`, `Height`, `Angle` (+ `CornerRadius`). An Ellipse given only
  `Width` keeps the default `Height`, so it is not a circle.
- Triangle: `Point1..3` in image space.
- BitmapMask: `Image` input, `Channel` (Red, Green, Blue, Alpha, Hue, Luminance, Saturation,
  Coverage), `FitInput` (Crop, Stretch, Inside, Width, Height, Outside), `Low/High`,
  `ClipBlack/White`; output `Mask`. A Loader of a rendered matte PNG gave the same coverage as the
  source mask.
- Chaining: a mask fed into another mask's `EffectMask` is the base; the receiving mask is applied
  onto it by its `PaintMode` (`Subtract` = incoming minus receiving).

Following tracks:

- Tracker outputs: `Output`, `SteadyPosition`, `UnsteadyPosition`, `SteadyAxis`, `SteadySize`,
  `UnsteadySize`, `SteadyAngle`, `UnsteadyAngle`, `PositionN`, `PerspectivePositionN`,
  `PositionXN/YN`, `PerspectivePositionXN/YN`, `SteadyPositionN`, `UnsteadyPositionN`.
- `UnsteadyPosition` = 0.5 + track − track(reference frame); it moves a mask with the tracked
  feature (centroid 0.5 → 0.7 → 0.9 for a track 0.3 → 0.5 → 0.7). `SteadyPosition` is the inverse.
- Tracker outputs do not evaluate without an image on `Tracker.Input` (the mask rendered full frame).
- A pasted Tracker with a path (Phase 0 route) and an image on its input: linking a mask `Center`
  to `UnsteadyPosition` did not freeze Fusion. The freeze guard still applies to Trackers that
  were tracked by script with their IntelliTrack slot.
- An expression keeps a mask's offset from the track:
  `Point(Trk.UnsteadyPosition.X + -0.2, Trk.UnsteadyPosition.Y + -0.1)`.
- Planar Tracker has only an image `Output`; its `Track` input is driven by a `<name>Track`
  BezierSpline of `Matrix` values. `PlanarTransform.Track.ConnectTo(trackSpline.Value)` and
  mask → `PlanarTransform.Input` → plate `EffectMask` moves the mask.
- `Matrix.ToRef` is a column-major 4x4 that maps the current frame to the reference frame:
  translation is elements 12/13, and a ToRef translation of (+0.2, +0.1) moved the mask by
  (−0.2, −0.1). Elements 3/7 act as perspective terms.

Fusion pitfall found while building this:

- `comp.AddTool(id, -32768, -32768)` (auto-place) while a tool is active auto-wires the new tool:
  a Background was merged with the active tool through a new Merge, and a Blur's `Input` was
  connected to it. With explicit coordinates and no active tool, nothing is wired. The Phase 1
  preview rig used auto-place and could chain stray Merges into the user's graph; it now clears
  the active tool, places its rig at (−30000, −30000) and verifies its own connections
  (`PREVIEW_RIG_FAILED` otherwise). `fusion_add_loader` and the new mask tools do the same.

## Confirmed Fusion 21.2 Behavior (v0.3 Phase 3, tracking): 2026-12-10

Checked against synthetic clips with known motion, by reading tracked paths and by rendering
(`fusion_render_preview_frame` red/alpha centroids and coverage). Errors are pixels of a 1920x1080
frame. Live tests: `tests/test_live_trackers.py`. Test plates: the synthetic square clip
(`tests/fixtures/synthetic_square_clip.json`, (0.3, 0.4) + (0.02, 0.01) per frame) and FastNoise
pinned by a CornerPositioner whose corners move linearly (ground truth: the corner homography),
merged over an opaque full-frame Background.

Point Tracker:

- A Tracker made by `comp.Paste` of a table whose `Trackers` slots are
  `{IsAI = false, ID, PatternTime, PatternX, PatternY}` has classic pattern slots only: no
  `IntelliTrack<N>` input. Its image input must be connected after the paste (the pasted
  `SourceOp` link is not kept). Forward track: max 0.009 px; reverse (`PatternTime` = 20,
  `TrackReverse` pressed at 20): max 0.009 px, mean 0.008 px.
- Linking `Transform.Center` to such a Tracker's `SteadyPosition` does not freeze Fusion, and the
  square stays put: steady drift 0.0 px. The Phase 1 freeze and the "Render did not complete" job
  are tied to the IntelliTrack slot; the Phase 3 tools never create one.
- `AddPointTracker` (pressed without viewing the tool) adds a pattern slot; `LoadSettings` with
  an extended `Trackers` table returns True and adds nothing. The new slot's pattern is taken at
  the comp's **current frame**, whatever time `SetInput` is given: move `CurrentTime` to the
  pattern frame first. Slot 2 tracked to 0.009 px.
- Track paths: `TrackedCenterN` is driven by a `PolyPath` (for example `<Tracker>Pattern1Path`,
  Source `Position`) with a displacement `BezierSpline`. `LoadSettings` rewriting an existing path
  (centre-relative `PolyLine` points + displacement 0..1) reads back to 1e-16; Fusion renames the
  modifiers (`_1`) and keeps the animation. A slot with no path needs a new Tracker pasted with
  the path (Phase 0 route); a Tracker pasted that way drives a steady link exactly like a tracked one.
- Corner positioning, 4 points on the warped noise plate: default `AdaptiveMode` (0) drifted to
  2.17 px over 20 frames; `AdaptiveMode` 1 (every frame) held 0.44 px. Then `Operation = 2`,
  `Merge = 1` (FG only), a white full-frame `Foreground` and `TopLeft/TopRight/BottomLeft/
  BottomRight` = 0..3 (the corner menus list the points in order): rendered alpha coverage equals
  the tracked quad's area, centroid within 0.53 px.
- Stabilise: `Operation = 1` (Match Move), `Merge = 0` (BG only); defaults `Position = 1`,
  `Reference = 1` (start). The tracked square stays put in the Tracker's Output: drift 0.0 px.
- Track presses run from the comp's render range. `comp.Render{Start, End}` (the preview
  renderer) sets the render range and current frame to the rendered frame, so a preview at frame
  20 made the next `TrackForward` run 20..20. `fusion_render_preview_frame` now restores both.
- `comp.GetConsoleHistory(n)` returns entries from sequence n onwards plus `First`, `Last`,
  `Count`, `Total`; track jobs now read only lines written after the press.

Planar Tracker:

- Image input `Background`; `TrackerType = "Point"` (Hybrid opened a dialog). `Pattern.Polygon`
  points are relative to `Pattern.Center` (0.5, 0.5), same dict as masks.
- It needs a stationary, full-frame image area. Tracking a CornerPositioner output on its own, or
  a texture moved by a Transform, gave near-zero motion (errors around 110 px): the tracker
  follows the image's domain of definition. Merged over an opaque full-frame Background, tracked
  points were within 0.35 px.
- `TrackToEnd` with no polygon opens a modal "Track failed: invalid pattern polygon" dialog that
  blocks scripting. `fusion_planar_tracker_run` checks the region and the `Operation` first.
- Track data: the `Track` input is driven by a `<name>Track` BezierSpline; keys are
  `{1: frame, Flags, Value = Matrix {RefTime, RefSize = {1920, 1080}, RefAspect, ToRef = {0..15}}}`.
  Extras on the spline: `SplineColor`, `PlanarTrackWidth/Height`, `PlanarTrackPixelAspectX/Y`,
  `NameSet`. A fresh tracker already has the spline with one placeholder key
  (`IsBogus = true`, identity) at the current frame.
- `ToRef` convention: column-major 4x4; as a 3x3 homography on (x, y, 1) in 0..1 coordinates with
  the origin bottom-left it is `[[m0, m4, m12], [m1, m5, m13], [m3, m7, m15]]`, mapping the
  current frame to the reference frame (fit rms 0.024 px against the true homographies).
- Writing track data: `LoadSettings` with the spline's `KeyFrames` replaced works (identity keys
  → no motion); pasting a spline and `Track.ConnectTo(spline.Value)` also works and gave an
  identical steady result.
- Modes (`Operation`): `"Steady"` holds the plane still (red dot drift 0.28 px over 20 frames).
  `"CornerPin"`: `CornerPin1.Image` takes the insert, `CornerPin1.TopLeft`... are set at the
  reference frame, `CornerPin1.Enable = 1` (`NumberOfCornerPins` 1, `CornerPinMergeMode` 2,
  `MappingType` 1 = perspective); insert centroid within 0.53 px. `"Stabilize"` needs
  `Stabilize.ComputeStabilization` (not verified from scripts, not offered).
- The `CreatePlanarTransform` button returns True from a script and creates nothing. Built by
  hand (`AddTool("Dimension.PlanarTransform")`, `Input`, `Track.ConnectTo(<tracker track
  spline>.Value)`), a dot drawn at the reference frame followed the plane within 0.34 px.

Other:

- `CornerPositioner` (registry id `CornerPositioner`): `MappingType` 1 = perspective
  (homography-exact, 0.15 px), 0 = bilinear.
- `FastNoise`: `Color1Alpha` defaults to 0 (transparent); set it to 1 for an opaque texture.
  `Color2Red = 0` gives cyan noise, so a red marker can be measured by its red centroid.

### Not yet known (needs Anj or later phases)

- Why IntelliTrack stalls under scripting (avoided since Phase 3: the tools never create the slot).
- Planar Stabilize mode (`Stabilize.ComputeStabilization`) from a script.
- Tracking accuracy on real footage (the Phase 3 and Phase 4 numbers are from synthetic plates).

## Confirmed Fusion 21.2 Behavior (v0.4 Phase 4, Magic Mask / Camera Tracker / Surface Tracker): 2026-12-10

All three are Fusion Studio tools (the live tests carry `@pytest.mark.studio_only`).

### Magic Mask

- Schema: `Input` (Image), `Strokes` (MagicMaskStrokes), `Solid.Matte` / `Garbage.Matte` (Mask), `Mode` FuID
  `Faster`/`Better`, `ReferenceTime`, `RefineRange`, `StrokeMode` (`Add`/`Sub`/`Select`), `UseLegacyMagicMask`,
  matte sliders `Filter`, `MatteBlur`, `Passes`, `ErodeDilate`, `MatteGamma`, `LowMatteThreshold`, `High`,
  `RestoreFringe`, `InvertMatte`, `PostMultiplyImage`; buttons `TrackForward`, `TrackReverse`,
  `TrackBidirectional`, `TrackForwardFromCurrentTime`, `TrackReverseFromCurrentTime`, `StopTracking`,
  `ClearCurrent`/`ClearRange`/`ClearAll`, `GoToStart`/`GoToRefTime`/`GoToEnd`, `CacheRegen`/`CacheClear`.
- Strokes: confirmed in Phase 1 (paste a BezierSpline keyed at the reference frame). Several points per kind are
  separate strokes: `PosStrokes {1: {1: x, 2: y}, 2: {...}}`, `NegStrokes {...}`. Points use Fusion's normalised
  image space (0..1, origin bottom-left): a positive point at the ellipse centre `(0.3, 0.5)` isolated it.
- After a track, the hidden inputs `ProcessedFramesLow` / `ProcessedFramesHigh` hold the tracked range (saved
  settings only; `ProcessedFramesLow` at 0 is saved with no `Value`). `ReferenceTime` becomes `Disabled`.
- `SaveSettings` carries `CachePath` (a local disk-cache file under the user's temp folder) and `AlgoVersion`;
  `fusion_magic_mask_status` never returns the path.
- `TrackForwardFromCurrentTime` / `TrackReverseFromCurrentTime` track one frame from the current frame, whatever
  the render range: forward at 0 with range 0..12 gave `ProcessedFramesHigh` 1, then 2 from frame 1; reverse at
  frame 6 printed `Range: 5.0 to 5.0`. `ProcessedFramesLow` is not saved after a reverse step either, so the low
  end of the tracked range is unknown; `fusion_magic_mask_track` also returns the console's rendered range.
- Rendering a frame outside the tracked range still produced a correct matte on the synthetic clip (Magic Mask
  computes on demand), so a render alone does not prove a frame was tracked.
- Forward from frame 0 printed one render line `Render started ... (Range: 1.0 to 20.0)` and took under 1 s for
  20 frames at 960x540 (Better).
- Matte finesse sliders apply to already-tracked frames with no re-track (an `ErodeDilate` change moved the
  coverage on the next render).

### Camera Tracker (`Dimension.CameraTracker`)

- Inputs: `ImageToTrack` (Image), `TrackMask` (Mask); outputs `ImageOutput`, `SceneOutput` (3D).
- Buttons: `AutoTrack`, `AddUserTrack`, `TrackSelected`, `DeleteAllTracks`, `Reset`, `DoSolve`, `RefineSolve`
  (NYI), `DeleteSolve`, `CleanFilterTracks`, `CleanForegroundTracks`, `RunExporter`, `UpdatePreviousExport`,
  plus the per-selection `Operation.*`, `SelectedTracks.*` and `SceneTransform.*.SetFromSelection` buttons.
- Camera: `Camera.FocalLength` (mm), `Camera.FilmGate` (FuID, default `BMD_URSA_4K_16x9`),
  `Camera.ApertureW`/`ApertureH` (inches), `Camera.ResolutionGateFit`, `Camera.CenterPoint`.
  Solve options: `CameraMotionType` (`FreeCamera`), `RefineFocalLength`, `EnableLensParameters`, `Model`
  (`FusionRadial`), `k1..p2`, `AcceptSolveError` (3.0), `TrackFiltering.MinimumTrackLength` (6),
  `TrackFiltering.MaximumTrackError` (0.15), `TrackFiltering.MaximumSolveError` (2.5).
- `AutoTrack` runs as a render job over the render range (1.7 s for 31 frames of a 1920x1080 software 3D render:
  142 tracks, 65 of them 15+ frames). The tracks are not inputs: they live in the saved settings,
  `Tools[<name>].TrackSet.Tracks {i: {ID, BaseName, Postfix, EndStatus, Flags, Patterns, Markers {k: {Time,
  Correlation, Center {1: x, 2: y}}}}}`, centres in 0..1 image space. `EndStatus` is `Correlation`,
  `CrossCheck`, `Lost` or missing.
- `DoSolve` with tracks: the press returns at once and Fusion shows a modal progress window titled
  `Solving frames: <tool>` that closes itself (0.3 s here). The job model now treats windows whose title starts
  with `Solving frames` as progress, not as a block (it reported `BLOCKED_BY_DIALOG` before). With **no**
  tracks, Solve opened a modal titled `<tool>` that froze the bridge (Phase 0), so `DoSolve` is refused below
  8 tracks of at least `MinimumTrackLength` markers (`NOT_ENOUGH_TRACKS`, in `fusion_press_button` too).
- After a solve the saved settings gain `Reconstruction`: `SolveCalled`, `SolveConverged`, `SolveError` (average
  reprojection error, px; the console summary's "Solve Error = 0.0312"), `SolveNumTracks`, `Locators {i:
  {TrackID, Position, SolveError {Min, Max, Avg}}}`, `Cameras {i: {Time, Position, Rotation 3x3}}`,
  `FocalLength`, `PrinciplePoint`, `Lens`, `SeedTime1`/`SeedTime2`, `SolveRange`, `SolveTime`. The `Summary`
  input stays empty; the console prints the same summary.
- The solved camera animates `SolvedCamera.Translate.X/Y/Z` and `SolvedCamera.Rotate.X/Y/Z` through six
  BezierSplines named `XOffset` ... `ZRotation`. The first camera sits at the origin of the solve frame and the
  `SceneTransform` (origin Z -8) moves the scene, so the camera starts at (0, 0, 8). Scale is free: a truck of
  3 units came back as 2.0 units, straight, evenly paced and with rotations under 0.01 degrees.
- `RunExporter` from a script (no dialog) builds `Camera3D` (animated through six `<Camera>XOffset`... splines,
  image plane fed by the tracked image), `PointCloud3D` (points in saved settings `Positions {i: {1: x, 2: y,
  3: z, 4: "auto_<trackID>", ...}}`), a `Shape3D` ground plane, `LensDistort`, `Merge3D` and a Renderer3D named
  `<tool>_Renderer`, per the `Export.*` checkboxes (`Camera`, `EnableCameraImagePlane`, `PointCloud`,
  `GroundPlane`, `Renderer`, `LensDistort`); the `PreviousExport.*` inputs then point at them.
- The press returns before every exported node exists: read the comp straight after and only the Camera3D was
  there. `fusion_camera_tracker_export_scene` waits until the new-node list stops changing.
- With `Export.EnableCameraImagePlane = 0` the exported Camera3D still had the tracked image on `ImageInput`
  and rendered it as a full-frame image plane (alpha coverage 1.0). The tool disconnects it when
  `image_plane=false`. With it off, a 0.015-radius sphere placed at an exported point-cloud position and
  rendered through the exported camera landed 0.006-0.05 px from that point's 2D track.
- Pressing `RunExporter` again builds a second, separate set (`Camera3D2`, `PointCloud3D2`, ...) and re-points
  `PreviousExport.*`. `UpdatePreviousExport` returned True and changed nothing visible in probes (a changed
  `SceneTransform.Scale.Scale` did not reach the exported camera), so the tools do not offer it.

### Surface Tracker (`SurfaceTracker`)

- Inputs: `Input`, `Overlay` (Image), `OcclusionMask` (Mask); data inputs `BoundaryCustom` (BoundaryCollection),
  `MeshCustom` (FuTriMesh), `WarpableCanvas`, `PinnableCanvas`; `TrackedRange` (hidden Point).
- `BoundaryCustom` = `{__ctor: "BoundaryCollection", NumPositiveBounds: 1, BoundaryPoints: {1: {1: x1, 2: y1,
  3: x2, ...}}}`: a flat list. It round-trips through `comp.Paste`; a nested `{1: {1: x, 2: y}}` list did not
  (it read back as zeros).
- ~~Tracking is UI-only~~: corrected in v0.5.1 (2026-12-11). Tracking is scriptable; Phase 4 pressed the
  buttons while `ProcessStage` was still Bounds (0). What works, matching the Inspector's stage row
  (`ProcessStage` 0 Bounds, 1 Mesh, 2 Track, 3 Result):
  1. View the tool (`comp.CurrentFrame.ViewOn(tool, 1)`) at the start frame. Not viewed, nothing happens:
     no mesh, `TrackedRange` stays (-1, -1).
  2. `SetInput("ProcessStage", 1)`: the mesh is built at the current frame within about a second and
     `TrackedRange` reads (t, t). Works inside `comp.Lock()` / undo.
  3. `SetInput("ProcessStage", 2)`, then press `TrackForward` (or `TrackReverse` from the last frame) with the
     time argument. Frames 0-10 tracked in about 1.5 s.
  4. `RegenerateMesh` pressed in the Mesh stage resets a tracked tool to (t, t), discarding the track;
     re-entering the Mesh stage without it keeps the track.
- The Inspector's "Bound N Too Few Points" label after a scripted boundary is stale; it reads "Bound 1"
  once the tool is reselected, and the boundary meshes correctly.
- Fusion's Inspector buttons (`Fusion::CustomButton`) expose UIA Invoke, but Invoke does nothing. A
  `PostMessage` click on the main window does press them (not needed in the end).

## Confirmed DaVinci Resolve Studio 21.2.1 Behavior (v0.5 Phase 5, Resolve bridge): 2026-12-11

Windows 11, Resolve Studio 21.2.1.7 with external scripting set to Local, Fusion Studio 21.2 alongside.

Connection:

- Fusion Studio's own `fusionscript.pyd` reaches Resolve: `scriptapp("Resolve")` works with no Resolve library
  or environment variables. Resolve 21.1+ also ships `ResolvePython.exe` (Python 3.14) where
  `import DaVinciResolveScript` works out of the box.
- **With Fusion Studio closed, `scriptapp("Fusion")` connects to Resolve's built-in Fusion**
  (`GetVersion()` → `{..., 'App': 'Resolve'}`, `FUSIONS_FileName` = Resolve.exe). With both running it reaches
  Fusion Studio (`'App': 'Fusion'`). `connect_to_fusion` now refuses the Resolve case (`CONNECTED_TO_RESOLVE`)
  unless a Resolve comp was targeted on purpose.
- Any modal in Resolve blocks its scripting API: while Fusion's "Render completed!" box (from an unlocked
  `comp.Render` on a Resolve comp) was open, `CreateTimelineFromClips` and `AppendToTimeline` returned None.
  The main window is disabled while it is open, as in Fusion Studio. A locked render shows no box.

Fusion comps on timeline items:

- `Timeline.InsertFusionCompositionIntoTimeline()` adds a 120-frame "Fusion Composition" item at the playhead on
  track 1, with one comp, `Composition 1`, holding `MediaOut1`. A media clip item starts with no comps;
  `AddFusionComp()` adds one with `MediaIn1` and `MediaOut1`.
- `GetFusionCompByIndex/ByName` return ordinary Fusion `Composition` objects: `GetToolList`, `AddTool`,
  `Lock`, `StartUndo`, `SetInput` and a locked Saver `comp.Render` all work, so every `fusion_*` tool runs
  on them unchanged (`resolve_target_fusion_page_comp`). `resolve.Fusion().GetCurrentComp()` is None on the
  Edit page, so the target keeps the comp by item id and name instead.
- **`ImportFusionComp(path)` replaces the contents of the item's active comp** (the last one given to
  `LoadFusionCompByName`) and only creates a comp when the item has none. It never adds one, despite the API
  reference ("creating and adding a new composition"). Seen on a Fusion Composition item, on a media clip and
  with two comps (the loaded one was replaced each time), including over user nodes.
- A comp saved from Fusion Studio has no `MediaOut`, so the item renders black until one is wired. Adding a
  `MediaOut` with `AddTool` and connecting it shows the comp on the timeline.
- `ExportFusionComp(path, index)` writes a .comp that Fusion Studio opens with identical nodes, connections and
  values. `RenameFusionCompByName`, `DeleteFusionCompByName` work.
- `Timeline.CreateFusionClip([items])` replaces adjacent items with one "Fusion Clip 1" item spanning them; its
  comp lives in the media pool, so `GetFusionCompNameList()` on the new item is empty.

Clip operations (Color/Edit page):

- `TimelineItem.ExportFrame(offset, {"outputType": "file", "filePath": ..., "maxDimension": n})` renders a frame
  at timeline resolution (or capped by `maxDimension`), graded, through Fusion comps. It is the render check for
  the bridge (`resolve_export_frame`).
- `Stabilize()` returns True in about 0.25 s and stabilises with the Inspector's current settings, which are not
  exposed (`GetProperty()` has no stabilisation keys). On a synthetic shake (±6 px / ±4 px) the frame-to-frame
  jitter was removed and a slow drift of a few pixels remained: the default smooths rather than locks.
- `SmartReframe()` returns True; `Project.GetSmartReframeStatus()` reports `{"JobStatus": "Complete"}`. It only
  moves the frame when the timeline crops mismatched resolutions (`timelineInputResMismatchBehavior` =
  `scaleToCrop`): on a 360x640 timeline the subject's centroid stayed within 0.32-0.63 of the width, against
  0.11-0.86 with a plain centre crop. With scale-to-fit it changed nothing.
- `CreateMagicMask("F"|"B"|"BI")` and `RegenerateMagicMask()` return False on a clip with no Magic Mask strokes,
  on the Edit and Color pages. Scripts cannot draw strokes, so the positive path needs strokes drawn in
  Resolve first (not verified here).

Native MCP server: `ResolveMCP.exe --dump-tools` lists 19 tools (no Fusion-page tools); see
`briefs/native_mcp_diff_2026-12-11.md`.

## Confirmed Fusion 21.2 Behavior (v0.6 Phase 6, workflow macros): 2026-12-11

The four `fusion_setup_*` macros add no new Fusion API; each step is an existing verified tool. What
building them turned up:

- **Reading an expression-driven input after a comp edit can freeze Fusion.** A mask whose `Center`
  carries the keep-offset expression `Point(Trk.UnsteadyPosition.X + dx, ...)` (from
  `fusion_attach_mask_to_track`), then any `AddTool` in an undo group, then reading that `Center` with
  `GetInput` (as `list_nodes` did to count nodes in `fusion_create_node`): Fusion went Not Responding and
  needed a restart, twice in a row. The same read on a fresh comp with no edit in between returned at once
  (timed reads gave None). `GetExpression()` on the input stays safe. Since 0.6.0, an input with an
  expression is reported by its expression text (`"expression"` in `fusion_get_node` input entries) and
  its value is not evaluated, and node counts come from `GetToolList()` length without reading inputs.
- **A match-moving point Tracker renders the frame under the playhead unprocessed** after a scripted
  playhead move (a scripted track ends with the playhead on its last frame). Seen in preview renders and in
  a real Saver render (frames 18 and 19 stabilised, frame 20 under the playhead raw; a second render the
  same). Viewing the Tracker in a viewer at that frame fixed it, and moving the playhead broke it again.
  Every other frame was right. The Phase 3 test missed it because its playhead had ended on the reference
  frame, where stabilised and raw are the same image. Since 0.6.0, `fusion_tracker_set_operation` /
  `fusion_tracker_stabilize_setup` in match_move park the playhead on the reference frame
  (`playhead_frame` in the result, plus a warning). Not checked: whether a playhead moved by hand in the
  UI does the same. The Planar Tracker (Steady, Corner Pin) did not show it.
- Roto on a MatteControl: source on `Background`, the mask on `Garbage.Matte` with
  `Garbage.MaskInverted = 1` (the mask keeps what is inside it) and `PostMultiplyImage = 1`. The output is
  the plate cut out, its alpha the mask. Magic Mask's own output is already the image with the matte in alpha.
- Tracking runs as a job that can outlive `timeout_s` (still `success=true`, `job.state == "running"`);
  the macros treat that as a stopping point (`JOB_NOT_FINISHED`) rather than building on an unfinished track.

## Current Write API Limits

- No render-triggering output reads are used.
- Connection editing supports Image and 3D scene (`DataType3D`) sockets, plus Image into a 3D material input
  (`MtlGraph3D`, which Fusion takes as the diffuse texture; live 21.2). Masks go through `fusion_connect_mask`.
- There is not yet a tool to create or edit modifier/expression links.
- There is not yet a tool to set a Background corner color as one grouped RGB/RGBA value; use scalar channel inputs for now.
- `Saver` creation now avoids `AddTool` defsettings and applies `Clip` after creation while the comp is locked.
- Saver-targeted `fusion_render` is no longer the active release blocker after the five-cycle public regression passed, but it remains intentionally narrow: no retry path, no pre-render status polling, and no Saver `Clip` mutation during render.
- `MediaOut` remains Resolve-specific for this project.
- Single-key deletion is supported for scalar BezierSpline animation; Point Path single-key deletion remains unsupported.
- Keyframe/expression setters support `replace=true`, but arbitrary modifier replacement remains unsupported.
- Adding multiple keyframes to the same input should use `fusion_batch_set_keyframes`; sequential single-key calls can be rejected by animation occupancy checks unless replacement is explicitly intended.
- Graph rollback is best-effort. It disconnects links and deletes nodes created by the failed request; it does not restore pre-existing comp settings changed earlier in the same graph request.
- Whole-comp rendering without a specific Saver is live-confirmed with one and two connected Savers, but Saver-targeted rendering remains the recommended default when an agent intends one specific output.
- Ambiguous display names are rejected; callers should prefer exact input IDs from `fusion_get_node`.

## Discovery: 2026-07-13

- OS: macOS 26.5.2, build 25F84.
- Standalone Fusion: `/Applications/Blackmagic Fusion 20/Fusion.app`
- Fusion version: 20.3.2.
- Resolve app also installed: `/Applications/DaVinci Resolve/DaVinci Resolve.app`
- Fusion scripting manual found at:
  `/Applications/Blackmagic Fusion 20/Developer/Fusion 8 Script Manual.pdf`
- Text extraction copy saved at:
  `docs/Fusion_8_Script_Manual.txt`
- Fusion bundled scripts found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Resources/Fusion/Scripts`
- Fusion scripting library found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fusionscript.so`
- Fusion script interpreter found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fuscript`
- User Fusion script directories found under:
  `~/Library/Application Support/Blackmagic Design/Fusion/Scripts`
- System Fusion script directories found under:
  `/Library/Application Support/Blackmagic Design/Fusion/Scripts`

## Python / Module Findings

- Default `python3`: 3.14.3 in the live discovery environment.
- Default Python could not import `mcp`, `DaVinciResolveScript`, or `fusionscript` without extra paths.
- With `PYTHONPATH=/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries`, Python 3.14.3 successfully imports `fusionscript`.
- `fusionscript.so` is a universal binary with `x86_64` and `arm64` architectures.
- Resolve's `DaVinciResolveScript.py` exists at:
  `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules/DaVinciResolveScript.py`

## Verified Local API References

Local Fusion Lua scripts reference:

- `fusion:GetCurrentComp()`
- `composition:GetToolList(false, "Loader")`
- `composition:GetToolList(false, "Saver")`
- `composition:Lock()`
- `composition:StartUndo(...)`
- `composition:Unlock()`
- tool attributes such as `TOOLS_Name` and `TOOLB_Selected`
- composition attributes such as `COMPN_RenderStart`, `COMPN_RenderEnd`, and `COMPN_GlobalStart`

## Verified Local Manual References

The extracted manual documents:

- `Fusion.GetCurrentComp()`
- `Fusion.NewComp([quiet][, autoclose][, hidden])`
- `Fusion.LoadComp(...)`
- `Composition.GetToolList([selected][, regid])`
- `Composition.AddTool(id[, defsettings][, xpos][, ypos])`
- `Composition.Save(filename)`
- `FlowView.GetPosTable(tool)` for Python flow positions.
- `Operator.GetInputList([type])`
- `Operator.GetOutputList([type])`
- `PlainInput.GetConnectedOutput()`
- `PlainOutput.GetConnectedInputs()`

## Live Connection Status

Live connection now succeeds against Fusion Studio 21.0.2 and active comp `Composition1`.

The next verification step is to create a disposable node in Fusion manually, then run `scripts/inspect_read_only.py` to confirm live Fusion 21 input/output/position behavior before implementing write operations.
