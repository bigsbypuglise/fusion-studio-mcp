"""Shared safety scaffolding for Fusion write operations."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator


@contextmanager
def composition_edit_scope(comp: Any, label: str, *, dry_run: bool = False) -> Iterator[dict[str, Any]]:
    """Wrap a composition edit in Fusion lock/undo calls.

    The ``finally`` block is intentionally defensive: failed write operations
    must still close any undo group they opened and unlock the composition.
    """

    state = {
        "label": label,
        "dry_run": dry_run,
        "locked": False,
        "undo_started": False,
        "cleanup_errors": [],
    }
    if dry_run:
        yield state
        return

    try:
        comp.Lock()
        state["locked"] = True
        comp.StartUndo(label)
        state["undo_started"] = True
        yield state
    finally:
        if state["undo_started"]:
            try:
                comp.EndUndo(True)
            except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
                state["cleanup_errors"].append(f"EndUndo failed: {type(exc).__name__}: {exc}")
        if state["locked"]:
            try:
                comp.Unlock()
            except Exception as exc:  # noqa: BLE001 - Fusion bridge can raise opaque errors
                state["cleanup_errors"].append(f"Unlock failed: {type(exc).__name__}: {exc}")
