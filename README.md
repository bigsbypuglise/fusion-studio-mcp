# Fusion Studio MCP

Local MCP server for inspecting and controlling standalone Blackmagic Fusion Studio through Fusion's scripting API.

This project starts conservatively: prove the Fusion connection first, then expose read-only inspection tools, then add guarded edit tools with dry-run and undo behavior.

## Current Status

- Project scaffold created: 2026-07-13
- Target app found: Blackmagic Fusion 20.3.2
- Python import path confirmed for Fusion's bundled `fusionscript.so`
- Fusion was not running during initial discovery, so live composition inspection is not verified yet
- MCP Python SDK was not installed in the default Python environment during discovery

## Requirements

- macOS
- Blackmagic Fusion Studio 20.3.2 or compatible
- Python 3.11+ recommended
- Fusion's bundled scripting library path available:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries`
- MCP Python SDK for server mode

## Quick Connection Test

1. Open standalone Fusion Studio.
2. Open or create a disposable composition.
3. Run:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries:src" python3 scripts/test_fusion_connection.py
```

The script prints structured JSON. If Fusion is closed, it should return `success: false` with `FUSION_NOT_RUNNING`.

## Run MCP Server

The MCP SDK was not installed at project kickoff. After installing the dependency in a project virtual environment, run:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries:src" python3 -m fusion_mcp.server
```

## Safety

The first implementation is read-only except for future explicit test scripts. Editing tools will be added only after connection and inspection are proven against a disposable comp.

Production compositions should not be used for integration testing.

