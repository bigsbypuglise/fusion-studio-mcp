"""Node graph read helpers."""

from __future__ import annotations

from typing import Any

from .fusion_connection import list_nodes


def graph_snapshot(comp: Any) -> dict[str, Any]:
    return {
        "nodes": list_nodes(comp),
        "connections": [],
        "warnings": ["Connection extraction is not implemented until Fusion input/output APIs are verified."],
    }

