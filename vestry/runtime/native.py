"""Relocatable native dependencies shared by desktop runtime consumers."""

from pathlib import Path


def bundled_node_bin() -> Path | None:
    # Resources/backend/vestry/runtime/native.py -> Resources/node/bin.
    directory = Path(__file__).resolve().parents[3] / "node" / "bin"
    return directory if (directory / "node").is_file() else None
