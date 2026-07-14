"""Minimal MCP server entry point for Fusion Studio."""

from __future__ import annotations

from .logging_config import configure_logging
from .tools.inspection import (
    fusion_get_node,
    fusion_get_selected_nodes,
    fusion_get_status,
    fusion_list_nodes,
    fusion_summarize_comp,
)


def build_server():
    try:
        from mcp.server.fastmcp import FastMCP
    except ModuleNotFoundError as exc:
        raise SystemExit(
            "The MCP Python SDK is not installed. Install project requirements first: "
            "python3 -m pip install -r requirements.txt"
        ) from exc

    server = FastMCP("fusion-studio-mcp")

    @server.tool()
    def fusion_get_status_tool() -> dict:
        """Return Fusion connection and active composition status."""

        return fusion_get_status()

    @server.tool()
    def fusion_list_nodes_tool() -> dict:
        """Return all nodes in the active Fusion composition."""

        return fusion_list_nodes()

    @server.tool()
    def fusion_get_node_tool(node_name: str) -> dict:
        """Return full read-only details for one node by name or internal id."""

        return fusion_get_node(node_name)

    @server.tool()
    def fusion_get_selected_nodes_tool() -> dict:
        """Return read-only details for currently selected nodes."""

        return fusion_get_selected_nodes()

    @server.tool()
    def fusion_summarize_comp_tool() -> dict:
        """Return a compact active-comp summary for AI agents."""

        return fusion_summarize_comp()

    return server


def main() -> None:
    configure_logging()
    build_server().run()


if __name__ == "__main__":
    main()
