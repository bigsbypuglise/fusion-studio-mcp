#!/usr/bin/env python3
"""Probe standalone Fusion Studio and print a structured JSON result."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from fusion_mcp.fusion_connection import inspect_current_composition  # noqa: E402


def main() -> int:
    result = inspect_current_composition()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())

