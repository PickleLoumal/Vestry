"""PostgreSQL contract for cross-turn Generation-time proof resolution."""

from __future__ import annotations

import json
import os
import uuid
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from vestry.application.services.posthoc_verification import PostHocVerificationService
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    CanonicalQuantity,
    EvidenceDraft,
    EvidenceHandle,
    canonical_attribution_graph_hash,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import tool_result_payload_hash
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore


def _database_dsn(dsn: str, database: str) -> str:
    parsed = urlsplit(dsn)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{database}", parsed.query, parsed.fragment)
    )


def _run_snapshot_from_answer(answer) -> AttributionRunSnapshot:
    graph = answer.attribution
    return AttributionRunSnapshot(
        run_id=graph.run_id,
        session_id=graph.session_id,
        sources=graph.sources,
        evidence=graph.evidence,
        evidence_spans=graph.evidence_spans,
        handles=tuple(
            EvidenceHandle.create(
                ordinal=ordinal,
                evidence_id=item.evidence_id,
                display_value=item.display_value,
            )
            for ordinal, item in enumerate(graph.evidence, 1)
        ),
        formulas=graph.formulas,
    )


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("stored_version", [3, 4])
async def test_postgres_resolves_cross_turn_proof_with_owner_isolation(
    stored_version,
) -> None:
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for proof integration")

    database = f"vestry_posthoc_proof_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    memory: RuntimeStore | None = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        memory = RuntimeStore(
            dsn=_database_dsn(admin_dsn, database),
        )
        await memory.initialize()
        async with memory._pool.acquire() as conn:  # type: ignore[union-attr]
            await memory._create_table_if_needed(conn)
        memory._table_ensured = True

        user_id = "posthoc-proof-owner"
        session_id = "posthoc-proof-session"
        origin_run_id = "posthoc-proof-origin"
        current_run_id = "posthoc-proof-followup"
        payload = {"balance": "42.00"}
        content_hash = tool_result_payload_hash(
            tool_name="ledger_balance",
            payload=payload,
        )
        origin_run = AttributionRun.open(
            run_id=origin_run_id,
            session_id=session_id,
        )
        (balance,) = origin_run.ingest_tool_result(
            call_id="call-balance",
            tool_name="ledger_balance",
            drafts=[
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label="Cash balance",
                    display_value="HKD 42.00",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("42.00"),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                    ),
                    source_revision="ledger-v1",
                    locator="balance",
                    metadata={
                        "source_content_hash": content_hash,
                        "source_canonicalization_version": "tool-result-json-v1",
                    },
                )
            ],
        )
        annotation = value_anchor(balance.alias, balance.display_value)
        origin_answer = AnswerAttributor.compile(
            raw_markdown=f"Balance {annotation}.",
            evidence=origin_run.freeze(),
        )
        current_run = AttributionRun.open(
            run_id=current_run_id,
            session_id=session_id,
        )
        (imported_balance,) = current_run.import_snapshot(
            _run_snapshot_from_answer(origin_answer),
            evidence_ids=(origin_answer.attribution.evidence[0].evidence_id,),
        )
        annotation_2 = value_anchor(
            imported_balance.alias, imported_balance.display_value
        )
        current_answer = AnswerAttributor.compile(
            raw_markdown=f"Still {annotation_2}.",
            evidence=current_run.freeze(),
        )

        await memory._store_to_conversations(
            Interaction(
                interaction_id=origin_run_id,
                session_id=session_id,
                query="What is my balance?",
                response_summary=origin_answer.document.plain_text,
                tools_used=["ledger_balance"],
                document=origin_answer.document,
                attribution=origin_answer.attribution,
                interaction_metadata={"user_id": user_id},
            ),
            user_id=user_id,
        )
        await memory._store_to_conversations(
            Interaction(
                interaction_id=current_run_id,
                session_id=session_id,
                query="Is that unchanged?",
                response_summary=current_answer.document.plain_text,
                document=current_answer.document,
                attribution=current_answer.attribution,
                interaction_metadata={"user_id": user_id},
            ),
            user_id=user_id,
        )
        proof = await memory.save_tool_result_snapshot(
            ToolResultSnapshot.capture(
                interaction_id=origin_run_id,
                user_id=user_id,
                session_id=session_id,
                run_id=origin_run_id,
                call_id="call-balance",
                tool_name="ledger_balance",
                arguments={},
                payload=payload,
            )
        )

        stored_graph = current_answer.attribution.model_dump(mode="json")
        if stored_version == 3:
            stored_graph["schema_version"] = 3
            for item in stored_graph["evidence"]:
                item["fingerprint"] = "a" * 64
            for span in stored_graph["evidence_spans"]:
                span["value_hash"] = "b" * 64
            stored_graph["graph_hash"] = canonical_attribution_graph_hash(
                {
                    key: value
                    for key, value in stored_graph.items()
                    if key != "graph_hash"
                }
            )
            async with memory._connection() as conn:
                await conn.execute(
                    "UPDATE rag_conversations SET attribution=$1::jsonb WHERE id=$2",
                    json.dumps(stored_graph),
                    current_run_id,
                )

        record = await PostHocVerificationService(memory).verify(
            session_id=session_id,
            interaction_id=current_run_id,
            user_id=user_id,
        )
        other_owner_proofs = await memory.get_tool_result_snapshots_for_proofs(
            session_id=session_id,
            proof_refs=(ToolResultProofRef.from_snapshot(proof),),
            user_id="posthoc-proof-other-owner",
        )

        assert record.result.status == "passed"
        assert record.result.graph_hash == stored_graph["graph_hash"]
        assert record.result.projection_graph_hash == (
            current_answer.attribution.graph_hash if stored_version == 3 else None
        )
        assert (
            await memory.get_posthoc_verification(
                session_id=session_id, interaction_id=current_run_id, user_id=user_id
            )
            == record
        )
        async with memory._connection() as conn:
            retained = await conn.fetchval(
                "SELECT attribution FROM rag_conversations WHERE id=$1", current_run_id
            )
        assert json.loads(retained) == stored_graph
        assert other_owner_proofs == ()
    finally:
        if memory is not None:
            await memory.close()
        await admin.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = $1 AND pid <> pg_backend_pid()
            """,
            database,
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        await admin.close()
