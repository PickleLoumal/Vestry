from __future__ import annotations

import asyncio

import pytest

from vestry.presentation import app as app_module
from vestry.presentation.dependencies import providers


class _IdleFinancialMissionService:
    async def get_mission_by_origin_session(self, **_kwargs):
        return None


class _IdleLedgerMissionInvalidationProjector:
    def __init__(self, **_kwargs) -> None:
        return None

    async def run_once(self) -> int:
        return 0


class _ReadyAutomationUpdateBus:
    def online_user_ids(self):
        return ()

    async def verify_transport(self) -> None:
        return None


class _ReadyAnalysisWorkspaceService:
    def __init__(self) -> None:
        self.initialized_with: list[object] = []

    async def initialize(self, native_sandbox: object) -> None:
        self.initialized_with.append(native_sandbox)


class _BlockingRecoverySessionManager:
    def set_background_availability(self, _online_users):
        pass

    def __init__(self) -> None:
        self.recovery_started = asyncio.Event()
        self.release_recovery = asyncio.Event()

    def start_eviction_loop(self) -> None:
        return None

    def set_event_listener(self, _listener) -> None:
        return None

    def set_automation_heartbeat(self, _heartbeat) -> None:
        return None

    async def recover_durable_intents(self) -> int:
        self.recovery_started.set()
        await self.release_recovery.wait()
        return 1

    async def shutdown(self) -> None:
        self.release_recovery.set()


@pytest.mark.asyncio
async def test_full_app_startup_initializes_the_cached_analysis_service_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native_sandbox = object()
    initialized_with: list[object] = []
    provider_prewarm_started = False

    class _AnalysisService:
        async def initialize(self, resolved: object) -> None:
            initialized_with.append(resolved)
            raise RuntimeError("sandbox initialization failed")

    async def provider_prewarm() -> None:
        nonlocal provider_prewarm_started
        provider_prewarm_started = True

    analysis_service = _AnalysisService()
    monkeypatch.setattr(
        "vestry.analysis_runtime.sandbox.resolve_native_analysis_sandbox",
        lambda: native_sandbox,
    )
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        lambda: analysis_service,
    )
    monkeypatch.setattr(
        providers,
        "get_turn_coordinator",
        lambda: type("TurnCoordinatorProbe", (), {})(),
    )
    monkeypatch.setattr(
        app_module,
        "_prewarm_provider_transports",
        provider_prewarm,
    )

    application = app_module.create_app()
    startup = application.router.on_startup[-1]
    with pytest.raises(RuntimeError, match="sandbox initialization failed"):
        await startup()

    assert initialized_with == [native_sandbox]
    assert provider_prewarm_started is False
    assert application.state.startup_complete is False


@pytest.mark.asyncio
async def test_desktop_startup_never_announces_ready_without_ledger_and_chat_runtime(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    native_sandbox = object()
    analysis_service = _ReadyAnalysisWorkspaceService()

    async def initialize_ledger() -> object:
        return object()

    async def ledger_unavailable() -> bool:
        return False

    async def runtime_ready() -> None:
        return None

    async def provider_prewarm() -> None:
        return None

    monkeypatch.setattr(app_module, "initialize_ledger_engine", initialize_ledger)
    monkeypatch.setattr(app_module, "health_check_ledger_db", ledger_unavailable)
    monkeypatch.setattr(app_module, "_prewarm_provider_transports", provider_prewarm)
    monkeypatch.setattr(providers, "initialize_runtime_store", runtime_ready)
    monkeypatch.setattr(
        "vestry.analysis_runtime.sandbox.resolve_native_analysis_sandbox",
        lambda: native_sandbox,
    )
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        lambda: analysis_service,
    )
    monkeypatch.setattr(providers, "get_session_manager", lambda: None)
    monkeypatch.setenv("VESTRY_DESKTOP_API_PORT", "8642")

    application = app_module.create_app()
    startup = application.router.on_startup[-1]

    with pytest.raises(RuntimeError, match="Ledger database is unavailable"):
        await startup()

    assert application.state.startup_complete is False
    assert analysis_service.initialized_with == [native_sandbox]
    assert "VESTRY_DESKTOP_READY" not in capsys.readouterr().out


@pytest.mark.asyncio
async def test_desktop_ready_does_not_wait_for_durable_chat_recovery(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session_manager = _BlockingRecoverySessionManager()
    native_sandbox = object()
    analysis_service = _ReadyAnalysisWorkspaceService()

    async def ready() -> None:
        return None

    async def ledger_ready() -> bool:
        return True

    monkeypatch.setattr(app_module.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(app_module.settings, "recurring_auto_post_enabled", False)
    monkeypatch.setenv("VESTRY_DESKTOP_API_PORT", "8642")
    monkeypatch.setenv("VESTRY_DESKTOP_STARTED_AT_MONOTONIC", "10.0")
    monkeypatch.setattr(app_module.time, "monotonic", lambda: 12.5)
    monkeypatch.setattr(app_module, "initialize_ledger_engine", ready)
    monkeypatch.setattr(app_module, "health_check_ledger_db", ledger_ready)
    monkeypatch.setattr(app_module, "_prewarm_provider_transports", ready)
    monkeypatch.setattr(
        app_module,
        "_start_feedback_notification_worker",
        lambda _app: ready(),
    )
    monkeypatch.setattr(providers, "initialize_runtime_store", ready)
    monkeypatch.setattr(
        "vestry.analysis_runtime.sandbox.resolve_native_analysis_sandbox",
        lambda: native_sandbox,
    )
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        lambda: analysis_service,
    )
    monkeypatch.setattr(
        providers,
        "get_automation_update_bus",
        lambda: _ReadyAutomationUpdateBus(),
    )
    monkeypatch.setattr(providers, "get_session_manager", lambda: session_manager)
    monkeypatch.setattr(providers, "get_automation_service", lambda: None)
    monkeypatch.setattr(
        providers,
        "get_financial_mission_service",
        _IdleFinancialMissionService,
    )
    monkeypatch.setattr(
        "vestry.mission.ledger_invalidation_projector."
        "LedgerMissionInvalidationProjector",
        _IdleLedgerMissionInvalidationProjector,
    )
    monkeypatch.setattr(
        providers,
        "get_turn_coordinator",
        lambda: type("TurnCoordinatorProbe", (), {})(),
    )

    application = app_module.create_app()
    startup = application.router.on_startup[-1]
    startup_task = asyncio.create_task(startup())
    try:
        await asyncio.wait_for(asyncio.shield(startup_task), timeout=0.1)
        await asyncio.wait_for(session_manager.recovery_started.wait(), timeout=0.1)

        assert application.state.startup_complete is True
        assert analysis_service.initialized_with == [native_sandbox]
        assert session_manager.release_recovery.is_set() is False
        startup_output = capsys.readouterr().out
        assert "VESTRY_DESKTOP_STAGE stage=app_ready elapsed_ms=2500" in startup_output
        assert "VESTRY_DESKTOP_READY port=8642" in startup_output
    finally:
        session_manager.release_recovery.set()
        if not startup_task.done():
            await startup_task
        recovery_task = getattr(application.state, "durable_recovery_task", None)
        if recovery_task is not None:
            await recovery_task
        await application.router.on_shutdown[-1]()
