# Fusion Studio MCP

Local MCP server for inspecting and controlling standalone Blackmagic Fusion Studio through Fusion's scripting API.

This project starts conservatively: prove the Fusion connection first, then expose read-only inspection tools, then add guarded edit tools with dry-run and undo behavior.

## Current Status

- Project scaffold created: 2026-07-13
- Target app found: Blackmagic Fusion 21.0.2
- Python import path confirmed for Fusion's bundled `fusionscript.so`
- Live composition inspection verified against `Composition1`
- Local `.venv` created with pytest, ruff, and the Python MCP SDK
- Read-only MCP tools implemented for status, node listing, single-node lookup, selected-node reads, and compact comp summaries

## Requirements

- macOS
- Blackmagic Fusion Studio 21.0.2 or compatible
- Python 3.11+ recommended
- Fusion's bundled scripting library path available:
  `/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries`
- Python MCP SDK for server mode

## Setup

Create a local virtual environment and install the project:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[dev]'
```

Set `PYTHONPATH` when running live Fusion probes so Python can import Fusion's bundled
`fusionscript.so`:

```bash
export PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src"
```

## Quick Connection Test

1. Open standalone Fusion Studio.
2. Open or create a disposable composition.
3. Run:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python scripts/test_fusion_connection.py
```

The script prints structured JSON. If Fusion is closed, it should return `success: false` with `FUSION_NOT_RUNNING`.

## Read-Only Inspection Probe

Run all read-only tool functions without starting an MCP client:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python scripts/inspect_read_only.py
```

Current read-only tools:

- `fusion_get_status_tool`
- `fusion_list_nodes_tool`
- `fusion_get_node_tool(node_name)`
- `fusion_get_selected_nodes_tool`
- `fusion_summarize_comp_tool`

Node list entries include:

- Node name and Fusion tool type
- Flow position from `comp.CurrentFrame.FlowView.GetPosTable(tool)` when Fusion exposes it
- Inputs with ID, name, data type, current non-image value, connected output, and input attrs
- Outputs with ID, name, data type, connected inputs, and output attrs
- Key settings summary for non-image controls

## Run MCP Server

After setup, run:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m fusion_mcp.server
```

Example MCP-style operations:

```text
fusion_get_status_tool()
fusion_list_nodes_tool()
fusion_get_node_tool(node_name="Blur1")
fusion_get_selected_nodes_tool()
fusion_summarize_comp_tool()
```

Example compact summary response from live empty `Composition1`:

```json
{
  "success": true,
  "operation": "fusion_summarize_comp",
  "agent_summary": {
    "composition_name": "Composition1",
    "node_count": 0,
    "selected_nodes": [],
    "tool_type_counts": {},
    "plain_english": "Composition Composition1 has 0 node(s); 0 selected."
  }
}
```

## Testing

Run unit tests and lint:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
.venv/bin/python -m pytest
.venv/bin/python -m ruff check src tests scripts
```

## Safety

The current implementation is read-only. It does not modify the active comp.

Read-only inspection intentionally does not call `Output.GetValue()` because that can trigger upstream rendering. Output inspection only reads output attrs and connection metadata.

Production compositions should not be used for integration testing.
