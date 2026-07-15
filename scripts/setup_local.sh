#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv}"

cd "$ROOT_DIR"

"$PYTHON_BIN" -m venv "$VENV_DIR"
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -e '.[dev]'

cat <<EOF
FusionMCP local setup complete.

Virtual environment:
  $VENV_DIR

For live Fusion commands, use:
  export PYTHONPATH="/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src"

Quick smoke checks:
  $VENV_DIR/bin/python -m pytest -q
  $VENV_DIR/bin/python -m ruff check src tests scripts
EOF
