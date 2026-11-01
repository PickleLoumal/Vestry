"""Source identities survive native formatting, not numerical source matching."""

from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.attribution.compiler import AnswerAttributor
from vestry.vql.sdk import ledger_client as lc


def test_coverage_expense_publishes_its_rate_unit_at_the_source():
    rows = extract_balance_evidence(
        {
            "balance": {
                "currency": "HKD",
                "net_worth": "100000",
                "financial_structure": {
                    "liquidity_coverage": {
                        "liquid_assets": "90000",
                        "average_monthly_expense": "25997.4633",
                    }
                },
            }
        }
    )
    expense = next(r for r in rows if r.locator.endswith("average_monthly_expense"))
    liquid = next(r for r in rows if r.locator.endswith("coverage.liquid_assets"))
    assert expense.per_unit == "month"
    assert expense.display_value == "25,997.46 HKD/month"
    assert liquid.per_unit is None
    assert liquid.display_value == "90,000.00 HKD"


@pytest.mark.asyncio
async def test_formatted_quantities_publish_the_same_sources_without_recalculation():
    native = NativeRuntime(engine(n=1)[0])
    definitions = [
        ("balance", "140260.04", "HKD"),
        ("share", "0.930647", "ratio"),
        ("flow", "-2649.03", "HKD/month"),
        ("rate", "-11.345643", "percent"),
    ]
    result = await native.query(
        {
            "inputs": [
                {
                    "name": name,
                    "kind": "assumption",
                    "value": value,
                    "unit": unit,
                    "label": name,
                    "scenario_id": "presentation",
                }
                for name, value, unit in definitions
            ],
            "outputs": [name for name, _, _ in definitions],
        }
    )
    tables = lc._decode_result(result.result)["items"]
    amount, share, flow, rate = [
        lc.scalar(tables[name], "value") for name, _, _ in definitions
    ]
    before = native.run.freeze()
    wording = "完整的解释、建议与2030目标名称保留。"
    text = (
        f"{wording}余额{amount:,.0f},约{amount.format('.1f', scale='万')}。"
        f"占比{share:.1%}。月净现金流{flow:,.0f}。储蓄率{rate:.1%}。"
    )
    answer = AnswerAttributor.compile(raw_markdown=text, evidence=before)
    nodes = [
        n
        for b in answer.document.blocks
        for n in b.inlines
        if n.type == "evidence_value"
    ]
    ids = [
        native.run.reference_index().evidence_for_reference(c.ref).evidence_id
        for c in (amount, amount, share, flow, rate)
    ]
    assert [n.evidence_id for n in nodes] == ids
    assert "140,260 HKD" in answer.document.plain_text
    assert "14.0万 HKD" in answer.document.plain_text
    assert "93.1%" in answer.document.plain_text
    assert "-2,649 HKD/month" in answer.document.plain_text
    assert "-11.3%" in answer.document.plain_text
    assert wording in answer.document.plain_text
    assert amount.value == Decimal("140260.04")
    assert native.run.freeze() == before


def test_factored_row_units_do_not_cross_equal_values():
    def row(ref):
        return {
            "amount": {
                "ref": ref,
                "datatype": "decimal",
                "value": "100",
                "answer_token": f"[value:{ref}]",
            }
        }

    result = lc._decode_result(
        {
            "items": {
                "amounts": {
                    "row_count": {
                        "ref": "count",
                        "datatype": "decimal",
                        "value": "3",
                        "unit": "count",
                    },
                    "columns": {
                        "amount": {
                            "unit": "currency",
                            "evidence": {"per_unit": "month"},
                        }
                    },
                    "rows": [row("v1"), row("v2"), row("v3")],
                    "evidence": {"kind": "observation"},
                    "row_evidence": [
                        [{"columns": ["amount"], "metadata": {"currency": c}}]
                        for c in ["HKD", "USD", "CNY"]
                    ],
                    "cell_evidence": [{}, {}, {"amount": {"per_unit": "year"}}],
                }
            }
        }
    )
    cells = [r["amount"] for r in result["items"]["amounts"]["rows"]]
    assert [f"{c:,.0f}" for c in cells] == [
        "[100 HKD/month](value:v1)",
        "[100 USD/month](value:v2)",
        "[100 CNY/year](value:v3)",
    ]


def test_default_display_names_and_missing_values_stay_unchanged():
    name = lc.RuntimeValueCell("v1", "2030目标", "string")
    value = lc.RuntimeValueCell(
        "v2", Decimal("12.3"), "decimal", "[12.30 HKD](value:v2)", currency="HKD"
    )
    assert f"{name}" == "2030目标"
    assert f"{name:>8}" == "  2030目标"
    assert f"{value}" == value.answer_token
    assert repr(value) == repr(value.answer_token)
    with pytest.raises(ValueError, match="ratio quantity"):
        format(value, ".0%")
