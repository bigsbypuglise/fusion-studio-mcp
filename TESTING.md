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

## Manual Integration Test

Use a disposable Fusion composition.

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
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

Standalone Fusion Studio 21.0.2 does not create `MediaOut` with `comp.AddTool("MediaOut", ...)`.
The live setup therefore validates the confirmed `Background -> Transform` chain and records the
missing terminal `MediaOut` behavior as an API limitation needing a product decision.

## Live Editing Test

Live pytest coverage is opt-in because it modifies the active Fusion composition:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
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

## Production Safety

Do not run future write-operation tests on an important comp. Use a new disposable composition and save test outputs under `examples/` or `deliverables/test-renders/`.
