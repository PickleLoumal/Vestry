from __future__ import annotations

import base64
import json
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.admin import import_cookie as cookie_import


def _encoded_metadata(**overrides) -> str:
    payload = {
        "id": "cookie-row-1",
        "transferBillsId": [],
        "originalRefundBillsId": [],
        "notIncludeBudget": False,
        "notIncludeEI": False,
        "typeIsSystem": False,
        "onlyCard": False,
    }
    payload.update(overrides)
    return base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")


def _row(
    *,
    time_str: str = "2026-03-16 09:07",
    flow: str = "支出",
    cat_1: str = "旅行",
    cat_2: str = "",
    amount_raw: str = "HK$1,184.57",
    currency: str = "HKD",
    memo: str = "Kyoto/2026",
    account: str = "汇财金卡(7486)",
    ledger_tag: str = "固定支出",
    tags: str = "",
    other_raw: str | None = None,
) -> cookie_import.CookieRow:
    return cookie_import.CookieRow(
        time_str=time_str,
        flow=flow,
        cat_1=cat_1,
        cat_2=cat_2,
        amount_raw=amount_raw,
        currency=currency,
        memo=memo,
        account=account,
        ledger_tag=ledger_tag,
        tags=tags,
        other_raw=other_raw or _encoded_metadata(),
    )


def test_decode_cookie_metadata_reads_flags_and_links():
    metadata = cookie_import._decode_cookie_metadata(
        _encoded_metadata(
            id="cookie-abc",
            transferBillsId=["cookie-def"],
            originalRefundBillsId=["cookie-old"],
            notIncludeBudget=True,
            notIncludeEI=True,
        )
    )

    assert metadata.id == "cookie-abc"
    assert metadata.transfer_bill_ids == ("cookie-def",)
    assert metadata.original_refund_bill_ids == ("cookie-old",)
    assert metadata.not_include_budget is True
    assert metadata.not_include_ei is True


def test_build_transfer_payload_uses_fx_exchange_for_cross_currency_pair():
    source_row = _row(
        flow="支出",
        cat_1="转出",
        amount_raw="CN¥100.00",
        currency="CNY",
        memo="换汇到汇丰One",
        account="工商银行",
        other_raw=_encoded_metadata(id="cookie-src", transferBillsId=["cookie-dst"]),
    )
    destination_row = _row(
        flow="收入",
        cat_1="转入",
        amount_raw="HK$107.00",
        currency="HKD",
        memo="来自工商银行",
        account="汇丰One(3197)",
        other_raw=_encoded_metadata(
            id="cookie-dst",
            transferBillsId=["cookie-src"],
            notIncludeBudget=True,
        ),
    )
    source_account = cookie_import.AccountSnapshot(
        id="account-src",
        name="工商银行",
        currency="CNY",
        account_type="asset",
    )
    destination_account = cookie_import.AccountSnapshot(
        id="account-dst",
        name="汇丰One(3197)",
        currency="HKD",
        account_type="asset",
    )

    payload = cookie_import._build_transfer_payload(
        source_row=source_row,
        destination_row=destination_row,
        source_account=source_account,
        destination_account=destination_account,
    )

    assert payload["type"] == "transfer"
    assert payload["entry_kind"] == "fx_exchange"
    assert payload["original_amount"] == Decimal("100.00")
    assert payload["original_currency"] == "CNY"
    assert payload["settled_amount"] == Decimal("107.00")
    assert payload["settled_currency"] == "HKD"
    assert payload["exclude_from_budget"] is True


def test_build_row_payload_marks_foreign_purchase_estimates():
    row = _row(
        amount_raw="¥1680",
        currency="JPY",
        memo="Tokyo Hotel",
        other_raw=_encoded_metadata(
            id="cookie-jpy-1",
            notIncludeBudget=True,
            notIncludeEI=True,
        ),
    )
    account = cookie_import.AccountSnapshot(
        id="account-1",
        name="汇财金卡(7486)",
        currency="HKD",
        account_type="liability",
    )

    payload = cookie_import._build_row_payload(
        row,
        account,
        category_id="category-1",
        settled_amount=Decimal("88.20"),
        estimated_rate=Decimal("0.0525"),
    )

    assert payload["type"] == "expense"
    assert payload["category_id"] == "category-1"
    assert payload["entry_kind"] == "foreign_purchase"
    assert payload["original_amount"] == Decimal("1680")
    assert payload["original_currency"] == "JPY"
    assert payload["settled_amount"] == Decimal("88.20")
    assert payload["settled_currency"] == "HKD"
    assert payload["fx_rate_source"] == "fx_rates_estimate"
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True


