from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dream_jobs_does_not_import_presentation_schemas() -> None:
    source = (ROOT / "vestry/runtime/dream_jobs.py").read_text()

    assert "vestry.presentation.schemas.admin" not in source


def test_current_user_memory_router_does_not_import_admin_router() -> None:
    source = (ROOT / "vestry/presentation/routers/memory.py").read_text()

    assert "vestry.presentation.routers.admin" not in source
