# Roadmap

## Phase 1: Connection Proof

- Connect to running standalone Fusion Studio.
- Detect active composition.
- Print composition metadata and node list.
- Handle closed Fusion, missing comp, missing module, and incompatible Python cleanly.

## Phase 2: Read-Only MCP Tools

- `fusion_get_status`
- `fusion_list_nodes`
- `fusion_get_node`
- `fusion_get_connections`
- `fusion_get_selected_nodes`
- `fusion_get_comp_attributes`

## Phase 3: Controlled Editing

- Node creation, rename, positioning, selection, and deletion.
- Parameter edits with validation.
- Node connections and disconnections.
- Shared safety wrapper with dry-run, undo group, locking, logging, and summaries.

## Phase 4: Composition, Media, Rendering

- Open, save, save-as, version compositions.
- Loader/Saver management.
- Render range and render execution.
- Image-sequence detection.

## Phase 5: Workflow Templates

- Basic CG integration.
- Multilayer EXR setup.
- Basic keying setup.
- Tracking setup starters.
- C4D render integration.

