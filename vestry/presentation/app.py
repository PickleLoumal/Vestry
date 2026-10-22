"""
FastAPI Application Factory.

Creates and configures the FastAPI application.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from structlog.contextvars import bind_contextvars, clear_contextvars

from vestry.application.services.profiles import ProfileService
from vestry.config import settings
from vestry.ledger import (
    close_ledger_engine,
    health_check_ledger_db,
    initialize_ledger_engine,
)
from vestry.ledger.business_date import (
    DEFAULT_LEDGER_TIMEZONE,
    actor_timezone_scope,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import configure_logging, get_logger
from vestry.presentation.dependencies.auth import (
    USER_SESSION_COOKIE_NAME,
    USER_WRITE_HEADER_NAME,
    USER_WRITE_HEADER_VALUE,
)
from vestry.presentation.routers import (
    accounts,
    admin,
    admin_auth,
    admin_credit_billing,
    agents,
    ai_usage,
    attribution_evaluations,
    auth,
    automations,
    budgets,
    categories,
    context,
    csv_imports,
    financial_missions,
    goals,
    health,
    installments,
    landing,
    ledgers,
    market,
    memory,
    onboarding,
    provider_credentials,
    quant,
    search,
    subscriptions,
    transactions,
)


def _try_runtime_dsn_configured(settings_obj) -> bool:
    """Resolve runtime_dsn defensively for the startup banner.

    ``settings.runtime_dsn`` raises when ``runtime_db_mode=cloud`` but no cloud DSN is
    configured; reporting the misconfiguration in the startup log is more useful
    than crashing the application factory.
    """
    try:
        return bool(settings_obj.runtime_dsn)
    except Exception:
        return False


if TYPE_CHECKING:
    pass

# Initialize logging system immediately
configure_logging()
logger = get_logger(__name__)
RECURRING_AUTO_POST_INTERVAL_SECONDS = 3600
USER_DATA_WRITE_PREFIXES = (
    "/accounts",
    "/agents",
    "/automation-runs",
    "/automations",
    "/budgets",
    "/categories",
    "/financial-missions",
    "/goals",
    "/installments",
    "/ledgers",
    "/memory",
    "/notifications",
    "/onboarding",
    "/provider-credentials",
    "/quant",
    "/subscriptions",
    "/transactions",
)


async def _prewarm_provider_transports() -> None:
    """Warm configured provider pools without delaying application readiness."""

    try:
        from vestry.presentation.dependencies.providers import (
            get_provider_registry,
        )

        statuses = await get_provider_registry().prewarm_transports()
        logger.info("provider_transport_prewarm_complete", statuses=statuses)
    except Exception as exc:
        logger.warning("provider_transport_prewarm_failed", error=str(exc))


async def _recover_durable_intents_after_ready(session_manager) -> None:
    """Recover interrupted Chat work without delaying workspace readiness."""

    try:
        from vestry.presentation.dependencies.providers import prepare_execution_runtime

        await prepare_execution_runtime()
        recovered = await session_manager.recover_durable_intents()
        logger.info("durable_intent_recovery_complete", session_count=recovered)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # Recovery is scoped to the affected conversations. A corrupt or slow
        # historical projection must not make Accounts, Quant, or Goals
        # unavailable during application startup.
        logger.warning("durable_intent_recovery_failed", error=str(exc))


async def _run_ledger_invalidation_projector(
    projector,
    *,
    stop: asyncio.Event,
    poll_interval_seconds: float = 1.0,
) -> None:
    """Project Ledger invalidations; Mission analysis stays in the Chat turn."""

    while not stop.is_set():
        try:
            await projector.run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "ledger_invalidation_projector_failed",
                error=str(exc),
            )
        try:
            await asyncio.wait_for(
                stop.wait(),
                timeout=max(0.001, poll_interval_seconds),
            )
        except TimeoutError:
            continue


USER_DATA_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


async def _run_recurring_auto_post_for_owner(
    *,
    owner_user_id: str | None,
) -> dict[str, object]:
    from vestry.presentation.dependencies.providers import get_market_data_engine

    market_data_provider = get_market_data_engine()
    source_results: dict[str, object] = {}
    posted_count = 0
    failure_count = 0
    repositories = (
        ("subscriptions", LedgerSubscriptionRepository),
        ("installments", LedgerInstallmentRepository),
    )
    for source, repository_type in repositories:
        try:
            result = await repository_type(
                market_data_provider=market_data_provider,
                owner_user_id=owner_user_id,
            ).run_auto_post()
        except Exception as exc:
            failure_count += 1
            source_results[source] = {"error": str(exc)}
            logger.warning(
                "recurring_auto_post_source_failed",
                source=source,
                owner_user_id=owner_user_id,
                error=str(exc),
            )
            continue

        source_posted_count = int(result.get("posted_count", 0) or 0)
        source_failure_count = int(result.get("failure_count", 0) or 0)
        posted_count += source_posted_count
        failure_count += source_failure_count
        source_results[source] = result

    return {
        "owner_user_id": owner_user_id,
        "posted_count": posted_count,
        "failure_count": failure_count,
        "sources": source_results,
    }


async def _run_recurring_auto_post_once() -> dict[str, object]:
    if not settings.supabase_url and settings.runtime_mode != "local_app":
        with actor_timezone_scope(DEFAULT_LEDGER_TIMEZONE):
            result = await _run_recurring_auto_post_for_owner(owner_user_id=None)
        return {
            "posted_count": int(result.get("posted_count", 0) or 0),
            "failure_count": int(result.get("failure_count", 0) or 0),
            "owners_processed": 1,
            "owners": [result],
        }

    posted_count = 0
    failure_count = 0
    owner_results: list[dict[str, object]] = []
    profile_service = ProfileService()
    if settings.runtime_mode == "local_app":
        from vestry.presentation.dependencies.providers import get_app_update_bus

        connections = get_app_update_bus()
        owner_user_ids = connections.authenticated_user_ids()
    else:
        owner_user_ids = await profile_service.list_active_ledger_owner_ids()
    for owner_user_id in owner_user_ids:
        try:
            owner_tz = await profile_service.get_timezone(owner_user_id)
            if (
                settings.runtime_mode == "local_app"
                and owner_user_id not in connections.authenticated_user_ids()
            ):
                continue
            with ledger_owner_scope(owner_user_id), actor_timezone_scope(owner_tz):
                result = await _run_recurring_auto_post_for_owner(
                    owner_user_id=owner_user_id,
                )
            owner_posted_count = int(result.get("posted_count", 0) or 0)
            owner_failure_count = int(result.get("failure_count", 0) or 0)
            posted_count += owner_posted_count
            failure_count += owner_failure_count
            owner_results.append(result)
            if owner_posted_count > 0:
                logger.info(
                    "recurring_auto_post_owner_applied",
                    owner_user_id=owner_user_id,
                    posted_count=owner_posted_count,
                )
        except Exception as exc:
            failure_count += 1
            logger.warning(
                "recurring_auto_post_owner_failed",
                owner_user_id=owner_user_id,
                error=str(exc),
            )
            owner_results.append(
                {
                    "owner_user_id": owner_user_id,
                    "posted_count": 0,
                    "failure_count": 1,
                    "error": str(exc),
                }
            )

    return {
        "posted_count": posted_count,
        "failure_count": failure_count,
        "owners_processed": len(owner_user_ids),
        "owners": owner_results,
    }


async def _recurring_auto_post_loop() -> None:
    """Account maintenance: recurring posting and durable notification projection."""
    from vestry.desktop.lifecycle import admission
    from vestry.notifications.monitor import refresh_notifications

    next_post_at = 0.0
    while True:
        with admission.background_activity() as admitted:
            if admitted:
                now = asyncio.get_running_loop().time()
                if settings.recurring_auto_post_enabled and now >= next_post_at:
                    try:
                        result = await _run_recurring_auto_post_once()
                        if (
                            result.get("posted_count", 0)
                            or result.get("failure_count", 0)
                        ):
                            logger.info("recurring_auto_post_completed", result=result)
                    except Exception as exc:
                        logger.warning("recurring_auto_post_failed", error=str(exc))
                    next_post_at = now + RECURRING_AUTO_POST_INTERVAL_SECONDS
                await refresh_notifications()
        await asyncio.sleep(60 if admitted else 2)


def create_app() -> FastAPI:
    """
    Create and configure the FastAPI application.

    Returns:
        Configured FastAPI application instance.
    """
    app = FastAPI(
        title="Vestry Brain",
        description="AI-powered personal finance intelligence API",
        version="0.2.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    from vestry.application.services.account_lifecycle import AccountLifecycleMiddleware

    app.add_middleware(AccountLifecycleMiddleware)
    app.state.startup_complete = False
    app.state.runtime_schema_ok = False

    # Configure CORS from environment
    _configure_cors(app)

    # Configure OpenTelemetry
    _configure_telemetry(app)

    # Add structured logging middleware
    app.middleware("http")(_logging_middleware)
    app.middleware("http")(_user_session_middleware)

    # Include routers
    from vestry.presentation.routers import account

    app.include_router(account.router)
    app.include_router(health.router, tags=["Health"])
    if settings.is_public_site_runtime:
        app.include_router(landing.router, tags=["Landing"])
        app.include_router(landing.admin_router, tags=["Admin"])

        @app.on_event("startup")
        async def public_site_startup_event() -> None:
            await initialize_ledger_engine()
            if not await health_check_ledger_db():
                raise RuntimeError("Vestry PostgreSQL is unavailable")
            app.state.startup_complete = True
            app.state.runtime_schema_ok = True

        @app.on_event("shutdown")
        async def public_site_shutdown_event() -> None:
            await close_ledger_engine()

        logger.info("public_site_runtime_configured")
        return app

    from vestry.presentation.routers.ai import router as ai_router
    from vestry.presentation.routers.chat_suggestions import (
        router as chat_suggestions_router,
    )
    from vestry.presentation.routers.mobile_sync import router as mobile_sync_router

    app.include_router(ai_router, prefix="/ai", tags=["AI"])
    app.include_router(chat_suggestions_router)
    app.include_router(mobile_sync_router, prefix="/sync", tags=["Device sync"])
    app.include_router(auth.router)
    app.include_router(ai_usage.router)
    from vestry.presentation.routers import notifications

    app.include_router(notifications.router)
    app.include_router(attribution_evaluations.router)
    app.include_router(memory.router)
    app.include_router(admin_auth.router)
    app.include_router(admin.router, tags=["Admin"])
    app.include_router(admin_credit_billing.router)
    app.include_router(
        transactions.router, prefix="/transactions", tags=["Transactions"]
    )
    app.include_router(accounts.router, prefix="/accounts", tags=["Accounts"])
    app.include_router(categories.router, prefix="/categories", tags=["Categories"])
    app.include_router(ledgers.router, prefix="/ledgers", tags=["Ledgers"])
    app.include_router(budgets.router, prefix="/budgets", tags=["Budgets"])
    app.include_router(goals.router, prefix="/goals", tags=["Goals"])
    app.include_router(
        subscriptions.router, prefix="/subscriptions", tags=["Subscriptions"]
    )
    app.include_router(
        installments.router, prefix="/installments", tags=["Installments"]
    )
    app.include_router(quant.router, prefix="/quant", tags=["Quant"])
    app.include_router(search.router, prefix="/search", tags=["Search"])
    app.include_router(agents.router, prefix="/agents", tags=["Agents"])
    app.include_router(automations.router, tags=["Automations"])
    from vestry.presentation.routers import updates

    app.include_router(updates.router, tags=["Updates"])
    app.include_router(financial_missions.router, tags=["Financial Missions"])
    app.include_router(market.router, tags=["Market Data"])
    app.include_router(context.router, prefix="/context", tags=["Context"])
    app.include_router(onboarding.router, prefix="/onboarding", tags=["Onboarding"])
    app.include_router(provider_credentials.router)
    app.include_router(csv_imports.router)
    app.include_router(landing.router, tags=["Landing"])
    app.include_router(landing.admin_router, tags=["Admin"])

    upload_root = Path(settings.user_avatar_upload_root).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    app.mount(
        "/uploads",
        StaticFiles(directory=str(upload_root)),
        name="user_uploads",
    )

    # =====================================================
    # Startup/Shutdown Events
    # =====================================================
    # Per-process set tracking fire-and-forget background tasks the chat
    # service spawns (for example post-turn memory extraction). Holding strong
    # refs prevents Python's GC from cancelling them
    # while they are still running. ``shutdown_event`` drains the set
    # with a bounded timeout so we don't strand a transaction.
    from vestry.presentation.dependencies.providers import get_runtime_background_tasks

    app.state.background_tasks = get_runtime_background_tasks()

    @app.on_event("startup")
    async def startup_event():
        """Warm local services and start non-blocking provider transport prewarm."""
        from vestry.analysis_runtime.sandbox import (
            resolve_native_analysis_sandbox,
        )
        from vestry.presentation.dependencies.providers import (
            get_analysis_workspace_service,
        )

        # Only the full product runtime exposes the persistent analysis
        # workspace. Public-site, migration, and worker processes share the
        # image but must not require a sandbox they cannot use.
        native_sandbox = await asyncio.to_thread(resolve_native_analysis_sandbox)
        analysis_workspace_service = get_analysis_workspace_service()
        await analysis_workspace_service.initialize(native_sandbox)
        app.state.startup_complete = False
        app.state.runtime_schema_ok = False
        logger.info("startup_prewarm_begin")
        app.state.provider_transport_prewarm_task = asyncio.create_task(
            _prewarm_provider_transports(),
            name="provider-transport-prewarm",
        )
        try:
            await initialize_ledger_engine()
            db_ok = await health_check_ledger_db()
            if not db_ok:
                raise RuntimeError("Ledger database is unavailable")
            from vestry.presentation.dependencies.providers import (
                get_automation_service,
                get_session_manager,
                initialize_runtime_store,
            )

            # These constructors bind process-owned services; they do not read
            # runtime tables. Bind shared owners on this thread before starting
            # schema compilation, then overlap it with required store I/O.

            try:
                session_manager = get_session_manager()
                automation_service = get_automation_service()

                from vestry.presentation.dependencies.providers import (
                    get_execution_runtime,
                    prepare_execution_runtime,
                )

                app.state.execution_runtime = get_execution_runtime()

                async def prepare_execution() -> None:
                    try:
                        await prepare_execution_runtime()
                    except Exception:
                        logger.exception("execution_runtime_startup_failed")
                        raise

                app.state.execution_startup_task = asyncio.create_task(
                    prepare_execution(), name="execution-runtime-startup"
                )
            except Exception as exc:
                raise RuntimeError("chat runtime startup failed") from exc

            await initialize_runtime_store()
            app.state.runtime_schema_ok = True
            from vestry.presentation.dependencies.providers import (
                get_app_update_bus,
            )

            app_updates = get_app_update_bus()
            if app_updates is None:
                raise RuntimeError("Application update transport is unavailable")
            await app_updates.verify_transport()
            app.state.recurring_auto_post_task = asyncio.create_task(
                _recurring_auto_post_loop(), name="account-maintenance",
            )
            # VES-168: start the resident WS session-manager eviction loop.
            try:
                from vestry.presentation.dependencies.providers import (
                    get_financial_mission_service,
                    get_market_data_engine,
                )

                if session_manager is not None:
                    session_manager.set_background_availability(
                        app_updates.online_user_ids
                    )
                    app.state.session_manager = session_manager
                    app.state.session_eviction_task = (
                        session_manager.start_eviction_loop()
                    )
                    if automation_service is not None:
                        from vestry.automation.chat_bridge import (
                            build_automation_event_listener,
                            build_automation_heartbeat,
                        )
                        from vestry.automation.event_relay import AutomationEventRelay
                        from vestry.automation.scheduler import AutomationScheduler
                        from vestry.notifications.store import NotificationStore
                        from vestry.presentation.dependencies.providers import (
                            get_memories,
                            get_runtime_store,
                        )

                        session_manager.set_event_listener(
                            build_automation_event_listener(automation_service)
                        )
                        session_manager.set_automation_heartbeat(
                            build_automation_heartbeat(automation_service)
                        )
                        app.state.automation_stop_event = asyncio.Event()
                        from vestry.automation.insight_worker import AutomationInsightWorker

                        insight_worker = AutomationInsightWorker(
                            service=automation_service, market_data=get_market_data_engine(),
                            memories=get_memories(),
                        )
                        async def dispatch_user_automation(request):
                            await prepare_execution_runtime()
                            return await session_manager.dispatch_automation_turn(request)

                        automation_scheduler = AutomationScheduler(
                            service=automation_service,
                            dispatcher=dispatch_user_automation,
                            system_dispatcher=insight_worker.dispatch,
                            worker_id=f"api:{uuid.uuid4()}",
                            event_relay=AutomationEventRelay(
                                service=automation_service,
                                notification_store=NotificationStore(get_runtime_store()),
                                market_data_provider=get_market_data_engine(),
                            ).run_once,
                            max_dispatches_per_cycle=1,
                            dispatch_batch_delay_seconds=1.0,
                            online_user_ids=app_updates.online_user_ids,
                        )
                        app.state.automation_scheduler = automation_scheduler
                        insight_worker.on_finished = automation_scheduler.wake
                        app.state.insight_worker = insight_worker
                        from vestry.presentation.dependencies.providers import (
                            get_chat_suggestion_service,
                            get_memories,
                        )

                        memories = get_memories()
                        suggestions = get_chat_suggestion_service()

                        async def background_presence_changed(
                            user_id: str, online: bool
                        ) -> None:
                            await suggestions.set_online(user_id, online)
                            if online:
                                from vestry.application.services.profiles import (
                                    ProfileService,
                                )
                                from vestry.ledger.tenancy import ledger_owner_scope

                                with ledger_owner_scope(user_id):
                                    profile = (
                                        await ProfileService().get_by_auth_user_id(
                                            user_id
                                        )
                                    )
                                    if profile is not None:
                                        await (
                                            automation_service.ensure_overview_insights(
                                                user_id=user_id,
                                                timezone_name=profile.timezone,
                                            )
                                        )
                                await session_manager.recover_durable_intents(
                                    user_id=user_id, automation_only=True
                                )
                            else:
                                await session_manager.suspend_automations(user_id)
                            await memories.set_online(user_id, online)
                            automation_scheduler.wake()

                        app_updates.set_presence_listener(
                            background_presence_changed
                        )
                        app.state.memory_maintenance_task = asyncio.create_task(
                            memories.run_forever(stop=app.state.automation_stop_event),
                            name="memory-maintenance",
                        )

                        async def run_automation_scheduler() -> None:
                            await automation_scheduler.run_forever(
                                stop=app.state.automation_stop_event
                            )

                        app.state.automation_scheduler_task = asyncio.create_task(
                            run_automation_scheduler(),
                            name="automation-scheduler",
                        )
                    else:
                        logger.info(
                            "automation_scheduler_skipped",
                            reason="automation_service_unavailable",
                        )

                    if settings.financial_missions_enabled:
                        mission_service = get_financial_mission_service()
                        if mission_service is None:
                            raise RuntimeError(
                                "required Financial Mission services are unavailable"
                            )
                        from vestry.mission.ledger_invalidation_projector import (
                            LedgerMissionInvalidationProjector,
                        )

                        ledger_invalidation_projector = (
                            LedgerMissionInvalidationProjector(
                                consumer=mission_service,
                            )
                        )
                        app.state.ledger_invalidation_projector = (
                            ledger_invalidation_projector
                        )
                        app.state.ledger_invalidation_projector_stop = asyncio.Event()
                        app.state.ledger_invalidation_projector_task = (
                            asyncio.create_task(
                                _run_ledger_invalidation_projector(
                                    ledger_invalidation_projector,
                                    stop=app.state.ledger_invalidation_projector_stop,
                                ),
                                name="ledger-invalidation-projector",
                            )
                        )
                else:
                    raise RuntimeError("required chat session manager is unavailable")
            except Exception as exc:
                raise RuntimeError("chat runtime startup failed") from exc
            logger.info("startup_prewarm_complete", ledger_db_ok=db_ok)
        except BaseException as e:
            # Required ledger and RuntimeStore initialization owns readiness.
            # Let Uvicorn fail startup instead of advertising a process that can
            # only return 500/503 for every product route.
            if not isinstance(e, asyncio.CancelledError):
                logger.exception("startup_prewarm_failed", error=str(e))
            provider_prewarm_task = getattr(
                app.state, "provider_transport_prewarm_task", None
            )
            if provider_prewarm_task is not None and not provider_prewarm_task.done():
                provider_prewarm_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await provider_prewarm_task
            execution_task = getattr(app.state, "execution_startup_task", None)
            if execution_task is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(execution_task)
                with contextlib.suppress(Exception):
                    await app.state.execution_runtime.close()
            raise
        app.state.startup_complete = True
        if settings.runtime_mode == "local_app":
            from vestry.presentation.dependencies.providers import (
                get_chat_suggestion_service,
            )

            app.state.chat_suggestions_task = asyncio.create_task(
                get_chat_suggestion_service().run_forever(),
                name="chat-suggestions",
            )
            api_port = os.environ.get("VESTRY_DESKTOP_API_PORT")
            if api_port:
                started_at = os.environ.get("VESTRY_DESKTOP_STARTED_AT_MONOTONIC")
                if started_at is not None:
                    with contextlib.suppress(ValueError):
                        elapsed_ms = max(
                            0,
                            round((time.monotonic() - float(started_at)) * 1000),
                        )
                        print(
                            "VESTRY_DESKTOP_STAGE "
                            f"stage=app_ready elapsed_ms={elapsed_ms}",
                            flush=True,
                        )
        app.state.durable_recovery_task = asyncio.create_task(
            _recover_durable_intents_after_ready(session_manager),
            name="durable-intent-recovery",
        )

    @app.on_event("shutdown")
    async def shutdown_event():
        from vestry.desktop.lifecycle import admission

        if admission.deadline:
            # Leave time for the launcher to close its PostgreSQL child last.
            import time

            remaining = max(0.1, admission.deadline - time.monotonic() - 3.0)
            try:
                async with asyncio.timeout(remaining):
                    await shutdown_resources()
            except TimeoutError:
                admission.shutdown_failed = True
                logger.error("desktop_shutdown_deadline_exceeded")
        else:
            await shutdown_resources()

    async def settle_shutdown_task(task):
        try:
            await task
        except asyncio.CancelledError:
            # Suppress cancellation of the child, never the enclosing deadline.
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise

    async def shutdown_resources():
        """Clean up resources on shutdown."""
        app.state.startup_complete = False
        app.state.runtime_schema_ok = False
        logger.info("shutdown_cleanup_begin")
        try:
            execution_task = getattr(app.state, "execution_startup_task", None)
            if execution_task is not None:
                with contextlib.suppress(Exception):
                    await asyncio.shield(execution_task)
            task = getattr(app.state, "recurring_auto_post_task", None)
            if task is not None:
                task.cancel()
                await settle_shutdown_task(task)

            suggestions_task = getattr(app.state, "chat_suggestions_task", None)
            if suggestions_task is not None:
                suggestions_task.cancel()
                await settle_shutdown_task(suggestions_task)

            session_manager = getattr(app.state, "session_manager", None)

            durable_recovery_task = getattr(app.state, "durable_recovery_task", None)
            if durable_recovery_task is not None and not durable_recovery_task.done():
                durable_recovery_task.cancel()
                await settle_shutdown_task(durable_recovery_task)

            automation_stop = getattr(app.state, "automation_stop_event", None)
            if automation_stop is not None:
                automation_stop.set()
            insight_worker = getattr(app.state, "insight_worker", None)
            if insight_worker is not None:
                await insight_worker.close()
            automation_task = getattr(app.state, "automation_scheduler_task", None)
            if automation_task is not None:
                await settle_shutdown_task(automation_task)
            memory_task = getattr(app.state, "memory_maintenance_task", None)
            if memory_task is not None:
                await settle_shutdown_task(memory_task)

            invalidation_stop = getattr(
                app.state,
                "ledger_invalidation_projector_stop",
                None,
            )
            if invalidation_stop is not None:
                invalidation_stop.set()
            invalidation_task = getattr(
                app.state,
                "ledger_invalidation_projector_task",
                None,
            )
            if invalidation_task is not None:
                await settle_shutdown_task(invalidation_task)

            if session_manager is not None:
                with contextlib.suppress(Exception):
                    await session_manager.shutdown()

            provider_prewarm_task = getattr(
                app.state, "provider_transport_prewarm_task", None
            )
            if provider_prewarm_task is not None and not provider_prewarm_task.done():
                provider_prewarm_task.cancel()
                await settle_shutdown_task(provider_prewarm_task)

            # Drain in-flight turn-coordinator background tasks (post-turn
            # memory extraction etc.) with a hard 30s ceiling so a stuck
            # task can't block process exit indefinitely.
            background = getattr(app.state, "background_tasks", None)
            if background:
                pending = [t for t in list(background) if not t.done()]
                if pending:
                    try:
                        await asyncio.wait_for(
                            asyncio.gather(*pending, return_exceptions=True),
                            timeout=30.0,
                        )
                    except TimeoutError:
                        logger.warning(
                            "background_tasks_drain_timeout",
                            pending=len(pending),
                        )

            from vestry.presentation.dependencies.providers import close_vestry_runtime

            try:
                # VestryLoop owns both the shadow-evaluation task set and the
                # shared provider registry.  Closing the registry directly can
                # tear transports down underneath an in-flight shadow checker.
                await close_vestry_runtime()
            except Exception as exc:
                logger.exception(
                    "vestry_runtime_shutdown_failed",
                    error_type=type(exc).__name__,
                )

            from vestry.imports.review_resolution_events import (
                get_csv_review_resolution_event_bus,
            )

            with contextlib.suppress(Exception):
                await get_csv_review_resolution_event_bus().close()

            from vestry.presentation.dependencies.providers import (
                get_app_update_bus,
            )

            with contextlib.suppress(Exception):
                app_updates = get_app_update_bus()
                if app_updates is not None:
                    await app_updates.close()

            await close_ledger_engine()
            logger.info("shutdown_cleanup_complete")
        except Exception as e:
            from vestry.desktop.lifecycle import admission

            admission.shutdown_failed = True
            logger.warning("shutdown_cleanup_failed", error=str(e))

    logger.info(
        "application_startup",
        env_summary={
            "runtime_mode": settings.runtime_mode,
            "llm_provider": settings.llm_provider,
            "is_llm_configured": settings.is_llm_configured,
            "is_search_configured": settings.is_search_configured,
            "ledger_db_mode": settings.ledger_db_mode,
            "ledger_db_dsn_configured": bool(settings.ledger_db_dsn),
            "runtime_db_mode": settings.runtime_db_mode,
            "runtime_db_dsn_configured": _try_runtime_dsn_configured(settings),
            "runtime_schema_bootstrap_enabled": settings.runtime_schema_bootstrap_enabled,
            "otel_configured": settings.is_otel_configured,
            "debug": settings.debug,
            "log_level": settings.log_level,
            "log_format": settings.log_format,
        },
    )

    return app


async def _user_session_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Protect cookie-authenticated writes against cross-site requests."""
    if _requires_user_write_header(request):
        return JSONResponse(
            status_code=403,
            content={
                "detail": (
                    f"Missing or invalid {USER_WRITE_HEADER_NAME} header. "
                    "Set 'X-Vestry-User: 1' on current-user write requests."
                )
            },
        )

    return await call_next(request)


