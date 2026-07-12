from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_legacy_dream_job_runtime_is_removed() -> None:
    assert not (ROOT / "vestry/runtime/dream_jobs.py").exists()
    assert not (ROOT / "vestry/runtime/dream_loop.py").exists()


def test_current_user_memory_router_does_not_import_admin_router() -> None:
    source = (ROOT / "vestry/presentation/routers/memory.py").read_text()

    assert "vestry.presentation.routers.admin" not in source
