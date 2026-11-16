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


class _ReadyAppUpdateBus:
    def set_event_relay_listener(self, _wake):
        pass

    def set_maintenance_listener(self, _wake):
        pass

    async def start(self):
        pass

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
    lifetime = application.router.lifespan_context(application)
    startup = lifetime.__aenter__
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
    lifetime = application.router.lifespan_context(application)
    startup = lifetime.__aenter__

    with pytest.raises(RuntimeError, match="Ledger database is unavailable"):
        await startup()

    assert application.state.startup_complete is False
    assert analysis_service.initialized_with == [native_sandbox]
    assert "VESTRY_DESKTOP_READY" not in capsys.readouterr().out


@pytest.mark.asyncio
@pytest.mark.parametrize("execution_pending", [False, True])
@pytest.mark.parametrize(
    "database_modes",
    [("local", "local"), ("cloud", "cloud"), ("local", "custom"), ("custom", "local")],
)
async def test_desktop_ready_does_not_wait_for_durable_chat_recovery(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    execution_pending: bool,
    database_modes: tuple[str, str],
) -> None:
    from unittest.mock import AsyncMock

    app_updates = _ReadyAppUpdateBus()
    app_updates.verify_transport = AsyncMock()
    session_manager = _BlockingRecoverySessionManager()
    execution_release = asyncio.Event()
    if not execution_pending:
        execution_release.set()

    async def prepare_execution():
        await execution_release.wait()

    monkeypatch.setattr(providers, "prepare_execution_runtime", prepare_execution)
    native_sandbox = object()
    analysis_service = _ReadyAnalysisWorkspaceService()

    async def ready() -> None:
        return None

    async def ledger_ready() -> bool:
        return True

    monkeypatch.setattr(app_module.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(app_module.settings, "runtime_db_mode", database_modes[0])
    monkeypatch.setattr(app_module.settings, "ledger_db_mode", database_modes[1])
    monkeypatch.setattr(
        app_module.settings, "ledger_db_cloud_dsn", "postgresql://localhost/test"
    )
    monkeypatch.setattr(app_module.settings, "recurring_auto_post_enabled", False)
    monkeypatch.setenv("VESTRY_DESKTOP_API_PORT", "8642")
    monkeypatch.setenv("VESTRY_DESKTOP_STARTED_AT_MONOTONIC", "10.0")
    monkeypatch.setattr(app_module.time, "monotonic", lambda: 12.5)
    monkeypatch.setattr(app_module, "initialize_ledger_engine", ready)
    monkeypatch.setattr(app_module, "health_check_ledger_db", ledger_ready)
    monkeypatch.setattr(app_module, "_prewarm_provider_transports", ready)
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
        "get_app_update_bus",
        lambda: app_updates,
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
    lifetime = application.router.lifespan_context(application)
    startup = lifetime.__aenter__
    startup_task = asyncio.create_task(startup())
    try:
        await asyncio.wait_for(asyncio.shield(startup_task), timeout=0.1)
        if execution_pending:
            assert not session_manager.recovery_started.is_set()
            execution_release.set()
        await asyncio.wait_for(session_manager.recovery_started.wait(), timeout=0.1)

        assert application.state.startup_complete is True
        assert application.openapi_schema is None
        assert analysis_service.initialized_with == [native_sandbox]
        assert session_manager.release_recovery.is_set() is False
        startup_output = capsys.readouterr().out
        assert "VESTRY_DESKTOP_STAGE stage=app_ready elapsed_ms=2500" in startup_output
        assert "VESTRY_DESKTOP_READY" not in startup_output
        assert app_updates.verify_transport.await_count == int(
            database_modes != ("local", "local")
        )
    finally:
        execution_release.set()
        session_manager.release_recovery.set()
        if not startup_task.done():
            await startup_task
        recovery_task = getattr(application.state, "durable_recovery_task", None)
        if recovery_task is not None:
            await recovery_task
        await lifetime.__aexit__(None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("schema_failure", [False, True])
async def test_execution_build_overlaps_store_io_without_publishing_unchecked_reads(
    monkeypatch, schema_failure
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    schema_started, build_started = asyncio.Event(), asyncio.Event()
    release_schema, release_build = asyncio.Event(), asyncio.Event()
    manager = _BlockingRecoverySessionManager()
    owner = SimpleNamespace(close=AsyncMock())

    async def ready():
        return None

    async def ledger_ready():
        return True

    async def prepare():
        build_started.set()
        await release_build.wait()

    async def initialize_store():
        schema_started.set()
        await release_schema.wait()
        if schema_failure:
            raise RuntimeError("required schema failed")

    monkeypatch.setattr(app_module.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(app_module.settings, "financial_missions_enabled", False)
    monkeypatch.setattr(app_module, "initialize_ledger_engine", ready)
    monkeypatch.setattr(app_module, "health_check_ledger_db", ledger_ready)
    monkeypatch.setattr(app_module, "close_ledger_engine", ready)
    monkeypatch.setattr(app_module, "_prewarm_provider_transports", ready)
    monkeypatch.setattr(app_module, "_recurring_auto_post_loop", ready)
    monkeypatch.setattr(
        "vestry.analysis_runtime.sandbox.resolve_native_analysis_sandbox", object
    )
    monkeypatch.setattr(
        providers, "get_analysis_workspace_service", _ReadyAnalysisWorkspaceService
    )
    monkeypatch.setattr(providers, "get_session_manager", lambda: manager)
    monkeypatch.setattr(providers, "get_automation_service", lambda: None)
    monkeypatch.setattr(providers, "get_execution_runtime", lambda: owner)
    monkeypatch.setattr(providers, "prepare_execution_runtime", prepare)
    monkeypatch.setattr(providers, "initialize_runtime_store", initialize_store)
    monkeypatch.setattr(providers, "get_app_update_bus", _ReadyAppUpdateBus)
    monkeypatch.setattr(
        providers,
        "get_chat_suggestion_service",
        lambda: SimpleNamespace(run_forever=ready),
    )
    monkeypatch.setattr(providers, "close_vestry_runtime", owner.close)
    application = app_module.create_app()
    lifetime = application.router.lifespan_context(application)
    startup = asyncio.create_task(lifetime.__aenter__())
    try:
        await asyncio.wait_for(schema_started.wait(), 1)
        await asyncio.wait_for(build_started.wait(), 1)
        assert not startup.done()
        assert not application.state.startup_complete
        assert not application.state.runtime_schema_ok
        release_schema.set()
        if schema_failure:
            # A failed startup must join and close its newly-owned builder.
            await asyncio.sleep(0)
            assert not startup.done()
            release_build.set()
            with pytest.raises(RuntimeError, match="required schema failed"):
                await asyncio.wait_for(startup, 1)
            owner.close.assert_awaited_once()
            assert not application.state.startup_complete
        else:
            await asyncio.wait_for(startup, 1)
            assert application.state.startup_complete
            assert application.state.runtime_schema_ok
            assert not release_build.is_set()
    finally:
        release_schema.set()
        release_build.set()
        manager.release_recovery.set()
        await asyncio.gather(startup, return_exceptions=True)
        await lifetime.__aexit__(None, None, None)