def _requires_user_write_header(request: Request) -> bool:
    if request.method.upper() not in USER_DATA_WRITE_METHODS:
        return False
    path = request.url.path
    if not any(
        path == prefix or path.startswith(f"{prefix}/")
        for prefix in USER_DATA_WRITE_PREFIXES
    ):
        return False
    if not request.cookies.get(USER_SESSION_COOKIE_NAME):
        return False
    return request.headers.get(USER_WRITE_HEADER_NAME) != USER_WRITE_HEADER_VALUE


def _is_secure_request(request: Request) -> bool:
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0]
    return request.url.scheme == "https" or forwarded_proto.strip().lower() == "https"


async def _logging_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """
    Middleware to add correlation ID and log requests.

    1. Generates unique request_id.
    2. Binds it to structlog context (so all logs in this request have it).
    3. Logs request entry and exit (with duration).
    """
    clear_contextvars()

    import sentry_sdk

    supplied_id = request.headers.get("X-Request-ID", "")
    try:
        request_id = str(uuid.UUID(supplied_id))
    except ValueError:
        request_id = str(uuid.uuid4())
    bind_contextvars(request_id=request_id)

    # Bind other useful context
    bind_contextvars(
        path=request.url.path,
        method=request.method,
        client_ip=request.client.host if request.client else "unknown",
    )

    # The Sentry ASGI integration already owns a request isolation scope. A nested
    # scope here would disappear before its outer exception handler captures.
    scope = sentry_sdk.get_isolation_scope()
    scope.set_user(None)
    scope.set_context(
        "http_request",
        {"request_id": request_id, "method": request.method, "url": str(request.url)},
    )
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id

    # In production, we might want to log every request
    # For now, let's rely on specific agent logs to avoid noise

    return response


