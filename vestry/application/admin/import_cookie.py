"""
Normalize Cookie CSV data into the live ledger with journal-first writes.
"""

from __future__ import annotations

import base64
import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from sqlalchemy import select

from vestry.application.services.installments import build_preview
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    InstallmentConfirmationModel,
    InstallmentModel,
    TransactionModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.repositories.ledger import LedgerRepository

KNOWN_LIABILITY_ACCOUNTS = {"京东白条", "花呗", "汇财金卡(7486)"}
KNOWN_ACCOUNT_CURRENCIES = {
    "汇丰One(3197)": "HKD",
    "汇财金卡(7486)": "HKD",
    "工商银行": "CNY",
    "京东白条": "CNY",
    "花呗": "CNY",
}
TRANSFER_SOURCE_CATEGORIES = {"转出", "还款", "充值"}
RECURRING_KEYWORDS = {
    "spotify",
    "google one",
    "icloud",
    "youtube",
    "netflix",
    "claude",
    "chatgpt",
    "apple music",
}
INSTALLMENT_KEYWORDS = {
    "install",
    "分期",
    "macbook",
    "lg 4k",
    "iphone",
    "ipad",
    "airpods",
    "camera",
}
GENERIC_CANDIDATE_NAMES = {
    "旅行",
    "餐饮",
    "交通",
    "礼物",
    "早餐",
    "午餐",
    "晚餐",
}


@dataclass(frozen=True)
class CookieMetadata:
    id: str | None
    transfer_bill_ids: tuple[str, ...] = ()
    original_refund_bill_ids: tuple[str, ...] = ()
    not_include_budget: bool = False
    not_include_ei: bool = False
    type_is_system: bool = False
    only_card: bool = False


@dataclass(frozen=True)
class AccountSnapshot:
    id: str
    name: str
    currency: str
    account_type: str


@dataclass(frozen=True)
class InstallmentContractOverride:
    name: str
    original_amount: Decimal
    fee_total: Decimal
    installments_total: int
    settle_date: date
    first_due_date: date
    first_payment_date: date
    frequency: str = "monthly"
    currency: str | None = None
    installment_amount: Decimal | None = None
    auto_post: bool = False
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    notes: str | None = None


