"""One source can be presented at different precisions without new evidence."""

from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributedAnswer, CanonicalQuantity
from vestry.attribution.financial_evidence import format_quantity_reference
from vestry.attribution.validation import validate_attribution


@pytest.mark.asyncio
async def test_per_mention_format_preserves_exact_source_and_all_analysis():
    native = NativeRuntime(engine(n=1)[0])
    result = returned_item(
        await native.query(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "metrics": [{"name": "amount", "expression": "tx.amount * 140247.81"}],
                "outputs": ["amount"],
            }
        ),
        "amount",
    )
    cell = result["rows"][0]["value"]
    wording = "保留任意分析、2030目标和建议, 不能删成指标清单。"
    snapshot = native.run.freeze()
    native_fact = native.run.reference_index().evidence_for_reference(cell["ref"])
    raw = (
        wording
        + value_anchor(cell["ref"])
        + "; 约"
        + value_anchor(
            cell["ref"],
            format_quantity_reference(
                native_fact.quantity, format_spec=",.0f", scale="units"
            ),
        )
        + "; 约"
        + value_anchor(
            cell["ref"],
            format_quantity_reference(
                native_fact.quantity, format_spec=".1f", scale="万"
            ),
        )
    )
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=snapshot)
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid
    # Free analysis remains publishable; its bare year can still be reported by
    # the audit. This change neither suppresses warnings nor binds authored text.
    assert all(i.evidence_id is None for i in report.issues)
    assert wording in answer.document.plain_text
    assert "140,248 HKD" in answer.document.plain_text
    assert "14.0万 HKD" in answer.document.plain_text
    nodes = [
        n
        for b in answer.document.blocks
        for n in b.inlines
        if n.type == "evidence_value"
    ]
    assert len(nodes) == 3
    assert len({n.evidence_id for n in nodes}) == 1
    e = next(
        e for e in answer.attribution.evidence if e.evidence_id == nodes[0].evidence_id
    )
    assert e.quantity.decimal_value == Decimal("140247.81")
    assert e in snapshot.evidence
    assert snapshot == native.run.freeze()
    assert AttributedAnswer.model_validate_json(answer.model_dump_json()) == answer


@pytest.mark.parametrize(
    "value,unit,spec,scale,expected",
    [
        (".1354047", "ratio", ".1%", "units", "13.5%"),
        ("-11.345643", "percent", ".1%", "units", "-11.3%"),
        ("-11.345643", "percent", ".1f", "units", "-11.3%"),
        ("140247.81", "HKD", ",.0f", "units", "140,248 HKD"),
        ("140247.81", "HKD", ".1f", "万", "14.0万 HKD"),
    ],
)
def test_native_decimal_format_uses_quantity_unit(value, unit, spec, scale, expected):
    q = CanonicalQuantity(
        decimal_value=Decimal(value),
        dimension="currency" if unit == "HKD" else "ratio",
        canonical_unit=unit,
        currency="HKD" if unit == "HKD" else None,
    )
    assert format_quantity_reference(q, format_spec=spec, scale=scale) == expected


def test_money_is_not_rendered_as_a_percentage():
    q = CanonicalQuantity(
        decimal_value=Decimal("15"),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
    )
    with pytest.raises(ValueError, match="ratio quantity"):
        format_quantity_reference(q, format_spec=".1%", scale="units")


@pytest.mark.parametrize("dimension,unit", [("scalar", "1"), ("ratio", "ratio")])
@pytest.mark.parametrize("cadence", [None, "month"])
def test_percent_presentation_preserves_numerator_scale_and_cadence(
    dimension, unit, cadence
):
    q = CanonicalQuantity(
        decimal_value=Decimal(".1264595"),
        dimension=dimension,
        canonical_unit=unit,
        per_unit=cadence,
    )
    assert format_quantity_reference(q, format_spec=".1%", scale="units") == (
        "12.6%" + (f"/{cadence}" if cadence else "")
    )


@pytest.mark.asyncio
async def test_rate_reference_publishes_full_analysis_with_unchanged_quantity():
    native = NativeRuntime(engine(n=1)[0])
    result = await native.query(
        {
            "inputs": [
                {
                    "name": "charge",
                    "kind": "assumption",
                    "value": "3000",
                    "unit": "HKD/month",
                    "label": "contract monthly equivalent",
                    "scenario_id": "monthly_budget",
                },
                {
                    "name": "budget",
                    "kind": "assumption",
                    "value": "25000",
                    "unit": "HKD",
                    "label": "budget for one calendar month",
                    "scenario_id": "monthly_budget",
                },
            ],
            "metrics": [{"name": "rate", "expression": "charge.value/budget.value"}],
            "outputs": ["rate"],
        }
    )
    cell = returned_item(result, "rate")["rows"][0]["value"]
    snapshot = native.run.freeze()
    native_fact = native.run.reference_index().evidence_for_reference(cell["ref"])
    raw = (
        "预算消耗速率为"
        + value_anchor(
            cell["ref"],
            format_quantity_reference(
                native_fact.quantity, format_spec=".1%", scale="units"
            ),
        )
        + "; 实际支付仍取决于扣款日期, 保留完整解释。"
    )
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=snapshot)
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid
    assert "12.0%/month" in answer.document.plain_text
    assert "实际支付仍取决于扣款日期, 保留完整解释。" in answer.document.plain_text
    assert snapshot == native.run.freeze()
    assert any(
        e.quantity and e.quantity.per_unit == "month"
        for e in answer.attribution.evidence
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("layout", ["table", "records"])
async def test_result_format_applies_to_quantities_and_preserves_named_cells(layout):
    native = NativeRuntime(engine(n=3)[0])
    result = returned_item(
        await native.query(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [
                    {
                        "name": "selected",
                        "source": "tx",
                        "columns": ["description", "amount"],
                    }
                ],
                "outputs": ["selected"],
            }
        ),
        "selected",
    )
    answer = AnswerAttributor.compile_results(
        references=(result["ref"],),
        evidence=native.run.freeze(),
        layout=layout,
        format_spec=",.0f",
    )
    report = validate_attribution(
        document=answer.document, attribution=answer.attribution
    )
    assert report.is_valid
    assert "Meal 0" in answer.document.plain_text
    assert "Meal 2" in answer.document.plain_text
    assert "3 HKD" in answer.document.plain_text
    assert "3.00 HKD" not in answer.document.plain_text
