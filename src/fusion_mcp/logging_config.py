"""Logging setup for Fusion MCP."""

from __future__ import annotations

import logging
import os
from pathlib import Path


def configure_logging() -> None:
    log_dir = Path(os.environ.get("FUSION_MCP_LOG_DIR", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=log_dir / "fusion_mcp.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

