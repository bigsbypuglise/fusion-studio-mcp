#!/usr/bin/env python3
"""Run the read-only Fusion inspection tool functions and print JSON."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from fusion_mcp.tools.inspection import (  # noqa: E402
    fusion_get_selected_nodes,
    fusion_get_status,
    fusion_list_nodes,
    fusion_summarize_comp,
)


def main() -> int:
    results = {
        "status": fusion_get_status(),
        "nodes": fusion_list_nodes(),
        "selected_nodes": fusion_get_selected_nodes(),
        "summary": fusion_summarize_comp(),
    }
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0 if all(item.get("success") for item in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
