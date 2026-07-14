# FusionMCP Kickoff Summary

Source prompt: `FusionMCP_Kickoff.rtf`

Goal: build a local MCP server that lets an AI agent inspect and control standalone Blackmagic Fusion Studio via Fusion's Python or Lua scripting API.

Initial priority:

1. Inspect local environment.
2. Prove standalone Fusion connection.
3. Implement read-only composition inspection.
4. Add minimal MCP server.
5. Add guarded write tools only after read-only behavior is verified.

Key safety constraints:

- Verify Fusion API calls locally before relying on them.
- Never make destructive composition changes without an explicit tool call.
- Use dry-run/preview for broad graph edits.
- Prefer simple stable tools over exposing every feature.
- Do not overwrite compositions or renders unless explicitly instructed.

