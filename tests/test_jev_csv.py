import asyncio
import copy
import json

import httpx
import pytest

from vestry.imports.review_signal_contracts import (
    CSV_READINESS_BLOCKER_CODES,
    CSV_RECURRING_REVIEW_SIGNAL_CODES,
    CSV_REVIEW_ISSUE_CODES,
)
from vestry.jev_csv import engine
from vestry.jev_csv.drafts import build_drafts
from vestry.jev_csv.prompts import choice, field_questions
from vestry.jev_csv.review import CHECKS
from vestry.jev_csv.validation import (
    CLASSIFICATION_CHECKS,
    normalize_amount,
    validate_plans,
    validate_rows,
)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("￥1,234.50", "1234.50"),
        ("0.01", "0.01"),
        ("1,20", None),
        ("NaN", None),
        ("1e3", None),
        ("-2.00", "-2.00"),
        (None, None),
    ],
)
def test_amount_copy_does_not_guess_or_round(value, expected):
    assert normalize_amount(value) == expected


def row(**changes):
    return {
        "source_row": 1,
        "event": "purchase",
        "direction": "expense",
        "is_refund": False,
        "selection": "retain",
        "date": "2026-07-01 12:00:00",
        "amount": "10.00",
        "currency": "CNY",
        "account": "余额",
        "counter_account": "none",
        "category": "Food",
        "budget_tag": "Daily Expenses",
    } | changes


def test_parent_category_is_legal_and_missing_expense_classification_blocks_posting():
    catalog = {"Food": {"type": "expense", "leaf": False}}
    result = validate_rows(
        [row(), row(source_row=2, category="unknown", budget_tag="unknown")], catalog
    )
    assert result["rows"][0]["issues"] == []
    assert result["issue_counts"] == {"missing_category": 1, "missing_budget_tag": 1}
    assert not result["posting_ready"]
    assert (
        "Food"
        in field_questions(1, {"cash": "cash"}, catalog, "expense")["category"][
            "criteria"
        ]
    )


def test_questions_follow_the_selected_event_and_scale_with_accounts():
    accounts = {f"Account {n}": str(n) for n in range(100)}
    categories = {"Meals": {"type": "expense"}, "Salary": {"type": "income"}}
    expense = field_questions(1, accounts, categories, "expense")
    assert set(expense["category"]["criteria"]) == {"Meals", "unknown"}
    assert len(expense["account"]["criteria"]) == 100
    assert "counter_account" not in expense
    income = field_questions(1, accounts, categories, "income")
    assert set(income["category"]["criteria"]) == {"Salary", "unknown"}
    assert "budget_tag" not in income
    transfer = field_questions(1, accounts, categories, "transfer")
    assert set(transfer) == {"account", "counter_account", "selection"}
    assert (
        transfer["account"]["criteria"]
        == transfer["counter_account"]["criteria"]
        == accounts
    )
    assert set(field_questions(1, accounts, categories, "no_posting")) == {"selection"}


def test_refund_is_preserved_and_not_approved_as_ordinary_income():
    original = row(
        event="refund_received", direction="income", is_refund=True, category="unknown"
    )
    before = copy.deepcopy(original)
    result = validate_rows([original], {})
    assert original == before
    assert result["issue_counts"] == {
        "missing_category": 1,
        "refund_write_mapping_required": 1,
    }


def test_alias_transfer_and_excluded_cash_fail():
    result = validate_rows(
        [
            row(
                event="own_transfer",
                direction="transfer",
                counter_account="账户余额(个人余额)",
                category="none",
                selection="exclude_nonmovement",
            )
        ],
        {},
    )
    assert result["issue_counts"] == {
        "monetary_event_excluded": 1,
        "same_transfer_account": 1,
    }


def test_income_choice_does_not_override_explicit_source_expense():
    result = validate_rows(
        [
            row(
                event="receipt",
                direction="income",
                source_direction="支出",
                category="unknown",
            )
        ],
        {},
    )
    assert "explicit_source_direction_conflict" in result["issue_counts"]


