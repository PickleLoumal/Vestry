#!/usr/bin/env python3
"""
Export FastAPI OpenAPI schema as clean JSON (without startup/log noise).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from pathlib import Path


def _ensure_repo_root_on_sys_path() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    repo_root_str = str(repo_root)
    if repo_root_str not in sys.path:
        sys.path.insert(0, repo_root_str)


def main() -> int:
    # Keep logs minimal during import; stdout is reserved for JSON output.
    os.environ.setdefault("LOG_LEVEL", "ERROR")
    os.environ.setdefault("LOG_FORMAT", "json")
    _ensure_repo_root_on_sys_path()

    capture = io.StringIO()
    with contextlib.redirect_stdout(capture):
        from vestry.presentation.app import app

    schema = app.openapi()
    json.dump(schema, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

