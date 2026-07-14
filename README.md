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
- Guarded editing MCP tools implemented for selection, input reads/writes, renaming, and FlowView positioning
- Live editing validation passed against disposable `Composition1`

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
- `fusion_get_node_input_tool(node_name, input_name)`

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
fusion_select_nodes_tool(node_names=["Background1", "Transform1"])
fusion_get_node_input_tool(node_name="Transform1", input_name="Blend")
fusion_set_node_input_tool(node_name="Transform1", input_name="Blend", value=0.5)
fusion_set_node_name_tool(node_name="Transform1", new_name="Transform_Main")
fusion_set_node_position_tool(node_name="Transform_Main", x=0, y=0)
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

## Safe Editing Tools

Editing operations validate the active composition, node, and input before modifying anything. Writes
use Fusion `Lock()`, `StartUndo(...)`, `EndUndo(True)`, and `Unlock()` via a defensive cleanup
wrapper so failed operations do not leave an undo group open.

Implemented editing tools:

- `fusion_select_nodes_tool(node_names)`
- `fusion_get_node_input_tool(node_name, input_name)`
- `fusion_set_node_input_tool(node_name, input_name, value)`
- `fusion_set_node_name_tool(node_name, new_name)`
- `fusion_set_node_position_tool(node_name, x, y)`

`fusion_set_node_input_tool` supports common Fusion value types:

- finite scalar numbers
- booleans, converted to `1` or `0` for numeric Fusion inputs
- strings for `Text` and `FuID` inputs
- points as `[x, y]` or `{"x": x, "y": y}`
- colors as `[r, g, b]`, `[r, g, b, a]`, or matching dict keys when Fusion exposes a `Color` input

Unsupported or ambiguous values return a structured failure and do not attempt a write. Image inputs
are rejected by value-setting tools because they must be edited as connections, not scalar values.

Example success response:

```json
{
  "success": true,
  "operation": "fusion_set_node_input",
  "node_name": "FMC_Test_Transform",
  "input_id": "Size",
  "previous_value": 1.0,
  "requested_value": 0.8,
  "confirmed_value": 0.8,
  "summary": "Set FMC_Test_Transform.Size."
}
```

Example validation failure:

```json
{
  "success": false,
  "operation": "fusion_set_node_input",
  "error_code": "UNSUPPORTED_INPUT_VALUE",
  "error_message": "Image inputs are connections, not scalar values.",
  "node_name": "FMC_Test_Transform",
  "input_id": "Input",
  "requested_value": 1
}
```

## Testing

Run unit tests and lint:

```bash
cd /Volumes/OpenClawDrive/OpenClaw/projects/2026-07-13_FusionMCP
.venv/bin/python -m pytest
.venv/bin/python -m ruff check src tests scripts
```

Run the opt-in live editing test only against a disposable active Fusion composition:

```bash
RUN_FUSION_LIVE_TESTS=1 PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src" .venv/bin/python -m pytest tests/test_live_editing.py -q
```

## Safety

Write tools intentionally modify the active composition. Use them only on disposable or explicitly
approved comps until broader production safeguards are added.

Read-only inspection intentionally does not call `Output.GetValue()` because that can trigger upstream rendering. Output inspection only reads output attrs and connection metadata.

Production compositions should not be used for integration testing.

Standalone Fusion Studio 21.0.2 did not create a Resolve-style `MediaOut` node via
`comp.AddTool("MediaOut", ...)` during live validation. The disposable live test comp therefore uses
a confirmed non-rendering `Background -> Transform` chain and treats the terminal Transform as the
summary terminal node until Anj decides whether standalone output should use Saver, no terminal node,
or Resolve-specific behavior later.
