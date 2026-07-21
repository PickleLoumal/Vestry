"""Structured evidence for ledger read tools."""

from __future__ import annotations

import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.attribution.tool_evidence import (
    materialize_observations as _materialize_observations,
)


def _coerce_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = (
            value
            if isinstance(value, Decimal)
            else Decimal(str(value).replace(",", ""))
        )
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _fmt_currency(amount: Decimal, currency: str) -> str:
    return f"{currency} {amount:,.2f}"


def _add_currency_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    currency: str,
    locator: str,
    api_endpoint: str,
    calculation_method: str,
    group: str,
    source: str = "ledger",
    kind: str = "metric",
    metadata: dict[str, Any] | None = None,
    temporal_scope: str | None = None,
    entity_scope: str | None = None,
    measure: str | None = None,
    derivation: dict[str, Any] | None = None,
) -> None:
    numeric = _coerce_decimal(value)
    if numeric is None:
        return
    rows.append(
        {
            "source": source,
            "kind": kind,
            "label": label,
            "numeric_value": numeric,
            "display_value": _fmt_currency(numeric, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "confidence": 1.0,
            "group": group,
            "metadata": metadata,
            "temporal_scope": temporal_scope,
            "entity_scope": entity_scope,
            "measure": measure,
            "derivation": derivation,
        }
    )


def _add_scalar_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    display_value: str,
    unit: str | None,
    currency: str | None = None,
    locator: str,
    api_endpoint: str = "GET /budgets/plan",
    calculation_method: str,
    group: str,
    source: str = "ledger",
    kind: str = "metric",
    metadata: dict[str, Any] | None = None,
    derivation: dict[str, Any] | None = None,
    temporal_scope: str | None = None,
    entity_scope: str | None = None,
    measure: str | None = None,
) -> None:
    numeric = _coerce_decimal(value)
    if numeric is None:
        return
    rows.append(
        {
            "source": source,
            "kind": kind,
            "label": label,
            "numeric_value": numeric,
            "display_value": display_value,
            "unit": unit,
            "currency": currency,
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "confidence": 1.0,
            "group": group,
            "metadata": metadata,
            "derivation": derivation,
            "temporal_scope": temporal_scope,
            "entity_scope": entity_scope,
            "measure": measure,
        }
    )


