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

## Current Write API Limits

- No render-triggering output reads are used.
- Connection editing currently supports Image flow sockets only.
- There is not yet a tool to create or edit modifier/expression links.
- There is not yet a tool to set a Background corner color as one grouped RGB/RGBA value; use scalar channel inputs for now.
- `Saver` creation uses `/tmp/fusionmcp_saver_placeholder.exr` unless/until the create-node API grows a settings argument.
- `MediaOut` remains Resolve-specific for this project.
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
  `/Users/bigsby/Library/Application Support/Blackmagic Design/Fusion/Scripts`
- System Fusion script directories found under:
  `/Library/Application Support/Blackmagic Design/Fusion/Scripts`

## Python / Module Findings

- Default `python3`: 3.14.3 at `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`.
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
