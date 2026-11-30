from __future__ import annotations

import pytest

from vestry.attribution.scope import (
    formula_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.attribution.user_evidence import (
    user_quantity_evidence,
)


@pytest.mark.parametrize(
    "query", ["现金50000", "现金50000 CNY", "年利率6%", "按30天计算"]
)
def test_model_projection_distinguishes_unknown_text_from_measured_scalars(query):
    from vestry.attribution.references import model_evidence_cell

    (draft,) = user_quantity_evidence(query)
    item = draft.model_dump(mode="json")
    before = draft.quantity.model_dump(mode="json")
    cell = model_evidence_cell("v1", item)
    assert cell["per_unit"] == "unspecified_in_literal_text"
    if draft.quantity.dimension == "scalar":
        assert cell["dimension"] == "unspecified"
        assert cell["unit"] == "unspecified"
    else:
        assert cell["dimension"] == draft.quantity.dimension
        assert cell["unit"] == draft.quantity.canonical_unit
    assert item["quantity"] == before


def test_structured_scalar_and_period_total_retain_complete_model_identities():
    from vestry.attribution.references import model_evidence_cell

    for dimension, unit in (("scalar", "1"), ("currency", "HKD")):
        item = {
            "quantity": {
                "dimension": dimension,
                "canonical_unit": unit,
                "per_unit": None,
            },
            "display_value": "1",
            "metadata": {},
        }
        cell = model_evidence_cell("v1", item)
        assert cell["dimension"] == dimension
        assert cell["unit"] == unit
        assert "per_unit" not in cell


@pytest.mark.parametrize(
    "query,dimension",
    [
        ("本月预算16000", "scalar"),
        ("房租只付1500块", "scalar"),
        ("本月支出有10笔", "count"),
        ("预算分成3类", "scalar"),
        ("收入增长15", "scalar"),
    ],
)
def test_context_does_not_assign_a_currency_to_untyped_text(query, dimension):
    (draft,) = user_quantity_evidence(
        query,
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    assert draft.quantity.dimension == dimension
    assert draft.quantity.currency is None
    assert "unit_inference_source" not in draft.metadata
    assert "scope_payload" not in draft.metadata


@pytest.mark.parametrize(
    "text,dimension,unit",
    [
        ("提高3个百分点", "percentage", "percentage_point"),
        ("3 pp", "percentage", "percentage_point"),
        ("共3笔", "count", "count"),
        ("3 items", "count", "count"),
        ("3倍", "ratio", "ratio"),
        ("3 times", "ratio", "ratio"),
        ("3 quarter", "duration", "quarter"),
        ("3 quarters", "duration", "quarter"),
    ],
)
def test_explicit_user_units_survive_source_capture_and_model_projection(
    text, dimension, unit
):
    from decimal import Decimal

    from vestry.attribution.references import model_evidence_cell
    from vestry.attribution.source_locator import resolve_source_locator
    from vestry.runtime.loop.source_evidence import current_turn_evidence_sources

    (source,) = current_turn_evidence_sources(
        query=text,
        reporting_currency="HKD",
        ledger_id="ledger-1",
        automation_trigger_evidence=(),
    )
    (draft,) = source.drafts
    assert draft.quantity.decimal_value == Decimal("3")
    assert draft.quantity.dimension == dimension
    assert draft.quantity.canonical_unit == unit
    assert draft.quantity.currency is None
    assert "scope_payload" not in draft.metadata
    assert resolve_source_locator(source.content.payload, draft.locator)[0] == (
        draft.metadata["source_quote"]
    )
    start = draft.metadata["source_start_byte"]
    end = draft.metadata["source_end_byte"]
    assert text.encode()[start:end].decode() == draft.metadata["source_quote"]
    cell = model_evidence_cell("v1", draft.model_dump(mode="json"))
    assert cell["dimension"] == dimension
    assert cell["unit"] == unit


def test_equal_user_amounts_keep_independent_source_spans() -> None:
    drafts = user_quantity_evidence(
        "预算16000，实际支出16000",  # noqa: RUF001
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert len(drafts) == 2
    assert [draft.locator for draft in drafts] == [
        "/user-query/bytes/6:11",
        "/user-query/bytes/26:31",
    ]


def test_rank_is_not_a_user_quantity() -> None:
    assert not user_quantity_evidence("餐饮预算排名第2")


def test_untyped_money_requires_an_exact_reporting_ledger_identity() -> None:
    (draft,) = user_quantity_evidence(
        "预算16000",
        reporting_currency="HKD",
    )

    assert draft.quantity is not None
    assert draft.quantity.dimension == "scalar"


def test_card_last4_is_an_identifier_not_a_quantity() -> None:
    assert (
        user_quantity_evidence(
            "账户：HSBC Mastercard ···3197（尾号 3197）",  # noqa: RUF001
            reporting_currency="HKD",
            reporting_ledger_id="ledger-1",
        )
        == ()
    )


def test_explicit_money_uses_selected_ledger_scope_without_currency_inference() -> None:
    (draft,) = user_quantity_evidence(
        "预算 CHF 16000",
        reporting_ledger_id="ledger-1",
    )

    assert draft.quantity is not None
    assert draft.quantity.currency == "CHF"
    assert draft.metadata["scope_payload"] == {
        "entity_scope": "ledger:ledger-1",
        "input_currency": "CHF",
        "ledger_id": "ledger-1",
        "scope_kind": "user_input",
    }


def test_user_budget_scope_can_compare_with_same_ledger_financial_scope() -> None:
    (budget,) = user_quantity_evidence(
        "本月预算16000 HKD",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    ledger_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-07-01", "end_date": "2026-07-27"},
        }
    )

    comparison = formula_scope_payload(
        [
            {
                **budget.metadata["scope_payload"],
                "scope_fingerprint": budget.metadata["scope_fingerprint"],
            },
            ledger_scope,
        ],
    )

    assert comparison is not None
    assert comparison["ledger_id"] == "ledger-1"
    assert comparison["scope_kind"] == "formula_composition"


@pytest.mark.parametrize(
    "query",
    [
        "目标储蓄率15%",
        "当前储蓄率15%",
        "计划把储蓄率提高到15%",
        "Expense cap is HKD 800",
        "实际支出已从 HKD 1000 降到 HKD 800",
    ],
)
def test_literal_source_proof_does_not_claim_a_semantic_classification(query):
    from vestry.attribution.source_locator import resolve_source_locator
    from vestry.attribution.user_evidence import user_query_source_payload

    source = user_query_source_payload(query)
    for draft in user_quantity_evidence(query):
        assert draft.quantity.semantic_role == "observation"
        assert "semantic_classifier" not in draft.metadata
        assert (
            draft.metadata["source_quote"]
            == resolve_source_locator(source, draft.locator)[0]
        )
        start, end = (
            draft.metadata["source_start_byte"],
            draft.metadata["source_end_byte"],
        )
        assert query.encode()[start:end].decode() == draft.metadata["source_quote"]
        assert (
            resolve_source_locator(source, draft.metadata["source_text_locator"])[0]
            == query
        )


def test_calendar_month_ranges_are_not_financial_quantities():
    from vestry.attribution.quantity_parser import parse_visible_quantities

    for calendar in (
        "7-8月",
        "7月至8月",
        "7–8 月",  # noqa: RUF001
        "7月到8月",
        "11—12月",
        "2026 年 7 月 1 日到 9 月 30 日",
        "9月1日至30日",
        "9月1至30日",
        "8月31日到9月30日",
        "7、8、9月",
        "8 和 9 月",
        "7月及8月",
        "2026年7–9月",  # noqa: RUF001
        "2026年7月到9月",
        "2026年7、8、9月",
        "2026年7月1日至8月31日",
        "6 月 13/20/21 日",
        "6月13/20/21日",
        "6月1/15号",
        "每月 2 日",
        "每月18–23日",  # noqa: RUF001
        "每月1、15号",
        "on the 2nd of each month",
        "the 25th of every month",
    ):
        parsed = parse_visible_quantities(f"{calendar}支出 100 HKD")
        assert len(parsed) == 1
        assert parsed[0].surface == "100 HKD"
    for duration in ("7-8个月", "7至8个月", "7-8 HKD", "7-8天"):
        assert len(parse_visible_quantities(duration)) == 2
    for quantity in ("2026 HKD", "7.2%", "2026年7.2%", "每月2日元", "2日内付款"):
        assert parse_visible_quantities(quantity)
    for ordinal in (
        "第1步",
        "第 1 至 3 步",
        "第2、4项",
        "第 3 个月",
        "第1、2个月",
        "第25笔",
        "第2次",
    ):
        parsed = parse_visible_quantities(f"{ordinal}减少100 HKD，共3项")  # noqa: RUF001
        assert [item.surface for item in parsed] == ["100 HKD", "3项"]
    parsed = parse_visible_quantities(
        "来源 3590fac5-be12-4827-ba1f-ff2621315f78 的金额 100 HKD"
    )
    assert [item.surface for item in parsed] == ["100 HKD"]


@pytest.mark.parametrize(
    "text",
    [
        "rollout_summaries/2026-09-28T16-36-50-AHH7-gift_planning.md",
        "rollout_summaries/2026-09-28T16-36-50-CMZ1-cashflow.md",
        "AHH 7",
        "invoice ABC123",
        "try 5 options",
        "all 3 items",
    ],
)
def test_identifier_text_never_becomes_an_unsupported_currency(text: str) -> None:
    drafts = user_quantity_evidence(
        text, reporting_currency="HKD", reporting_ledger_id="ledger-1"
    )
    assert all(draft.quantity.currency is None for draft in drafts)
    assert all("scope_payload" not in draft.metadata for draft in drafts)


def test_explicit_currencies_use_the_shared_iso_catalog_and_exact_source() -> None:
    from vestry.attribution.source_locator import resolve_source_locator
    from vestry.attribution.user_evidence import user_query_source_payload
    from vestry.ledger.currencies import supported_currency_codes

    for currency in supported_currency_codes():
        query = f"Budget {currency} 100"
        (draft,) = user_quantity_evidence(query, reporting_ledger_id="ledger-1")
        assert draft.quantity.currency == currency
        assert draft.metadata["scope_payload"]["input_currency"] == currency
        assert (
            resolve_source_locator(user_query_source_payload(query), draft.locator)[0]
            == draft.metadata["source_quote"]
        )


@pytest.mark.parametrize("text,currency", [("hkd500", "HKD"), ("usd 100", "USD")])
def test_existing_lowercase_currency_aliases_remain_explicit(text, currency):
    (draft,) = user_quantity_evidence(text)
    assert draft.quantity.currency == currency


@pytest.mark.parametrize(
    "identifier",
    [
        "7t",
        "12abc",
        "42_name",
        "R2D2",
        "账单文件(20250701-20260701)",
        "导出（20250701_20260701）",
    ],
)
def test_identifier_digits_do_not_become_financial_quantities(identifier):
    from vestry.attribution.quantity_parser import parse_visible_quantities

    values = parse_visible_quantities(f"{identifier}，支出100 CNY，共3笔。")
    assert [v.decimal_value for v in values] == [100, 3]


@pytest.mark.parametrize(
    "text",
    ["7USD", "7months", "7k", "预算20250701", "100 CNY", "7%", "20251301-20261401"],
)
def test_identifier_filter_keeps_real_quantities(text):
    from vestry.attribution.quantity_parser import parse_visible_quantities

    assert parse_visible_quantities(text)


def test_slash_separated_prices_are_not_calendar_day_lists():
    from vestry.attribution.quantity_parser import parse_visible_quantities

    assert parse_visible_quantities("6月账单金额13/20/21 CNY")
    assert parse_visible_quantities("6月13/20/21日元")
    assert parse_visible_quantities("6月13/20/999日")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "1月 19,166 / 2月 26,504 / 3月 57,979 / 4月 27,962 / "
            "5月 60,566 / 6月 46,007 / 7月 43,317 / 8月 17,059 / 9月 17,617",
            [
                "19,166", "26,504", "57,979", "27,962", "60,566",
                "46,007", "43,317", "17,059", "17,617",
            ],
        ),
        ("1 月 23,100，3 月 44,400，6 月 48,200", ["23,100", "44,400", "48,200"]),  # noqa: RUF001
        ("7 月 8、8 月 0、9 月 0、10 月 0", ["8", "0", "0", "0"]),
        ("1月19.50元，2月3.5%", ["19.50", "3.5%"]),  # noqa: RUF001
        ("1月19日支付19,166元", ["19,166"]),
    ],
)
def test_month_labels_do_not_hide_financial_values_as_implicit_days(text, expected):
    from vestry.attribution.quantity_parser import parse_visible_quantities

    assert [item.surface for item in parse_visible_quantities(text)] == expected


