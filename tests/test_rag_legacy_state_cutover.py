from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone

import asyncpg
import pytest

from vestry.application.services.proposal_models import ProposalGroupDocument
from vestry.infrastructure.rag.rag_legacy_state_cutover import (
    CANONICAL_AUTOMATION_TOOL,
    LEGACY_AUTOMATION_TOOL,
    ProposalIdentityMapping,
    RagLegacyStateCutoverError,
    _assert_distinct_databases,
    _canonicalize_automation_config,
    _canonicalize_automation_grants,
    _canonicalize_automation_instruction,
    _group_hash,
    _merge_group_snapshots,
    finalize_cutover_on_connections,
    inspect_cutover_on_connections,
    prepare_cutover_on_connections,
)


class _IdentityConnection:
    def __init__(self, database_name: str) -> None:
        self.database_name = database_name

    async def fetchrow(self, _query: str) -> dict[str, str]:
        return {
            "database_name": self.database_name,
            "server_port": "5432",
            "postmaster_started_at": "1786090000.000000",
        }


@pytest.mark.asyncio
async def test_cross_database_coordinator_rejects_same_database() -> None:
    ledger = _IdentityConnection("vestry")
    rag_same_database = _IdentityConnection("vestry")
    rag_other_database = _IdentityConnection("vestry_rag")

    with pytest.raises(
        RagLegacyStateCutoverError,
        match="cannot target one database twice",
    ):
        await _assert_distinct_databases(ledger, rag_same_database)  # type: ignore[arg-type]

    await _assert_distinct_databases(ledger, rag_other_database)  # type: ignore[arg-type]


def test_automation_config_cutover_is_exact_and_deduplicated() -> None:
    assert _canonicalize_automation_config(
        {
            "enabled_tool_names": [
                LEGACY_AUTOMATION_TOOL,
                CANONICAL_AUTOMATION_TOOL,
                "other_tool",
            ]
        }
    ) == {"enabled_tool_names": [CANONICAL_AUTOMATION_TOOL, "other_tool"]}

    with pytest.raises(
        RagLegacyStateCutoverError,
        match="unprovable legacy tool reference",
    ):
        _canonicalize_automation_config(
            {
                "enabled_tool_names": ["other_tool"],
                "nested_legacy_name": LEGACY_AUTOMATION_TOOL,
            }
        )


def test_automation_instruction_cutover_rejects_ambiguous_prose() -> None:
    assert (
        _canonicalize_automation_instruction(f"Use {LEGACY_AUTOMATION_TOOL} weekly")
        == f"Use {CANONICAL_AUTOMATION_TOOL} weekly"
    )

    with pytest.raises(
        RagLegacyStateCutoverError,
        match="ambiguously contains legacy and canonical tools",
    ):
        _canonicalize_automation_instruction(
            f"Compare {LEGACY_AUTOMATION_TOOL} with {CANONICAL_AUTOMATION_TOOL}"
        )


def test_automation_grant_cutover_deduplicates_only_equivalent_grants() -> None:
    assert _canonicalize_automation_grants(
        [
            {"tool_name": LEGACY_AUTOMATION_TOOL, "actions": ["invoke"]},
            {"tool_name": CANONICAL_AUTOMATION_TOOL, "actions": ["invoke"]},
        ]
    ) == [{"tool_name": CANONICAL_AUTOMATION_TOOL, "actions": ["invoke"]}]

    with pytest.raises(
        RagLegacyStateCutoverError,
        match="conflicting legacy/canonical grants",
    ):
        _canonicalize_automation_grants(
            [
                {"tool_name": LEGACY_AUTOMATION_TOOL, "actions": ["invoke"]},
                {"tool_name": CANONICAL_AUTOMATION_TOOL, "actions": ["approve"]},
            ]
        )


