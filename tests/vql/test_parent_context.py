"""A flattened billing row retains its account context and original locators."""

from dataclasses import replace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import result_observations


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "view,items,key",
    [
        ("statements", "statements", "id"),
        ("payment_options", "payable_statements", "statement_id"),
    ],
)
async def test_account_context_is_not_part_of_statement_grain(view, items, key):
    data = {
        "cards": [
            {
                "account_id": f"card-{i}",
                "account_name": "Same display name",
                "currency": currency,
                "statement_payment_status": "unpaid",
                items: [{key: f"statement-{i}", "closing_date": "2026-04-30"}],
            }
            for i, currency in enumerate(("CNY", "HKD"))
        ],
        "query_scope": {"ledger_id": "ledger", "as_of": "2026-10-16"},
    }

    async def read(_):
        return data

    relation = replace(
        build_catalog(None).resolve("account", view), execute=read, extractors=()
    )
    bundle = await DomainQueryEngine(
        Catalog([relation]), session_scope=relational_session
    ).execute(
        {
            "queries": [
                {
                    "name": "bills",
                    "domain": "account",
                    "view": view,
                    "parameters": {"as_of": "2026-10-16"}
                    if view == "payment_options"
                    else {},
                }
            ],
            "outputs": ["bills"],
        }
    )
    assert bundle["items"]["bills"]["grain"] == ["account_id", key]
    rows = scalar_datasets(bundle)["bills"]["rows"]
    assert [(r["account_id"], r["account_name"], r["currency"]) for r in rows] == [
        ("card-0", "Same display name", "CNY"),
        ("card-1", "Same display name", "HKD"),
    ]
    snapshot, model = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["bills"]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id=snapshot.run_id,
        user_id="user",
        session_id=snapshot.session_id,
        run_id=snapshot.run_id,
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    assert audit.status == "passed"
