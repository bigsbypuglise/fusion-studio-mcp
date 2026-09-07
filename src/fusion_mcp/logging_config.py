"""Logging setup for Fusion MCP.

The server runs over stdio, so stdout is reserved for MCP traffic. Log output goes to a file in a
user-writable directory, and falls back to stderr if that directory cannot be created. This matters
because MCP clients such as Claude Desktop launch servers from a working directory the user cannot
write to; a relative default would crash the server before the MCP handshake.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

APP_DIR_NAME = "fusion-studio-mcp"
LOG_FILE_NAME = "fusion_mcp.log"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def default_log_dir(platform: str | None = None, environ: dict[str, str] | None = None) -> Path:
    """Return a per-user, absolute log directory for the current platform."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = Path(environ.get("HOME") or environ.get("USERPROFILE") or Path.home())

    if platform.startswith("win"):
        base = environ.get("LOCALAPPDATA")
        root = Path(base) if base else home / "AppData" / "Local"
        return root / APP_DIR_NAME / "logs"
    if platform == "darwin":
        return home / "Library" / "Logs" / APP_DIR_NAME
    state_home = environ.get("XDG_STATE_HOME")
    root = Path(state_home) if state_home else home / ".local" / "state"
    return root / APP_DIR_NAME / "logs"


def resolve_log_dir(environ: dict[str, str] | None = None) -> Path:
    """Return the configured log directory, honoring ``FUSION_MCP_LOG_DIR`` when set.

    A relative override is resolved against the current working directory so that the behavior is
    explicit rather than depending on where the client happened to launch the process.
    """
    environ = os.environ if environ is None else environ
    override = environ.get("FUSION_MCP_LOG_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return default_log_dir(environ=environ)


def build_log_handler(log_dir: Path) -> tuple[logging.Handler, Path | None]:
    """Return a file handler for ``log_dir`` or a stderr handler if the directory is unusable."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / LOG_FILE_NAME
        return logging.FileHandler(log_path, encoding="utf-8"), log_path
    except OSError:
        return logging.StreamHandler(sys.stderr), None


def configure_logging(environ: dict[str, str] | None = None) -> Path | None:
    """Configure root logging and return the active log file path, or ``None`` for stderr."""
    log_dir = resolve_log_dir(environ)
    handler, log_path = build_log_handler(log_dir)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    if log_path is None:
        logging.getLogger(__name__).warning(
            "Could not create log directory %s; logging to stderr instead. "
            "Set FUSION_MCP_LOG_DIR to a writable absolute path to change this.",
            log_dir,
        )
    return log_path
