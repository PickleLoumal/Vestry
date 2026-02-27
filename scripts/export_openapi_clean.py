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


def main() -> int:
    # Keep logs minimal during import; stdout is reserved for JSON output.
    os.environ.setdefault("LOG_LEVEL", "ERROR")
    os.environ.setdefault("LOG_FORMAT", "json")

    capture = io.StringIO()
    with contextlib.redirect_stdout(capture):
        from vestry.presentation.app import app

    schema = app.openapi()
    json.dump(schema, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