def test_nonmovement_does_not_require_fictional_money_fields():
    result = validate_rows(
        [
            row(
                event="authorization_hold",
                direction="no_posting",
                selection="exclude_nonmovement",
                amount="0",
                currency="unknown",
                account="unknown",
                category="none",
            )
        ],
        {},
    )
    assert result["issue_counts"] == {}


def test_zero_purchase_exclusion_is_not_a_lost_cash_movement():
    result = validate_rows([row(amount="0.00", selection="exclude_nonmovement")], {})
    assert result["issue_counts"] == {}


def test_catalog_complete_and_provider_options_never_truncated():
    assert set(CLASSIFICATION_CHECKS).isdisjoint(CHECKS)
    assert CHECKS.keys() | set(CLASSIFICATION_CHECKS) | {"ledger_rejected"} == (
        CSV_READINESS_BLOCKER_CODES
        | CSV_RECURRING_REVIEW_SIGNAL_CODES
        | CSV_REVIEW_ISSUE_CODES
    )
    with pytest.raises(ValueError, match="silently truncated"):
        choice("choose", {str(i): i for i in range(256)})


def test_draft_preserves_refund_and_requires_real_identity():
    source = row(
        event="refund_received",
        direction="income",
        is_refund=True,
        description="退款",
        external_id="original-id",
        notes="",
    )
    draft = build_drafts([source], [], "source-hash", "2026-09-20")
    result = draft["transactions"][0]
    assert result["is_refund"] is True
    assert result["proposed_fields"]["source_account_id"] is None
    assert "is_refund" not in result["proposed_fields"]
    assert "refund_write_mapping" in result["required_resolution"]
    assert result["ready_to_submit"] is False


@pytest.mark.parametrize("bad_answers", [{}, {"header": {"choice": "999"}}])
def test_provider_cannot_drop_or_invent_answers(tmp_path, monkeypatch, bad_answers):
    source = tmp_path / "bill.csv"
    source.write_text("date,amount\n2026-07-01,1.00\n")
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, json={"answers": bad_answers})
    )
    monkeypatch.setattr(
        engine.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=transport, **kwargs),
    )
    with pytest.raises(ValueError, match=r"answers|candidate"):
        asyncio.run(
            engine.run_import(
                source,
                tmp_path / "out",
                "test-secret",
                as_of="2026-09-20",
            )
        )


def test_installment_requires_terms_and_supported_frequency():
    plan = {
        "candidate": 1,
        "plan_kind": "installment",
        "frequency": "quarterly",
        "proposed_amount": "100",
        "anchor_date": "unknown",
        "currency": "CNY",
        "timezone": "unknown",
        "amount_basis": "unknown",
        "fee_basis": "total",
        "fee_amount": "unknown",
        "installments_total": "unknown",
        "installments_paid": "unknown",
        "creation_readiness": "ready",
    }
    result = validate_plans([plan])
    missing = result["plans"][0]["missing"]
    assert {
        "recurring_frequency",
        "recurring_schedule",
        "recurring_fee_amount",
        "recurring_installments_total",
        "recurring_installments_paid",
        "model_readiness_overclaim",
    } <= set(missing)
    assert result["creation_ready"] == 0


