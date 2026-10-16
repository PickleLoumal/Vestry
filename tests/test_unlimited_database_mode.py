"""Unlimited uses the normal tool runtime but never the proposal lifecycle."""

import os
from uuid import uuid4

import asyncpg
import pytest

from tests.test_loop_execution import _execution_context
from tests.test_tools_registry_golden import _build_registry
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.config import settings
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


def test_catalog_switches_between_proposals_and_direct_coding():
    base = _build_registry()
    non_proposal_names = []
    for unlimited in (False, True):
        request = ToolPoolRequest(mode="chat", unlimited=unlimited)
        registry = compile_tool_execution_snapshot(base.registry, request)
        names = {t.name for t in registry.tool_defs if is_tool_admitted(t, request)}
        assert "database_sql" not in names
        assert {"analysis_exec", "analysis_write"} <= names
        non_proposal_names.append(
            {
                t.name
                for t in registry.tool_defs
                if is_tool_admitted(t, request)
                and t.display.interaction_kind != "proposal"
            }
        )
        assert "Skill" in {t.name for t in registry.exposed_tool_defs}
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
            tool = next(t for t in registry.tool_defs if t.name == "analysis_exec")
            decision = build_default_tool_policy_engine().evaluate(
                ToolPermissionContext("sql-1", tool.name, {}, tool, request)
            )
            assert decision.decision == "allow"
            assert tool.display.interaction_kind == "none"
    assert non_proposal_names[0] == non_proposal_names[1]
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
        return build_unified_system_prompt(**kwargs)

    executor = AgentTurnExecutor(
        tool_registry=_build_registry(),
        system_prompt_builder=build_prompt,
        proposal_service=service,
    )
    for mode in ("manual", "approve_for_me", "unlimited", "manual"):
        await service.set_approval_mode(actor=actor, mode=mode)
        admitted = await executor._prepare_admitted_turn(
            context=context, turn_context=turn
        )
        assert admitted.tool_registry.request.unlimited is (mode == "unlimited")
        names = {t.name for t in admitted.tool_registry.exposed_tool_defs}
        assert "database_sql" not in names
        assert "analysis_exec" in names
        assert "Skill" in names
        assert admitted.system_prompt.startswith("You are Vestry Strategist")
        assert "`pf-net-worth`" in admitted.system_prompt
        assert "`subscription-editor`" in admitted.system_prompt
        assert (
            prompts[-1]["skill_runtime_section"]
            == prompts[0]["skill_runtime_section"]
        )
        if mode == "unlimited":
            assert "## Unlimited execution policy" in admitted.system_prompt
            assert not any(
                t.display.interaction_kind == "proposal"
                for t in admitted.tool_registry.exposed_tool_defs
            )
        else:
            assert "## Unlimited execution policy" not in admitted.system_prompt
        skill_handler = admitted.tool_registry.get_handler("Skill")
        assert skill_handler is not None
        loaded = await skill_handler({"skill": "pf-net-worth"})
        assert loaded["skill_id"] == "pf-net-worth"
        assert "canonical ledger source" in loaded["protocol_markdown"]
    assert await service.get_session_summary(turn.session_id, actor=actor) == []


