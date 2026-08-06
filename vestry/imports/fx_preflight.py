"""Deterministic historical-FX readiness checks for CSV imports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from vestry.imports.contracts import CsvImportRow
from vestry.imports.matching import ExistingAccount
from vestry.ledger.currencies import quantize_currency_amount

HistoricalFxRateKey = tuple[str, str, date]
HistoricalFxRateProvider = Callable[
    [str, UUID, tuple[HistoricalFxRateKey, ...]],
    Awaitable[dict[HistoricalFxRateKey, Decimal]],
]

SETTLEMENT_CONFIRMATION_REQUIRED = {
    "code": "settlement_confirmation_required",
    "message": ("Confirm the received amount suggested from the source transfer."),
    "field": "settled_amount",
}


async def empty_historical_fx_rates(
    _owner_user_id: str,
    _ledger_id: UUID,
    _requests: tuple[HistoricalFxRateKey, ...],
) -> dict[HistoricalFxRateKey, Decimal]:
    return {}


def _suggested_settlement_patch(
    *,
    amount: Decimal,
    settled_currency: str,
    source_amount: object,
    source_currency: str,
) -> dict[str, Any]:
    """Source-derived settlement that still needs an explicit confirm."""

    return {
        "original_amount": source_amount,
        "original_currency": source_currency,
        "settled_amount": format(
            quantize_currency_amount(amount, settled_currency),
            "f",
        ),
        "settled_currency": settled_currency,
        "settlement_confirmed": False,
        "_settlement_source": "source_suggestion",
    }


def _entity_has_identity(entity: object) -> bool:
    return isinstance(entity, dict) and bool(
        entity.get("id") or entity.get("proposal_key") or entity.get("name")
    )


def suggest_transfer_settlement_from_source(
    data: dict,
    *,
    accounts: tuple[ExistingAccount, ...] = (),
    account_matches: tuple[dict, ...] = (),
) -> dict[str, Any] | None:
    """Suggest received amount from the source leg when FX is not required.

    Safe sources: same-currency destination, unresolved destination (new
    account inherits the row currency), or an executed FX rate. Never invents
    a market-converted amount for cross-currency transfers. When the
    destination is already identified but its native currency cannot be
    resolved (for example reconcile-on-read without the accounts catalog),
    leave settlement empty rather than guessing same-currency.
    """

    if data.get("transaction_type") != "transfer":
        return None
    if data.get("settled_amount") is not None:
        return None
    if data.get("settlement_confirmed") is True:
        return None
    source_currency = str(data.get("currency") or "").upper()
    try:
        amount = Decimal(str(data.get("amount") or ""))
    except (InvalidOperation, ValueError):
        return None
    if amount <= 0 or len(source_currency) != 3:
        return None

    destination_currency = _account_native_currency(
        data.get("counter_account"),
        accounts=accounts,
        account_matches=account_matches,
    )
    executed_rate = data.get("executed_fx_rate")
    if executed_rate is not None and destination_currency:
        try:
            rate = Decimal(str(executed_rate))
        except (InvalidOperation, ValueError):
            rate = Decimal("0")
        if rate > 0:
            return _suggested_settlement_patch(
                amount=amount * rate,
                settled_currency=destination_currency,
                source_amount=data.get("amount"),
                source_currency=source_currency,
            )

    if destination_currency == source_currency:
        return _suggested_settlement_patch(
            amount=amount,
            settled_currency=source_currency,
            source_amount=data.get("amount"),
            source_currency=source_currency,
        )
    if destination_currency is None and not _entity_has_identity(
        data.get("counter_account")
    ):
        # Destination still unset — assume the eventual account inherits the
        # source currency (same construction as fx_preflight assumed transfers).
        return _suggested_settlement_patch(
            amount=amount,
            settled_currency=source_currency,
            source_amount=data.get("amount"),
            source_currency=source_currency,
        )
    return None


def cross_currency_transfer_issue(
    data: dict,
    *,
    accounts: tuple[ExistingAccount, ...],
    account_matches: tuple[dict, ...],
) -> dict | None:
    """Flag transfers whose booked amount currency differs from the destination.

    ``from`` is always the row's booked currency (``normalized_data.currency``),
    matching ``apply_historical_fx_preflight`` — never the source account's
    native currency. Preferring the source-account native used to emit false
    ``HKD → CNY`` warnings when the row was booked in CNY but an account match
    still carried a stale/wrong HKD tag.
    """

    if (
        data.get("transaction_type") != "transfer"
        or data.get("settled_amount") is not None
    ):
        return None
    source_currency = str(data.get("currency") or "").upper()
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


def settled_currency_mismatch_issue(
    data: dict,
    *,
    accounts: tuple[ExistingAccount, ...] = (),
    account_matches: tuple[dict, ...] = (),
) -> dict | None:
    """Validate a stored settlement against the current destination account.

    Row edits can change the destination after a settlement was suggested or
    confirmed. Recomputing this issue on every edit keeps review and commit on
    the same currency facts instead of discovering the mismatch at posting.
    """

    if data.get("settled_amount") is None:
        return None
    settled_currency = str(data.get("settled_currency") or "").upper()
    if not settled_currency:
        return None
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
    if not native_currency or settled_currency == native_currency:
        return None
    return {
        "code": "settled_currency_mismatch",
        "message": (
            "The settled currency must match the destination "
            f"account's native currency ({native_currency})."
        ),
        "field": "settled_currency",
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
    snapshot_currency = str(entity.get("currency") or "").upper()
    if snapshot_currency:
        return snapshot_currency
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
                    _suggested_settlement_patch(
                        amount=amount,
                        settled_currency=source_currency,
                        source_amount=data.get("amount"),
                        source_currency=source_currency,
                    )
                )
                prepared[row.row_number] = replace(row, normalized_data=data)
                assumed_transfer_settlements += 1
            else:
                prepared[row.row_number] = row
            continue

        settled_amount = data.get("settled_amount")
        if settled_amount is not None:
            issue = settled_currency_mismatch_issue(
                data,
                accounts=accounts,
                account_matches=account_matches,
            )
            if issue is not None:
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
                    issues=issues,
                )
                continue
            data["settled_currency"] = native_currency
            data.setdefault("original_amount", data.get("amount"))
            data.setdefault("original_currency", source_currency)
            # Mapped / user-supplied settlement is already authoritative.
            data.setdefault("settlement_confirmed", True)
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
                    _suggested_settlement_patch(
                        amount=amount * rate,
                        settled_currency=native_currency,
                        source_amount=data.get("amount"),
                        source_currency=source_currency,
                    )
                )
                prepared[row.row_number] = replace(row, normalized_data=data)
                executed_rate_settlements += 1
                continue

        if source_currency == native_currency:
            if transaction_type == "transfer":
                data.update(
                    _suggested_settlement_patch(
                        amount=amount,
                        settled_currency=native_currency,
                        source_amount=data.get("amount"),
                        source_currency=source_currency,
                    )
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
                    if not isinstance(item, dict) or item.get("code") != issue["code"]
                ),
                issue,
            )
            prepared[row.row_number] = replace(
                row,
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
                if not isinstance(item, dict) or item.get("code") != issue["code"]
            ),
            issue,
        )
        output.append(
            replace(
                prepared_row,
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
    "SETTLEMENT_CONFIRMATION_REQUIRED",
    "HistoricalFxRateKey",
    "HistoricalFxRateProvider",
    "apply_historical_fx_preflight",
    "cross_currency_transfer_issue",
    "empty_historical_fx_rates",
    "suggest_transfer_settlement_from_source",
]