@pytest.mark.parametrize(
    "source_date, expected_date",
    [
        ("2026-07-01", "2026-07-01"),
        ("20260701T120000", "2026-07-01"),
        ("2026W011T120000", "2025-12-29"),
        ("2026-07-01T00:30:00+08:00", "2026-07-01"),
        ("2026-02-30", None),
    ],
)
def test_full_workflow_uses_selected_event_and_report_currency(
    tmp_path, monkeypatch, source_date, expected_date
):
    source = tmp_path / "bill.csv"
    source.write_text(
        "date,description,amount,account,merchant,id,status\n"
        f"{source_date},午饭,10.00,余额,餐馆,123,交易成功\n"
    )
    observed = []

    def respond(request):
        body = json.loads(request.content)
        observed.append(body)
        answers = {}
        for key, q in body["questions"].items():
            candidates = q["criteria"]
            if "plan_kind" in body["questions"]:
                if key == "anchor_date":
                    assert set(candidates) == {"unknown"} | (
                        {expected_date} if expected_date else set()
                    )
                    assert body["state"]["contract"]["source_end"] == expected_date
                    selected = expected_date or "unknown"
                else:
                    selected = {
                        "plan_kind": "subscription",
                        "frequency": "monthly",
                        "proposed_amount": "10.00",
                        "currency": "CNY",
                        "account": "余额",
                        "timezone": "Asia/Shanghai",
                        "creation_readiness": "needs_confirmation",
                        "schedule_evidence": "ambiguous",
                    }.get(key, "unknown")
            elif key == "0" and "subscription" in candidates:
                selected = "subscription"
            elif key == "header":
                selected = "0"
            elif key in (
                "date",
                "description",
                "amount",
                "account",
                "counterparty",
                "external_id",
                "source_status",
            ):
                selected = {
                    "counterparty": "merchant",
                    "external_id": "id",
                    "source_status": "status",
                }.get(key, key)
            elif "Not supplied" in candidates.values():
                selected = "none"
            elif key == "currency" or (
                key.endswith("_currency") and "CNY" in candidates
            ):
                selected = "CNY"
            elif key.endswith("_event"):
                selected = "purchase"
            elif key.endswith("_recurring_hint"):
                selected = "ordinary"
            elif key.endswith("_funding_shape"):
                selected = "single_account"
            elif key == "r1_account":
                assert body["state"]["records"]["1"]["selected"]["event"] == "purchase"
                assert body["state"]["source_money"]["currency"] == "CNY"
                selected = "余额"
            elif key.endswith("_category") and "Food" in candidates:
                selected = "Food"
            elif key.endswith("_budget_tag") and "Daily Expenses" in candidates:
                selected = "Daily Expenses"
            elif key.endswith("_selection"):
                selected = "retain"
            elif "issue" in candidates:
                selected = "unknown"
            else:
                selected = "none"
            assert selected in candidates, (key, selected)
            answers[key] = {"choice": selected, "confidence": 0.9}
        return httpx.Response(
            200, json={"answers": answers, "model": "test", "usage": {}}
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        engine.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw),
    )
    result = asyncio.run(
        engine.run_import(source, tmp_path / "out", "test-secret", as_of="2026-09-20")
    )
    assert len(result["transactions"]) == 1
    assert result["summary"]["ledger_written"] is False
    assert result["summary"]["csv_importer_used"] is False
    draft = json.loads((tmp_path / "out" / "vestry-drafts.json").read_text())
    transaction = draft["transactions"][0]
    assert transaction["proposed_fields"]["date"] == expected_date
    assert transaction["proposed_fields"]["tags"] == ["Daily Expenses"]
    assert transaction["source_time"] == source_date
    assert transaction["ready_to_submit"] is False
    assert (
        draft["recurring"][0]["proposed_fields"]["schedule"]["subscription_date"]
        == expected_date
    )
    validation = json.loads((tmp_path / "out" / "validation.json").read_text())
    assert ("invalid_date" in validation["rows"]["issue_counts"]) == (
        expected_date is None
    )
    review = json.loads((tmp_path / "out" / "jev-review.json").read_text())
    statuses = review["rows"][0]["readiness_checks"]
    assert statuses["missing_category"] == statuses["missing_budget_tag"] == "pass"
    assert statuses["category_type_mismatch"] == "pass"
    assert statuses["ledger_rejected"] == "not_applicable"
    assert not any(
        f"r1_{code}" in call["questions"]
        for call in observed
        for code in (*CLASSIFICATION_CHECKS, "ledger_rejected")
    )
    assert all(
        "test-secret" not in p.read_text() for p in (tmp_path / "out").rglob("*.json")
    )
    with pytest.raises(ValueError, match="empty"):
        asyncio.run(
            engine.run_import(
                source, tmp_path / "out", "test-secret", as_of="2026-09-20"
            )
        )
