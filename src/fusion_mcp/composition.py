"""Composition-level read helpers."""

from __future__ import annotations

from typing import Any

from .fusion_connection import composition_summary


def get_comp_attributes(comp: Any) -> dict[str, Any]:
    return composition_summary(comp).get("attrs", {})

