"""Minimal MCP server entry point for Fusion Studio."""

from __future__ import annotations

from .logging_config import configure_logging
from .resolve_bridge import resolve_installed
from .tools import resolve as resolve_tools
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
from .tools.workflows import (
    fusion_setup_camera_track_scene,
    fusion_setup_roto,
    fusion_setup_screen_replace,
    fusion_setup_stabilize,
)
from .tools.camera_tracker import (
    fusion_camera_tracker_auto_track,
    fusion_camera_tracker_create,
    fusion_camera_tracker_export_scene,
    fusion_camera_tracker_get_solve_report,
    fusion_camera_tracker_solve,
    fusion_surface_tracker_create,
    fusion_surface_tracker_track,
)
from .tools.magic_mask import (
    fusion_magic_mask_create,
    fusion_magic_mask_set_finesse,
    fusion_magic_mask_status,
    fusion_magic_mask_track,
)
from .tools.trackers import (
    fusion_planar_tracker_create,
    fusion_planar_tracker_create_planar_transform,
    fusion_planar_tracker_get_track_data,
    fusion_planar_tracker_run,
    fusion_planar_tracker_set_mode,
    fusion_planar_tracker_set_region,
    fusion_planar_tracker_set_track_data,
    fusion_tracker_add_point,
    fusion_tracker_create,
    fusion_tracker_get_path,
    fusion_tracker_link_output,
    fusion_tracker_run,
    fusion_tracker_set_operation,
    fusion_tracker_set_path,
    fusion_tracker_stabilize_setup,
)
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

    # ------------------------------------------------------------------ Phase 3: tracking

    @server.tool()
    def fusion_tracker_create_tool(
        points: list,
        source_node: str | None = None,
        name: str | None = None,
        operation_mode: str = "none",
        adaptive_mode: str | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a Tracker with classic pattern points (never IntelliTrack, which froze 21.2
        from scripts). points: [{x, y, pattern_width?, pattern_height?, search_width?,
        search_height?, name?, pattern_frame?, path?}] in 0..1 image coordinates; path
        [{frame, x, y}] imports an existing track. adaptive_mode: none / every_frame /
        best_match (every_frame held perspective-warped texture to 0.44 px)."""

        return fusion_tracker_create(
            points, source_node=source_node, name=name, operation_mode=operation_mode,
            adaptive_mode=adaptive_mode, x=x, y=y,
        )

    @server.tool()
    def fusion_tracker_add_point_tool(
        node_name: str,
        x: float,
        y: float,
        pattern_width: float | None = None,
        pattern_height: float | None = None,
        search_width: float | None = None,
        search_height: float | None = None,
        name: str | None = None,
        pattern_frame: float | None = None,
    ) -> dict:
        """Add a pattern point to a Tracker at (x, y) in 0..1 image coordinates."""

        return fusion_tracker_add_point(
            node_name, x, y, pattern_width=pattern_width, pattern_height=pattern_height,
            search_width=search_width, search_height=search_height, name=name, pattern_frame=pattern_frame,
        )

    @server.tool()
    def fusion_tracker_run_tool(
        node_name: str,
        direction: str = "forward",
        start_frame: float | None = None,
        confirm: bool = False,
        wait: bool = True,
        timeout_s: float = 120.0,
        allow_risky: bool = False,
    ) -> dict:
        """Track a Tracker (forward / reverse / bidirectional) as a job; needs confirm=true
        because it replaces track data. Poll with fusion_get_job_status when wait=false."""

        return fusion_tracker_run(
            node_name, direction=direction, start_frame=start_frame, confirm=confirm, wait=wait,
            timeout_s=timeout_s, allow_risky=allow_risky,
        )

    @server.tool()
    def fusion_tracker_get_path_tool(
        node_name: str,
        point: int = 1,
        start_frame: float | None = None,
        end_frame: float | None = None,
        step: float = 1.0,
    ) -> dict:
        """Read a tracked point's path per frame (0..1 and pixels)."""

        return fusion_tracker_get_path(node_name, point=point, start_frame=start_frame, end_frame=end_frame, step=step)

    @server.tool()
    def fusion_tracker_set_path_tool(node_name: str, point: int, samples: list, replace: bool = False) -> dict:
        """Overwrite a tracked point's path with [{frame, x, y}] (needs replace=true). Only
        points that already have a path; otherwise use fusion_tracker_create with path."""

        return fusion_tracker_set_path(node_name, point, samples, replace=replace)

    @server.tool()
    def fusion_tracker_set_operation_tool(
        node_name: str,
        operation_mode: str,
        foreground_node: str | None = None,
        merge: str | None = None,
        corners: dict | None = None,
        mapping_type: str | None = None,
        position: bool | None = None,
        rotation: bool | None = None,
        scaling: bool | None = None,
        reference: str | None = None,
        reference_frame: float | None = None,
        replace: bool = False,
    ) -> dict:
        """Tracker operation: none / match_move / corner_positioning / perspective_positioning.
        merge: bg_only / fg_only / fg_over_bg / bg_over_fg. corners: {top_left: point, ...}.
        mapping_type: bilinear / perspective. reference: select_time / start / start_and_end /
        end / custom (or reference_frame)."""

        return fusion_tracker_set_operation(
            node_name, operation_mode, foreground_node=foreground_node, merge=merge, corners=corners,
            mapping_type=mapping_type, position=position, rotation=rotation, scaling=scaling,
            reference=reference, reference_frame=reference_frame, replace=replace,
        )

    @server.tool()
    def fusion_tracker_link_output_tool(
        tracker_node: str,
        target_node: str,
        target_input: str,
        output: str = "steady_position",
        point: int | None = None,
        replace: bool = False,
        allow_risky: bool = False,
    ) -> dict:
        """Drive a Point/Number input from a Tracker output (steady_position, unsteady_position,
        steady_angle, steady_size, steady_axis, or per point: position, perspective_position)."""

        return fusion_tracker_link_output(
            tracker_node, target_node, target_input, output=output, point=point, replace=replace, allow_risky=allow_risky,
        )

    @server.tool()
    def fusion_tracker_stabilize_setup_tool(
        node_name: str,
        position: bool = True,
        rotation: bool = False,
        scaling: bool = False,
        reference: str = "start",
        reference_frame: float | None = None,
    ) -> dict:
        """Turn a tracked Tracker into a stabiliser: its Output is the Input held still
        (Match Move, Merge BG only)."""

        return fusion_tracker_stabilize_setup(
            node_name, position=position, rotation=rotation, scaling=scaling, reference=reference,
            reference_frame=reference_frame,
        )

    @server.tool()
    def fusion_planar_tracker_create_tool(
        source_node: str | None = None,
        region: list | None = None,
        name: str | None = None,
        motion_type: str = "perspective",
        reference_frame: float | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a Planar Tracker (TrackerType Point) on source_node with an optional region
        polygon [{x, y}] in 0..1 image coordinates. The input must cover the whole frame and
        stay put (footage does; a moving Transform does not)."""

        return fusion_planar_tracker_create(
            source_node=source_node, region=region, name=name, motion_type=motion_type,
            reference_frame=reference_frame, x=x, y=y,
        )

    @server.tool()
    def fusion_planar_tracker_set_region_tool(
        node_name: str, points: list, frame: float | None = None, replace: bool = False
    ) -> dict:
        """Set a Planar Tracker's region polygon [{x, y}] (0..1 image coordinates) at the
        reference frame."""

        return fusion_planar_tracker_set_region(node_name, points, frame=frame, replace=replace)

    @server.tool()
    def fusion_planar_tracker_run_tool(
        node_name: str,
        direction: str = "to_end",
        start_frame: float | None = None,
        confirm: bool = False,
        wait: bool = True,
        timeout_s: float = 120.0,
        allow_risky: bool = False,
    ) -> dict:
        """Track a Planar Tracker (to_end / to_start / bidirectional / next / previous) as a
        job; needs a region, Track mode and confirm=true."""

        return fusion_planar_tracker_run(
            node_name, direction=direction, start_frame=start_frame, confirm=confirm, wait=wait,
            timeout_s=timeout_s, allow_risky=allow_risky,
        )

    @server.tool()
    def fusion_planar_tracker_set_mode_tool(
        node_name: str,
        mode: str,
        steady_frame: float | None = None,
        invert_steady: bool | None = None,
        corner_pin_image: str | None = None,
        corner_pin_corners: dict | None = None,
        corner_pin_mapping: str | None = None,
        replace: bool = False,
    ) -> dict:
        """Planar Tracker mode: track / steady (plane held still) / corner_pin (pin
        corner_pin_image; corners {top_left: [x, y], ...} at the reference frame)."""

        return fusion_planar_tracker_set_mode(
            node_name, mode, steady_frame=steady_frame, invert_steady=invert_steady,
            corner_pin_image=corner_pin_image, corner_pin_corners=corner_pin_corners,
            corner_pin_mapping=corner_pin_mapping, replace=replace,
        )

    @server.tool()
    def fusion_planar_tracker_create_planar_transform_tool(
        tracker_node: str,
        input_node: str | None = None,
        name: str | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Add a PlanarTransform that moves input_node with the tracked plane (shares the
        tracker's Track spline)."""

        return fusion_planar_tracker_create_planar_transform(tracker_node, input_node=input_node, name=name, x=x, y=y)

    @server.tool()
    def fusion_planar_tracker_get_track_data_tool(
        node_name: str, start_frame: float | None = None, end_frame: float | None = None
    ) -> dict:
        """Read a Planar Tracker's track as per-frame 3x3 homographies (normalised image
        coordinates; to_reference and from_reference)."""

        return fusion_planar_tracker_get_track_data(node_name, start_frame=start_frame, end_frame=end_frame)

    @server.tool()
    def fusion_planar_tracker_set_track_data_tool(
        node_name: str, frames: list, reference_frame: float | None = None, replace: bool = False
    ) -> dict:
        """Write a Planar Tracker's track from [{frame, to_reference | from_reference}] 3x3
        homographies; replace=true overwrites existing data."""

        return fusion_planar_tracker_set_track_data(node_name, frames, reference_frame=reference_frame, replace=replace)

    # ------------------------------------------------------------------ v0.4 Phase 4

    @server.tool()
    def fusion_magic_mask_create_tool(
        source_node: str | None = None,
        points: list | None = None,
        name: str | None = None,
        quality: str = "better",
        reference_frame: float | None = None,
        matte_finesse: dict | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a Magic Mask on source_node with stroke points [{x, y, positive}] (0..1,
        origin bottom-left) at reference_frame; quality faster|better; matte_finesse keys
        refine_range, blur, passes, erode_dilate, gamma, low, high, restore_fringe, invert,
        post_multiply. Then track it with fusion_magic_mask_track."""

        return fusion_magic_mask_create(
            source_node, points=points, name=name, quality=quality, reference_frame=reference_frame,
            matte_finesse=matte_finesse, x=x, y=y,
        )

    @server.tool()
    def fusion_magic_mask_track_tool(
        node_name: str,
        direction: str = "forward",
        start_frame: float | None = None,
        confirm: bool = False,
        wait: bool = True,
        timeout_s: float = 300.0,
    ) -> dict:
        """Track a Magic Mask as a job: forward | reverse | forward_then_reverse (from the
        reference frame) or one_frame_fwd | one_frame_back (from the current frame).
        Replaces the tracked matte, so confirm=true."""

        return fusion_magic_mask_track(
            node_name, direction=direction, start_frame=start_frame, confirm=confirm, wait=wait, timeout_s=timeout_s
        )

    @server.tool()
    def fusion_magic_mask_status_tool(node_name: str) -> dict:
        """Read a Magic Mask's quality, reference frame, strokes, matte finesse and the frame
        range tracked so far."""

        return fusion_magic_mask_status(node_name)

    @server.tool()
    def fusion_magic_mask_set_finesse_tool(node_name: str, matte_finesse: dict, replace: bool = False) -> dict:
        """Set Magic Mask matte-finesse values (blur, erode_dilate, gamma, low, high, ...);
        animated inputs need replace=true. No re-track is needed."""

        return fusion_magic_mask_set_finesse(node_name, matte_finesse, replace=replace)

    @server.tool()
    def fusion_camera_tracker_create_tool(
        source_node: str | None = None,
        name: str | None = None,
        focal_length_mm: float | None = None,
        film_gate: str | None = None,
        aperture_w_in: float | None = None,
        aperture_h_in: float | None = None,
        refine_focal_length: bool | None = None,
        mask_node: str | None = None,
        track_channel: str | None = None,
        detection_threshold: float | None = None,
        min_feature_separation: float | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a Camera Tracker on source_node with camera focal length (mm), film gate id,
        aperture (inches) and an optional mask_node on TrackMask. Next: _auto_track, _solve."""

        return fusion_camera_tracker_create(
            source_node, name=name, focal_length_mm=focal_length_mm, film_gate=film_gate,
            aperture_w_in=aperture_w_in, aperture_h_in=aperture_h_in, refine_focal_length=refine_focal_length,
            mask_node=mask_node, track_channel=track_channel, detection_threshold=detection_threshold,
            min_feature_separation=min_feature_separation, x=x, y=y,
        )

    @server.tool()
    def fusion_camera_tracker_auto_track_tool(
        node_name: str, confirm: bool = False, wait: bool = True, timeout_s: float = 600.0
    ) -> dict:
        """Run Camera Tracker Auto Track as a job (confirm=true); returns track counts."""

        return fusion_camera_tracker_auto_track(node_name, confirm=confirm, wait=wait, timeout_s=timeout_s)

    @server.tool()
    def fusion_camera_tracker_solve_tool(
        node_name: str, confirm: bool = False, wait: bool = True, timeout_s: float = 600.0, allow_risky: bool = False
    ) -> dict:
        """Solve the camera from the tracks as a job (confirm=true); refused with fewer than
        8 usable tracks. Returns average solve error (px), locators and focal length."""

        return fusion_camera_tracker_solve(node_name, confirm=confirm, wait=wait, timeout_s=timeout_s, allow_risky=allow_risky)

    @server.tool()
    def fusion_camera_tracker_get_solve_report_tool(node_name: str, sample_every: float | None = None) -> dict:
        """Report a Camera Tracker's tracks and solve (average solve error px, converged,
        locators, focal length, lens); sample_every adds the solved camera path."""

        return fusion_camera_tracker_get_solve_report(node_name, sample_every=sample_every)

    @server.tool()
    def fusion_camera_tracker_export_scene_tool(
        node_name: str, include: dict | None = None, new_export: bool = False
    ) -> dict:
        """Export the solved scene (Fusion's Export button): Camera3D, PointCloud3D, ground
        plane, LensDistort, Merge3D, Renderer3D. include keys camera, image_plane, point_cloud,
        ground_plane, renderer, lens_distort. A second export needs new_export=true."""

        return fusion_camera_tracker_export_scene(node_name, include=include, new_export=new_export)

    @server.tool()
    def fusion_surface_tracker_create_tool(
        source_node: str | None = None,
        boundary: list | None = None,
        name: str | None = None,
        overlay_node: str | None = None,
        quality: str | None = None,
        motion_range: float | None = None,
        mesh_rigidity: float | None = None,
        point_limit: float | None = None,
        x: float | None = None,
        y: float | None = None,
    ) -> dict:
        """Create a Surface Tracker with a boundary polygon [{x, y}] (0..1) and optional
        overlay. Track it next with fusion_surface_tracker_track."""

        return fusion_surface_tracker_create(
            source_node, boundary=boundary, name=name, overlay_node=overlay_node, quality=quality,
            motion_range=motion_range, mesh_rigidity=mesh_rigidity, point_limit=point_limit, x=x, y=y,
        )

    @server.tool()
    def fusion_surface_tracker_track_tool(
        node_name: str,
        direction: str = "forward",
        start_frame: float | None = None,
        confirm: bool = False,
        replace: bool = False,
        wait: bool = True,
        timeout_s: float = 600.0,
    ) -> dict:
        """Track a Surface Tracker over the render range: direction forward (from the start),
        reverse (from the end) or bidirectional (from start_frame). Views the tool, builds the
        mesh and switches to the Track stage first, then runs the track as a job (poll it with
        fusion_get_job_status when wait=false). Needs confirm=true; re-tracking a tool that
        already holds a track needs replace=true (old settings are backed up to a .setting).
        Warp the overlay with its WarpOperation / OverlaySource inputs (fusion_set_node_input)."""

        return fusion_surface_tracker_track(
            node_name, direction=direction, start_frame=start_frame, confirm=confirm,
            replace=replace, wait=wait, timeout_s=timeout_s,
        )

    @server.tool()
    def fusion_setup_roto_tool(
        source_node: str,
        method: str = "magic_mask",
        points: list | None = None,
        center: dict | list | None = None,
        width: float | None = None,
        height: float | None = None,
        soft_edge: float | None = None,
        track_point: dict | list | None = None,
        reference_frame: float | None = None,
        track: bool = True,
        confirm: bool = False,
        name_prefix: str | None = None,
        timeout_s: float = 600.0,
    ) -> dict:
        """Macro: cut a subject out of source_node (alpha = subject). method magic_mask uses
        stroke points [{x, y, positive}] and tracks the matte; polygon / bspline (points) or
        ellipse / rectangle (center, width, height) put a mask on a MatteControl, optionally
        following a Tracker on track_point {x, y}. Coordinates 0..1. Tracking needs confirm=true;
        track=false only builds. Returns nodes, output_node and every step."""

        return fusion_setup_roto(
            source_node, method=method, points=points, center=center, width=width, height=height,
            soft_edge=soft_edge, track_point=track_point, reference_frame=reference_frame, track=track,
            confirm=confirm, name_prefix=name_prefix, timeout_s=timeout_s,
        )

    @server.tool()
    def fusion_setup_screen_replace_tool(
        plate_node: str,
        corners: dict,
        replacement_node: str,
        region: list | None = None,
        reference_frame: float | None = None,
        motion_type: str = "perspective",
        track: bool = True,
        confirm: bool = False,
        name_prefix: str | None = None,
        timeout_s: float = 600.0,
    ) -> dict:
        """Macro: replace a screen in plate_node with replacement_node. corners {top_left,
        top_right, bottom_right, bottom_left: {x, y}} (0..1) at reference_frame. A Planar Tracker
        tracks the screen (or region) and corner-pins the replacement onto it; its output is the
        result. Needs confirm=true to track."""

        return fusion_setup_screen_replace(
            plate_node, corners, replacement_node, region=region, reference_frame=reference_frame,
            motion_type=motion_type, track=track, confirm=confirm, name_prefix=name_prefix, timeout_s=timeout_s,
        )

    @server.tool()
    def fusion_setup_stabilize_tool(
        source_node: str,
        method: str = "tracker",
        points: list | None = None,
        rotation: bool = False,
        scaling: bool = False,
        reference: str = "start",
        reference_frame: float | None = None,
        track: bool = True,
        confirm: bool = False,
        name_prefix: str | None = None,
        timeout_s: float = 600.0,
    ) -> dict:
        """Macro: stabilise source_node. method tracker tracks feature points [{x, y}] (2+ for
        rotation/scaling) and match-moves with Merge "BG only"; method planar tracks a region on
        a flat surface and holds it steady. reference start / end / frame. Needs confirm=true."""

        return fusion_setup_stabilize(
            source_node, method=method, points=points, rotation=rotation, scaling=scaling, reference=reference,
            reference_frame=reference_frame, track=track, confirm=confirm, name_prefix=name_prefix, timeout_s=timeout_s,
        )

    @server.tool()
    def fusion_setup_camera_track_scene_tool(
        source_node: str,
        focal_length_mm: float | None = None,
        film_gate: str | None = None,
        mask_node: str | None = None,
        export: list | None = None,
        confirm: bool = False,
        name_prefix: str | None = None,
        timeout_s: float = 900.0,
    ) -> dict:
        """Macro: camera-track source_node into a 3D scene: Camera Tracker, Auto Track, Solve
        (stops if too few tracks), Export (default camera, point_cloud, ground_plane, renderer).
        Returns the solve error in pixels and the exported nodes. Needs confirm=true."""

        return fusion_setup_camera_track_scene(
            source_node, focal_length_mm=focal_length_mm, film_gate=film_gate, mask_node=mask_node,
            export=export, confirm=confirm, name_prefix=name_prefix, timeout_s=timeout_s,
        )

    if resolve_installed():
        _register_resolve_tools(server)

    return server


def _register_resolve_tools(server) -> None:
    """resolve_* tools: registered when DaVinci Resolve is installed (or
    FUSION_MCP_ENABLE_RESOLVE=1); each reports RESOLVE_NOT_RUNNING when Resolve is closed."""

    @server.tool()
    def resolve_get_status_tool() -> dict:
        """Resolve's product, version, page, current project and timeline, and which comp the
        fusion_* tools target (Fusion Studio unless resolve_target_fusion_page_comp is set)."""

        return resolve_tools.resolve_get_status()

    @server.tool()
    def resolve_list_fusion_comps_tool(
        timeline_name: str | None = None, item_id: str | None = None, include_tools: bool = False
    ) -> dict:
        """List the timeline's video items (item_id, name, track, start/end) and their Fusion
        comps; include_tools=true adds node names per comp."""

        return resolve_tools.resolve_list_fusion_comps(timeline_name, item_id, include_tools)

    @server.tool()
    def resolve_load_fusion_comp_tool(item_id: str, comp_name: str, timeline_name: str | None = None) -> dict:
        """Make comp_name the item's active Fusion comp."""

        return resolve_tools.resolve_load_fusion_comp(item_id, comp_name, timeline_name)

    @server.tool()
    def resolve_import_fusion_comp_tool(
        path: str,
        item_id: str | None = None,
        comp_name: str | None = None,
        new_item: bool = False,
        replace: bool = False,
        media_out_from: str | None = None,
        timeline_name: str | None = None,
    ) -> dict:
        """Import a .comp file (e.g. saved from Fusion Studio) onto a Resolve timeline item.
        new_item=true inserts a Fusion Composition at the playhead. On item_id a new comp is
        added unless comp_name is given; replacing a comp with nodes needs replace=true and
        exports a backup first. media_out_from wires that node to a MediaOut so the timeline
        shows the comp."""

        return resolve_tools.resolve_import_fusion_comp(
            path, item_id=item_id, comp_name=comp_name, new_item=new_item, replace=replace,
            media_out_from=media_out_from, timeline_name=timeline_name,
        )

    @server.tool()
    def resolve_export_fusion_comp_tool(
        item_id: str, comp_name: str, path: str, allow_overwrite: bool = False, timeline_name: str | None = None
    ) -> dict:
        """Export one of an item's Fusion comps to a .comp file (open it in Fusion Studio)."""

        return resolve_tools.resolve_export_fusion_comp(item_id, comp_name, path, allow_overwrite, timeline_name)

    @server.tool()
    def resolve_target_fusion_page_comp_tool(
        item_id: str | None = None,
        comp_name: str | None = None,
        timeline_name: str | None = None,
        clear: bool = False,
        load: bool = True,
    ) -> dict:
        """Point every fusion_* tool at one comp on a Resolve timeline item (clear=true goes back
        to Fusion Studio). While set, fusion_new_comp and fusion_open_comp refuse."""

        return resolve_tools.resolve_target_fusion_page_comp(item_id, comp_name, timeline_name, clear, load)

    @server.tool()
    def resolve_insert_fusion_composition_tool(timeline_name: str | None = None) -> dict:
        """Insert an empty Fusion Composition item at the playhead."""

        return resolve_tools.resolve_insert_fusion_composition(timeline_name)

    @server.tool()
    def resolve_create_fusion_clip_tool(
        item_ids: list[str], confirm: bool = False, timeline_name: str | None = None
    ) -> dict:
        """Combine timeline items into one Fusion clip (confirm=true)."""

        return resolve_tools.resolve_create_fusion_clip(item_ids, confirm, timeline_name)

    @server.tool()
    def resolve_create_magic_mask_tool(
        item_id: str, mode: str = "forward", confirm: bool = False, timeline_name: str | None = None
    ) -> dict:
        """Run Color page Magic Mask analysis (forward | backward | bidirectional). Scripts cannot
        draw Magic Mask strokes: they must already exist on the item's Color page node."""

        return resolve_tools.resolve_create_magic_mask(item_id, mode, confirm, timeline_name)

    @server.tool()
    def resolve_regenerate_magic_mask_tool(item_id: str, confirm: bool = False, timeline_name: str | None = None) -> dict:
        """Re-run an existing Color page Magic Mask (strokes drawn in Resolve)."""

        return resolve_tools.resolve_regenerate_magic_mask(item_id, confirm, timeline_name)

    @server.tool()
    def resolve_stabilize_clip_tool(item_id: str, confirm: bool = False, timeline_name: str | None = None) -> dict:
        """Stabilise a media clip with Resolve's stabiliser at its current settings."""

        return resolve_tools.resolve_stabilize_clip(item_id, confirm, timeline_name)

    @server.tool()
    def resolve_smart_reframe_tool(
        item_id: str, confirm: bool = False, wait: bool = True, timeout_s: float = 120.0,
        timeline_name: str | None = None,
    ) -> dict:
        """Smart Reframe a clip on a timeline of another aspect ratio; the timeline must crop
        mismatched resolutions (scaleToCrop) for the frame to move."""

        return resolve_tools.resolve_smart_reframe(item_id, confirm, wait, timeout_s, timeline_name)

    @server.tool()
    def resolve_export_frame_tool(
        frame: int, path: str, item_id: str | None = None, max_dimension: int = 0,
        allow_overwrite: bool = False, timeline_name: str | None = None,
    ) -> dict:
        """Render one timeline (or item) frame to .png/.jpg and return channel stats, to check
        a Resolve edit by its pixels."""

        return resolve_tools.resolve_export_frame(frame, path, item_id, max_dimension, allow_overwrite, timeline_name)


def main() -> None:
    configure_logging()
    build_server().run()


if __name__ == "__main__":
    main()
