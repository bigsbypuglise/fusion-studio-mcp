"""Logging setup for Fusion MCP."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def _candidate_log_dirs() -> list[Path]:
    """Writable log directories, most preferred first.

    The default must be absolute. MCP clients launch the server with an
    arbitrary working directory - Claude Desktop uses `/` - so a relative
    default resolves to `/logs` and fails on a read-only file system.
    """

    candidates: list[Path] = []
    override = os.environ.get("FUSION_MCP_LOG_DIR")
    if override:
        candidates.append(Path(override).expanduser())
    # Repo root, so a source checkout keeps logging to ./logs as before.
    candidates.append(Path(__file__).resolve().parents[2] / "logs")
    candidates.append(Path.home() / "Library" / "Logs" / "fusion-studio-mcp")
    return candidates


def configure_logging() -> None:
    """Configure file logging, degrading to stderr rather than failing.

    Logging must never take the server down, and must never write to stdout,
    which carries the MCP stdio protocol.
    """

    for log_dir in _candidate_log_dirs():
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            logging.basicConfig(
                filename=str(log_dir / "fusion_mcp.log"),
                level=logging.INFO,
                format=_LOG_FORMAT,
            )
        except OSError:
            continue
        return

    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format=_LOG_FORMAT)
    logging.getLogger(__name__).warning("No writable log directory; logging to stderr.")
