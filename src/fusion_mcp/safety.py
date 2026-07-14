"""Shared safety scaffolding for future write operations."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator


@contextmanager
def composition_edit_scope(comp: Any, label: str, *, dry_run: bool = False) -> Iterator[dict[str, Any]]:
    """Prepare a consistent wrapper for future write operations.

    This is intentionally conservative. It does not call Lock/StartUndo during
    dry runs, and write tools are not implemented until connection tests pass.
    """

    state = {"label": label, "dry_run": dry_run, "locked": False, "undo_started": False}
    if dry_run:
        yield state
        return

    comp.Lock()
    state["locked"] = True
    comp.StartUndo(label)
    state["undo_started"] = True
    try:
        yield state
    finally:
        comp.EndUndo(True)
        comp.Unlock()

