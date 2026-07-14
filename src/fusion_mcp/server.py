"""Minimal MCP server entry point for Fusion Studio."""

from __future__ import annotations

from .logging_config import configure_logging
from .tools.animation import (
    fusion_clear_keyframes,
    fusion_delete_keyframe,
    fusion_get_expression,
    fusion_get_keyframes,
    fusion_remove_expression,
    fusion_set_expression,
    fusion_set_keyframe,
)
from .tools.connections import (
    fusion_connect_nodes,
    fusion_create_node,
    fusion_delete_node,
    fusion_disconnect_input,
    fusion_get_connections,
)
from .tools.editing import (
    fusion_get_node_input,
    fusion_select_nodes,
    fusion_set_node_input,
    fusion_set_node_name,
    fusion_set_node_position,
)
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

    @server.tool()
    def fusion_select_nodes_tool(node_names: list[str]) -> dict:
        """Select active-composition nodes by exact name or internal id."""

        return fusion_select_nodes(node_names)

    @server.tool()
    def fusion_get_node_input_tool(node_name: str, input_name: str) -> dict:
        """Return one node input's metadata and current non-image value."""

        return fusion_get_node_input(node_name, input_name)

    @server.tool()
    def fusion_set_node_input_tool(node_name: str, input_name: str, value) -> dict:
        """Set one scalar/string/point/color node input with undo protection."""

        return fusion_set_node_input(node_name, input_name, value)

    @server.tool()
    def fusion_set_node_name_tool(node_name: str, new_name: str) -> dict:
        """Rename one node with undo protection."""

        return fusion_set_node_name(node_name, new_name)

    @server.tool()
    def fusion_set_node_position_tool(node_name: str, x: float, y: float) -> dict:
        """Move one node in FlowView with undo protection."""

        return fusion_set_node_position(node_name, x, y)

    @server.tool()
    def fusion_create_node_tool(
        tool_id: str,
        name: str | None = None,
        x: float | None = None,
        y: float | None = None,
        settings: dict | None = None,
    ) -> dict:
        """Create one Fusion node after validating the tool id."""

        return fusion_create_node(tool_id, name=name, x=x, y=y, settings=settings)

    @server.tool()
    def fusion_connect_nodes_tool(
        source_node: str,
        source_output: str,
        target_node: str,
        target_input: str,
        replace: bool = False,
    ) -> dict:
        """Connect one Image output to one Image input."""

        return fusion_connect_nodes(
            source_node,
            source_output,
            target_node,
            target_input,
            replace=replace,
        )

    @server.tool()
    def fusion_disconnect_input_tool(node_name: str, input_name: str) -> dict:
        """Disconnect one node input."""

        return fusion_disconnect_input(node_name, input_name)

    @server.tool()
    def fusion_get_connections_tool(node_name: str | None = None) -> dict:
        """Return image-flow connections, optionally filtered to one node."""

        return fusion_get_connections(node_name)

    @server.tool()
    def fusion_delete_node_tool(node_name: str, confirm: bool = False) -> dict:
        """Delete one node only when confirm is true."""

        return fusion_delete_node(node_name, confirm=confirm)

    @server.tool()
    def fusion_set_keyframe_tool(node_name: str, input_name: str, frame: float, value) -> dict:
        """Set one keyframe on a scalar or point input."""

        return fusion_set_keyframe(node_name, input_name, frame, value)

    @server.tool()
    def fusion_get_keyframes_tool(node_name: str, input_name: str) -> dict:
        """Return keyframes and animation state for one input."""

        return fusion_get_keyframes(node_name, input_name)

    @server.tool()
    def fusion_delete_keyframe_tool(
        node_name: str, input_name: str, frame: float, confirm: bool = False
    ) -> dict:
        """Delete one scalar BezierSpline keyframe when confirmed."""

        return fusion_delete_keyframe(node_name, input_name, frame, confirm=confirm)

    @server.tool()
    def fusion_clear_keyframes_tool(node_name: str, input_name: str, confirm: bool = False) -> dict:
        """Clear native keyframed animation from one input when confirmed."""

        return fusion_clear_keyframes(node_name, input_name, confirm=confirm)

    @server.tool()
    def fusion_set_expression_tool(node_name: str, input_name: str, expression: str) -> dict:
        """Set a native Fusion expression on one static scalar or point input."""

        return fusion_set_expression(node_name, input_name, expression)

    @server.tool()
    def fusion_get_expression_tool(node_name: str, input_name: str) -> dict:
        """Return expression and state for one input."""

        return fusion_get_expression(node_name, input_name)

    @server.tool()
    def fusion_remove_expression_tool(
        node_name: str, input_name: str, confirm: bool = False
    ) -> dict:
        """Remove one expression when confirmed."""

        return fusion_remove_expression(node_name, input_name, confirm=confirm)

    return server


def main() -> None:
    configure_logging()
    build_server().run()


if __name__ == "__main__":
    main()
