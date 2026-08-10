from __future__ import annotations

import pytest

from vestry.presentation import app as app_module
from vestry.presentation.dependencies import providers


@pytest.mark.asyncio
async def test_desktop_startup_never_announces_ready_without_ledger_and_chat_runtime(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def initialize_ledger() -> object:
        return object()

    async def ledger_unavailable() -> bool:
        return False

    async def rag_ready() -> None:
        return None

    async def provider_prewarm() -> None:
        return None

    monkeypatch.setattr(app_module, "initialize_ledger_engine", initialize_ledger)
    monkeypatch.setattr(app_module, "health_check_ledger_db", ledger_unavailable)
    monkeypatch.setattr(app_module, "_prewarm_provider_transports", provider_prewarm)
    monkeypatch.setattr(providers, "initialize_required_rag_services", rag_ready)
    monkeypatch.setattr(providers, "get_session_manager", lambda: None)
    monkeypatch.setenv("VESTRY_DESKTOP_API_PORT", "8642")

    application = app_module.create_app()
    startup = application.router.on_startup[-1]

    with pytest.raises(RuntimeError, match="Ledger database is unavailable"):
        await startup()

    assert application.state.startup_complete is False
    assert "VESTRY_DESKTOP_READY" not in capsys.readouterr().out