def test_group_source_hash_covers_non_current_revisions() -> None:
    created_at = datetime(2026, 8, 7, 4, 0, tzinfo=timezone.utc)
    document = ProposalGroupDocument.model_validate(
        {
            "group_id": "grp-1",
            "session_id": "session-1",
            "actor": "actor-1",
            "kind": "proposal_group",
            "status": "pending",
            "title": "Group",
            "summary": "Group",
            "version": 2,
            "created_at": created_at,
            "items": [
                {
                    "item_id": "item-1",
                    "group_id": "grp-1",
                    "display_order": 1,
                    "action_type": "create_transaction",
                    "status": "pending",
                    "current_revision_id": "revision-2",
                    "execution_result": None,
                }
            ],
            "revisions": {
                "revision-1": {
                    "revision_id": "revision-1",
                    "item_id": "item-1",
                    "summary": "Original",
                    "details": {},
                    "impact_snapshot": {},
                    "payload": {},
                    "status": "superseded",
                    "created_at": created_at,
                },
                "revision-2": {
                    "revision_id": "revision-2",
                    "item_id": "item-1",
                    "summary": "Current",
                    "details": {},
                    "impact_snapshot": {},
                    "payload": {},
                    "status": "pending",
                    "supersedes_revision_id": "revision-1",
                    "created_at": created_at,
                },
            },
        }
    )
    changed = document.model_copy(deep=True)
    changed.revisions["revision-1"].summary = "Drifted history"

    assert _group_hash(document) != _group_hash(changed)


def test_approval_projection_merges_one_canonical_group_without_duplicates() -> None:
    mappings = {
        proposal_id: ProposalIdentityMapping(
            proposal_id=proposal_id,
            group_id="group-1",
            item_id=item_id,
            session_id="session-1",
            actor="actor-1",
            source_kind="alias",
            source_hash="sha256:" + "0" * 64,
        )
        for proposal_id, item_id in (
            ("proposal-1", "item-1"),
            ("proposal-2", "item-2"),
        )
    }
    canonical = {"group_id": "group-1", "status": "approved", "items": []}

    assert _merge_group_snapshots(
        [{"group_id": "group-0"}, {"group_id": "group-1", "status": "stale"}],
        [{"proposal_id": "proposal-1"}, {"proposal_id": "proposal-2"}],
        mappings,
        {"group-1": canonical},
    ) == [{"group_id": "group-0"}, canonical]


def _postgres_dsn(name: str) -> str:
    return os.getenv(name, "").strip()


async def _create_ledger_schema(conn: asyncpg.Connection, schema: str) -> None:
    await conn.execute(
        f"""
        CREATE SCHEMA "{schema}";
        CREATE TABLE "{schema}".alembic_version (
            version_num TEXT PRIMARY KEY
        );
        INSERT INTO "{schema}".alembic_version VALUES ('20260807_0084');
        CREATE TABLE "{schema}".proposal_groups (
            group_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            approved_at TIMESTAMPTZ,
            executed_at TIMESTAMPTZ,
            expires_at TIMESTAMPTZ
        );
        CREATE TABLE "{schema}".proposal_items (
            item_id TEXT PRIMARY KEY,
            group_id TEXT NOT NULL REFERENCES "{schema}".proposal_groups(group_id),
            display_order INTEGER NOT NULL,
            action_type TEXT NOT NULL,
            status TEXT NOT NULL,
            current_revision_id TEXT NOT NULL,
            execution_result JSONB,
            legacy_proposal_id TEXT UNIQUE
        );
        CREATE TABLE "{schema}".proposal_revisions (
            revision_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES "{schema}".proposal_items(item_id),
            summary TEXT NOT NULL,
            details JSONB NOT NULL,
            impact_snapshot JSONB NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL,
            supersedes_revision_id TEXT,
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE "{schema}".proposal_legacy_records (
            proposal_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            action_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            details JSONB NOT NULL,
            impact_snapshot JSONB NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL,
            approved_at TIMESTAMPTZ,
            executed_at TIMESTAMPTZ,
            execution_result JSONB
        );
        """
    )