def _safe_name(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    return text or fallback


def _pointer_escape(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def _canonical_tag(value: Any) -> str:
    return unicodedata.normalize("NFC", str(value or "").strip()).casefold()


def _clean_metadata(raw: dict[str, Any]) -> dict[str, Any] | None:
    cleaned = {key: value for key, value in raw.items() if value not in (None, "")}
    return cleaned or None


def _recent_spending_summary_metadata(
    payload: dict[str, Any],
    *,
    currency: str,
    count: Any,
) -> dict[str, Any] | None:
    period = payload.get("period")
    match = payload.get("match")
    period_meta = period if isinstance(period, dict) else {}
    match_meta = match if isinstance(match, dict) else {}
    return _clean_metadata(
        {
            "metric_type": "recent_spending_total",
            "currency": currency,
            "transaction_count": count,
            "period_mode": str(period_meta.get("mode") or "").strip(),
            "period_start_date": str(period_meta.get("start_date") or "").strip(),
            "period_end_date": str(period_meta.get("end_date") or "").strip(),
            "timezone": str(period_meta.get("timezone") or "").strip(),
            "match_query": str(match_meta.get("query") or "").strip(),
            "matched_count": match_meta.get("matched_count"),
        }
    )


def extract_recent_spending_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    match = payload.get("match")
    match_meta = match if isinstance(match, dict) else {}
    matched_count = match_meta.get("matched_count")
    count_value = matched_count if matched_count is not None else payload.get("total")
    period = payload.get("period")
    period_meta = period if isinstance(period, dict) else {}
    start_date = str(period_meta.get("start_date") or "").strip()
    end_date = str(period_meta.get("end_date") or "").strip()
    temporal_scope = (
        f"{start_date}/{end_date}"
        if start_date and end_date
        else start_date or end_date or None
    )
    match_query = str(match_meta.get("query") or "").strip()
    if _coerce_decimal(count_value) is not None:
        _add_scalar_evidence(
            rows,
            label=(
                f"Matched transaction count ({match_query})"
                if match_query
                else "Recent spending transaction count"
            ),
            value=count_value,
            display_value=str(count_value),
            unit="count",
            locator=("match.matched_count" if matched_count is not None else "total"),
            api_endpoint="GET /transactions/recent-spending",
            calculation_method=(
                "Count of ledger transactions matching the requested query"
                if matched_count is not None
                else "Count of returned ledger expense transactions"
            ),
            group="recent_spending_summary",
            metadata=_clean_metadata(
                {
                    "match_query": match_query,
                    "returned_count": payload.get("total"),
                    "limit": payload.get("limit"),
                }
            ),
            temporal_scope=temporal_scope,
            entity_scope=match_query or "recent_spending",
            measure="transaction_count",
        )

    for idx, total in enumerate(payload.get("currency_totals") or []):
        if not isinstance(total, dict):
            continue
        currency = str(total.get("currency") or "")
        _add_currency_evidence(
            rows,
            label=f"Recent spending total ({currency})",
            value=total.get("amount"),
            currency=currency,
            locator=f"currency_totals.{idx}.amount",
            api_endpoint="GET /transactions/recent-spending",
            calculation_method=(
                "Sum of read-only expense transactions in the requested period"
            ),
            group="recent_spending_summary",
            metadata=_recent_spending_summary_metadata(
                payload,
                currency=currency,
                count=total.get("count"),
            ),
        )

    for idx, item in enumerate(payload.get("items") or []):
        if not isinstance(item, dict):
            continue
        currency = str(item.get("currency") or "")
        description = _safe_name(item.get("description"), "Expense")
        tx_date = str(item.get("transaction_date") or "").strip()
        account_name = _safe_name(
            item.get("source_account") or item.get("destination_account"),
            "",
        )
        account_id = str(
            item.get("source_account_id") or item.get("destination_account_id") or ""
        ).strip()
        metadata = _clean_metadata(
            {
                "transaction_id": str(
                    item.get("id") or item.get("transaction_id") or ""
                ).strip(),
                "source_record_key": str(
                    item.get("id") or item.get("transaction_id") or ""
                ).strip(),
                "entity_type": "transaction",
                "transaction_description": description,
                "transaction_type": "expense",
                "transaction_date": tx_date,
                "account_id": account_id,
                "account_name": account_name,
                "category": str(item.get("category") or "").strip(),
                "category_id": str(item.get("category_id") or "").strip(),
            }
        )
        label = f"{description} expense"
        if tx_date:
            label = f"{label} ({tx_date})"
        _add_currency_evidence(
            rows,
            label=label,
            value=item.get("amount"),
            currency=currency,
            locator=f"items.{idx}.amount",
            api_endpoint="GET /transactions/recent-spending",
            calculation_method="Ledger expense transaction amount",
            group="recent_spending_items",
            metadata=metadata,
        )

    return _materialize_observations(rows)


def extract_accounts_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, account in enumerate(payload.get("accounts") or []):
        if not isinstance(account, dict):
            continue
        name = _safe_name(account.get("name"), "Account")
        currency = str(account.get("currency_code") or "")
        account_id = str(account.get("id") or "").strip()
        account_metadata = _clean_metadata(
            {
                "entity_type": "account",
                "source_record_key": account_id,
                "account_id": account_id,
                "account_name": name,
                "account_type": str(account.get("type") or "").strip(),
                "account_subtype": str(account.get("subtype") or "").strip(),
                "card_network": str(account.get("card_network") or "").strip(),
                "card_last4": str(account.get("card_last4") or "").strip(),
                "currency": currency,
                "last_activity_date": str(
                    account.get("last_activity_date") or ""
                ).strip(),
            }
        )
        _add_currency_evidence(
            rows,
            label=f"{name} account balance",
            value=account.get("current_balance"),
            currency=currency,
            locator=f"accounts.{idx}.current_balance",
            api_endpoint="GET /accounts/read-summary",
            calculation_method="Ledger account current balance",
            group="accounts",
            metadata=account_metadata,
            entity_scope=account_id or name,
            measure="current_balance",
        )

        repayment = account.get("repayment_summary")
        if isinstance(repayment, dict):
            is_forecast = (
                repayment.get("amount_kind") == "open_cycle_forecast"
                or repayment.get("recommendation_allowed") is False
                or repayment.get("status") == "forecast"
                or repayment.get("source") == "profile_forecast"
            )
            _add_currency_evidence(
                rows,
                label=(
                    f"{name} next statement forecast"
                    if is_forecast
                    else f"{name} card amount due"
                ),
                value=repayment.get("amount_due"),
                currency=str(repayment.get("currency") or currency),
                locator=f"accounts.{idx}.repayment_summary.amount_due",
                api_endpoint="GET /accounts/read-summary",
                calculation_method=(
                    "Open-cycle credit card statement forecast"
                    if is_forecast
                    else "Finalized statement remaining due"
                ),
                group="card_repayment_summary",
                source="calc",
                kind="derived",
                metadata=_clean_metadata(
                    {
                        "entity_type": "statement",
                        "source_record_key": (
                            str(repayment.get("account_id") or "").strip()
                            if is_forecast
                            else str(repayment.get("statement_id") or "").strip()
                        ),
                        "statement_id": str(
                            repayment.get("statement_id") or ""
                        ).strip(),
                        "account_id": str(
                            repayment.get("account_id") or account_id
                        ).strip(),
                        "account_name": str(
                            repayment.get("account_name") or name
                        ).strip(),
                        "amount_kind": str(
                            repayment.get("amount_kind") or ""
                        ).strip(),
                        "due_date": str(repayment.get("due_date") or "").strip(),
                        "status": str(repayment.get("status") or "").strip(),
                        "source": str(repayment.get("source") or "").strip(),
                        "currency": str(
                            repayment.get("currency") or currency
                        ).strip(),
                    }
                ),
                temporal_scope=str(repayment.get("due_date") or "").strip() or None,
                entity_scope=str(repayment.get("account_id") or account_id),
                measure=(
                    "open_cycle_forecast"
                    if is_forecast
                    else "settlement_remaining_due"
                ),
            )

    return _materialize_observations(rows)


def extract_subscriptions_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, subscription in enumerate(payload.get("subscriptions") or []):
        if not isinstance(subscription, dict):
            continue
        name = _safe_name(subscription.get("name"), "Subscription")
        currency = str(subscription.get("currency") or "")
        _add_currency_evidence(
            rows,
            label=f"{name} subscription amount",
            value=subscription.get("amount"),
            currency=currency,
            locator=f"subscriptions.{idx}.amount",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method="Ledger subscription recurring amount",
            group="subscriptions",
        )

    for group_idx, duplicate_group in enumerate(payload.get("duplicate_groups") or []):
        if not isinstance(duplicate_group, dict):
            continue
        for sub_idx, subscription in enumerate(
            duplicate_group.get("subscriptions") or []
        ):
            if not isinstance(subscription, dict):
                continue
            name = _safe_name(subscription.get("name"), "Subscription")
            currency = str(subscription.get("currency") or "")
            _add_currency_evidence(
                rows,
                label=f"Duplicate candidate {name} subscription amount",
                value=subscription.get("amount"),
                currency=currency,
                locator=(
                    f"duplicate_groups.{group_idx}.subscriptions.{sub_idx}.amount"
                ),
                api_endpoint="GET /subscriptions/read-summary",
                calculation_method="Conservative duplicate subscription detection",
                group="subscription_duplicates",
                kind="derived",
            )

    return _materialize_observations(rows)


def extract_card_statement_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    cards = payload.get("cards")
    if not isinstance(cards, list):
        return _materialize_observations(rows)

    for idx, card in enumerate(cards):
        if not isinstance(card, dict):
            continue
        account_name = str(card.get("account_name") or "Credit card")
        account_id = str(card.get("account_id") or "").strip()
        currency = str(card.get("currency") or "")
        forecast = card.get("forecast")
        if isinstance(forecast, dict):
            _add_currency_evidence(
                rows,
                label=f"{account_name} next statement forecast",
                value=forecast.get("statement_amount"),
                currency=currency,
                locator=f"cards.{idx}.forecast.statement_amount",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method="Open-cycle credit card statement forecast",
                group="card_statement_forecast",
                source="calc",
                kind="derived",
                metadata=_clean_metadata(
                    {
                        "entity_type": "statement",
                        "source_record_key": account_id,
                        "account_id": account_id,
                        "account_name": account_name,
                        "amount_kind": "open_cycle_forecast",
                        "due_date": str(forecast.get("due_date") or "").strip(),
                        "status": "forecast",
                        "currency": currency,
                    }
                ),
                temporal_scope=str(forecast.get("due_date") or "").strip() or None,
                entity_scope=account_id or account_name,
                measure="open_cycle_forecast",
            )
            _add_currency_evidence(
                rows,
                label=f"{account_name} open-cycle new charges",
                value=forecast.get("new_charges"),
                currency=currency,
                locator=f"cards.{idx}.forecast.new_charges",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method="Open-cycle credit card statement forecast",
                group="card_statement_forecast",
                source="calc",
                kind="derived",
                metadata=_clean_metadata(
                    {
                        "entity_type": "statement",
                        "source_record_key": account_id,
                        "account_id": account_id,
                        "account_name": account_name,
                        "amount_kind": "open_cycle_new_charges",
                        "due_date": str(forecast.get("due_date") or "").strip(),
                        "status": "forecast",
                        "currency": currency,
                    }
                ),
                temporal_scope=str(forecast.get("due_date") or "").strip() or None,
                entity_scope=account_id or account_name,
                measure="open_cycle_new_charges",
            )

        pending = card.get("pending_statement")
        if isinstance(pending, dict):
            _add_currency_evidence(
                rows,
                label=f"{account_name} pending statement remaining due",
                value=pending.get("remaining_due"),
                currency=currency,
                locator=f"cards.{idx}.pending_statement.remaining_due",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method=(
                    "Existing closed credit card statement less recorded payments"
                ),
                group="card_statement_pending",
                metadata=_clean_metadata(
                    {
                        "entity_type": "statement",
                        "source_record_key": str(
                            pending.get("id") or ""
                        ).strip(),
                        "statement_id": str(pending.get("id") or "").strip(),
                        "account_id": str(
                            pending.get("account_id") or account_id
                        ).strip(),
                        "account_name": account_name,
                        "amount_kind": "settlement_remaining_due",
                        "due_date": str(pending.get("due_date") or "").strip(),
                        "status": str(pending.get("status") or "").strip(),
                        "currency": currency,
                    }
                ),
                temporal_scope=str(pending.get("due_date") or "").strip() or None,
                entity_scope=str(pending.get("account_id") or account_id),
                measure="settlement_remaining_due",
            )

    return _materialize_observations(rows)


def extract_upcoming_payments_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, obligation in enumerate(payload.get("obligations") or []):
        if not isinstance(obligation, dict):
            continue
        name = _safe_name(obligation.get("name"), "Payment")
        due_date = str(obligation.get("due_date") or "").strip()
        label = f"{name} due"
        if due_date:
            label = f"{label} ({due_date})"
        _add_currency_evidence(
            rows,
            label=label,
            value=obligation.get("amount"),
            currency=str(obligation.get("currency") or ""),
            locator=f"obligations.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method="Upcoming payment obligation from ledger records",
            group="upcoming_payments",
            metadata=_clean_metadata(
                {
                    "entity_type": (
                        "statement"
                        if obligation.get("source_type") == "card_statement"
                        else "payment"
                    ),
                    "source_record_key": str(
                        obligation.get("source_id") or ""
                    ).strip(),
                    "source_id": str(obligation.get("source_id") or "").strip(),
                    "account_id": str(
                        obligation.get("account_id") or ""
                    ).strip(),
                    "account_name": name,
                    "due_date": due_date,
                    "status": str(obligation.get("status") or "").strip(),
                    "source_type": str(
                        obligation.get("source_type") or ""
                    ).strip(),
                    "currency": str(obligation.get("currency") or "").strip(),
                }
            ),
            temporal_scope=due_date or None,
            entity_scope=str(obligation.get("source_id") or "") or name,
            measure="payment_obligation",
        )

    for idx, summary in enumerate(payload.get("summary") or []):
        if not isinstance(summary, dict):
            continue
        currency = str(summary.get("currency") or "")
        source_type = _safe_name(summary.get("source_type"), "payment")
        _add_currency_evidence(
            rows,
            label=f"Upcoming {source_type} total ({currency})",
            value=summary.get("amount"),
            currency=currency,
            locator=f"summary.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method=(
                "Sum of upcoming payment obligations by source type and currency"
            ),
            group="upcoming_payments_summary",
            kind="derived",
        )

    return _materialize_observations(rows)


def extract_budget_plan_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Expose the complete current budget-plan read model as attributable evidence."""

    rows: list[dict[str, Any]] = []
    currency = str(payload.get("currency") or "").strip().upper()
    month = str(payload.get("month") or "").strip()
    if len(currency) != 3:
        return _materialize_observations(rows)

    root_locator = f"/budget-plan/{month or 'current'}"

    def locator(path: str) -> str:
        return f"{root_locator}/{path}"

    common_metadata = _clean_metadata(
        {
            "month": month,
            "currency": currency,
            "temporal_scope": month,
            "entity_scope": "budget_plan",
        }
    )

    def metric_metadata(metric_type: str) -> dict[str, Any] | None:
        return _clean_metadata(
            {
                **(common_metadata or {}),
                "metric_type": metric_type,
            }
        )

    top_currency_fields = (
        ("total_amount", "Monthly budget"),
        ("allocated_amount", "Budget allocated"),
        ("tag_allocated_amount", "Budget tag allocation"),
        ("spent", "Budget spent"),
    )
    for key, label in top_currency_fields:
        _add_currency_evidence(
            rows,
            label=label,
            value=payload.get(key),
            currency=currency,
            locator=locator(key),
            api_endpoint="GET /budgets/plan",
            calculation_method="Resolved monthly budget plan",
            group="budget_plan_summary",
            metadata=metric_metadata(key),
            temporal_scope=month or None,
            entity_scope="budget_plan",
            measure=key,
        )

    for key, label in (
        ("period_day_count", "Budget period length"),
        ("elapsed_day_count", "Budget elapsed days"),
        ("remaining_day_count", "Budget remaining days"),
    ):
        value = _coerce_decimal(payload.get(key))
        if value is None:
            continue
        _add_scalar_evidence(
            rows,
            label=label,
            value=value,
            display_value=f"{value:,.0f} 天",
            unit="days",
            locator=locator(key),
            calculation_method="Calendar position within the budget month",
            group="budget_plan_calendar",
            metadata=metric_metadata(key),
            temporal_scope=month or None,
            entity_scope="budget_plan",
            measure=key,
        )

    def add_derived_currency(
        *,
        key: str,
        label: str,
        expression: str,
        input_keys: tuple[str, ...],
        calculation_method: str,
    ) -> None:
        if _coerce_decimal(payload.get(key)) is None or any(
            _coerce_decimal(payload.get(input_key)) is None for input_key in input_keys
        ):
            return
        _add_currency_evidence(
            rows,
            label=label,
            value=payload.get(key),
            currency=currency,
            locator=locator(key),
            api_endpoint="GET /budgets/plan",
            calculation_method=calculation_method,
            group="budget_plan_summary",
            source="calc",
            kind="derived",
            metadata=metric_metadata(key),
            temporal_scope=month or None,
            entity_scope="budget_plan",
            measure=key,
            derivation={
                "expression": expression,
                "evaluator_version": "decimal-expression-v1",
                "inputs": tuple(
                    {"locator": locator(input_key)} for input_key in input_keys
                ),
            },
        )

    add_derived_currency(
        key="unallocated_amount",
        label="Budget unallocated",
        expression="x0 - x1",
        input_keys=("total_amount", "allocated_amount"),
        calculation_method="Monthly budget - allocated category budget",
    )
    add_derived_currency(
        key="remaining",
        label="Budget remaining",
        expression="x0 - x1",
        input_keys=("total_amount", "spent"),
        calculation_method="Monthly budget - current spend",
    )
    add_derived_currency(
        key="period_daily_budget_amount",
        label="Planned daily budget",
        expression="round(x0 / x1, 2)",
        input_keys=("total_amount", "period_day_count"),
        calculation_method="Monthly budget / budget period days",
    )
    add_derived_currency(
        key="daily_budget_amount",
        label="Remaining daily budget",
        expression="round(x0 / x1, 2)",
        input_keys=("remaining", "remaining_day_count"),
        calculation_method="Remaining budget / remaining days",
    )

    utilization = _coerce_decimal(payload.get("utilization_pct"))
    if (
        utilization is not None
        and _coerce_decimal(payload.get("spent")) is not None
        and _coerce_decimal(payload.get("total_amount")) not in {None, Decimal("0")}
    ):
        _add_scalar_evidence(
            rows,
            label="Budget utilization",
            value=utilization,
            display_value=f"{utilization:,.2f}%",
            unit="percent",
            locator=locator("utilization_pct"),
            calculation_method="Current spend / monthly budget",
            group="budget_plan_summary",
            source="calc",
            kind="derived",
            metadata=metric_metadata("utilization_pct"),
            temporal_scope=month or None,
            entity_scope="budget_plan",
            measure="utilization_pct",
            derivation={
                "expression": "round(x0 / x1 * 100, 2)",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": locator("spent")},
                    {"locator": locator("total_amount")},
                ),
            },
        )

    pace = payload.get("pace")
    if isinstance(pace, dict):
        for key, label in (
            ("expected_amount", "Expected spend to date"),
            ("reserve_amount", "Budget pace reserve"),
            ("deficit_amount", "Budget pace deficit"),
            ("projected_month_end_amount", "Projected month-end spend"),
            ("projected_remaining_spend", "Projected remaining spend"),
            ("historical_projected_p25_amount", "Projected spend P25"),
            ("historical_projected_p50_amount", "Projected spend P50"),
            ("historical_projected_p75_amount", "Projected spend P75"),
        ):
            _add_currency_evidence(
                rows,
                label=label,
                value=pace.get(key),
                currency=currency,
                locator=locator(f"pace/{key}"),
                api_endpoint="GET /budgets/plan",
                calculation_method="Budget pace projection",
                group="budget_plan_pace",
                source="calc",
                kind="observation",
                metadata=common_metadata,
                temporal_scope=month or None,
                entity_scope="budget_plan",
                measure=key,
            )
        for key, label in (
            ("expected_pct", "Expected budget pace"),
            ("actual_pct", "Actual budget pace"),
            ("delta_pct", "Budget pace variance"),
            ("historical_risk_pct", "Budget exhaustion risk"),
        ):
            value = _coerce_decimal(pace.get(key))
            if value is None:
                continue
            _add_scalar_evidence(
                rows,
                label=label,
                value=value,
                display_value=f"{value:,.2f}%",
                unit="percent",
                locator=locator(f"pace/{key}"),
                calculation_method="Budget pace projection",
                group="budget_plan_pace",
                source="calc",
                kind="observation",
                metadata=common_metadata,
                temporal_scope=month or None,
                entity_scope="budget_plan",
                measure=key,
            )
        eta_date = str(pace.get("eta_date") or "").strip()
        if eta_date:
            rows.append(
                {
                    "source": "calc",
                    "kind": "observation",
                    "label": "Projected budget exhaustion date",
                    "display_value": eta_date,
                    "scope": "user_financial",
                    "locator": locator("pace/eta_date"),
                    "api_endpoint": "GET /budgets/plan",
                    "calculation_method": "Budget pace projection",
                    "confidence": 1.0,
                    "group": "budget_plan_pace",
                    "metadata": common_metadata,
                    "temporal_scope": month or None,
                    "entity_scope": "budget_plan",
                }
            )

        projected = _coerce_decimal(pace.get("projected_month_end_amount"))
        budget = _coerce_decimal(payload.get("total_amount"))
        if projected is not None and budget is not None and projected > budget:
            overspend = projected - budget
            _add_scalar_evidence(
                rows,
                label="Projected budget overspend",
                value=overspend,
                display_value=_fmt_currency(overspend, currency),
                unit="currency",
                currency=currency,
                locator=locator("pace/projected_overspend_amount"),
                calculation_method="Projected month-end spend - monthly budget",
                group="budget_plan_pace",
                source="calc",
                kind="derived",
                metadata=common_metadata,
                temporal_scope=month or None,
                entity_scope="budget_plan",
                measure="projected_overspend_amount",
                derivation={
                    "expression": "x0 - x1",
                    "evaluator_version": "decimal-expression-v1",
                    "inputs": (
                        {"locator": locator("pace/projected_month_end_amount")},
                        {"locator": locator("total_amount")},
                    ),
                },
            )

    def append_scoped_rows(collection_name: str, name_key: str) -> None:
        collection = payload.get(collection_name)
        if not isinstance(collection, list):
            return
        scoped: list[tuple[str, str, dict[str, Any]]] = []
        for item in collection:
            if not isinstance(item, dict):
                continue
            name = _safe_name(item.get(name_key), "")
            if collection_name == "categories":
                stable_key = str(item.get("category_id") or "").strip()
                entity_scope = f"category:{stable_key}" if stable_key else ""
            else:
                stable_key = _canonical_tag(item.get("tag"))
                entity_scope = f"budget_tag:{stable_key}" if stable_key else ""
            if not stable_key or not name or not entity_scope:
                continue
            scoped.append((stable_key, entity_scope, item))

        for stable_key, entity_scope, item in sorted(
            scoped, key=lambda entry: entry[0]
        ):
            name = _safe_name(item.get(name_key), stable_key)
            prefix = locator(f"{collection_name}/{_pointer_escape(stable_key)}")
            metadata = _clean_metadata(
                {
                    "month": month,
                    "currency": currency,
                    "temporal_scope": month,
                    "entity_scope": entity_scope,
                    "budget_scope": collection_name,
                    "budget_scope_name": name,
                    "category_id": item.get("category_id"),
                    "tag_key": stable_key if collection_name == "tags" else None,
                }
            )
            for key, suffix in (("allocated_amount", "budget"), ("spent", "spent")):
                _add_currency_evidence(
                    rows,
                    label=f"{name} {suffix}",
                    value=item.get(key),
                    currency=currency,
                    locator=f"{prefix}/{key}",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Resolved monthly budget plan scope",
                    group=f"budget_plan_{collection_name}",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure=key,
                )

            allocated = _coerce_decimal(item.get("allocated_amount"))
            spent = _coerce_decimal(item.get("spent"))
            remaining = _coerce_decimal(item.get("remaining"))
            if remaining is None and allocated is not None and spent is not None:
                remaining = allocated - spent
            if remaining is not None and allocated is not None and spent is not None:
                _add_currency_evidence(
                    rows,
                    label=f"{name} remaining",
                    value=remaining,
                    currency=currency,
                    locator=f"{prefix}/remaining",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Scope budget - scope spend",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="remaining",
                    derivation={
                        "expression": "x0 - x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/allocated_amount"},
                            {"locator": f"{prefix}/spent"},
                        ),
                    },
                )

            period_days = _coerce_decimal(payload.get("period_day_count"))
            remaining_days = _coerce_decimal(payload.get("remaining_day_count"))
            if allocated is not None and period_days not in {None, Decimal("0")}:
                planned_daily = allocated / period_days
                _add_currency_evidence(
                    rows,
                    label=f"{name} planned daily budget",
                    value=planned_daily,
                    currency=currency,
                    locator=f"{prefix}/period_daily_budget_amount",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Scope budget / budget period days",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="period_daily_budget_amount",
                    derivation={
                        "expression": "round(x0 / x1, 2)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/allocated_amount"},
                            {"locator": locator("period_day_count")},
                        ),
                    },
                )
            if remaining is not None and remaining_days not in {None, Decimal("0")}:
                remaining_daily = remaining / remaining_days
                _add_currency_evidence(
                    rows,
                    label=f"{name} remaining daily budget",
                    value=remaining_daily,
                    currency=currency,
                    locator=f"{prefix}/daily_budget_amount",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Scope remaining / remaining days",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="daily_budget_amount",
                    derivation={
                        "expression": "round(x0 / x1, 2)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/remaining"},
                            {"locator": locator("remaining_day_count")},
                        ),
                    },
                )

            utilization = None
            if allocated not in {None, Decimal("0")} and spent is not None:
                utilization = spent / allocated * Decimal("100")
                _add_scalar_evidence(
                    rows,
                    label=f"{name} utilization",
                    value=utilization,
                    display_value=f"{utilization:,.2f}%",
                    unit="percent",
                    locator=f"{prefix}/utilization_pct",
                    calculation_method="Scope spend / scope budget * 100",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="utilization_pct",
                    derivation={
                        "expression": "round(x0 / x1 * 100, 2)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/spent"},
                            {"locator": f"{prefix}/allocated_amount"},
                        ),
                    },
                )

            total_budget = _coerce_decimal(payload.get("total_amount"))
            if allocated is not None and total_budget not in {None, Decimal("0")}:
                allocation = allocated / total_budget * Decimal("100")
                _add_scalar_evidence(
                    rows,
                    label=f"{name} allocation share",
                    value=allocation,
                    display_value=f"{allocation:,.2f}%",
                    unit="percent",
                    locator=f"{prefix}/allocation_pct",
                    calculation_method="Scope budget / monthly budget * 100",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="allocation_pct",
                    derivation={
                        "expression": "round(x0 / x1 * 100, 2)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/allocated_amount"},
                            {"locator": locator("total_amount")},
                        ),
                    },
                )

            if allocated is not None and spent is not None and spent > allocated:
                overspend_amount = spent - allocated
                _add_currency_evidence(
                    rows,
                    label=f"{name} budget overspend amount",
                    value=overspend_amount,
                    currency=currency,
                    locator=f"{prefix}/overspend_amount",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Scope spend - scope budget",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="overspend_amount",
                    derivation={
                        "expression": "x0 - x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{prefix}/spent"},
                            {"locator": f"{prefix}/allocated_amount"},
                        ),
                    },
                )

            if utilization is not None and utilization > 100:
                overspend_pct = utilization - Decimal("100")
                _add_scalar_evidence(
                    rows,
                    label=f"{name} budget overspend",
                    value=overspend_pct,
                    display_value=f"{overspend_pct:,.2f}%",
                    unit="percent",
                    locator=f"{prefix}/overspend_pct",
                    calculation_method="Budget utilization - 100%",
                    group=f"budget_plan_{collection_name}",
                    source="calc",
                    kind="derived",
                    metadata=metadata,
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="overspend_pct",
                    derivation={
                        "expression": "x0 - 100",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": ({"locator": f"{prefix}/utilization_pct"},),
                    },
                )

    append_scoped_rows("categories", "category_name")
    append_scoped_rows("tags", "tag")
    return _materialize_observations(rows)


__all__ = [
    "extract_accounts_read_evidence",
    "extract_budget_plan_evidence",
    "extract_card_statement_read_evidence",
    "extract_recent_spending_read_evidence",
    "extract_subscriptions_read_evidence",
    "extract_upcoming_payments_read_evidence",
]
