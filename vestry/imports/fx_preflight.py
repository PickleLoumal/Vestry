"""Deterministic historical-FX readiness checks for CSV imports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID

from vestry.imports.contracts import CsvImportRow
from vestry.imports.matching import ExistingAccount
from vestry.ledger.currencies import quantize_currency_amount

HistoricalFxRateKey = tuple[str, str, date]
HistoricalFxRateProvider = Callable[
    [str, UUID, tuple[HistoricalFxRateKey, ...]],
    Awaitable[dict[HistoricalFxRateKey, Decimal]],
]


async def empty_historical_fx_rates(
    _owner_user_id: str,
    _ledger_id: UUID,
    _requests: tuple[HistoricalFxRateKey, ...],
) -> dict[HistoricalFxRateKey, Decimal]:
    return {}


def cross_currency_transfer_issue(
    data: dict,
    *,
    accounts: tuple[ExistingAccount, ...],
    account_matches: tuple[dict, ...],
) -> dict | None:
    if (
        data.get("transaction_type") != "transfer"
        or data.get("settled_amount") is not None
    ):
        return None
    source_currency = _account_native_currency(
        data.get("account"),
        accounts=accounts,
        account_matches=account_matches,
    ) or str(data.get("currency") or "").upper()
    destination_currency = _account_native_currency(
        data.get("counter_account"),
        accounts=accounts,
        account_matches=account_matches,
    )
    if (
        not source_currency
        or not destination_currency
        or source_currency == destination_currency
    ):
        return None
    return {
        "code": "cross_currency_transfer_missing_settlement",
        "message": (
            f"This transfer moves from {source_currency} to {destination_currency}. "
            "Map the actual received amount or executed FX rate in File setup, "
            "or exclude this row."
        ),
        "field": "settled_amount",
    }


def _account_native_currency(
    entity: object,
    *,
    accounts: tuple[ExistingAccount, ...],
    account_matches: tuple[dict, ...],
) -> str | None:
    if not isinstance(entity, dict):
        return None
    entity_id = str(entity.get("id") or "")
    proposal_key = str(entity.get("proposal_key") or "")
    if entity_id:
        account = next(
            (item for item in accounts if item.account_id == entity_id),
            None,
        )
        if account is not None:
            return account.currency.upper()
    for match in account_matches:
        if entity_id and str(match.get("entity_id") or "") == entity_id:
            currency = str(match.get("currency") or "").upper()
            if currency:
                return currency
        if proposal_key and str(match.get("proposal_key") or "") == proposal_key:
            currency = str(match.get("currency") or "").upper()
            if currency:
                return currency
    return None


async def apply_historical_fx_preflight(
    rows: tuple[CsvImportRow, ...],
    *,
    owner_user_id: str,
    ledger_id: UUID,
    accounts: tuple[ExistingAccount, ...],
    account_matches: tuple[dict, ...],
    mapping: dict,
    rate_provider: HistoricalFxRateProvider,
) -> tuple[CsvImportRow, ...]:
    """Fence foreign-currency rows before the batch can become ready."""

    prepared: dict[int, CsvImportRow] = {}
    request_by_row: dict[int, HistoricalFxRateKey] = {}
    actual_settlements = 0
    executed_rate_settlements = 0
    missing_transfer_settlements = 0
    assumed_transfer_settlements = 0
    for row in rows:
        if row.decision == "exclude":
            prepared[row.row_number] = row
            continue
        data = dict(row.normalized_data)
        transaction_type = str(data.get("transaction_type") or "")
        settlement_entity = (
            data.get("counter_account")
            if transaction_type == "transfer"
            else data.get("account")
        )
        native_currency = _account_native_currency(
            settlement_entity,
            accounts=accounts,
            account_matches=account_matches,
        )
        source_currency = str(data.get("currency") or "").upper()
        try:
            booked_on = date.fromisoformat(str(data.get("date") or ""))
            amount = Decimal(str(data.get("amount") or ""))
        except (InvalidOperation, ValueError):
            prepared[row.row_number] = row
            continue
        if not source_currency or amount <= 0:
            prepared[row.row_number] = row
            continue
        if not native_currency:
            if (
                transaction_type == "transfer"
                and data.get("settled_amount") is None
                and data.get("executed_fx_rate") is None
            ):
                # The destination account is new, so its native currency is
                # unknown; it will be created in the row's currency, making
                # the transfer same-currency by construction.
                data.update(
                    {
                        "original_amount": data.get("amount"),
                        "original_currency": source_currency,
                        "settled_amount": float(
                            quantize_currency_amount(amount, source_currency)
                        ),
                        "settled_currency": source_currency,
                    }
                )
                prepared[row.row_number] = replace(row, normalized_data=data)
                assumed_transfer_settlements += 1
            else:
                prepared[row.row_number] = row
            continue

        settled_currency = str(data.get("settled_currency") or "").upper()
        settled_amount = data.get("settled_amount")
        if settled_amount is not None:
            if settled_currency and settled_currency != native_currency:
                issue = {
                    "code": "settled_currency_mismatch",
                    "message": (
                        "The settled currency must match the destination "
                        f"account's native currency ({native_currency})."
                    ),
                    "field": "settled_currency",
                }
                issues = (
                    *(
                        item
                        for item in row.issues
                        if not isinstance(item, dict)
                        or item.get("code") != issue["code"]
                    ),
                    issue,
                )
                prepared[row.row_number] = replace(
                    row,
                    normalized_data=data,
                    decision="pending",
                    issues=issues,
                )
                continue
            data["settled_currency"] = native_currency
            data.setdefault("original_amount", data.get("amount"))
            data.setdefault("original_currency", source_currency)
            prepared[row.row_number] = replace(row, normalized_data=data)
            actual_settlements += 1
            continue

        executed_rate = data.get("executed_fx_rate")
        if executed_rate is not None:
            try:
                rate = Decimal(str(executed_rate))
            except InvalidOperation:
                rate = Decimal("0")
            if rate > 0:
                data.update(
                    {
                        "original_amount": data.get("amount"),
                        "original_currency": source_currency,
                        "settled_amount": float(
                            quantize_currency_amount(
                                amount * rate,
                                native_currency,
                            )
                        ),
                        "settled_currency": native_currency,
                    }
                )
                prepared[row.row_number] = replace(row, normalized_data=data)
                executed_rate_settlements += 1
                continue

        if source_currency == native_currency:
            if transaction_type == "transfer":
                data.update(
                    {
                        "original_amount": data.get("amount"),
                        "original_currency": source_currency,
                        "settled_amount": float(
                            quantize_currency_amount(amount, native_currency)
                        ),
                        "settled_currency": native_currency,
                    }
                )
                prepared[row.row_number] = replace(row, normalized_data=data)
            else:
                prepared[row.row_number] = row
            continue
        if transaction_type == "transfer":
            issue = cross_currency_transfer_issue(
                data,
                accounts=accounts,
                account_matches=account_matches,
            )
            if issue is None:
                prepared[row.row_number] = row
                continue
            issues = (
                *(
                    item
                    for item in row.issues
                    if not isinstance(item, dict)
                    or item.get("code") != issue["code"]
                ),
                issue,
            )
            prepared[row.row_number] = replace(
                row,
                decision="pending",
                issues=issues,
            )
            missing_transfer_settlements += 1
            continue
        key = (source_currency, native_currency, booked_on)
        request_by_row[row.row_number] = key
        prepared[row.row_number] = row

    requested = tuple(sorted(set(request_by_row.values()), key=lambda item: item))
    try:
        available = (
            await rate_provider(owner_user_id, ledger_id, requested)
            if requested
            else {}
        )
    except Exception:
        available = {}

    available_count = 0
    missing_count = 0
    output: list[CsvImportRow] = []
    for row in rows:
        prepared_row = prepared[row.row_number]
        key = request_by_row.get(row.row_number)
        if key is None:
            output.append(prepared_row)
            continue
        raw_rate = available.get(key)
        try:
            rate = Decimal(str(raw_rate)) if raw_rate is not None else None
        except InvalidOperation:
            rate = None
        if rate is not None and rate > 0:
            available_count += 1
            output.append(prepared_row)
            continue

        source_currency, native_currency, booked_on = key
        issue = {
            "code": "missing_historical_fx_rate",
            "message": (
                "Historical FX is unavailable for "
                f"{source_currency}/{native_currency} on {booked_on.isoformat()}. "
                "Map an actual settled amount or executed FX rate in File setup, "
                "or exclude this row."
            ),
            "field": "fx",
        }
        issues = (
            *(
                item
                for item in prepared_row.issues
                if not isinstance(item, dict)
                or item.get("code") != issue["code"]
            ),
            issue,
        )
        output.append(
            replace(
                prepared_row,
                decision="pending",
                issues=issues,
            )
        )
        missing_count += 1

    mapping["fx_preflight"] = {
        "required_rows": len(request_by_row),
        "available_rows": available_count,
        "actual_settlement_rows": actual_settlements,
        "executed_rate_rows": executed_rate_settlements,
        "assumed_same_currency_transfer_rows": assumed_transfer_settlements,
        "missing_rows": missing_count + missing_transfer_settlements,
        "missing_historical_rate_rows": missing_count,
        "missing_transfer_settlement_rows": missing_transfer_settlements,
    }
    mapping["requires_historical_fx_input"] = bool(
        missing_count or missing_transfer_settlements
    )
    return tuple(output)


__all__ = [
    "HistoricalFxRateKey",
    "HistoricalFxRateProvider",
    "apply_historical_fx_preflight",
    "cross_currency_transfer_issue",
    "empty_historical_fx_rates",
]