def _configure_cors(app: FastAPI) -> None:
    """Configure CORS middleware.

    Reads ``settings.cors_allowed_origins`` (env: ``CORS_ALLOWED_ORIGINS``
    or ``VESTRY_CORS_ORIGINS``). Browsers reject ``allow_origins=["*"]``
    together with ``allow_credentials=True`` — that combination would
    silently break the cookie-session admin auth, so we always emit
    explicit origins.
    """
    origins = list(settings.cors_allowed_origins) or ["http://localhost:5173"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=settings.cors_allowed_origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    logger.info(
        "cors_configured",
        allow_origins=origins,
        has_origin_regex=bool(settings.cors_allowed_origin_regex),
    )


def _configure_telemetry(app: FastAPI) -> None:
    """
    Configure OpenTelemetry instrumentation.

    Supports both gRPC and HTTP/protobuf protocols based on configuration.
    Only initializes if OTEL_EXPORTER_OTLP_ENDPOINT is set.
    """
    if not settings.is_otel_configured:
        logger.info("telemetry_skipped", reason="OTEL_EXPORTER_OTLP_ENDPOINT not set")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter as OTLPSpanExporterGRPC,
        )
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter as OTLPSpanExporterHTTP,
        )
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.debug(
            "telemetry_unavailable", reason="OpenTelemetry packages not installed"
        )
        return

    otel_endpoint = settings.otel_exporter_otlp_endpoint
    otel_protocol = settings.otel_exporter_otlp_protocol
    otel_service_name = settings.otel_service_name
    otel_insecure = settings.otel_exporter_otlp_insecure

    logger.info(
        "telemetry_initializing",
        endpoint=otel_endpoint,
        protocol=otel_protocol,
        service_name=otel_service_name,
        insecure=otel_insecure,
    )

    try:
        # Create resource with service name
        resource = Resource.create(attributes={"service.name": otel_service_name})
        provider = TracerProvider(resource=resource)

        # Create exporter based on protocol
        if otel_protocol == "grpc":
            exporter = OTLPSpanExporterGRPC(
                endpoint=otel_endpoint,
                insecure=otel_insecure,
            )
        elif otel_protocol in ("http/protobuf", "http/json"):
            # HTTP exporter uses different endpoint format
            # If endpoint ends with :4317 (gRPC port), change to :4318 (HTTP port)
            http_endpoint = otel_endpoint
            if http_endpoint.endswith(":4317"):
                http_endpoint = http_endpoint.replace(":4317", ":4318")
            elif ":" not in http_endpoint.split("//")[-1]:
                # No port specified, add default HTTP port
                http_endpoint = f"{http_endpoint}:4318"

            exporter = OTLPSpanExporterHTTP(
                endpoint=http_endpoint,
                insecure=otel_insecure,
            )
        else:
            logger.error(
                "telemetry_failed",
                error=f"Unsupported protocol: {otel_protocol}",
                supported=["grpc", "http/protobuf", "http/json"],
            )
            return

        # Add batch processor
        processor = BatchSpanProcessor(exporter)
        provider.add_span_processor(processor)
        trace.set_tracer_provider(provider)

        # Instrument FastAPI (automatically creates spans for HTTP requests)
        FastAPIInstrumentor.instrument_app(app)

        # Instrument httpx (automatically creates spans for HTTP client calls)
        HTTPXClientInstrumentor().instrument()

        logger.info(
            "telemetry_initialized",
            endpoint=otel_endpoint,
            protocol=otel_protocol,
            service_name=otel_service_name,
        )
    except Exception as e:
        logger.exception(
            "telemetry_failed",
            error=str(e),
            error_type=type(e).__name__,
        )


# Create app instance for uvicorn
app = create_app()
