"""Behavioral tests for Scout's persistent local memory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from vestry.agents.scout import memory as scout_memory


class _FakeChromaClient:
    def get_or_create_collection(self, **_kwargs: Any) -> object:
        return object()


def test_scout_memory_uses_desktop_data_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str] = {}

    def persistent_client(*, path: str) -> _FakeChromaClient:
        captured["path"] = path
        return _FakeChromaClient()

    expected = tmp_path / "scout-memory"
    monkeypatch.setenv("VESTRY_SCOUT_MEMORY_ROOT", str(expected))
    monkeypatch.setattr(scout_memory.chromadb, "PersistentClient", persistent_client)

    scout_memory.ScoutMemory()

    assert captured["path"] == str(expected)