async def _create_rag_schema(
    conn: asyncpg.Connection,
    data_schema: str,
    automation_schema: str,
) -> None:
    await conn.execute(
        f"""
        CREATE SCHEMA "{data_schema}";
        CREATE SCHEMA "{automation_schema}";
        CREATE TABLE "{data_schema}".rag_conversations (
            id TEXT PRIMARY KEY,
            user_id TEXT,
            session_id TEXT NOT NULL,
            interaction_metadata JSONB,
            approvals JSONB
        );
        CREATE TABLE "{data_schema}".rag_memory_short (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            interaction_metadata JSONB,
            approvals JSONB
        );
        CREATE TABLE "{automation_schema}".automations (
            id UUID PRIMARY KEY,
            instruction TEXT NOT NULL,
            execution_config JSONB NOT NULL,
            grants JSONB NOT NULL,
            version INTEGER NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE "{automation_schema}".automation_runs (
            id UUID PRIMARY KEY,
            status TEXT NOT NULL,
            instruction_snapshot TEXT NOT NULL,
            config_snapshot JSONB NOT NULL,
            grants_snapshot JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL
        );
        """
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cross_database_cutover_is_lossless_and_cleans_all_staging() -> None:
    ledger_dsn = _postgres_dsn("VESTRY_TEST_LEDGER_POSTGRES_DSN")
    rag_dsn = _postgres_dsn("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not ledger_dsn or not rag_dsn:
        pytest.skip("set both Vestry PostgreSQL integration DSNs")

    suffix = uuid.uuid4().hex[:12]
    ledger_schema = f"cutover_ledger_{suffix}"
    rag_schema = f"cutover_rag_{suffix}"
    automation_schema = f"cutover_automation_{suffix}"
    ledger = await asyncpg.connect(ledger_dsn)
    rag = await asyncpg.connect(rag_dsn)
    created_at = datetime(2026, 8, 7, 4, 0, tzinfo=timezone.utc)
    automation_id = uuid.uuid4()
    automation_run_id = uuid.uuid4()
    try:
        await _create_ledger_schema(ledger, ledger_schema)
        await _create_rag_schema(rag, rag_schema, automation_schema)
        await ledger.execute(
            f"""
            INSERT INTO "{ledger_schema}".proposal_groups VALUES (
                'grp_existing', 'session-1', 'actor-1', 'proposal_group',
                'pending', 'Existing', 'Existing', 1, $1, NULL, NULL, NULL
            );
            INSERT INTO "{ledger_schema}".proposal_items VALUES (
                'itm_existing', 'grp_existing', 1, 'create_transaction',
                'pending', 'rev_existing', NULL, 'prop_alias'
            );
            INSERT INTO "{ledger_schema}".proposal_revisions VALUES (
                'rev_existing', 'itm_existing', 'Existing item',
                '{{"currency":"USD"}}', '{{"cash_delta":"-12.00"}}',
                '{{"amount":"12.00"}}', 'pending', NULL, $1
            );
            INSERT INTO "{ledger_schema}".proposal_legacy_records VALUES (
                'prop_legacy', 'session-1', 'actor-1', 'create_transaction',
                'Legacy item', '{{"currency":"USD"}}',
                '{{"cash_delta":"-20.00"}}', '{{"amount":"20.00"}}',
                'pending', $1, NULL, NULL, NULL
            );
            """,
            created_at,
        )
        approvals = [
            {
                "proposal_id": "prop_alias",
                "action_type": "create_transaction",
                "summary": "Answer-time alias snapshot",
                "details": {"currency": "USD"},
                "impact": {"cash_delta": "-12.00"},
                "status": "pending",
            },
            {
                "proposal_id": "prop_legacy",
                "action_type": "create_transaction",
                "summary": "Legacy item",
                "details": {"currency": "USD"},
                "impact": {"cash_delta": "-20.00"},
                "status": "pending",
            },
        ]
        await rag.execute(
            f"""
            INSERT INTO "{rag_schema}".rag_conversations
                (id, user_id, session_id, interaction_metadata, approvals)
            VALUES ('turn-1', 'actor-1', 'session-1', '{{"user_id":"actor-1"}}',
                    $1::jsonb);
            INSERT INTO "{rag_schema}".rag_memory_short
                (id, session_id, interaction_metadata, approvals)
            VALUES ('turn-1', 'session-1', NULL, $1::jsonb);
            """,
            json.dumps(approvals),
        )
        old_grant = (
            '[{"tool_name":"ledger_recent_spending_read",'
            '"actions":["invoke"]},'
            '{"tool_name":"ledger_transactions_query",'
            '"actions":["invoke"]}]'
        )
        await rag.execute(
            f"""
            INSERT INTO "{automation_schema}".automations VALUES (
                $3, 'Use {LEGACY_AUTOMATION_TOOL} weekly',
                '{{"enabled_tool_names":["{LEGACY_AUTOMATION_TOOL}",'
                '"{CANONICAL_AUTOMATION_TOOL}"]}}', $1::jsonb, 1, $2
            );
            INSERT INTO "{automation_schema}".automation_runs VALUES (
                $4, 'succeeded',
                'Use {LEGACY_AUTOMATION_TOOL} weekly',
                '{{"enabled_tool_names":["{LEGACY_AUTOMATION_TOOL}"]}}',
                '[{{"tool_name":"{LEGACY_AUTOMATION_TOOL}",'
                '"actions":["invoke"]}}]', $2
            );
            """,
            old_grant,
            created_at,
            automation_id,
            automation_run_id,
        )

        prepared = await prepare_cutover_on_connections(
            ledger,
            rag,
            ledger_schema=ledger_schema,
            rag_schema=rag_schema,
            automation_schema=automation_schema,
        )
        assert prepared.phase == "prepared"
        assert prepared.mapping_count == 2
        prepared_status = await inspect_cutover_on_connections(
            ledger,
            rag,
            ledger_schema=ledger_schema,
            rag_schema=rag_schema,
            automation_schema=automation_schema,
        )
        assert prepared_status.state == "prepared"
        assert prepared_status.ledger_revision_applied is False

        digest = hashlib.md5(b"prop_legacy", usedforsecurity=False).hexdigest()
        await ledger.execute(
            f"""
            INSERT INTO "{ledger_schema}".proposal_groups VALUES (
                'grp_legacy_{digest}', 'session-1', 'actor-1',
                'proposal_group', 'pending', 'Legacy item', 'Legacy item',
                1, $1, NULL, NULL, NULL
            );
            INSERT INTO "{ledger_schema}".proposal_items VALUES (
                'itm_legacy_{digest}', 'grp_legacy_{digest}', 1,
                'create_transaction', 'pending', 'rev_legacy_{digest}',
                NULL, NULL
            );
            INSERT INTO "{ledger_schema}".proposal_revisions VALUES (
                'rev_legacy_{digest}', 'itm_legacy_{digest}', 'Legacy item',
                '{{"currency":"USD"}}', '{{"cash_delta":"-20.00"}}',
                '{{"amount":"20.00"}}', 'pending', NULL, $1
            );
            DROP TABLE "{ledger_schema}".proposal_legacy_records;
            ALTER TABLE "{ledger_schema}".proposal_items
                DROP COLUMN legacy_proposal_id;
            UPDATE "{ledger_schema}".alembic_version
            SET version_num = '20260807_0085';
            """,
            created_at,
        )

        completed = await finalize_cutover_on_connections(
            ledger,
            rag,
            ledger_schema=ledger_schema,
            rag_schema=rag_schema,
            automation_schema=automation_schema,
        )
        assert completed.phase == "completed"
        assert completed.conversation_rows == 1
        assert completed.short_memory_rows == 1
        assert completed.automation_definitions_rewritten == 1
        assert completed.automation_runs_rewritten == 1

        columns = await rag.fetch(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = $1 AND column_name = 'approvals'
            """,
            rag_schema,
        )
        assert columns == []
        metadata = await rag.fetchval(
            f"""
            SELECT interaction_metadata
            FROM "{rag_schema}".rag_conversations
            WHERE id = 'turn-1'
            """
        )
        metadata_value = json.loads(metadata) if isinstance(metadata, str) else metadata
        proposal_groups = metadata_value["proposal_groups"]
        group_ids = [row["group_id"] for row in proposal_groups]
        assert group_ids == ["grp_existing", f"grp_legacy_{digest}"]
        assert LEGACY_AUTOMATION_TOOL not in await rag.fetchval(
            f"SELECT row_to_json(row)::text FROM "
            f'"{automation_schema}".automations AS row'
        )
        assert not await ledger.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = $1
                  AND table_name IN (
                      '_vestry_proposal_cutover_manifest',
                      '_vestry_proposal_cutover_state',
                      '_vestry_proposal_identity_manifest',
                      '_vestry_rag_legacy_cutover_state'
                  )
            )
            """,
            ledger_schema,
        )
        assert not await rag.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = $1
                  AND table_name IN (
                      '_vestry_proposal_identity_manifest',
                      '_vestry_rag_legacy_cutover_state'
                  )
            )
            """,
            rag_schema,
        )
        status = await inspect_cutover_on_connections(
            ledger,
            rag,
            ledger_schema=ledger_schema,
            rag_schema=rag_schema,
            automation_schema=automation_schema,
        )
        assert status.state == "completed"
        assert status.audit_present is True
        assert status.ledger_revision_applied is True
        assert status.ledger_legacy_surface_present is False
    finally:
        await ledger.execute(f'DROP SCHEMA IF EXISTS "{ledger_schema}" CASCADE')
        await rag.execute(f'DROP SCHEMA IF EXISTS "{rag_schema}" CASCADE')
        await rag.execute(f'DROP SCHEMA IF EXISTS "{automation_schema}" CASCADE')
        await ledger.close()
        await rag.close()
