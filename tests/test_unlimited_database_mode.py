"""Unlimited uses the normal tool runtime but never the proposal lifecycle."""

import os
from dataclasses import replace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest

from tests.test_loop_execution import _execution_context
from tests.test_tools_registry_golden import _build_registry
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.config import settings
from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    compile_tool_execution_snapshot,
    is_tool_admitted,
    tool_pool_request_from_payload,
    tool_pool_request_payload,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import AgentTurnExecutor
from vestry.runtime.loop.models import TurnRoute


def test_catalog_switches_between_proposals_and_direct_commands():
    base = _build_registry()
    for unlimited in (False, True):
        request = ToolPoolRequest(mode="chat", unlimited=unlimited)
        registry = compile_tool_execution_snapshot(base.registry, request)
        names = {t.name for t in registry.tool_defs if is_tool_admitted(t, request)}
        assert {"database_sql", "vql"}.isdisjoint(names)
        assert ("vql_write" in names) is unlimited
        assert {"analysis_exec", "analysis_write"} <= names
        assert (
            any(
                t.display.interaction_kind == "proposal"
                for t in registry.tool_defs
                if is_tool_admitted(t, request)
            )
            is not unlimited
        )
        assert (
            tool_pool_request_from_payload(tool_pool_request_payload(request))
            == request
        )
        if unlimited:
            tool = next(t for t in registry.tool_defs if t.name == "vql_write")
            decision = build_default_tool_policy_engine().evaluate(
                ToolPermissionContext("sql-1", tool.name, {}, tool, request)
            )
            assert decision.decision == "allow"
            assert tool.display.interaction_kind == "none"
    background = compile_tool_execution_snapshot(
        base.registry, ToolPoolRequest(mode="chat_suggestions", unlimited=True)
    )
    assert "database_sql" not in {t.name for t in background.exposed_tool_defs}


@pytest.mark.asyncio
async def test_turn_admission_uses_saved_mode_and_restores_proposals_when_disabled():
    store = InMemoryProposalStore()
    service = ProposalService(store=store, executors={})
    context = _execution_context(route=TurnRoute.AGENTIC)
    turn = TurnContextSnapshot.from_turn_request(context.request)
    actor = turn.user_id or turn.actor
    prompts = []

    def build_prompt(**kwargs):
        prompts.append(kwargs)
        return (
            render_permissions_fragment(
                SystemPromptInputs(permissions=kwargs["permissions"])
            )
            or ""
        )

    executor = AgentTurnExecutor(
        tool_registry=_build_registry(),
        system_prompt_builder=build_prompt,
        proposal_service=service,
    )
    service.get_approval_preferences = AsyncMock(wraps=service.get_approval_preferences)
    for mode in ("manual", "approve_for_me", "unlimited", "manual"):
        service.get_approval_preferences.reset_mock()
        await service.set_approval_mode(actor=actor, mode=mode)
        prepared = replace(
            context,
            tool_pool_request=await executor.prepare_tool_pool(
                context.request, context.provider
            ),
        )
        admitted = await executor._prepare_admitted_turn(
            context=prepared, turn_context=turn
        )
        service.get_approval_preferences.assert_awaited_once_with(actor=actor)
        assert admitted.tool_registry.request.unlimited is (mode == "unlimited")
        names = {t.name for t in admitted.tool_registry.exposed_tool_defs}
        assert {"database_sql", "vql"}.isdisjoint(names)
        assert ("vql_write" in names) == (mode == "unlimited")
        assert ("vql_propose" in names) == (mode != "unlimited")
        assert "analysis_exec" in names
        if mode == "unlimited":
            assert "vql_write" in admitted.system_prompt
            assert not any(
                t.display.interaction_kind == "proposal"
                for t in admitted.tool_registry.exposed_tool_defs
            )
    assert await service.get_session_summary(turn.session_id, actor=actor) == []


