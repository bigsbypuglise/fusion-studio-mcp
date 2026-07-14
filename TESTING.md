# Testing

## Unit Tests

Run:

```bash
PYTHONPATH=src python3 -m pytest
```

## Manual Integration Test

Use a disposable Fusion composition.

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries:src" python3 scripts/test_fusion_connection.py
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

## Production Safety

Do not run future write-operation tests on an important comp. Use a new disposable composition and save test outputs under `examples/` or `deliverables/test-renders/`.

