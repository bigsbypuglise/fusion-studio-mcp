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

Current live `Composition1` result:

- Connection succeeds.
- Active comp name is `Composition1`.
- Node count is `0`.
- Selected node count is `0`.

Before implementing edit tools, manually create a disposable node in `Composition1` and rerun
`scripts/inspect_read_only.py` to confirm live Fusion 21 node input/output/flow-position behavior.

## Production Safety

Do not run future write-operation tests on an important comp. Use a new disposable composition and save test outputs under `examples/` or `deliverables/test-renders/`.