def test_build_transfer_payload_rejects_same_currency_mismatch():
    source_row = _row(
        flow="支出",
        cat_1="转出",
        amount_raw="CN¥100.00",
        currency="CNY",
        memo="Transfer to cash",
        account="工商银行",
        other_raw=_encoded_metadata(id="cookie-src", transferBillsId=["cookie-dst"]),
    )
    destination_row = _row(
        flow="收入",
        cat_1="转入",
        amount_raw="CN¥99.00",
        currency="CNY",
        memo="From bank",
        account="现金",
        other_raw=_encoded_metadata(id="cookie-dst", transferBillsId=["cookie-src"]),
    )
    source_account = cookie_import.AccountSnapshot(
        id="account-src",
        name="工商银行",
        currency="CNY",
        account_type="asset",
    )
    destination_account = cookie_import.AccountSnapshot(
        id="account-dst",
        name="现金",
        currency="CNY",
        account_type="asset",
    )

    with pytest.raises(ValueError, match="must match exactly"):
        cookie_import._build_transfer_payload(
            source_row=source_row,
            destination_row=destination_row,
            source_account=source_account,
            destination_account=destination_account,
        )


def test_detect_recurring_candidates_finds_subscription_like_rows():
    rows = [
        _row(
            time_str="2026-02-12 09:00",
            amount_raw="CN¥19.41",
            currency="CNY",
            memo="Spotify Premium",
            cat_1="娱乐",
            account="工商银行",
            other_raw=_encoded_metadata(id="spotify-1"),
        ),
        _row(
            time_str="2026-03-12 09:00",
            amount_raw="CN¥19.41",
            currency="CNY",
            memo="Spotify Premium",
            cat_1="娱乐",
            account="工商银行",
            other_raw=_encoded_metadata(id="spotify-2"),
        ),
        _row(
            time_str="2026-03-13 09:00",
            amount_raw="HK$88.00",
            currency="HKD",
            memo="One-off lunch",
            cat_1="餐饮",
            account="汇丰One(3197)",
            other_raw=_encoded_metadata(id="lunch-1"),
        ),
    ]

    candidates = cookie_import._detect_recurring_candidates(rows)

    assert candidates
    assert candidates[0]["kind"] == "subscription"
    assert "Spotify Premium" in candidates[0]["name"]


def test_build_balance_update_payload_for_unpaired_update_row():
    row = _row(
        flow="支出",
        cat_1="转出",
        amount_raw="CN¥42.93",
        currency="CNY",
        memo="更新余额",
        account="工商银行",
        other_raw=_encoded_metadata(id="balance-fix-1"),
    )
    account = cookie_import.AccountSnapshot(
        id="account-icbc",
        name="工商银行",
        currency="CNY",
        account_type="asset",
    )

    payload = cookie_import._build_balance_update_payload(row, account)

    assert payload["type"] == "expense"
    assert payload["source_account_id"] == "account-icbc"
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True
    assert "cookie_balance_update" not in (payload.get("tags") or [])


def test_normalize_installment_overrides_preserves_zero_regular_payment():
    overrides = cookie_import._normalize_installment_overrides(
        {
            "Kyoto/2026": {
                "amount_basis": "principal_total",
                "amount": "6888.51",
                "fee_basis": "total",
                "fee_amount": "219.06",
                "currency": "HKD",
                "installments_total": 6,
                "start_date": "2026-03-16",
                "regular_payment_amount": 0,
            }
        }
    )

    assert overrides["Kyoto/2026"].regular_payment_amount == Decimal("0")


@pytest.mark.asyncio
async def test_cookie_import_uses_canonical_ledger_resolver() -> None:
    ledger_id = uuid4()

    class _LedgerRepository:
        async def ensure_primary_ledger(self):
            return ledger_id

    resolved = await cookie_import._ensure_primary_ledger(_LedgerRepository())

    assert resolved == str(ledger_id)


@pytest.mark.asyncio
async def test_import_cookie_csv_rejects_duplicate_cookie_ids(monkeypatch):
    duplicate_id = "cookie-dup"
    rows = [
        _row(time_str="2026-03-16 09:07", other_raw=_encoded_metadata(id=duplicate_id)),
        _row(time_str="2026-03-17 09:07", other_raw=_encoded_metadata(id=duplicate_id)),
    ]

    monkeypatch.setattr(cookie_import, "_load_csv", lambda _path: rows)

    result = await cookie_import.import_cookie_csv(
        Path("/tmp/ignored.csv"),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert result["error"] == "Duplicate Cookie ids detected"
    assert result["duplicate_ids"] == [duplicate_id]
