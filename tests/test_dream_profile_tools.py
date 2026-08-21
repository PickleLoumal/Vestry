import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
    prepare_tool_result,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_search import apply_catalog_exposure_policy
from vestry.orchestrator.tools_dream_profile import make_dream_profile_tool_defs


@pytest.mark.asyncio
async def test_profile_tools_expose_snapshot_and_structured_commit_only(
    tmp_path: Path,
) -> None:
    revision_id = UUID("00000000-0000-0000-0000-000000000901")
    query_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-dream-test",
            "entity_scope": "ledger:ledger-dream-test",
            "as_of": "2026-07-22",
            "timezone": "Asia/Hong_Kong",
            "reporting_currency": "HKD",
            "source_types": ["ledger.analytics"],
        }
    )
    snapshot_payload = {
        "schema_version": 3,
        "snapshot_id": "a" * 64,
        "availability": "available",
        "profile": {
            "title": "Dream financial profile",
            "title_hash": "b" * 64,
            "current_revision_id": str(revision_id),
            "current_revision_no": 1,
            "exists": True,
            "document_hash": "c" * 64,
            "blocks": [
                {
                    "block_id": "block:abc:0",
                    "content_hash": "d" * 64,
                    "markdown": "## Current\nProfile",
                }
            ],
        },
        "context": {
            "as_of": "2026-07-22",
            "timezone": "Asia/Hong_Kong",
            "observed_at": "2026-07-22T00:00:00+00:00",
            "sections": {
                "financial_position": {
                    "key": "financial_position",
                    "availability": "available",
                    "source": "ledger.analytics",
                    "as_of": "2026-07-22",
                    "observed_at": "2026-07-22T00:00:00+00:00",
                    "value": {
                        "reporting_currency": "HKD",
                        "liquid_assets": 10000.0,
                    },
                    "reason": None,
                }
            },
        },
        "context_fingerprint": "e" * 64,
        "query_scope": query_scope,
        "scope_fingerprint": query_scope["scope_fingerprint"],
    }
    result_payload = {
        "decision": "update",
        "created_revision": True,
        "evaluation_id": "00000000-0000-0000-0000-000000000902",
        "committed_revision_id": "00000000-0000-0000-0000-000000000903",
        "conflicts": [],
        "profile": {
            "title": "Dream financial profile",
            "current_revision_id": "00000000-0000-0000-0000-000000000903",
            "current_revision_no": 2,
            "document_hash": "f" * 64,
            "exists": True,
        },
    }
    consolidation = SimpleNamespace(
        snapshot=AsyncMock(
            return_value=SimpleNamespace(to_dict=lambda: snapshot_payload)
        ),
        commit=AsyncMock(return_value=SimpleNamespace(to_dict=lambda: result_payload)),
    )

    tools = make_dream_profile_tool_defs(
        consolidation,
        user_id_resolver=lambda: "user-1",
    )
    by_name = {tool.name: tool for tool in tools}
    production_tools = {
        tool.name: tool for tool in apply_catalog_exposure_policy(tools)
    }

    assert set(by_name) == {
        "dream_profile_snapshot_read",
        "dream_profile_commit",
    }
    assert {production_tools[name].catalog.exposure for name in production_tools} == {
        "searchable"
    }
    snapshot = await by_name["dream_profile_snapshot_read"].custom_handler({})
    result = await by_name["dream_profile_commit"].custom_handler(
        {
            "snapshot_id": "a" * 64,
            "base_revision_id": str(revision_id),
            "operations": [
                {
                    "op": "replace_block",
                    "block_id": "block:abc:0",
                    "expected_content_hash": "d" * 64,
                    "markdown": "## Current\nUpdated",
                }
            ],
            "evidence_refs": ["0:financial_position.liquid_assets"],
        }
    )

    assert snapshot == snapshot_payload
    assert result == result_payload
    commit_schema = by_name["dream_profile_commit"].input_schema
    assert "candidate_content_markdown" not in commit_schema["properties"]
    consolidation.commit.assert_awaited_once()
    assert consolidation.commit.await_args.kwargs["user_id"] == "user-1"

    snapshot_tool = by_name["dream_profile_snapshot_read"]
    assert snapshot_tool.evidence.extractors
    assert snapshot_tool.results.never_persist is True
    assert snapshot_tool.results.fetch_tool_name is None
    assert snapshot_tool.results.model_projector is not None

    source_snapshots = []

    async def capture_source_snapshot(source_snapshot) -> None:
        source_snapshots.append(source_snapshot)

    runtime_handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            snapshot_tool.name: snapshot_tool.custom_handler,
        },
        tool_defs=(snapshot_tool,),
        attribution_run=AttributionRun.open(
            run_id="dream-run",
            session_id="dream-session",
        ),
        source_snapshot_sink=capture_source_snapshot,
        snapshot_user_id="user-1",
    )
    materialized_snapshot = (
        await runtime_handlers[snapshot_tool.name](
            {},
            call_id="dream-call",
        )
    ).public_payload()
    assert materialized_snapshot["evidence"][0]["handle"]["alias"].startswith("e_")
    assert any(
        item["item"]["locator"]
        == "context.sections.financial_position.value.liquid_assets"
        for item in materialized_snapshot["evidence"]
    )
    assert len(source_snapshots) == 1
    assert source_snapshots[0].canonical_payload["snapshot_id"] == "a" * 64

    projected = snapshot_tool.results.model_projector(materialized_snapshot)
    assert projected["projection"]["state"] == "complete"
    assert "value" not in projected["context"]["sections"]["financial_position"]
    assert "context_fingerprint" not in projected
    assert by_name["dream_profile_snapshot_read"].catalog.contract_version == "3"
    assert by_name["dream_profile_commit"].catalog.contract_version == "3"
    commit_issue_schema = by_name["dream_profile_commit"].results.output_schema[
        "$defs"
    ]["_DreamCommitIssueResult"]
    assert commit_issue_schema["properties"]["code"]["enum"] == [
        "snapshot_not_found",
        "snapshot_profile_mismatch",
        "stale_profile_revision",
        "concurrent_revision",
    ]
    assert any(
        item.get("dream_ref") == "financial_position.liquid_assets"
        for item in projected["evidence"]
    )
    assert len(json.dumps(projected, ensure_ascii=False)) <= 48_000
    prepared = prepare_tool_result(
        call_id="dream-call",
        tool_name=snapshot_tool.name,
        output=materialized_snapshot,
        tool_def=snapshot_tool,
        tool_result_store=FileToolResultStore(base_dir=tmp_path),
        tool_runtime_state=None,
        session_id="dream-session",
        current_turn_chars=59_000,
        aggregate_budget_chars=60_000,
        summary="Dream snapshot",
    )
    assert prepared.reference is None
    assert prepared.model_output == projected

    oversized = dict(snapshot)
    oversized["profile"] = {
        **snapshot["profile"],
        "blocks": [
            {
                "block_id": "block:large:0",
                "content_hash": "d" * 64,
                "markdown": "x" * 60_000,
            }
        ],
    }
    partial = snapshot_tool.results.model_projector(oversized)
    assert partial["projection"]["state"] == "partial"
    assert partial["snapshot_id"] == "a" * 64
    assert partial["scope_fingerprint"] == query_scope["scope_fingerprint"]
    assert partial["projection"]["omitted_block_ids"] == ["block:large:0"]
    assert len(json.dumps(partial, ensure_ascii=False)) <= 48_000