@pytest.fixture
async def isolated_sql(monkeypatch):
    dsn = os.getenv("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    # These tests own a disposable database, never the configured user database.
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


def test_unlimited_shares_cfo_prompt_and_skills_with_execution_only_override():
    from vestry.orchestrator.prompts.fragments.base import PermissionSummary
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT
    from vestry.prompts.registry import get_prompt
    from vestry.runtime.skills.catalog_formatter import skill_runtime_section
    from vestry.runtime.skills.registry import get_skill_registry

    skills = skill_runtime_section(catalog_markdown="SENTINEL_SKILL_CATALOG")
    prompt = build_unified_system_prompt(
        permissions=PermissionSummary(unlimited=True),
        skill_runtime_section=skills,
    )
    base = build_unified_system_prompt(skill_runtime_section=skills)
    policy = get_prompt("strategist/unlimited-execution-v1")
    assert prompt.startswith(UNIFIED_AGENT_SYSTEM_PROMPT)
    assert prompt.replace(policy + "\n\n", "", 1) == base
    assert prompt.count(skills) == 1
    assert get_skill_registry().load_body("fact-citation").strip() in prompt
    assert prompt.count("## Evidence authoring contract") == 1
    assert "overrides only instructions" in policy
    assert "domain method, required inputs, target resolution, validation" in policy
    assert "VESTRY_LEDGER_DSN" in prompt
    assert "database_sql" not in prompt


@pytest.mark.asyncio
async def test_coding_runtime_direct_database_commit_and_no_retry(
    tmp_path, isolated_sql
):
    import json

    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisExecutionPolicy,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.desktop.embedded_pg import resolve_pg_bin_dir

    service = AnalysisWorkspaceService(
        tmp_path / "runtime",
        execution_policy=AnalysisExecutionPolicy(),
        database_environment=lambda: {
            "VESTRY_LEDGER_DSN": settings.ledger_db_dsn,
            "VESTRY_RUNTIME_DSN": settings.runtime_dsn,
            "VESTRY_PSQL": str(resolve_pg_bin_dir() / "psql"),
        },
    )
    await service.initialize(resolve_native_analysis_sandbox())
    scope = AnalysisWorkspaceScope.create(
        workspace_id="coding", session_scope_id="session", ledger_scope_id="ledger"
    )
    try:
        normal = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command='python3 -c "import os; '
                "assert 'VESTRY_LEDGER_DSN' not in os.environ\"",
            )
        )
        assert normal.status == "succeeded", normal.stderr.text
        program = """python3 - <<'PYTHON'
import asyncio, os
import asyncpg
async def main():
    c = await asyncpg.connect(os.environ['VESTRY_LEDGER_DSN'])
    await c.execute('CREATE TABLE sample(id int primary key, amount numeric); '
                    'INSERT INTO sample VALUES(1, 100); '
                    'ALTER TABLE sample ADD COLUMN note text')
    await c.execute("UPDATE sample SET note='committed' WHERE id=1")
    await c.execute('VACUUM sample')
    print(await c.fetchval('SELECT amount FROM sample WHERE id=1'))
    await c.close()
asyncio.run(main())
PYTHON"""
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command=program,
                unlimited=True,
            )
        )
        assert result.status == "succeeded", result.stderr.text
        assert result.unlimited and result.stdout.text.strip() == "100"
        assert (await isolated_sql("SELECT note FROM sample", rows=True))["rows"] == [
            {"note": "committed"}
        ]
        sql = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                unlimited=True,
                command='"$VESTRY_PSQL" -X -v ON_ERROR_STOP=1 '
                '"$VESTRY_LEDGER_DSN" <<\'SQL\'\n'
                "BEGIN; UPDATE sample SET amount=101 RETURNING amount; COMMIT;\nSQL",
            )
        )
        assert sql.status == "succeeded", sql.stderr.text
        assert "101" in sql.stdout.text
        assert sql.receipt is not None
        assert (await isolated_sql("SELECT amount::text FROM sample", rows=True))[
            "rows"
        ] == [{"amount": "101"}]
        failed = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                unlimited=True,
                command=program.replace(
                    "CREATE TABLE sample(id int primary key, amount numeric); ",
                    "DELETE FROM sample; ",
                ).replace("ALTER TABLE sample ADD COLUMN note text", "SELECT 1/0"),
            )
        )
        assert failed.status == "failed" and failed.unlimited
        # All statements in this single implicit transaction rolled back.
        assert (await isolated_sql("SELECT note FROM sample", rows=True))["rows"] == [
            {"note": "committed"}
        ]
        assert (
            "VESTRY_LEDGER_DSN"
            not in json.dumps(result.model_dump(mode="json")).split("command", 1)[0]
        )
    finally:
        await service.aclose()


def test_selected_account_identity_and_sql_types_reach_unlimited_prompt():
    from dataclasses import replace

    from vestry.orchestrator.prompts.fragments.base import PermissionSummary
    from vestry.runtime.loop.execution import _derive_session_environment

    context = _execution_context(route=TurnRoute.AGENTIC)
    turn = replace(
        TurnContextSnapshot.from_turn_request(context.request),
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
        permissions=PermissionSummary(unlimited=True),
        environment=_derive_session_environment(turn),
        account_schema=["Account: Visa Gold; id=selected-card; ledger_id=ledger-1"],
    )
    assert "account ID: selected-card" in prompt
    assert "tags: JSONB" in prompt
    assert "CHECK (jsonb_typeof(tags) = 'array')" in prompt
    assert "occurred_at: DATE" in prompt
    assert "typed financial evidence" in prompt


@pytest.mark.asyncio
async def test_bookkeeping_context_resolves_ids_without_balance_queries(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.ledger.repositories.transaction import LedgerTransactionRepository
    from vestry.presentation.dependencies import providers

    accounts = AsyncMock(
        return_value=[
            {
                "id": "card-id",
                "ledger_id": "ledger-id",
                "name": "Visa Gold",
                "currency_code": "HKD",
                "type": "credit_card",
            }
        ]
    )
    categories = AsyncMock(
        return_value=[
            {
                "id": "category-id",
                "full_path": "Dining / Other",
                "type": "expense",
                "is_leaf": True,
            }
        ]
    )
    monkeypatch.setattr(LedgerTransactionRepository, "get_account_identities", accounts)
    monkeypatch.setattr(LedgerTransactionRepository, "get_categories", categories)
    monkeypatch.setattr(providers, "get_market_data_engine", lambda: object())
    schema = "\n".join(await providers.get_bookkeeping_schema_provider()())
    assert "id=card-id; ledger_id=ledger-id; currency=HKD; type=credit_card" in schema
    assert "Dining / Other; id=category-id; leaf=True" in schema
    accounts.assert_awaited_once_with()
    categories.assert_awaited_once_with()
