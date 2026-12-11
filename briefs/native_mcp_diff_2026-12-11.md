# Resolve's native MCP vs fusion-studio-mcp: 2026-12-11

Source: `ResolveMCP.exe --dump-tools` from DaVinci Resolve Studio **21.2.1.7** (Windows). This ran
offline; the tool list does not depend on Resolve running. The kickoff brief expected the native
server in 21.1 with "~88 tools"; the 21.2.1 server has **19**.

## The native server's tools

| Group | Tools |
|---|---|
| App | `launch_resolve`, `get_resolve_status`, `get_whats_new` |
| Scripting | `get_scripting_api`, `search_scripting_api`, `run_script` (sandboxed Python 3.14 with the Resolve API; no `os`/`sys`/files), `run_script_unsafe` (full system access), `get_docs` |
| LUT / DCTL | `list_luts`, `read_dctl`, `write_dctl`, `delete_lut_file`, `generate_lut` |
| Extras | `list_extras_packages`, `install_extras_package` |
| Reading pixels and edits | `describe_grade`, `get_image`, `get_thumbnails`, `describe_timeline` |

It is a thin layer: everything beyond reading frames, grades, LUTs and the timeline goes through
`run_script` with the scripting API. **There are no Fusion-page tools.** Fusion work in the native
server means writing scripts against `TimelineItem.GetFusionCompByIndex()` and Fusion's own API
yourself.

## Where each fits

| Need | Native Resolve MCP | fusion-studio-mcp |
|---|---|---|
| Fusion node graphs (create, connect, inputs, keys, expressions) | `run_script` only, unguarded | `fusion_*` tools, with undo groups, `confirm` / `replace` guards and render checks |
| Masks, trackers, Magic Mask (Fusion), Camera Tracker | `run_script` only | dedicated tools (v0.2-v0.4) |
| Run `fusion_*` tools on a Resolve Fusion-page comp | n/a | `resolve_target_fusion_page_comp` (v0.5) |
| Move comps between Fusion Studio and a timeline | `run_script` | `resolve_import_fusion_comp` / `resolve_export_fusion_comp` (backs up before replacing) |
| Grades, LUTs, DCTLs, color reads | dedicated tools | not covered |
| Reading a timeline / frames | `describe_timeline`, `get_image`, `get_thumbnails` | `resolve_list_fusion_comps`, `resolve_export_frame` |
| Stabilize, Smart Reframe, Color-page Magic Mask | `run_script` | `resolve_stabilize_clip`, `resolve_smart_reframe`, `resolve_create_magic_mask` |

## Decision

The two are complementary: use the native server for color and editorial reads, and this server
for Fusion. The overlap (`resolve_get_status`, `resolve_export_frame`) is kept because the bridge
needs it to check its own results without a second server. Nothing in the native list replaces a
`fusion_*` tool.

Re-run `ResolveMCP.exe --dump-tools` after each Resolve update and refresh this file.
