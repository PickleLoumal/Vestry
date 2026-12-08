"""Native selections retain their layout and declared financial field types."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.validation import validate_attribution
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.sdk.ledger_client import RuntimeValueCell, scalar


def test_analysis_wording_and_numbers_are_preserved_without_a_publication_gate():
    text = "2030目标值得保留。假设每月多存1000元。应先核实收入稳定性。"
    answer = AnswerAttributor.compile(
        raw_markdown=text, evidence=NativeRuntime().run.freeze()
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert answer.document.plain_text == text
    assert report.issues  # Observation, never rejection or rewriting.


@pytest.mark.asyncio
async def test_analysis_and_native_values_share_one_lossless_document():
    runtime = NativeRuntime(engine(n=1)[0])
    item = returned_item(
        await runtime.query(
            {"queries": [{"name": "entries", "domain": "transaction"}]}
        ),
        "entries",
    )
    analysis = "这笔支出需要结合预算判断。不能单凭金额推断习惯。"
    item["rows"][0]["amount"] = RuntimeValueCell(
        **{
            k: v
            for k, v in item["rows"][0]["amount"].items()
            if k in {"ref", "value", "datatype", "answer_token"}
        }
    )
    ref = scalar(item, "amount").ref
    raw = "# 现金流与计划\n\n" + "\n\n".join(
        [analysis + f"账本金额为[value:{ref}]。[cite:{item['ref']}]" for _ in range(21)]
        + [f"[Result](result:{item['ref']})" for _ in range(3)]
    )
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=runtime.run.freeze())
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert answer.document.plain_text.count(analysis) == 21
    assert answer.document.plain_text.count("账本金额为1 HKD。") == 21
    assert [b.type for b in answer.document.blocks].count("table") == 1
    assert not report.issues
    assert runtime.proofs


@pytest.mark.asyncio
async def test_named_scalar_uses_returned_cell_without_constructing_a_new_address():
    runtime = NativeRuntime(engine(n=3)[0])
    item = returned_item(
        await runtime.query(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "total",
                        "source": "entries",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
                "outputs": ["total"],
            }
        ),
        "total",
    )
    item["rows"][0]["amount"] = RuntimeValueCell(
        **{
            k: v
            for k, v in item["rows"][0]["amount"].items()
            if k in {"ref", "value", "datatype", "answer_token"}
        }
    )
    selected = scalar(item, "amount")
    assert selected is item["rows"][0]["amount"]
    # Ordinary field selection fails where the field is read, before an
    # unrelated identity can enter the submitted document.
    with pytest.raises(KeyError, match="value"):
        scalar(item, "value")
    answer = AnswerAttributor.compile(
        raw_markdown=f"合计[value:{selected.ref}]。仍需核实支出用途。",
        evidence=runtime.run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert answer.document.plain_text == "合计6.00 HKD。仍需核实支出用途。"
    assert not report.issues
    assert runtime.proofs


@pytest.mark.asyncio
async def test_table_layout_has_one_owner_even_inside_a_paragraph():
    runtime = NativeRuntime(engine(n=2)[0])
    item = returned_item(
        await runtime.query(
            {"queries": [{"name": "entries", "domain": "transaction"}]}
        ),
        "entries",
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"# 账户明细\n\n[Result](result:{item['ref']})",
        evidence=runtime.run.freeze(),
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert [b.type for b in answer.document.blocks] == ["heading", "table"]
    assert len(answer.document.blocks[1].rows) == 2
    assert not report.issues


@pytest.mark.asyncio
async def test_budget_history_keeps_reporting_currency():
    from vestry.application.services.budget_plan import BudgetAllocationStatistics
    from vestry.ledger.budget_statistics import BudgetStatistics

    statistics = BudgetAllocationStatistics.model_validate(
        BudgetStatistics.calculate(
            monthly_amounts={
                month: Decimal(value)
                for month, value in zip(
                    ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09"],
                    ["10", "20", "30", "90", "100", "107.75"],
                    strict=True,
                )
            },
            currency="HKD",
        )
    )

    async def load(_):
        return {
            "currency": "HKD",
            "month": "2026-10",
            "period_month_count": 1,
            "availability": "available",
            "query_scope": {"ledger_id": "ledger", "reporting_currency": "HKD"},
            "categories": [
                {
                    "category_id": "c1",
                    "category_name": "Dining",
                    "allocated_amount": "100",
                    "spent": "120",
                    "allocation_stats": statistics.model_dump(mode="json"),
                }
            ],
        }

    relation = replace(
        build_catalog(None).resolve("budget", "categories"), execute=load
    )
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )
    item = returned_item(
        await runtime.query(
            {
                "queries": [{"name": "b", "domain": "budget", "view": "categories"}],
                "views": [
                    {
                        "name": "chosen",
                        "source": "b",
                        "columns": [
                            "category_name",
                            "allocated_amount",
                            "spent",
                            "allocation_stats.three_month_average_amount",
                        ],
                    }
                ],
            }
        ),
        "chosen",
    )
    answer = AnswerAttributor.compile_results(
        references=(item["ref"],), evidence=runtime.run.freeze(), layout="records"
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    quantities = [e.quantity for e in answer.attribution.evidence if e.quantity]
    average = next(q for q in quantities if q.decimal_value == Decimal("99.25"))
    assert average.currency == "HKD"
    assert average.entity_scope == "category:c1"
    assert average.temporal_scope == "2026-07/2026-09"
    average_fact = next(e for e in answer.attribution.evidence if e.quantity == average)
    assert average_fact.metadata["budget_scope_name"] == "Dining"
    assert average_fact.metadata["months"] == ["2026-07", "2026-08", "2026-09"]
    assert "99.25 HKD" in answer.document.plain_text
    assert not report.issues
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    replay = verify_answer_snapshot(
        answer,
        interaction_id=runtime.run.run_id,
        source_snapshots=tuple(runtime.proofs),
    )
    assert replay.status == "passed", replay.model_dump_json()
