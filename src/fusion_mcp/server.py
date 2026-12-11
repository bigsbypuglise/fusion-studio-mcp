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
from .tools.batch import (
    fusion_batch_delete_nodes,
    fusion_batch_set_inputs,
    fusion_batch_set_keyframes,
    fusion_create_graph,
)
from .tools.composition import (
    fusion_get_comp_path,
    fusion_get_comp_settings,
    fusion_get_current_frame,
    fusion_save_comp,
    fusion_set_comp_range,
    fusion_set_current_frame,
)
from .tools.diagnostics import (
    fusion_find_broken_connections,
    fusion_find_missing_media,
    fusion_get_tool_catalog,
    fusion_get_tool_schema,
    fusion_validate_comp,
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
from .tools.graph_schema import (
    fusion_export_graph,
    fusion_validate_graph_request,
)
from .tools.buttons import (
    fusion_cancel_job,
    fusion_get_job_status,
    fusion_list_buttons,
    fusion_press_button,
)
from .tools.comps import (
    fusion_add_loader,
    fusion_new_comp,
    fusion_open_comp,
    fusion_probe_capabilities,
)
from .tools.links import fusion_connect_mask, fusion_link_input
from .tools.mask_shapes import (
    fusion_animate_mask,
    fusion_edit_mask_points,
    fusion_get_mask_shape,
    fusion_set_mask_shape,
)
from .tools.masks import (
    fusion_attach_mask_to_track,
    fusion_create_mask,
    fusion_mask_from_matte_sequence,
    fusion_multipoly_add_shape,
    fusion_set_mask_properties,
)
from .tools.preview import fusion_render_preview_frame
from .tools.settings import (
    fusion_apply_tool_settings,
    fusion_get_tool_settings,
    fusion_paste_settings,
)
from .tools.render import (
    fusion_abort_render,
    fusion_get_render_status,
    fusion_get_saver_settings,
    fusion_render,
    fusion_set_saver_settings,
    fusion_validate_render,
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
    def fusion_set_keyframe_tool(
        node_name: str,
        input_name: str,
        frame: float,
        value,
        replace: bool = False,
    ) -> dict:
        """Set one keyframe on a scalar or point input."""

        return fusion_set_keyframe(node_name, input_name, frame, value, replace=replace)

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
    def fusion_set_expression_tool(
        node_name: str,
        input_name: str,
        expression: str,
        replace: bool = False,
    ) -> dict:
        """Set a native Fusion expression on one static scalar or point input."""

        return fusion_set_expression(node_name, input_name, expression, replace=replace)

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

    @server.tool()
    def fusion_get_comp_settings_tool() -> dict:
        """Return timeline, render, frame, path, and format composition settings."""

        return fusion_get_comp_settings()

    @server.tool()
    def fusion_set_comp_range_tool(start_frame: float, end_frame: float) -> dict:
        """Set global and render frame range with undo protection."""

        return fusion_set_comp_range(start_frame, end_frame)

    @server.tool()
    def fusion_set_current_frame_tool(frame: float) -> dict:
        """Set the active composition current frame with undo protection."""

        return fusion_set_current_frame(frame)

    @server.tool()
    def fusion_get_current_frame_tool() -> dict:
        """Return the active composition current frame."""

        return fusion_get_current_frame()

    @server.tool()
    def fusion_save_comp_tool(path: str | None = None) -> dict:
        """Save the active composition to its current path or a supplied .comp path."""

        return fusion_save_comp(path)

    @server.tool()
    def fusion_get_comp_path_tool() -> dict:
        """Return the active composition path, if saved."""

        return fusion_get_comp_path()

    @server.tool()
    def fusion_create_graph_tool(
        nodes: list[dict],
        connections: list[dict],
        comp_settings: dict | None = None,
    ) -> dict:
        """Create a structured node graph transactionally."""

        return fusion_create_graph(nodes, connections, comp_settings=comp_settings)

    @server.tool()
    def fusion_batch_set_inputs_tool(changes: list[dict]) -> dict:
        """Set multiple node inputs in one undo group."""

        return fusion_batch_set_inputs(changes)

    @server.tool()
    def fusion_batch_set_keyframes_tool(keyframes: list[dict]) -> dict:
        """Set multiple keyframes in one undo group."""

        return fusion_batch_set_keyframes(keyframes)

    @server.tool()
    def fusion_batch_delete_nodes_tool(node_names: list[str], confirm: bool = False) -> dict:
        """Delete explicitly listed nodes in one undo group when confirmed."""

        return fusion_batch_delete_nodes(node_names, confirm=confirm)

    @server.tool()
    def fusion_get_saver_settings_tool(node_name: str) -> dict:
        """Return render-relevant settings from one Saver node."""

        return fusion_get_saver_settings(node_name)

    @server.tool()
    def fusion_set_saver_settings_tool(node_name: str, settings: dict) -> dict:
        """Set validated Saver inputs such as Clip with undo protection."""

        return fusion_set_saver_settings(node_name, settings)

    @server.tool()
    def fusion_validate_render_tool(saver_node: str | None = None, allow_overwrite: bool = False) -> dict:
        """Validate render prerequisites without starting a render."""

        return fusion_validate_render(saver_node, allow_overwrite=allow_overwrite)

    @server.tool()
    def fusion_render_tool(
        start_frame: float | None = None,
        end_frame: float | None = None,
        saver_node: str | None = None,
        confirm: bool = False,
        allow_overwrite: bool = False,
    ) -> dict:
        """Run a synchronous render only when confirm is true."""

        return fusion_render(start_frame, end_frame, saver_node, confirm=confirm, allow_overwrite=allow_overwrite)

    @server.tool()
    def fusion_get_render_status_tool() -> dict:
        """Return Fusion render status attrs."""

        return fusion_get_render_status()

    @server.tool()
    def fusion_abort_render_tool(confirm: bool = False) -> dict:
        """Request render abort only when confirm is true."""

        return fusion_abort_render(confirm=confirm)

    @server.tool()
    def fusion_validate_comp_tool() -> dict:
        """Run read-only composition diagnostics."""

        return fusion_validate_comp()

    @server.tool()
    def fusion_find_broken_connections_tool() -> dict:
        """Find disconnected required image inputs."""

        return fusion_find_broken_connections()

    @server.tool()
    def fusion_find_missing_media_tool() -> dict:
        """Find missing Loader media and invalid Saver output paths."""

        return fusion_find_missing_media()

    @server.tool()
    def fusion_get_tool_catalog_tool(search: str | None = None) -> dict:
        """Return Fusion registry tool catalog metadata."""

        return fusion_get_tool_catalog(search)

    @server.tool()
    def fusion_get_tool_schema_tool(tool_id: str) -> dict:
        """Return registry and observed active-comp schema for one tool id."""

        return fusion_get_tool_schema(tool_id)

    @server.tool()
    def fusion_export_graph_tool(node_names: list[str] | None = None) -> dict:
        """Export a reusable graph schema from the active comp."""

        return fusion_export_graph(node_names)

    @server.tool()
    def fusion_validate_graph_request_tool(
        nodes: list[dict],
        connections: list[dict],
        comp_settings: dict | None = None,
    ) -> dict:
        """Validate a graph schema without modifying Fusion."""

        return fusion_validate_graph_request(nodes, connections, comp_settings=comp_settings)

    # --- v0.2 Phase 1 foundations -------------------------------------------------

    @server.tool()
    def fusion_probe_capabilities_tool() -> dict:
        """Report Fusion version, Studio-only tool availability, dialog detection and the
        known mask/tracker capability table (scriptable, settings-only, recipe, unverified)."""

        return fusion_probe_capabilities()

    @server.tool()
    def fusion_new_comp_tool(start_frame: int = 0, end_frame: int = 100) -> dict:
        """Create a new composition with a frame range and make it active."""

        return fusion_new_comp(start_frame, end_frame)

    @server.tool()
    def fusion_open_comp_tool(path: str) -> dict:
        """Open an existing .comp file and report Loaders pointing to missing media."""

        return fusion_open_comp(path)

    @server.tool()
    def fusion_add_loader_tool(
        path: str, name: str | None = None, x: float | None = None, y: float | None = None
    ) -> dict:
        """Add a Loader for an existing image/movie file and report its clip metadata."""

        return fusion_add_loader(path, name=name, x=x, y=y)

    @server.tool()
    def fusion_get_tool_settings_tool(node_name: str, include_animation: bool = True) -> dict:
        """Return a node's full settings table (as SaveSettings / .setting files), incl. its
        modifiers when include_animation is true. Table keys are strings for JSON."""

        return fusion_get_tool_settings(node_name, include_animation)

    @server.tool()
    def fusion_apply_tool_settings_tool(
        node_name: str, settings: dict, replace: bool = False, dry_run: bool = False
    ) -> dict:
        """Apply a settings table to an existing node with LoadSettings. Updates existing
        modifiers only; replace=true is needed to change animated or linked inputs."""

        return fusion_apply_tool_settings(node_name, settings, replace=replace, dry_run=dry_run)

    @server.tool()
    def fusion_paste_settings_tool(settings: dict, dry_run: bool = False) -> dict:
        """Create new nodes and modifiers from a settings table (comp.Paste). The route for
        tracker path import and Magic Mask strokes. Never modifies existing nodes."""

        return fusion_paste_settings(settings, dry_run=dry_run)

    @server.tool()
    def fusion_connect_mask_tool(
        mask_node: str,
        target_node: str,
        target_input: str = "EffectMask",
        paint_mode: str | None = None,
        replace: bool = False,
    ) -> dict:
        """Connect a mask node's Mask output to a Mask input (EffectMask, GarbageMatte,
        or another mask's EffectMask for chains). For chains, paint_mode is set on the
        target mask: target "Subtract" gives mask_node minus target."""

        return fusion_connect_mask(mask_node, target_node, target_input, paint_mode=paint_mode, replace=replace)

    @server.tool()
    def fusion_link_input_tool(
        target_node: str,
        target_input: str,
        source_node: str,
        source_output: str,
        replace: bool = False,
        allow_risky: bool = False,
    ) -> dict:
        """Drive a Point/Number input from another node's Point/Number output, e.g.
        Transform.Center from Tracker1.SteadyPosition. Refuses tracked Trackers that
        still have an IntelliTrack slot (froze Fusion 21.2) unless allow_risky=true."""

        return fusion_link_input(
            target_node, target_input, source_node, source_output, replace=replace, allow_risky=allow_risky
        )

    @server.tool()
    def fusion_list_buttons_tool(node_name: str) -> dict:
        """List a node's buttons and which ones the allow-list lets fusion_press_button press."""

        return fusion_list_buttons(node_name)

    @server.tool()
    def fusion_press_button_tool(
        node_name: str,
        button_id: str,
        at_time: float | None = None,
        confirm: bool = False,
        wait: bool = False,
        timeout_s: float = 120.0,
        allow_risky: bool = False,
    ) -> dict:
        """Press an allow-listed button (TrackForward, AddPointTracker, ...). Tracking and
        destructive buttons need confirm=true; tracking returns a job_id to poll."""

        return fusion_press_button(
            node_name,
            button_id,
            at_time=at_time,
            confirm=confirm,
            wait=wait,
            timeout_s=timeout_s,
            allow_risky=allow_risky,
        )

    @server.tool()
    def fusion_get_job_status_tool(job_id: str, wait: bool = False, timeout_s: float = 120.0) -> dict:
        """Poll a tracking job; wait=true blocks until it ends or timeout_s passes."""

        return fusion_get_job_status(job_id, wait=wait, timeout_s=timeout_s)

    @server.tool()
    def fusion_cancel_job_tool(job_id: str) -> dict:
        """Stop a running tracking job (StopTracking, then AbortRender if needed)."""

        return fusion_cancel_job(job_id)

    @server.tool()
    def fusion_render_preview_frame_tool(
        node_name: str,
        frame: float | None = None,
        output_name: str | None = None,
        include_image: bool = False,
    ):
        """Render one frame of a node (Image or Mask output) to PNG and return channel stats.
        include_image=true also returns the picture."""

        result = fusion_render_preview_frame(node_name, frame=frame, output_name=output_name)
        if include_image and result.get("success"):
            from mcp.server.fastmcp import Image

            return [result, Image(path=result["path"])]
        return result

    # --- v0.2 Phase 2 masks --------------------------------------------------------
    # Point coordinates: space="shape" is Fusion's own (X a fraction of width, Y of
    # height, relative to the mask Center and scaled by Size; handles are offsets from
    # their point). space="image" is 0..1 from the bottom-left, like Center.

    @server.tool()
    def fusion_create_mask_tool(
        mask_type: str,
        name: str | None = None,
        points: list | None = None,
        closed: bool = True,
        frame: float | None = None,
        space: str = "shape",
        center: list[float] | None = None,
        width: float | None = None,
        height: float | None = None,
        angle: float | None = None,
        size: float | None = None,
        soft_edge: float | None = None,
        border_width: float | None = None,
        invert: bool | None = None,
        level: float | None = None,
        solid: bool | None = None,
        paint_mode: str | None = None,
        attach_to: str | None = None,
        attach_input: str = "EffectMask",
        combine_with: str | None = None,
        image_source: str | None = None,
        replace: bool = False,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a mask (polygon, bspline, ellipse, rectangle, triangle, multipoly, bitmap,
        wand, ranges) with its shape and properties, optionally attached to attach_to's
        EffectMask, in one undo step. points: [{x, y, lx, ly, rx, ry}] (polygon handles
        optional; bspline x/y only; triangle = 3 image-space corners). With frame the shape
        is keyed, otherwise static. combine_with: existing mask fed into this mask's
        EffectMask; this mask is applied onto it by paint_mode (Subtract = combine_with minus this mask). Ellipse Height is
        width-relative; Rectangle Height is height-relative. Rolls back on failure."""

        return fusion_create_mask(
            mask_type, name=name, points=points, closed=closed, frame=frame, space=space,
            center=center, width=width, height=height, angle=angle, size=size, soft_edge=soft_edge,
            border_width=border_width, invert=invert, level=level, solid=solid, paint_mode=paint_mode,
            attach_to=attach_to, attach_input=attach_input, combine_with=combine_with,
            image_source=image_source, replace=replace, x=x, y=y,
        )

    @server.tool()
    def fusion_get_mask_shape_tool(
        node_name: str,
        frame: float | None = None,
        shape_index: int | None = None,
        space: str = "shape",
        include_keys: bool = False,
    ) -> dict:
        """Read a mask's points at a frame (static, key, or interpolated) plus its key frames.
        B-spline values between keys are a linear estimate (Fusion hides them from scripts).
        Ellipse/Rectangle/Triangle return their parameters instead."""

        return fusion_get_mask_shape(node_name, frame=frame, shape_index=shape_index, space=space, include_keys=include_keys)

    @server.tool()
    def fusion_set_mask_shape_tool(
        node_name: str,
        points: list,
        closed: bool = True,
        frame: float | None = None,
        replace: bool = False,
        shape_index: int | None = None,
        space: str = "shape",
    ) -> dict:
        """Set a polygon/bspline/MultiPoly shape: static without frame, keyed with frame.
        Overwriting a shape or key, or making an animated shape static, needs replace=true.
        A key must have the same point count as the other keys (POINT_COUNT_MISMATCH)."""

        return fusion_set_mask_shape(
            node_name, points, closed=closed, frame=frame, replace=replace, shape_index=shape_index, space=space
        )

    @server.tool()
    def fusion_animate_mask_tool(
        node_name: str,
        keys: list[dict],
        closed: bool = True,
        replace: bool = False,
        clear_existing: bool = False,
        shape_index: int | None = None,
        space: str = "shape",
    ) -> dict:
        """Key a shape at several frames in one undo step: keys=[{frame, points}]. Every key
        needs the same point count. replace=true overwrites existing keys/static shape;
        clear_existing=true (with replace) drops all existing keys first."""

        return fusion_animate_mask(
            node_name, keys, closed=closed, replace=replace, clear_existing=clear_existing,
            shape_index=shape_index, space=space,
        )

    @server.tool()
    def fusion_edit_mask_points_tool(
        node_name: str,
        ops: list[dict],
        frame: float | None = None,
        shape_index: int | None = None,
        space: str = "shape",
    ) -> dict:
        """Edit points with ops applied in order, 0-based index: {op: move, index, x, y | dx, dy},
        {op: insert, index, x, y, lx..}, {op: delete, index}, {op: set_handles, index, lx, ly, rx, ry}.
        Animated shapes need frame; insert/delete then apply to every key."""

        return fusion_edit_mask_points(node_name, ops, frame=frame, shape_index=shape_index, space=space)

    @server.tool()
    def fusion_set_mask_properties_tool(node_name: str, properties: dict, shape_index: int | None = None) -> dict:
        """Set mask properties in one undo step: soft_edge, border_width, invert, level, solid,
        paint_mode, motion_blur, quality, shutter_angle, output_size, use_frame_format,
        mask_width, mask_height, center, width, height, angle, size, corner_radius, filter,
        channel (bitmap) or exact input ids. Refuses animated/linked inputs."""

        return fusion_set_mask_properties(node_name, properties, shape_index=shape_index)

    @server.tool()
    def fusion_attach_mask_to_track_tool(
        mask_node: str,
        tracker_node: str,
        tracker_output: str = "UnsteadyPosition",
        keep_offset: bool = True,
        follow_angle: bool = False,
        follow_size: bool = False,
        replace: bool = False,
        allow_risky: bool = False,
    ) -> dict:
        """Make a mask follow a track. Tracker: Center driven by UnsteadyPosition (keeps the
        mask's offset via an expression), optional angle/size. Planar Tracker: inserts a
        PlanarTransform after the mask driven by the tracker's Track. Refuses scripted-tracked
        Trackers with an IntelliTrack slot (froze Fusion 21.2) unless allow_risky=true."""

        return fusion_attach_mask_to_track(
            mask_node, tracker_node, tracker_output=tracker_output, keep_offset=keep_offset,
            follow_angle=follow_angle, follow_size=follow_size, replace=replace, allow_risky=allow_risky,
        )

    @server.tool()
    def fusion_multipoly_add_shape_tool(
        node_name: str,
        points: list,
        closed: bool = True,
        frame: float | None = None,
        paint_mode: str | None = None,
        space: str = "shape",
    ) -> dict:
        """Add a sub-shape to a MultiPoly mask (reuses the first one while empty); paint_mode
        combines it with the shapes before it. Returns its shape_index."""

        return fusion_multipoly_add_shape(node_name, points, closed=closed, frame=frame, paint_mode=paint_mode, space=space)

    @server.tool()
    def fusion_mask_from_matte_sequence_tool(
        path: str | None = None,
        source_node: str | None = None,
        channel: str = "Alpha",
        name: str | None = None,
        invert: bool = False,
        attach_to: str | None = None,
        attach_input: str = "EffectMask",
        replace: bool = False,
    ) -> dict:
        """BitmapMask from a matte: path (first frame of a sequence, or a movie; adds a Loader)
        or source_node (an image node). channel: Alpha, Luminance, Red, ... Route for
        external segmentation mattes."""

        return fusion_mask_from_matte_sequence(
            path=path, source_node=source_node, channel=channel, name=name, invert=invert,
            attach_to=attach_to, attach_input=attach_input, replace=replace,
        )

    return server


def main() -> None:
    configure_logging()
    build_server().run()


if __name__ == "__main__":
    main()
