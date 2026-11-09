"""A broad read can support a small sourced answer without embedding that read."""

from copy import deepcopy
from dataclasses import replace

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributedAnswer, AttributionRunSnapshot
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.vql.catalog import Catalog
from vestry.vql.sdk.ledger_client import _decode_result


@pytest.mark.asyncio
async def test_selected_cells_and_reused_view_keep_only_the_requested_activity():
    service, _ = engine()
    reads = []
    description = "和 Alex 吃饭 | [店名] & <茶>\n随后散步"

    async def read(arguments):
        reads.append(arguments)
        return {
            "items": [
                {
                    "transaction_id": f"t{i}",
                    "transaction_date": "2026-07-12",
                    "description": description if i in {12, 1000} else "日常购物",
                    "notes": "" if i == 12 else None,
                }
                for i in range(1404)
            ],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-11-08"},
        }

    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                execute=read,
                extractors=(),
                columns={
                    "transaction_id": {"type": "string"},
                    "transaction_date": {"type": "string", "format": "date"},
                    "description": {"type": "string"},
                    "notes": {"type": "string", "nullable": True},
                },
                default_columns=(
                    "transaction_id",
                    "transaction_date",
                    "description",
                    "notes",
                ),
            )
        ]
    )
    native = NativeRuntime(service)
    publication = await native.query(
        {"queries": [{"name": "year", "domain": "transaction"}]}
    )
    year = _decode_result(deepcopy(publication.result))["items"]["year"]
    selected = [row for row in year["rows"] if "Alex" in row["description"].value]
    snapshot = AttributionRunSnapshot.model_validate_json(
        native.run.freeze().model_dump_json()
    )
    markdown = "| 入账日期 | 活动记录 |\n| --- | --- |\n" + "\n".join(
        f"| {row['transaction_date']} | {row['description']} |" for row in selected
    )
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=snapshot)
    (table,) = answer.document.blocks
    assert len(table.rows) == 2
    assert len(table.header) == 2
    assert "日常购物" not in answer.document.plain_text
    assert description in answer.document.plain_text
    expected = {
        native.run.reference_index().evidence_for_reference(row[field].ref).evidence_id
        for row in selected
        for field in ("transaction_date", "description")
    }
    assert {
        binding.evidence_id
        for edge in answer.attribution.edges
        for binding in edge.bindings
    } == expected
    assert AttributedAnswer.model_validate_json(answer.model_dump_json()) == answer
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id=native.run.run_id,
            source_snapshots=tuple(native.proofs),
        ).status
        == "passed"
    )

    # A paraphrase cites the chosen cells; it does not need an entire result block.
    summary = AnswerAttributor.compile(
        raw_markdown=f"和 Alex 用餐后散步。[cite:{selected[0]['description'].ref}]",
        evidence=snapshot,
    )
    assert all(block.type != "table" for block in summary.document.blocks)
    assert len(summary.attribution.citation_groups) == 1
    cited_edges = set(summary.attribution.citation_groups[0].edge_ids)
    assert {
        binding.evidence_id
        for edge in summary.attribution.edges
        if edge.edge_id in cited_edges
        for binding in edge.bindings
    } == {
        native.run.reference_index()
        .evidence_for_reference(selected[0]["description"].ref)
        .evidence_id
    }

    # Native table selection reuses the captured result instead of reading again.
    focused = await native.query(
        {
            "reuse": [{"name": "year", "result_id": year["result_id"]}],
            "views": [
                {
                    "name": "activities",
                    "source": "year",
                    "where": [
                        {
                            "field": "transaction_id",
                            "op": "in",
                            "value": [r["transaction_id"].value for r in selected],
                        }
                    ],
                    "columns": ["transaction_date", "description"],
                    "order_by": [{"field": "transaction_id"}],
                }
            ],
            "outputs": ["activities"],
        }
    )
    embedded = AnswerAttributor.compile(
        raw_markdown=focused.result["items"]["activities"]["answer_token"],
        evidence=native.run.freeze(),
    )
    assert len(embedded.document.blocks[0].rows) == 2
    assert len(embedded.document.blocks[0].header) == 2
    assert "日常购物" not in embedded.document.plain_text
    assert len(reads) == 1
    assert year["row_count"].value == len(year["rows"]) == 1404
    assert focused.result["items"]["activities"]["result_id"] != year["result_id"]
    assert (
        verify_answer_snapshot(
            embedded,
            interaction_id=native.run.run_id,
            source_snapshots=tuple(native.proofs),
        ).status
        == "passed"
    )
