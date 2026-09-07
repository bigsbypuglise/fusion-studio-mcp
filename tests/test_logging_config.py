import logging
from pathlib import Path

import pytest

from fusion_mcp.logging_config import (
    LOG_FILE_NAME,
    configure_logging,
    default_log_dir,
    resolve_log_dir,
)


@pytest.fixture(autouse=True)
def _reset_root_logging():
    yield
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def test_default_log_dir_is_absolute_and_per_user_on_each_platform():
    env = {"HOME": "/home/anj", "LOCALAPPDATA": r"C:\Users\anj\AppData\Local"}

    win = default_log_dir(platform="win32", environ=env)
    mac = default_log_dir(platform="darwin", environ=env)
    linux = default_log_dir(platform="linux", environ=env)

    assert win == Path(r"C:\Users\anj\AppData\Local") / "fusion-studio-mcp" / "logs"
    assert mac == Path("/home/anj") / "Library" / "Logs" / "fusion-studio-mcp"
    assert linux == Path("/home/anj") / ".local" / "state" / "fusion-studio-mcp" / "logs"
    # Never a bare relative "logs" folder, whatever the host platform's Path flavor.
    for path in (win, mac, linux):
        assert path.parts[0] != "logs"


def test_default_log_dir_honors_xdg_state_home_on_linux():
    env = {"HOME": "/home/anj", "XDG_STATE_HOME": "/var/state/anj"}
    assert default_log_dir(platform="linux", environ=env) == Path(
        "/var/state/anj/fusion-studio-mcp/logs"
    )


def test_resolve_log_dir_uses_env_override(tmp_path):
    override = tmp_path / "custom-logs"
    resolved = resolve_log_dir({"FUSION_MCP_LOG_DIR": str(override)})
    assert resolved == override.resolve()


def test_resolve_log_dir_ignores_blank_override(monkeypatch):
    monkeypatch.delenv("FUSION_MCP_LOG_DIR", raising=False)
    assert resolve_log_dir({"FUSION_MCP_LOG_DIR": "   "}) == default_log_dir(environ={})


def test_configure_logging_writes_to_file_in_override_dir(tmp_path):
    log_dir = tmp_path / "nested" / "logs"

    log_path = configure_logging({"FUSION_MCP_LOG_DIR": str(log_dir)})
    logging.getLogger("fusion_mcp.test").info("hello from test")
    logging.shutdown()

    assert log_path == log_dir.resolve() / LOG_FILE_NAME
    assert log_path.exists()
    assert "hello from test" in log_path.read_text(encoding="utf-8")


def test_configure_logging_falls_back_to_stderr_when_dir_is_unwritable(tmp_path, capsys):
    # A regular file where a directory is required makes mkdir fail on every platform.
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    unwritable_dir = blocker / "logs"

    log_path = configure_logging({"FUSION_MCP_LOG_DIR": str(unwritable_dir)})
    logging.getLogger("fusion_mcp.test").info("still alive")
    for handler in logging.getLogger().handlers:
        handler.flush()

    captured = capsys.readouterr()
    assert log_path is None
    assert "Could not create log directory" in captured.err
    assert "still alive" in captured.err
    assert captured.out == ""