@pytest.fixture
async def isolated_sql(monkeypatch):
    dsn = os.getenv("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    # These tests own a disposable database, never the configured user database.
    dsn = dsn.replace("postgresql+asyncpg://", "postgresql://", 1)
    name = "unlimited_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f'CREATE DATABASE "{name}"')
    from sqlalchemy.engine import make_url

    database_dsn = (
        make_url(dsn).set(database=name).render_as_string(hide_password=False)
    )
    monkeypatch.setattr(settings, "ledger_db_mode", "custom")
    monkeypatch.setattr(settings, "ledger_db_dsn_override", database_dsn)
    monkeypatch.setattr(settings, "ledger_db_schema_override", None)
    monkeypatch.setattr(settings, "runtime_db_mode", "custom")
    monkeypatch.setattr(settings, "runtime_db_dsn_override", database_dsn)

    async def run(sql, *, rows=False):
        conn = await asyncpg.connect(database_dsn)
        try:
            if rows:
                return {"rows": [dict(row) for row in await conn.fetch(sql)]}
            return {"command_status": await conn.execute(sql)}
        finally:
            await conn.close()

    try:
        yield run
    finally:
        from vestry.ledger.db import close_ledger_engine

        await close_ledger_engine()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


@pytest.mark.asyncio
async def test_migration_and_postgres_preference_roundtrip(isolated_sql):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy.ext.asyncio import create_async_engine

    from vestry.ledger.repositories.proposal_store import PostgresProposalStore

    await isolated_sql(
        "CREATE TABLE proposal_approval_preferences (actor varchar(256) PRIMARY KEY, "
        "mode varchar(32) NOT NULL, grant_id varchar(36) NOT NULL, "
        "updated_at timestamptz NOT NULL, "
        "CONSTRAINT ck_proposal_approval_mode "
        "CHECK (mode IN ('manual', 'approve_for_me')))"
    )
    engine = create_async_engine(
        settings.ledger_db_dsn.replace("postgresql://", "postgresql+asyncpg://")
    )
    spec = importlib.util.spec_from_file_location(
        "unlimited_migration",
        Path(__file__).parents[1]
        / "alembic/versions/20261013_0121_unlimited_database_mode.py",
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

    try:
        async with engine.begin() as connection:
            await connection.run_sync(upgrade)
        service = ProposalService(store=PostgresProposalStore(), executors={})
        saved = await service.set_approval_mode(actor="owner", mode="unlimited")
        restarted = ProposalService(store=PostgresProposalStore(), executors={})
        assert await restarted.get_approval_preferences(actor="owner") == saved
        assert (
            await restarted.get_approval_preferences(actor="other")
        ).mode == "manual"
        await restarted.set_approval_mode(actor="owner", mode="manual")
        assert (await service.get_approval_preferences(actor="owner")).mode == "manual"
    finally:
        await engine.dispose()


def test_unlimited_prompt_preserves_skills_and_overrides_mutation_transport():
    from vestry.orchestrator.prompts.fragments.base import PermissionSummary

    prompt = build_unified_system_prompt(
        permissions=PermissionSummary(ledger_tools=("vql_write",)),
        skill_runtime_section="SENTINEL_PROPOSAL_SKILL",
    )
    assert "SENTINEL_PROPOSAL_SKILL" in prompt
    assert "vql_write" in prompt
    assert "vql_propose" not in prompt
    assert "For expense proposals" not in prompt
    assert "Do not reimplement ledger semantics" not in prompt
    assert "transaction.defaults" not in prompt
    assert "database_sql" not in prompt
    assert "catalog={}" not in prompt
    assert "catalog.domain" not in prompt
    assert "[Result](result:...)" not in prompt
    assert "ledger client result already contains server-bound evidence" not in prompt


def test_selected_account_identity_reaches_unlimited_prompt():
    from dataclasses import replace

    from vestry.orchestrator.prompts.fragments.base import PermissionSummary
    from vestry.runtime.loop.execution import _derive_session_environment

    context = _execution_context(route=TurnRoute.AGENTIC)
    turn = replace(
        TurnContextSnapshot.from_turn_request(context.request),
        active_ledger_id="ledger-1",
        mentions=(
            {
                "type": "account",
                "id": "selected-card",
                "label_snapshot": "Visa Gold",
                "currency_code": "HKD",
            },
        ),
    )
    prompt = build_unified_system_prompt(
        permissions=PermissionSummary(ledger_tools=("vql_write",)),
        environment=_derive_session_environment(turn),
    )
    assert "account ID: selected-card" in prompt
    assert "Active ledger: ledger-1" in prompt
