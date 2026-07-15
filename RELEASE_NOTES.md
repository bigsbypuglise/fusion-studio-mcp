# Release Notes

Public Claude Desktop macOS install guide:
[docs/INSTALL_CLAUDE_DESKTOP_MACOS.md](docs/INSTALL_CLAUDE_DESKTOP_MACOS.md).

## v0.1.1 - Clean-Machine Acceptance Patch

Fusion Studio MCP `v0.1.1` is a patch release for the clean-machine acceptance pass and launch
documentation clarifications. It does not add new MCP features.

### Validation

- macOS clean-machine installation is live-validated from a fresh private GitHub clone using the
  documented setup flow.
- Fusion Studio 21.0.2 graph creation, editing, animation, export/rebuild, and rendering are
  live-validated with disposable compositions.
- A realistic existing-composition workflow is live-validated by adding a connected branch, editing
  one setting, adding animation, saving a new `.comp`, and rendering an explicit Saver without
  deleting unrelated nodes.

### Documentation Updates

- Clarifies that `python -m fusion_mcp.server` is a stdio MCP server entrypoint intended to be
  launched by an MCP client; when run directly in a terminal without a client attached, it may exit
  cleanly after stdin closes.
- Adds the Windows virtual-environment activation step after running the setup script.
- Windows installation instructions are included, but still require live Windows validation.

### Known Limits

- Windows setup has not yet been live-tested on a Windows machine.
- Use unique output folders for render tests and agent-generated renders.
- Saver-targeted rendering is the recommended default when a specific output is intended.
- `MediaOut` is treated as Resolve-specific; standalone Fusion Studio uses `Saver`.

## v0.1.0 - Initial Local Release Candidate

Fusion Studio MCP is a local MCP server for inspecting and controlling standalone Blackmagic Fusion
Studio through Fusion's scripting API. This first release candidate is focused on guarded graph
editing, repeatable Saver-targeted rendering, diagnostics, and reusable graph exchange.

### Highlights

- Connects to standalone Blackmagic Fusion Studio 21.0.2 through Fusion's local scripting bridge.
- Provides read-only composition, node, input, output, connection, selection, and FlowView inspection.
- Adds guarded node editing, node creation, image-flow connection editing, and confirmed deletion.
- Supports composition controls, transactional graph creation, batch input edits, and batch keyframes.
- Supports native scalar/point keyframes, expression set/get/remove, and animation-state inspection.
- Provides Saver settings, render validation, synchronous rendering, render status, and abort guards.
- Adds composition diagnostics, missing-media checks, tool catalog/schema inspection, graph export, and graph-request dry-run validation.
- Includes explicit overwrite protection with `allow_overwrite=false` by default.
- Includes local setup script, MCP client configuration example, and troubleshooting notes.

### Live Validation

Post-restart validation on Fusion Studio 21.0.2 confirmed:

- Connection recovery after manual Fusion restart.
- Server construction from a fresh process with 45 MCP tools registered.
- Practical graph build/export/save/render/rebuild/render:
  `Background -> Transform -> Blur -> ColorCorrector -> Merge -> Saver`, with a second Background into
  `Merge.Background`.
- Saver-targeted EXR and PNG sequence rendering into unique output folders.
- Explicit Saver selection in a multi-Saver comp.
- Whole-comp render behavior with all enabled connected Savers.
- Overwrite protection, missing output directory, disconnected Saver, and invalid range failures.

### Known Limits

- Use unique output folders for render tests and agent-generated renders.
- Saver-targeted rendering is the recommended default when a specific output is intended.
- Whole-comp rendering is live-confirmed, but it is less explicit than Saver-targeted rendering in multi-Saver comps.
- `MediaOut` is treated as Resolve-specific; standalone Fusion Studio uses `Saver`.
- Modifier/link editing beyond native expressions is intentionally out of scope for this release.
- Point `Path` single-key deletion remains unsupported because direct Python item deletion can crash the bridge.

### Publication Recommendation

- Version: `0.1.0`
- Suggested repository name: `fusion-studio-mcp`
- Suggested visibility: private for first GitHub publication, then public after one more clean-machine validation.