@dataclass(frozen=True)
class CookieRow:
    """Parsed Cookie CSV row plus raw metadata payload."""

    time_str: str
    flow: str
    cat_1: str
    cat_2: str
    amount_raw: str
    currency: str
    memo: str
    account: str
    ledger_tag: str
    tags: str
    other_raw: str = ""

    @property
    def tx_datetime(self) -> datetime | None:
        try:
            return datetime.strptime(self.time_str.strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            return None

    @property
    def tx_date(self) -> date | None:
        tx_dt = self.tx_datetime
        return tx_dt.date() if tx_dt is not None else None

    @property
    def amount(self) -> Decimal | None:
        s = self.amount_raw.replace(",", "").strip()
        s = re.sub(r"^[HKCN¥$€£]+\s*", "", s, flags=re.I)
        try:
            return Decimal(s)
        except (InvalidOperation, ValueError):
            return None

    @property
    def tx_type(self) -> str:
        return "income" if self.flow == "收入" else "expense"

    @property
    def metadata(self) -> CookieMetadata:
        return _decode_cookie_metadata(self.other_raw)

    @property
    def cookie_id(self) -> str:
        return self.metadata.id or _fallback_cookie_id(self)

    @property
    def external_ref(self) -> str:
        return f"cookie:{self.cookie_id}"

    @property
    def is_transfer_like(self) -> bool:
        return self.cat_1 in {"转入", "转出", "还款", "充值"}

    @property
    def is_source_like_transfer(self) -> bool:
        if self.cat_1 in TRANSFER_SOURCE_CATEGORIES:
            return True
        if self.cat_1 == "转入":
            return False
        return self.flow == "支出"

    @property
    def description(self) -> str:
        return self.memo or _category_name(self)


def _decode_cookie_metadata(raw: str) -> CookieMetadata:
    if not raw:
        return CookieMetadata(id=None)
    try:
        decoded = base64.b64decode(raw).decode("utf-8")
        payload = json.loads(decoded)
    except Exception:
        return CookieMetadata(id=None)
    return CookieMetadata(
        id=str(payload.get("id")).strip() if payload.get("id") else None,
        transfer_bill_ids=tuple(
            str(item).strip()
            for item in (payload.get("transferBillsId") or [])
            if str(item).strip()
        ),
        original_refund_bill_ids=tuple(
            str(item).strip()
            for item in (payload.get("originalRefundBillsId") or [])
            if str(item).strip()
        ),
        not_include_budget=bool(payload.get("notIncludeBudget", False)),
        not_include_ei=bool(payload.get("notIncludeEI", False)),
        type_is_system=bool(payload.get("typeIsSystem", False)),
        only_card=bool(payload.get("onlyCard", False)),
    )


def _parse_currency(raw: str) -> str:
    ccy = (raw or "HKD").upper().strip()
    if ccy in {"HK$", "HKD"}:
        return "HKD"
    if ccy in {"CN¥", "CNY"}:
        return "CNY"
    if ccy in {"$", "USD"}:
        return "USD"
    if ccy in {"¥", "JPY"}:
        return "JPY"
    if len(ccy) == 3 and ccy.isalpha():
        return ccy
    return "HKD"


def _load_csv(path: Path) -> list[CookieRow]:
    rows: list[CookieRow] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header_row = None
        for record in reader:
            if record and "时间" in str(record[0]):
                header_row = record
                break
        if header_row is None:
            return rows

        idx = {header.strip(): i for i, header in enumerate(header_row)}
        time_i = idx.get("时间", 0)
        flow_i = idx.get("收支", 1)
        cat1_i = idx.get("一级分类", 2)
        cat2_i = idx.get("二级分类", 3)
        amt_i = idx.get("金额", 4)
        ccy_i = idx.get("币种", 5)
        memo_i = idx.get("备注", 6)
        acc_i = idx.get("卡包", 7)
        ledger_tag_i = idx.get("账本标签", 8)
        tags_i = idx.get("普通标签", 9)
        other_i = idx.get("其他", 10)

        for record in reader:
            if len(record) < 8:
                continue
            rows.append(
                CookieRow(
                    time_str=record[time_i] if time_i < len(record) else "",
                    flow=(record[flow_i] if flow_i < len(record) else "").strip(),
                    cat_1=(record[cat1_i] if cat1_i < len(record) else "").strip(),
                    cat_2=(record[cat2_i] if cat2_i < len(record) else "").strip(),
                    amount_raw=(record[amt_i] if amt_i < len(record) else "").strip(),
                    currency=_parse_currency(record[ccy_i] if ccy_i < len(record) else ""),
                    memo=(record[memo_i] if memo_i < len(record) else "").strip(),
                    account=(record[acc_i] if acc_i < len(record) else "").strip(),
                    ledger_tag=(record[ledger_tag_i] if ledger_tag_i < len(record) else "").strip() or "默认",
                    tags=(record[tags_i] if tags_i < len(record) else "").strip(),
                    other_raw=(record[other_i] if other_i < len(record) else "").strip(),
                )
            )
    rows.sort(key=_row_sort_key)
    return rows


async def _ensure_primary_ledger(ledger_repo: LedgerRepository) -> str:
    all_ledgers = await ledger_repo.list_ledgers()
    items = all_ledgers if isinstance(all_ledgers, list) else []
    if items:
        preferred = next((item for item in items if item.get("name") == "Primary Ledger"), None)
        chosen = preferred or items[-1]
        return chosen["id"]
    created = await ledger_repo.create_ledger(name="Primary Ledger", base_currency="HKD")
    return created["id"]


def _semantic_tag(ledger_tag: str) -> str | None:
    normalized = (ledger_tag or "").strip()
    return normalized or None


def _merge_tags(raw_tags: str, ledger_tag: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()

    if raw_tags:
        for part in re.split(r"[;,，、]", raw_tags):
            normalized = part.strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                out.append(normalized)

    semantic = _semantic_tag(ledger_tag)
    if semantic and semantic not in seen:
        seen.add(semantic)
        out.append(semantic)

    return out


def _merge_row_tags(*rows: CookieRow) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for tag in _merge_tags(row.tags, row.ledger_tag):
            if tag not in seen:
                seen.add(tag)
                merged.append(tag)
    return merged


def _row_tags(row: CookieRow) -> list[str]:
    tags = _merge_tags(row.tags, row.ledger_tag)
    for refund_id in row.metadata.original_refund_bill_ids:
        refund_tag = f"cookie_refund_of:{refund_id}"
        if refund_tag not in tags:
            tags.append(refund_tag)
    return tags


def _fallback_cookie_id(row: CookieRow) -> str:
    raw = f"{row.time_str}|{row.account}|{row.amount_raw}|{row.memo}|{row.flow}"
    normalized = re.sub(r"[^A-Za-z0-9]+", "-", raw).strip("-")
    return normalized or "cookie-fallback"


def _category_name(row: CookieRow) -> str:
    if row.cat_2:
        return f"{row.cat_1} / {row.cat_2}"
    return row.cat_1 or "未分类"


def _row_sort_key(row: CookieRow) -> tuple[datetime, str]:
    return row.tx_datetime or datetime.min, row.cookie_id


def _normalize_transaction_type(tx_type: str | None) -> str:
    normalized = (tx_type or "expense").strip().lower()
    if normalized in {"withdrawal", "expense"}:
        return "expense"
    if normalized in {"deposit", "income"}:
        return "income"
    return "transfer"


def _normalize_description(description: str | None) -> str:
    return (description or "").strip()


def _quantize_rate(rate: Decimal) -> Decimal:
    return Decimal(str(rate)).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)


def _desired_account_type(name: str, existing_role: str | None = None) -> str:
    if name in KNOWN_LIABILITY_ACCOUNTS:
        return "liability"
    if existing_role:
        return existing_role
    return "asset"


def _preferred_account_currency(
    name: str,
    currency_counter: Counter[str],
    existing_currency: str | None = None,
) -> str:
    if existing_currency:
        return existing_currency.upper()
    if name in KNOWN_ACCOUNT_CURRENCIES:
        return KNOWN_ACCOUNT_CURRENCIES[name]
    if currency_counter:
        return str(currency_counter.most_common(1)[0][0]).upper()
    return "HKD"


def _build_row_payload(
    row: CookieRow,
    account: AccountSnapshot,
    *,
    settled_amount: Decimal | None = None,
    estimated_rate: Decimal | None = None,
) -> dict[str, Any]:
    if row.tx_date is None or row.amount is None:
        raise ValueError("Cookie row is missing date or amount")

    tx_type = row.tx_type
    payload: dict[str, Any] = {
        "type": tx_type,
        "amount": row.amount,
        "currency": row.currency,
        "description": row.description,
        "date": row.tx_date.isoformat(),
        "transaction_date": row.tx_date.isoformat(),
        "category_name": _category_name(row),
        "tags": _row_tags(row),
        "source_type": "cookie_csv",
        "source_id": row.cookie_id,
        "external_ref": row.external_ref,
        "exclude_from_budget": row.metadata.not_include_budget,
        "exclude_from_ei": row.metadata.not_include_ei,
    }
    if tx_type == "income":
        payload["destination_account_id"] = account.id
    else:
        payload["source_account_id"] = account.id

    if account.currency.upper() != row.currency.upper():
        if settled_amount is None or estimated_rate is None:
            raise ValueError("Cross-currency Cookie rows require settled_amount and estimated_rate")
        payload.update(
            {
                "entry_kind": "foreign_purchase" if tx_type == "expense" else "income",
                "original_amount": row.amount,
                "original_currency": row.currency,
                "settled_amount": settled_amount,
                "settled_currency": account.currency,
                "executed_fx_rate": _quantize_rate(estimated_rate),
                "fx_rate_source": "fx_rates_estimate",
            }
        )
    return payload


def _is_balance_update_row(row: CookieRow) -> bool:
    return row.description == "更新余额"


def _build_balance_update_payload(row: CookieRow, account: AccountSnapshot) -> dict[str, Any]:
    payload = _build_row_payload(row, account)
    tags = list(payload.get("tags") or [])
    if "cookie_balance_update" not in tags:
        tags.append("cookie_balance_update")
    payload["tags"] = tags
    payload["exclude_from_budget"] = True
    payload["exclude_from_ei"] = True
    return payload


def _build_transfer_payload(
    *,
    source_row: CookieRow,
    destination_row: CookieRow,
    source_account: AccountSnapshot,
    destination_account: AccountSnapshot,
) -> dict[str, Any]:
    if source_row.tx_date is None or source_row.amount is None:
        raise ValueError("Source transfer row is incomplete")
    if destination_row.amount is None:
        raise ValueError("Destination transfer row is incomplete")

    merged_ids = sorted({source_row.cookie_id, destination_row.cookie_id})
    payload: dict[str, Any] = {
        "type": "transfer",
        "amount": source_row.amount,
        "currency": source_account.currency,
        "description": source_row.description or destination_row.description or "内部转账",
        "date": source_row.tx_date.isoformat(),
        "transaction_date": source_row.tx_date.isoformat(),
        "source_account_id": source_account.id,
        "destination_account_id": destination_account.id,
        "tags": _merge_row_tags(source_row, destination_row),
        "source_type": "cookie_csv_transfer",
        "source_id": source_row.cookie_id,
        "external_ref": f"cookie-transfer:{'|'.join(merged_ids)}",
        "exclude_from_budget": (
            source_row.metadata.not_include_budget or destination_row.metadata.not_include_budget
        ),
        "exclude_from_ei": (
            source_row.metadata.not_include_ei or destination_row.metadata.not_include_ei
        ),
    }

    has_cross_currency = (
        source_row.currency.upper() != destination_row.currency.upper()
        or source_account.currency.upper() != destination_account.currency.upper()
    )
    if not has_cross_currency and source_row.amount != destination_row.amount:
        raise ValueError("Same-currency transfer legs must match exactly")
    if has_cross_currency:
        payload.update(
            {
                "entry_kind": "fx_exchange",
                "original_amount": source_row.amount,
                "original_currency": source_row.currency,
                "settled_amount": destination_row.amount,
                "settled_currency": destination_row.currency,
                "executed_fx_rate": _quantize_rate(destination_row.amount / source_row.amount),
                "fx_rate_source": "cookie_pair",
            }
        )
    return payload


def _normalize_candidate_key(text: str) -> str:
    lowered = (text or "").strip().lower()
    lowered = re.sub(r"\d+", "", lowered)
    lowered = re.sub(r"\s+", " ", lowered)
    return lowered.strip()


def _detect_recurring_candidates(rows: list[CookieRow]) -> list[dict[str, Any]]:
    grouped: dict[str, list[CookieRow]] = defaultdict(list)
    for row in rows:
        if row.is_transfer_like or row.tx_type != "expense" or row.amount is None:
            continue
        key = _normalize_candidate_key(row.description)
        if key:
            grouped[key].append(row)

    candidates: list[dict[str, Any]] = []
    for key, items in grouped.items():
        if len(items) < 2:
            continue
        if key in GENERIC_CANDIDATE_NAMES:
            continue
        items.sort(key=_row_sort_key)
        days_between = []
        for previous, current in zip(items, items[1:], strict=False):
            if previous.tx_date is not None and current.tx_date is not None:
                days_between.append((current.tx_date - previous.tx_date).days)
        unique_amounts = {
            str((item.amount or Decimal("0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            for item in items
        }
        has_monthly_gap = any(20 <= delta <= 40 for delta in days_between)
        has_stable_amounts = len(unique_amounts) == 1
        is_subscription = (
            key in RECURRING_KEYWORDS
            or any(keyword in key for keyword in RECURRING_KEYWORDS)
            or (has_monthly_gap and has_stable_amounts)
        )
        is_installment = any(keyword in key for keyword in INSTALLMENT_KEYWORDS)
        if not is_subscription and not is_installment:
            continue
        display_name = max((item.description for item in items), key=len)
        candidates.append(
            {
                "kind": "installment_candidate" if is_installment else "subscription",
                "name": display_name,
                "occurrences": len(items),
                "example_dates": [
                    item.tx_date.isoformat() for item in items[:3] if item.tx_date is not None
                ],
                "accounts": sorted({item.account for item in items if item.account}),
            }
        )
    candidates.sort(key=lambda item: (-int(item["occurrences"]), str(item["name"])))
    return candidates


def _normalize_installment_overrides(
    overrides: dict[str, dict[str, Any]] | None,
) -> dict[str, InstallmentContractOverride]:
    normalized: dict[str, InstallmentContractOverride] = {}
    for name, payload in (overrides or {}).items():
        normalized[name] = InstallmentContractOverride(
            name=name,
            original_amount=Decimal(str(payload["original_amount"])),
            fee_total=Decimal(str(payload["fee_total"])),
            installments_total=int(payload["installments_total"]),
            settle_date=_coerce_date(payload["settle_date"]),
            first_due_date=_coerce_date(payload["first_due_date"]),
            first_payment_date=_coerce_date(payload["first_payment_date"]),
            frequency=str(payload.get("frequency") or "monthly"),
            currency=str(payload["currency"]).upper() if payload.get("currency") else None,
            installment_amount=(
                Decimal(str(payload["installment_amount"]))
                if payload.get("installment_amount") is not None
                else None
            ),
            auto_post=bool(payload.get("auto_post", False)),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            notes=payload.get("notes"),
        )
    return normalized


def _coerce_date(value: date | str) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _transaction_signature(
    *,
    tx_type: str,
    tx_date: date,
    account_id: str | None,
    counter_account_id: str | None,
    amount: Decimal,
    currency: str,
    description: str,
) -> tuple[str, str, str, str, str, str, str]:
    return (
        _normalize_transaction_type(tx_type),
        tx_date.isoformat(),
        account_id or "",
        counter_account_id or "",
        str(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        currency.upper(),
        _normalize_description(description),
    )


def _payload_signature(payload: dict[str, Any]) -> tuple[str, str, str, str, str, str, str] | None:
    if payload.get("settled_amount") is not None or payload.get("entry_kind") in {"foreign_purchase", "fx_exchange"}:
        return None
    tx_type = _normalize_transaction_type(payload.get("type") or payload.get("transaction_type"))
    if tx_type == "income":
        account_id = payload.get("destination_account_id") or payload.get("source_account_id")
        counter_account_id = None
    elif tx_type == "expense":
        account_id = payload.get("source_account_id") or payload.get("destination_account_id")
        counter_account_id = None
    else:
        account_id = payload.get("source_account_id")
        counter_account_id = payload.get("destination_account_id")
    tx_date = _coerce_date(payload.get("transaction_date") or payload.get("date"))
    amount = Decimal(str(payload["amount"]))
    currency = str(payload.get("currency") or "HKD")
    description = str(payload.get("description") or "")
    return _transaction_signature(
        tx_type=tx_type,
        tx_date=tx_date,
        account_id=str(account_id) if account_id is not None else None,
        counter_account_id=str(counter_account_id) if counter_account_id is not None else None,
        amount=amount,
        currency=currency,
        description=description,
    )


def _pair_counterpart(row: CookieRow, rows_by_id: dict[str, CookieRow]) -> CookieRow | None:
    for transfer_id in row.metadata.transfer_bill_ids:
        counterpart = rows_by_id.get(transfer_id)
        if counterpart is not None:
            return counterpart
    return None


def _order_transfer_pair(row_a: CookieRow, row_b: CookieRow) -> tuple[CookieRow, CookieRow]:
    if row_a.is_source_like_transfer and not row_b.is_source_like_transfer:
        return row_a, row_b
    if row_b.is_source_like_transfer and not row_a.is_source_like_transfer:
        return row_b, row_a
    if row_a.flow == "支出" and row_b.flow == "收入":
        return row_a, row_b
    if row_b.flow == "支出" and row_a.flow == "收入":
        return row_b, row_a
    ordered = sorted([row_a, row_b], key=_row_sort_key)
    return ordered[0], ordered[1]


async def _ensure_accounts(
    *,
    ledger_id: str,
    rows: list[CookieRow],
) -> dict[str, AccountSnapshot]:
    acc_repo = LedgerAccountRepository(ledger_id=ledger_id)
    existing_accounts = await acc_repo.list_accounts()
    by_name = {str(account["name"]): account for account in existing_accounts}

    currencies_by_account: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row.account and row.currency:
            currencies_by_account[row.account][row.currency.upper()] += 1

    account_names = set(currencies_by_account.keys())
    account_names.update(
        name for name in KNOWN_LIABILITY_ACCOUNTS if name in by_name
    )

    for account_name in sorted(account_names):
        counter = currencies_by_account.get(account_name, Counter())
        existing = by_name.get(account_name)
        target_currency = _preferred_account_currency(
            account_name,
            counter,
            existing_currency=(existing or {}).get("currency_code"),
        )
        target_role = _desired_account_type(
            account_name,
            existing_role=(existing or {}).get("account_role"),
        )

        if existing is None:
            created = await acc_repo.create_account(
                name=account_name,
                account_type=target_role,
                currency_code=target_currency,
                opening_balance=0.0,
            )
            by_name[account_name] = created
            continue

        current_role = str(existing.get("account_role") or existing.get("type") or "asset")
        current_currency = str(existing.get("currency_code") or "HKD")
        if current_role != target_role or current_currency.upper() != target_currency.upper():
            updated = await acc_repo.update_account(
                existing["id"],
                currency_code=target_currency,
                account_role=target_role,
            )
            if updated is not None:
                by_name[account_name] = updated

    snapshots: dict[str, AccountSnapshot] = {}
    for name, payload in by_name.items():
        snapshots[name] = AccountSnapshot(
            id=str(payload["id"]),
            name=name,
            currency=str(payload.get("currency_code") or "HKD").upper(),
            account_type=str(payload.get("account_role") or payload.get("type") or "asset"),
        )
    return snapshots


async def _load_existing_transaction_maps(
    ledger_id: str,
) -> tuple[dict[str, str], dict[tuple[str, str, str, str, str, str, str], str]]:
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(
                    TransactionModel.id,
                    TransactionModel.account_id,
                    TransactionModel.counter_account_id,
                    TransactionModel.date,
                    TransactionModel.amount,
                    TransactionModel.currency,
                    TransactionModel.type,
                    TransactionModel.description,
                    TransactionModel.external_ref,
                ).where(TransactionModel.ledger_id == ledger_id)
            )
        ).all()

    by_external_ref: dict[str, str] = {}
    by_signature: dict[tuple[str, str, str, str, str, str, str], str] = {}
    for row in rows:
        tx_id = str(row.id)
        if row.external_ref:
            by_external_ref[str(row.external_ref)] = tx_id
        signature = _transaction_signature(
            tx_type=str(row.type),
            tx_date=row.date,
            account_id=str(row.account_id) if row.account_id is not None else None,
            counter_account_id=(
                str(row.counter_account_id) if row.counter_account_id is not None else None
            ),
            amount=Decimal(str(row.amount)),
            currency=str(row.currency),
            description=str(row.description or ""),
        )
        by_signature[signature] = tx_id
    return by_external_ref, by_signature


async def _apply_transaction_payload(
    *,
    payload: dict[str, Any],
    write_service: TransactionWriteService,
    existing_by_external_ref: dict[str, str],
    existing_by_signature: dict[tuple[str, str, str, str, str, str, str], str],
) -> tuple[str, str]:
    external_ref = str(payload.get("external_ref") or "")
    existing_id = existing_by_external_ref.get(external_ref) if external_ref else None
    if existing_id is None:
        signature = _payload_signature(payload)
        if signature is not None:
            existing_id = existing_by_signature.get(signature)

    if existing_id is not None:
        result = await write_service.update_transaction(existing_id, payload)
        status = "updated"
    else:
        result = await write_service.create_transaction(payload)
        status = "created"

    if not result.get("success") or not result.get("transaction"):
        raise ValueError(f"Failed to apply Cookie payload for {external_ref or payload.get('description')}")

    transaction_id = str(result["transaction"]["id"])
    if external_ref:
        existing_by_external_ref[external_ref] = transaction_id
    signature = _payload_signature(payload)
    if signature is not None:
        existing_by_signature[signature] = transaction_id
    return status, transaction_id


def _installment_confirmation_snapshot(preview) -> dict[str, Any]:
    return {
        "summary": preview.summary,
        "timeline": [
            {
                "sequence": entry.sequence,
                "due_date": entry.due_date.isoformat(),
                "amount": float(entry.amount),
                "currency": entry.currency,
                "recorded_at_settle": entry.recorded_at_settle,
            }
            for entry in preview.timeline
        ],
        "record_first_payment": preview.record_first_payment,
        "installments_paid_after_settle": preview.installments_paid_after_settle,
        "next_due_date": preview.next_due_date.isoformat() if preview.next_due_date else None,
    }


async def _apply_installment_overrides(
    *,
    ledger_id: str,
    overrides: dict[str, InstallmentContractOverride],
    row_lookup: dict[str, list[CookieRow]],
    imported_by_external_ref: dict[str, str],
) -> list[dict[str, Any]]:
    if not overrides:
        return []

    created: list[dict[str, Any]] = []
    async with session_scope() as session:
        for name, override in overrides.items():
            matches = [
                row
                for row in row_lookup.get(name, [])
                if row.tx_type == "expense" and row.tx_date == override.first_payment_date
            ]
            if not matches and row_lookup.get(name):
                matches = [row_lookup[name][0]]
            if len(matches) != 1:
                continue
            first_payment_row = matches[0]
            transaction_id = imported_by_external_ref.get(first_payment_row.external_ref)
            if transaction_id is None:
                continue
            tx_row = await session.get(TransactionModel, transaction_id)
            if tx_row is None:
                continue

            existing = await session.scalar(
                select(InstallmentModel).where(
                    InstallmentModel.ledger_id == ledger_id,
                    InstallmentModel.name == override.name,
                    InstallmentModel.account_id == tx_row.account_id,
                )
            )
            if existing is not None:
                created.append(
                    {
                        "id": str(existing.id),
                        "name": existing.name,
                        "status": "existing",
                    }
                )
                continue

            currency = override.currency or tx_row.currency
            if override.installment_amount is not None:
                installment_amount = override.installment_amount
            elif tx_row.amount is not None:
                installment_amount = Decimal(str(tx_row.amount))
            else:
                installment_amount = (
                    (override.original_amount + override.fee_total)
                    / Decimal(str(override.installments_total))
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            total_amount = (override.original_amount + override.fee_total).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
            preview = build_preview(
                settle_date=override.settle_date,
                first_due_date=override.first_due_date,
                first_payment_date=override.first_payment_date,
                frequency=override.frequency,
                installments_total=override.installments_total,
                installment_amount=installment_amount,
                name=override.name,
                currency=currency,
                total_amount=total_amount,
                account_id=str(tx_row.account_id),
                category_id=str(tx_row.category_id) if tx_row.category_id is not None else None,
                auto_post=override.auto_post,
                exclude_from_budget=override.exclude_from_budget,
                exclude_from_ei=override.exclude_from_ei,
                notes=override.notes,
            )

            installment = InstallmentModel(
                ledger_id=tx_row.ledger_id,
                name=override.name,
                total_amount=total_amount,
                original_amount=override.original_amount,
                currency=currency,
                frequency=override.frequency,
                installments_total=override.installments_total,
                installments_paid=preview.installments_paid_after_settle,
                installment_amount=installment_amount,
                fee_total=override.fee_total,
                fee_per_period=(
                    override.fee_total / Decimal(str(override.installments_total))
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                start_date=override.first_due_date,
                next_due_date=preview.next_due_date,
                account_id=tx_row.account_id,
                category_id=tx_row.category_id,
                source_transaction_id=tx_row.id,
                status=(
                    "completed"
                    if preview.installments_paid_after_settle >= override.installments_total
                    else "active"
                ),
                auto_post=override.auto_post,
                exclude_from_budget=override.exclude_from_budget,
                exclude_from_ei=override.exclude_from_ei,
                notes=override.notes,
            )
            session.add(installment)
            await session.flush()

            confirmation = InstallmentConfirmationModel(
                ledger_id=installment.ledger_id,
                installment_id=installment.id,
                snapshot=_installment_confirmation_snapshot(preview),
            )
            session.add(confirmation)
            await session.flush()

            created.append(
                {
                    "id": str(installment.id),
                    "name": installment.name,
                    "original_amount": float(installment.original_amount or 0),
                    "total_amount": float(installment.total_amount),
                    "installments_total": installment.installments_total,
                    "installments_paid": installment.installments_paid,
                    "installment_amount": float(installment.installment_amount),
                    "next_due_date": (
                        installment.next_due_date.isoformat()
                        if installment.next_due_date is not None
                        else None
                    ),
                    "status": installment.status,
                }
            )
    return created


async def import_cookie_csv(
    csv_path: Path,
    *,
    installment_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    rows = _load_csv(csv_path)
    if not rows:
        return {"error": "No rows parsed", "path": str(csv_path)}
    duplicate_ids = [
        cookie_id
        for cookie_id, count in Counter(row.cookie_id for row in rows).items()
        if count > 1
    ]
    if duplicate_ids:
        return {
            "error": "Duplicate Cookie ids detected",
            "path": str(csv_path),
            "duplicate_ids": duplicate_ids[:20],
        }

    ledger_repo = LedgerRepository()
    ledger_id = await _ensure_primary_ledger(ledger_repo)
    accounts = await _ensure_accounts(ledger_id=ledger_id, rows=rows)
    existing_by_external_ref, existing_by_signature = await _load_existing_transaction_maps(ledger_id)
    write_service = TransactionWriteService(ledger_id)
    fx_service = LedgerFxService(ledger_id)
    overrides = _normalize_installment_overrides(installment_overrides)

    rows_by_id = {row.cookie_id: row for row in rows}
    rows_by_name: dict[str, list[CookieRow]] = defaultdict(list)
    for row in rows:
        if row.memo:
            rows_by_name[row.memo].append(row)
    processed_ids: set[str] = set()
    imported_by_external_ref: dict[str, str] = {}
    errors: list[str] = []
    skipped_rows: list[str] = []
    unmatched_transfer_rows: list[str] = []
    created_count = 0
    updated_count = 0
    fx_exchange_count = 0
    estimated_fx_count = 0

    for row in rows:
        if row.cookie_id in processed_ids:
            continue
        if not row.account or row.account not in accounts:
            skipped_rows.append(row.cookie_id)
            continue
        if row.tx_date is None or row.amount is None or row.amount <= 0:
            skipped_rows.append(row.cookie_id)
            continue

        try:
            if row.is_transfer_like:
                counterpart = _pair_counterpart(row, rows_by_id)
                if counterpart is None or counterpart.account not in accounts:
                    if _is_balance_update_row(row):
                        payload = _build_balance_update_payload(row, accounts[row.account])
                        status, transaction_id = await _apply_transaction_payload(
                            payload=payload,
                            write_service=write_service,
                            existing_by_external_ref=existing_by_external_ref,
                            existing_by_signature=existing_by_signature,
                        )
                        if status == "created":
                            created_count += 1
                        else:
                            updated_count += 1
                        imported_by_external_ref[row.external_ref] = transaction_id
                        processed_ids.add(row.cookie_id)
                        continue
                    unmatched_transfer_rows.append(row.cookie_id)
                    skipped_rows.append(row.cookie_id)
                    continue

                source_row, destination_row = _order_transfer_pair(row, counterpart)
                payload = _build_transfer_payload(
                    source_row=source_row,
                    destination_row=destination_row,
                    source_account=accounts[source_row.account],
                    destination_account=accounts[destination_row.account],
                )
                status, transaction_id = await _apply_transaction_payload(
                    payload=payload,
                    write_service=write_service,
                    existing_by_external_ref=existing_by_external_ref,
                    existing_by_signature=existing_by_signature,
                )
                if payload.get("entry_kind") == "fx_exchange":
                    fx_exchange_count += 1
                if status == "created":
                    created_count += 1
                else:
                    updated_count += 1
                imported_by_external_ref[source_row.external_ref] = transaction_id
                imported_by_external_ref[destination_row.external_ref] = transaction_id
                processed_ids.add(source_row.cookie_id)
                processed_ids.add(destination_row.cookie_id)
                continue

            account = accounts[row.account]
            settled_amount = None
            estimated_rate = None
            if account.currency.upper() != row.currency.upper():
                settled_amount = await fx_service.convert_amount(
                    row.amount,
                    row.currency,
                    account.currency,
                    as_of=row.tx_date,
                    ledger_id=ledger_id,
                )
                estimated_rate = await fx_service.get_rate(
                    row.currency,
                    account.currency,
                    as_of=row.tx_date,
                    ledger_id=ledger_id,
                )
            payload = _build_row_payload(
                row,
                account,
                settled_amount=settled_amount,
                estimated_rate=estimated_rate,
            )
            status, transaction_id = await _apply_transaction_payload(
                payload=payload,
                write_service=write_service,
                existing_by_external_ref=existing_by_external_ref,
                existing_by_signature=existing_by_signature,
            )
            if settled_amount is not None and estimated_rate is not None:
                estimated_fx_count += 1
            if status == "created":
                created_count += 1
            else:
                updated_count += 1
            imported_by_external_ref[row.external_ref] = transaction_id
            processed_ids.add(row.cookie_id)
        except Exception as exc:  # pragma: no cover - defensive path
            errors.append(f"{row.time_str} {row.description[:40]} -> {exc}")
            skipped_rows.append(row.cookie_id)

    installments_created = await _apply_installment_overrides(
        ledger_id=ledger_id,
        overrides=overrides,
        row_lookup=rows_by_name,
        imported_by_external_ref=imported_by_external_ref,
    )

    candidates = _detect_recurring_candidates(rows)
    return {
        "path": str(csv_path),
        "ledger_id": ledger_id,
        "rows_total": len(rows),
        "transactions_created": created_count,
        "transactions_updated": updated_count,
        "skipped": len(skipped_rows),
        "accounts": len(accounts),
        "fx_exchange_count": fx_exchange_count,
        "estimated_fx_count": estimated_fx_count,
        "unmatched_transfer_rows": unmatched_transfer_rows[:20],
        "installments_created": installments_created,
        "candidates": candidates[:20],
        "errors": errors[:20],
    }
