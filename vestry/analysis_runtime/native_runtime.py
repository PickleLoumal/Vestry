"""Locate bundled command dependencies for the general analysis executor."""

import os
import sys
from pathlib import Path


def native_root() -> Path | None:
    configured = os.environ.get("VESTRY_PDF_RUNTIME")
    if configured:
        return Path(configured).resolve()
    # Relocatable desktop Python: Resources/python/bin/python3.
    candidate = Path(sys.executable).resolve().parents[2] / "pdf"
    return candidate if candidate.is_dir() else None


def native_environment() -> dict[str, str]:
    root = native_root()
    if root is None:
        return {}
    return {
        "FONTCONFIG_FILE": str(root / "fonts.conf"),
    }