def test_monthly_amounts_and_counts_are_preserved_without_source_guessing():
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.run import AttributionRun

    text = "月度支出：1月19,166，2月26,504。导入笔数：7月8、8月0。"  # noqa: RUF001
    prepared = AnswerAttributor.prepare(
        raw_markdown=text,
        evidence=AttributionRun.open(run_id="monthly", session_id="monthly").freeze(),
    )
    assert prepared.finish().document.plain_text == text


def test_short_statement_date_range_is_calendar_but_arithmetic_is_not():
    from vestry.attribution.quantity_parser import parse_visible_quantities

    for calendar in (
        "9-6 至 10-6 期间",
        "9-6到10-6账期",
        "09-06 → 10-06 期間",
        "2026\u201110\u201106",
        "2026\u201010\u201006",
    ):
        parsed = parse_visible_quantities(f"这张账单在 {calendar}结转了 1981.30 CNY")
        assert [q.surface for q in parsed] == ["1981.30 CNY"]
    for arithmetic in ("9-6 元", "9-6 至 10-6 CNY", "13-6 至 14-6 期间"):
        assert parse_visible_quantities(arithmetic)


@pytest.mark.parametrize(
    "prefix,suffix,expected",
    [
        ("", "%", "49.652323257048729551959444791628476910"),
        ("-", "", "-49.652323257048729551959444791628476910"),
        ("", "k", "49652.323257048729551959444791628476910"),
    ],
)
def test_visible_decimal_parsing_is_exact_beyond_default_context(
    prefix, suffix, expected
):
    from decimal import Decimal, localcontext

    from vestry.attribution.quantity_parser import parse_visible_quantities

    with localcontext() as context:
        context.prec = 6
        parsed = parse_visible_quantities(
            f"{prefix}49.652323257048729551959444791628476910{suffix}"
        )
    assert len(parsed) == 1
    assert parsed[0].decimal_value == Decimal(expected)
