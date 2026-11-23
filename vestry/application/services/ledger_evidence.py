"""Source observations for canonical ledger domain results."""

from __future__ import annotations

import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.application.services.ledger_read_contract import (
    STATEMENT_COMPONENT_DEFINITIONS,
)
from vestry.application.services.ledger_transaction_query_contract import (
    transaction_query_covers_match_set,
)
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    CanonicalLiteral,
    CanonicalLiteralDatatype,
    DomainFunctionDerivationDraft,
    EvidenceDerivationInput,
    LiteralSemanticKey,
)
from vestry.attribution.financial_evidence import format_currency as _fmt_currency
from vestry.attribution.financial_evidence import period_metadata
from vestry.attribution.scope import canonical_scope_payload
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.attribution.tool_evidence import (
    materialize_observations as _materialize_observations,
)
from vestry.ledger.currencies import currency_minor_units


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
    aggregation: str | None = None,
    per_unit: str | None = None,
    measure: str | None = None,
    metric_id: str | None = None,
    derivation: dict[str, Any] | None = None,
    raw_fields: Any | None = None,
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
            "display_value": _fmt_currency(numeric, currency, per_unit=per_unit),
            "unit": "currency",
            "currency": currency,
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "group": group,
            "metadata": metadata,
            "temporal_scope": temporal_scope,
            "entity_scope": entity_scope,
            "aggregation": aggregation,
            "per_unit": per_unit,
            "measure": measure,
            "metric_id": metric_id or (metadata or {}).get("metric_type"),
            "derivation": derivation,
            "raw_fields": raw_fields,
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
    per_unit: str | None = None,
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
    raw_fields: Any | None = None,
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
            "per_unit": per_unit,
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "group": group,
            "metadata": metadata,
            "derivation": derivation,
            "temporal_scope": temporal_scope,
            "entity_scope": entity_scope,
            "measure": measure,
            **({"raw_fields": raw_fields} if raw_fields is not None else {}),
        }
    )


def _add_literal_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    datatype: CanonicalLiteralDatatype,
    field_id: str,
    entity_id: str,
    locator: str,
    api_endpoint: str,
    calculation_method: str,
    group: str,
    metadata: dict[str, Any] | None = None,
    period_id: str | None = None,
    raw_fields: Any | None = None,
) -> None:
    if value is None:
        return
    lexical_value = (
        str(value).lower() if isinstance(value, bool) else str(value).strip()
    )
    if not lexical_value:
        return
    rows.append(
        {
            "source": "ledger",
            "kind": "context",
            "label": label,
            "display_value": lexical_value,
            "literal": CanonicalLiteral(
                lexical_value=lexical_value,
                datatype=datatype,
                semantic_key=LiteralSemanticKey(
                    field_id=field_id,
                    entity_id=entity_id,
                    period_id=period_id,
                ),
            ),
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "group": group,
            "metadata": metadata,
            "raw_fields": raw_fields,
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


_TRANSACTION_AUTHORING_FIELDS = (
    ("transaction_date", "Date"),
    ("description", "Description"),
    ("amount", "Amount"),
)


def _with_authoring_record_field(
    metadata: dict[str, Any],
    *,
    schema_id: str,
    record_id: str,
    field_id: str,
    collection_id: str | None = None,
    collection_label: str | None = None,
    fields: tuple[tuple[str, str], ...] = _TRANSACTION_AUTHORING_FIELDS,
) -> dict[str, Any]:
    """Attach a producer-owned record schema without interpreting prose."""

    field_ids = tuple(field[0] for field in fields)
    field_labels = dict(fields)
    if not record_id or field_id not in field_labels:
        return metadata
    return {
        **metadata,
        AUTHORING_RECORD_METADATA_KEY: {
            "schema_id": schema_id,
            "record_id": record_id,
            "field_id": field_id,
            "field_label": field_labels[field_id],
            "field_order": field_ids.index(field_id),
            "required_field_ids": list(field_ids),
            "collection_id": collection_id,
            "collection_label": collection_label,
        },
    }


def _complete_record_evidence(
    rows: list[dict[str, Any]],
    *,
    start: int,
    record: dict[str, Any],
    record_id: str,
    entity_type: str,
    prefix: str,
    literal_fields: dict[str, CanonicalLiteralDatatype],
    api_endpoint: str,
    group: str,
    metadata: dict[str, Any],
) -> None:
    """Group explicitly produced fields, adding the source-owned literal facts.

    A record only declares fields actually captured in this source result.
    Missing optional facts remain absent; no value or identity is inferred.
    """
    existing = {row["locator"] for row in rows[start:]}
    for field, datatype in literal_fields.items():
        locator = f"{prefix}.{field}"
        if locator in existing:
            continue
        value: Any = record
        for part in field.split("."):
            if isinstance(value, dict):
                value = value.get(part)
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                value = None
                break
        _add_literal_evidence(
            rows,
            label=f"{record.get('name') or entity_type} {field.replace('_', ' ')}",
            value=value,
            datatype=datatype,
            field_id=f"{entity_type}_{field}",
            entity_id=f"{entity_type}:{record_id}",
            locator=locator,
            api_endpoint=api_endpoint,
            calculation_method="Recorded source field",
            group=group,
            metadata=metadata,
        )
    if not record_id:
        return
    record_rows = rows[start:]
    fields = tuple(
        (row["locator"].removeprefix(f"{prefix}."), row["label"]) for row in record_rows
    )
    for row, (field_id, _label) in zip(record_rows, fields, strict=True):
        row["metadata"] = _with_authoring_record_field(
            row.get("metadata") or {},
            schema_id=f"ledger.{entity_type}.v1",
            record_id=record_id,
            field_id=field_id,
            fields=fields,
        )


def _metadata_with_account_identity(
    raw: dict[str, Any],
    account: dict[str, Any],
    *,
    account_id: str = "",
    account_name: str = "",
) -> dict[str, Any]:
    """Keep the canonical four-field account snapshot on every account-backed fact."""

    return {
        **(_clean_metadata(raw) or {}),
        "account_id": str(account.get("account_id") or account_id).strip(),
        "account_name": str(account.get("account_name") or account_name).strip(),
        "card_network": str(account.get("card_network") or "generic").strip(),
        "card_last4": str(account.get("card_last4") or "").strip() or None,
    }


def _nested_value(
    row: dict[str, Any],
    detail: dict[str, Any],
    key: str,
) -> Any:
    """Read a canonical obligation field with legacy-detail compatibility."""

    value = row.get(key)
    return detail.get(key) if value in (None, "") else value


def _upcoming_query_scope(payload: dict[str, Any]) -> dict[str, Any]:
    raw_scope = payload.get("query_scope")
    query_scope = dict(raw_scope) if isinstance(raw_scope, dict) else {}
    for key in (
        "entity_scope",
        "as_of",
        "horizon_start",
        "horizon_date",
        "timezone",
        "include_overdue",
        "source_types",
    ):
        if query_scope.get(key) in (None, "") and payload.get(key) not in (None, ""):
            query_scope[key] = payload.get(key)
    return query_scope


def _upcoming_scope_fingerprint(
    payload: dict[str, Any],
    obligation: dict[str, Any] | None = None,
) -> str:
    if obligation is not None:
        direct = str(obligation.get("scope_fingerprint") or "").strip()
        if direct:
            return direct
    query_scope = _upcoming_query_scope(payload)
    return str(
        query_scope.get("scope_fingerprint") or payload.get("scope_fingerprint") or ""
    ).strip()


def _upcoming_temporal_scope(query_scope: dict[str, Any]) -> str | None:
    as_of = str(query_scope.get("as_of") or "").strip()
    horizon_date = str(query_scope.get("horizon_date") or "").strip()
    if as_of and horizon_date:
        return f"{as_of}/{horizon_date}"
    return as_of or horizon_date or None


def _obligation_entity_type(source_type: str) -> str:
    return {
        "subscription": "subscription",
        "installment": "installment",
        "card_statement": "statement",
    }.get(source_type, "payment")


def _obligation_calculation_method(source_type: str) -> str:
    return {
        "subscription": (
            "Projected subscription payment occurrence from the canonical "
            "subscription schedule"
        ),
        "installment": (
            "Projected installment payment occurrence from the canonical "
            "installment schedule"
        ),
        "card_statement": "Actionable finalized card-statement remaining due",
    }.get(source_type, "Upcoming payment obligation from ledger records")


def extract_bookkeeping_defaults_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Bind inferred defaults to the exact transaction frontier that voted for them."""

    rows: list[dict[str, Any]] = []
    frontier = [
        str(value)
        for value in payload.get("matched_transaction_ids") or []
        if str(value).strip()
    ]
    scope_metadata = {
        "ledger_id": payload.get("ledger_id"),
        "as_of": payload.get("as_of"),
        "scope_fingerprint": payload.get("scope_fingerprint"),
        "source_revision": payload.get("source_revision"),
    }
    match_count = payload.get("match_count")
    if _coerce_decimal(match_count) is not None:
        _add_scalar_evidence(
            rows,
            label="Bookkeeping match count",
            value=match_count,
            display_value=str(match_count),
            unit="count",
            locator="match_count",
            api_endpoint="vql:transaction.defaults",
            calculation_method=(
                "Count of canonical current transactions contributing to the "
                "bookkeeping suggestion"
            ),
            group="bookkeeping_match_summary",
            metadata=_clean_metadata(
                {
                    **scope_metadata,
                    "source_record_keys": frontier,
                    "source_record_identity": "transaction_id",
                    "match_basis": payload.get("match_basis"),
                    "candidate_source": payload.get("candidate_source"),
                }
            ),
            entity_scope="ledger_transactions",
            measure="transaction_count",
        )

    top_account = payload.get("top_account")
    if isinstance(top_account, dict):
        account_id = str(top_account.get("id") or "").strip()
        account_name = str(top_account.get("name") or account_id).strip()
        if account_id:
            _add_literal_evidence(
                rows,
                label="Suggested bookkeeping account",
                value=account_name,
                datatype="string",
                field_id="account_name",
                entity_id=f"account:{account_id}",
                locator="top_account.name",
                api_endpoint="vql:transaction.defaults",
                calculation_method=(
                    "Highest-ranked account among the matched transaction frontier"
                ),
                group="bookkeeping_ranked_defaults",
                metadata=_clean_metadata(
                    {
                        **scope_metadata,
                        "account_id": account_id,
                        "account_name": account_name,
                        "source_record_keys": frontier,
                        "confidence": payload.get("top_account_confidence"),
                    }
                ),
                raw_fields=top_account,
            )

    top_category = payload.get("top_category")
    if isinstance(top_category, dict):
        category_id = str(top_category.get("id") or "").strip()
        category_path_value = str(top_category.get("path") or "").strip()
        category_name = str(top_category.get("name") or "").strip()
        category_path = category_path_value or category_name or category_id
        category_label_field = (
            "path" if category_path_value else "name" if category_name else "id"
        )
        if category_id:
            _add_literal_evidence(
                rows,
                label="Suggested bookkeeping category",
                value=category_path,
                datatype="string",
                field_id="category_path",
                entity_id=f"category:{category_id}",
                locator=f"top_category.{category_label_field}",
                api_endpoint="vql:transaction.defaults",
                calculation_method=(
                    "Highest-ranked category among the matched transaction frontier"
                ),
                group="bookkeeping_ranked_defaults",
                metadata=_clean_metadata(
                    {
                        **scope_metadata,
                        "category_id": category_id,
                        "category_path": category_path,
                        "source_record_keys": frontier,
                        "confidence": payload.get("top_category_confidence"),
                    }
                ),
                raw_fields=top_category,
            )

    # The singleton default and candidate lists are different source coordinates.
    # Publish every advertised numeric field at its own coordinate; otherwise
    # VQL correctly treats an unbound number as missing during projection.
    ranked = [
        ("top_account", "account", top_account),
        ("top_category", "category", top_category),
        *(
            (f"top_accounts.{i}", "account", item)
            for i, item in enumerate(payload.get("top_accounts") or [])
        ),
        *(
            (f"top_categories.{i}", "category", item)
            for i, item in enumerate(payload.get("top_categories") or [])
        ),
    ]
    for path, entity, candidate in ranked:
        if not isinstance(candidate, dict):
            continue
        entity_id = str(candidate.get("id") or "")
        label = candidate.get("path") or candidate.get("name") or entity_id
        for field in ("count", "score"):
            value = candidate.get(field)
            _add_scalar_evidence(
                rows,
                label=f"{label} {field}",
                value=value,
                display_value=str(value),
                unit="count" if field == "count" else None,
                locator=f"{path}.{field}",
                api_endpoint="vql:transaction.defaults",
                calculation_method=(
                    "Matched transaction vote count"
                    if field == "count"
                    else "History-derived ranking score"
                ),
                group="bookkeeping_ranked_defaults",
                metadata=_clean_metadata(
                    {
                        **scope_metadata,
                        f"{entity}_id": entity_id,
                        "source_record_keys": frontier,
                    }
                ),
                entity_scope=f"{entity}:{entity_id}",
                measure="transaction_count" if field == "count" else "ranking_score",
            )
    for field in ("overall_score", "top_account_score", "top_category_score"):
        value = payload.get(field)
        _add_scalar_evidence(
            rows,
            label=field,
            value=value,
            display_value=str(value),
            unit=None,
            locator=field,
            api_endpoint="vql:transaction.defaults",
            calculation_method="History-derived ranking score",
            group="bookkeeping_ranked_defaults",
            metadata=_clean_metadata(
                {**scope_metadata, "source_record_keys": frontier}
            ),
            measure="ranking_score",
        )

    for index, item in enumerate(payload.get("recent_matches") or []):
        if not isinstance(item, dict):
            continue
        transaction_id = str(item.get("transaction_id") or "").strip()
        currency = str(item.get("currency") or "").strip().upper()
        if not transaction_id or not currency:
            continue
        _add_currency_evidence(
            rows,
            label=f"Matched transaction {transaction_id}",
            value=item.get("amount"),
            currency=currency,
            locator=f"recent_matches.{index}.amount",
            api_endpoint="vql:transaction.defaults",
            calculation_method="Canonical amount of a ranked matching transaction",
            group="bookkeeping_recent_matches",
            metadata=_clean_metadata(
                {
                    **scope_metadata,
                    "transaction_id": transaction_id,
                    "source_record_key": transaction_id,
                    "transaction_date": item.get("date"),
                    "description": item.get("description"),
                }
            ),
            temporal_scope=str(item.get("date") or "").strip() or None,
            entity_scope=f"transaction:{transaction_id}",
            measure="cash_flow_amount",
            metric_id="transaction_amount",
            raw_fields=item,
        )

    return _materialize_observations(rows)


def extract_posted_transactions_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Exact posted records; relational operators own membership and aggregates."""
    rows: list[dict[str, Any]] = []
    _append_posted_transaction_evidence(
        rows,
        payload,
        authoring_schema_id="ledger.transaction.v2",
        text_query="",
        account_id_field="source_account_id",
        account_name_field="source_account",
    )
    return _materialize_observations(rows)


def _append_posted_transaction_evidence(
    rows,
    payload,
    *,
    authoring_schema_id,
    text_query,
    account_id_field,
    account_name_field,
):
    reporting_rates = {}
    for index, rate in enumerate(payload.get("reporting_rates", [])):
        locator = f"reporting_rates.{index}.rate"
        reporting_rates[(rate["base_currency"], rate["date"])] = locator
        _add_scalar_evidence(
            rows,
            label=f"FX {rate['base_currency']}/{rate['quote_currency']}",
            value=rate["rate"],
            display_value=_fmt_currency(
                rate["rate"], rate["quote_currency"], per_unit=rate["base_currency"]
            ),
            unit=rate["quote_currency"],
            currency=rate["quote_currency"],
            per_unit=rate["base_currency"],
            measure="fx_rate",
            temporal_scope=rate["date"],
            locator=locator,
            api_endpoint="vql:transaction",
            calculation_method="Canonical ledger FX for the transaction valuation date",
            group="transaction_reporting_rates",
            metadata={"valuation_date": rate["date"]},
        )
    for idx, item in enumerate(payload.get("items") or []):
        if not isinstance(item, dict):
            continue
        currency = str(item.get("currency") or "")
        description = _safe_name(item.get("description"), "Transaction")
        tx_date = str(item.get("transaction_date") or "").strip()
        account_name = str(item.get(account_name_field) or "").strip()
        account_id = str(item.get(account_id_field) or "").strip()
        transaction_id = str(item.get("transaction_id") or "").strip()
        transaction_type = str(item.get("transaction_type") or "").strip()
        metadata = _metadata_with_account_identity(
            {
                "transaction_id": transaction_id,
                "journal_entry_id": str(item.get("journal_entry_id") or "").strip(),
                "entry_kind": str(item.get("entry_kind") or "").strip(),
                **{
                    name: item[name]
                    for side in ("source", "destination")
                    for suffix in ("is_system", "system_purpose", "linked_account_id")
                    if (name := f"{side}_account_{suffix}") in item
                },
                "source_record_key": transaction_id,
                "entity_type": "transaction",
                "transaction_description": description,
                "transaction_type": transaction_type,
                "exclude_from_ei": item.get("exclude_from_ei"),
                "exclude_from_budget": item.get("exclude_from_budget"),
                "transaction_date": tx_date,
                "category": str(item.get("category") or "").strip(),
                "category_id": str(item.get("category_id") or "").strip(),
                "temporal_source_field": "transaction_date",
                "raw_fields_binding": "source_record",
            },
            item,
            account_id=account_id,
            account_name=account_name,
        )
        label = f"{description} {transaction_type or 'transaction'}"
        if tx_date:
            label = f"{label} ({tx_date})"
        transaction_entity_id = f"transaction:{transaction_id}"
        authoring_record_kwargs = {
            "schema_id": authoring_schema_id,
            "record_id": transaction_id,
            "collection_id": str(payload.get("scope_fingerprint") or "").strip()
            or None,
            "collection_label": text_query or None,
        }
        _add_literal_evidence(
            rows,
            label=f"{description} account name",
            value=account_name,
            datatype="string",
            field_id="account_name",
            entity_id=transaction_entity_id,
            locator=f"items.{idx}.{account_name_field}",
            api_endpoint="vql:transaction",
            calculation_method="Canonical ledger transaction account name",
            group="transaction_query_items",
            metadata=metadata,
            period_id=tx_date or None,
            raw_fields=item,
        )
        for field, measure in (
            ("installment_payment_number", "payment_number"),
            ("installment_payments_total", "installments_total"),
        ):
            _add_scalar_evidence(
                rows,
                label=f"{description} {field.replace('_', ' ')}",
                value=item.get(field),
                display_value=str(item.get(field)),
                unit="count",
                locator=f"items.{idx}.{field}",
                api_endpoint="vql:transaction",
                calculation_method="Recorded installment period count",
                group="transaction_query_items",
                metadata={
                    **metadata,
                    "installment_plan_id": item.get("installment_plan_id"),
                    "entity_id": (
                        f"installment:{item['installment_plan_id']}"
                        if item.get("installment_plan_id")
                        else transaction_entity_id
                    ),
                },
                temporal_scope=tx_date or None,
                entity_scope=(
                    f"installment:{item['installment_plan_id']}"
                    if item.get("installment_plan_id")
                    else transaction_entity_id
                ),
                measure=measure,
                raw_fields=item,
            )
        _add_literal_evidence(
            rows,
            label=f"{description} description",
            value=description,
            datatype="string",
            field_id="description",
            entity_id=transaction_entity_id,
            locator=f"items.{idx}.description",
            api_endpoint="vql:transaction",
            calculation_method="Canonical ledger transaction description",
            group="transaction_query_items",
            metadata=_with_authoring_record_field(
                metadata,
                field_id="description",
                **authoring_record_kwargs,
            ),
            period_id=tx_date or None,
            raw_fields=item,
        )
        if tx_date:
            _add_literal_evidence(
                rows,
                label=f"{description} transaction date",
                value=tx_date,
                datatype="date",
                field_id="transaction_date",
                entity_id=transaction_entity_id,
                locator=f"items.{idx}.transaction_date",
                api_endpoint="vql:transaction",
                calculation_method="Canonical ledger transaction date",
                group="transaction_query_items",
                metadata=_with_authoring_record_field(
                    metadata,
                    field_id="transaction_date",
                    **authoring_record_kwargs,
                ),
                period_id=tx_date,
                raw_fields=item,
            )
        _add_currency_evidence(
            rows,
            label=label,
            value=item.get("amount"),
            currency=currency,
            locator=f"items.{idx}.amount",
            api_endpoint="vql:transaction",
            calculation_method="Canonical ledger transaction amount",
            group="transaction_query_items",
            metadata=_with_authoring_record_field(
                metadata,
                field_id="amount",
                **authoring_record_kwargs,
            ),
            temporal_scope=tx_date or None,
            entity_scope=transaction_entity_id,
            measure="cash_flow_amount",
            metric_id="transaction_amount",
            raw_fields=item,
        )

        reporting = item.get("reporting_amount")
        if reporting is not None:
            derivation = None
            if "reporting_rates" in payload:
                inputs = [{"locator": f"items.{idx}.amount"}]
                expression = "abs(x0)"
                if currency != reporting["currency"]:
                    inputs.append({"locator": reporting_rates[(currency, tx_date)]})
                    expression += " * x1"
                minor_units = currency_minor_units(reporting["currency"])
                derivation = {
                    "expression": f"round({expression}, {minor_units})",
                    "evaluator_version": "decimal-expression-v1",
                    "precision": 38,
                    "rounding_mode": "ROUND_HALF_UP",
                    "inputs": tuple(inputs),
                }
            _add_currency_evidence(
                rows,
                label=f"{label} in reporting currency",
                value=reporting["amount"],
                currency=reporting["currency"],
                locator=f"items.{idx}.reporting_amount.amount",
                api_endpoint="vql:transaction",
                calculation_method=(
                    "Canonical transaction-date FX valuation used by Quant"
                ),
                group="transaction_query_items",
                metadata={**metadata, "currency": reporting["currency"]},
                temporal_scope=tx_date or None,
                entity_scope=transaction_entity_id,
                measure="cash_flow_amount",
                metric_id="transaction_reporting_amount",
                source="calc" if derivation else "ledger",
                kind="derived" if derivation else "metric",
                derivation=derivation,
                raw_fields=item,
            )


def extract_transactions_query_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Bind transaction-query counts and amounts to generation-time records."""

    rows: list[dict[str, Any]] = []
    match_set_complete = transaction_query_covers_match_set(payload)
    raw_scope = payload.get("query_scope")
    query_scope = raw_scope if isinstance(raw_scope, dict) else {}
    start_date = str(query_scope.get("start_date") or "").strip()
    end_date = str(query_scope.get("end_date") or "").strip()
    temporal_scope = (
        f"{start_date}/{end_date}"
        if start_date and end_date
        else start_date or end_date or None
    )
    text_query = str(query_scope.get("text_query") or "").strip()
    matched_count = payload.get("matched_count")
    if _coerce_decimal(matched_count) is not None:
        _add_scalar_evidence(
            rows,
            label=(
                f"Matched transaction count ({text_query})"
                if text_query
                else "Matched transaction count"
            ),
            value=matched_count,
            display_value=str(matched_count),
            unit="count",
            locator="matched_count",
            api_endpoint="vql:transaction",
            calculation_method="Count returned by the canonical transaction query",
            group="transaction_query_summary",
            metadata={
                **_clean_metadata(
                    {
                        "metric_type": "transaction_query_matched_count",
                        "text_query": text_query,
                        "text_match": query_scope.get("text_match"),
                        "returned_count": payload.get("returned_count"),
                        "has_more": payload.get("has_more"),
                        "count_source_locator": "match_frontier.record_keys",
                        "count_source_identity": "transaction_id",
                        "source_revision": payload.get("source_revision"),
                    }
                ),
                **period_metadata(query_scope),
            },
            temporal_scope=temporal_scope,
            entity_scope=str(query_scope.get("entity_scope") or "ledger_transactions"),
            measure="transaction_count",
        )
    _add_scalar_evidence(
        rows,
        label="Returned transaction count",
        value=payload.get("returned_count"),
        display_value=str(payload.get("returned_count")),
        unit="count",
        locator="returned_count",
        api_endpoint="vql:transaction",
        calculation_method="Recorded transaction count for the returned page",
        group="transaction_query_summary",
        metadata=_clean_metadata(
            {
                "metric_type": "transaction_query_returned_count",
                "completeness": "returned_page_only",
                "cursor_offset": query_scope.get("cursor_offset"),
                "source_revision": payload.get("source_revision"),
            }
        ),
        temporal_scope=temporal_scope,
        entity_scope=(
            f"transaction_query:{payload.get('scope_fingerprint') or 'unscoped'}:"
            f"returned_page:{query_scope.get('cursor_offset', 0)}"
        ),
        measure="transaction_returned_count",
    )
    activity_date_count = payload.get("distinct_transaction_date_count")
    if _coerce_decimal(activity_date_count) is not None:
        _add_scalar_evidence(
            rows,
            label=(
                f"Distinct transaction dates ({text_query})"
                if text_query
                else "Distinct transaction dates"
            ),
            value=activity_date_count,
            display_value=str(activity_date_count),
            unit="count",
            locator="distinct_transaction_date_count",
            api_endpoint="vql:transaction",
            calculation_method=(
                "Distinct calendar dates in the complete transaction match frontier"
            ),
            group="transaction_query_summary",
            metadata={
                **_clean_metadata(
                    {
                        "metric_type": "transaction_query_activity_date_count",
                        "text_query": text_query,
                        "text_match": query_scope.get("text_match"),
                        "activity_dates": payload.get("distinct_transaction_dates"),
                        "count_source_locator": "match_frontier.record_dates",
                        "count_source_aggregation": "distinct",
                        "source_revision": payload.get("source_revision"),
                    }
                ),
                **period_metadata(query_scope),
            },
            temporal_scope=temporal_scope,
            entity_scope=str(query_scope.get("entity_scope") or "ledger_transactions"),
            measure="transaction_activity_date_count",
        )

    query_entity_id = (
        f"transaction_query:{payload.get('scope_fingerprint') or 'unscoped'}"
    )
    match_frontier = payload.get("match_frontier")
    frontier_algorithm = (
        str(match_frontier.get("algorithm") or "").strip()
        if isinstance(match_frontier, dict)
        else ""
    )
    authoring_schema_id = (
        "ledger.transaction.v2"
        if frontier_algorithm == "ledger-transaction-frontier-v2"
        else "ledger.transaction.v1"
    )
    for date_idx, activity_date in enumerate(
        payload.get("distinct_transaction_dates") or []
    ):
        _add_literal_evidence(
            rows,
            label=(
                f"Matched transaction date ({text_query})"
                if text_query
                else "Matched transaction date"
            ),
            value=activity_date,
            datatype="date",
            field_id="distinct_transaction_date",
            entity_id=query_entity_id,
            period_id=str(activity_date),
            locator=f"distinct_transaction_dates.{date_idx}",
            api_endpoint="vql:transaction",
            calculation_method=(
                "Canonical distinct transaction date returned by the ledger query"
            ),
            group="transaction_query_activity_dates",
            metadata=_clean_metadata(
                {
                    "text_query": text_query,
                    "source_revision": payload.get("source_revision"),
                }
            ),
            raw_fields=activity_date,
        )

    _append_posted_transaction_evidence(
        rows,
        payload,
        authoring_schema_id=authoring_schema_id,
        text_query=text_query,
        account_id_field="account_id",
        account_name_field="account_name",
    )

    label_prefix = (
        f"Matched transactions ({text_query})" if text_query else "Matched transactions"
    )
    for grain, period_field, date_width, amount_metric in (
        ("date", "transaction_date", 10, "transaction_date_amount_total"),
        ("period", "period", 7, "transaction_amount_total"),
    ):
        totals_field = f"returned_{grain}_totals"
        for total_idx, total in enumerate(payload[totals_field]):
            period, currency = total[period_field], total["currency"]
            matching = [
                item_idx
                for item_idx, item in enumerate(payload["items"])
                if item["transaction_date"][:date_width] == period
                and item["currency"] == currency
            ]
            aggregate_entity = (
                f"transaction_query:{payload.get('scope_fingerprint')}:"
                f"{period}:{currency}"
            )
            metadata = {
                "entity_id": aggregate_entity,
                "period_id": period,
                "text_query": text_query,
                "currency": currency,
                "match_set_complete": match_set_complete,
            }
            amounts = [("amount", currency, total["amount"])]
            reporting = total.get("reporting_amount")
            if reporting is not None:
                amounts.append(
                    (
                        "reporting_amount.amount",
                        reporting["currency"],
                        reporting["amount"],
                    )
                )
            for amount_field, amount_currency, amount in amounts:
                is_reporting = amount_field != "amount"
                _add_currency_evidence(
                    rows,
                    label=f"{label_prefix} total for {period}"
                    + (" in reporting currency" if is_reporting else ""),
                    value=amount,
                    currency=amount_currency,
                    locator=f"{totals_field}.{total_idx}.{amount_field}",
                    api_endpoint="vql:transaction",
                    calculation_method=(
                        "Deterministic sum of returned transaction amounts"
                    ),
                    group=f"transaction_query_{grain}_totals",
                    kind="derived",
                    metadata=_clean_metadata(
                        {
                            **metadata,
                            "currency": amount_currency,
                            "original_currency": currency,
                            "transaction_count": total["count"],
                        }
                    ),
                    temporal_scope=period,
                    entity_scope=aggregate_entity,
                    aggregation="sum",
                    measure="cash_flow_amount",
                    metric_id=(
                        amount_metric.replace("amount", "reporting_amount")
                        if is_reporting
                        else amount_metric
                    ),
                    derivation={
                        "expression": " + ".join(f"x{i}" for i in range(len(matching))),
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": tuple(
                            {"locator": f"items.{i}.{amount_field}"} for i in matching
                        ),
                    },
                )
            _add_scalar_evidence(
                rows,
                label=f"{label_prefix} count for {period}",
                value=total["count"],
                display_value=str(total["count"]),
                unit="count",
                locator=f"{totals_field}.{total_idx}.count",
                api_endpoint="vql:transaction",
                calculation_method=(
                    "Count of returned transactions by period and currency"
                ),
                group=f"transaction_query_{grain}_totals",
                metadata=_clean_metadata(
                    {**metadata, "metric_type": f"transaction_query_{grain}_count"}
                ),
                temporal_scope=period,
                entity_scope=aggregate_entity,
                measure="transaction_count",
            )

    return _materialize_observations(rows)


def extract_credit_card_proposal_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Amounts owned by a proposal revision, never evidence of a posted payment."""
    rows: list[dict[str, Any]] = []
    group = payload.get("proposal_group") or {}
    for index, item in enumerate(group.get("items") or []):
        action = item.get("action_type")
        if action not in {
            "pay_credit_card_statement",
            "set_credit_card_statement_control",
        }:
            continue
        payment = action == "pay_credit_card_statement"
        revision = item["current_revision"]
        impact = revision["impact_snapshot"]
        details = revision["details"]
        identity = (
            f"proposal:{group['group_id']}:{item['item_id']}:{revision['revision_id']}"
        )
        account_id = details["card_account_id" if payment else "account_id"]
        account_name = details["card_account" if payment else "account_name"]
        observed_at = details["payment_date" if payment else "as_of"]
        metadata = {
            "proposal_group_id": group["group_id"],
            "proposal_item_id": item["item_id"],
            "proposal_revision_id": revision["revision_id"],
            "proposal_status": item["status"],
            "statement_id": details["statement_id"],
            "account_id": account_id,
            "account_name": account_name,
            "closing_date": details["closing_date"],
            "payment_date" if payment else "as_of": observed_at,
        }
        if payment:
            metadata.update(
                payment_kind=details["payment_kind"],
                cycle_state_before=details.get("cycle_state"),
                obligation_state_before=details.get("obligation_state"),
            )
        else:
            metadata.update(action=details["operation"])
            _add_literal_evidence(
                rows,
                label=f"{account_name} {details['closing_date']} {details['action']}",
                value=details["operation"],
                datatype="string",
                field_id="statement_action",
                entity_id=identity,
                period_id=observed_at,
                locator=f"proposal_group.items.{index}.current_revision.details.operation",
                api_endpoint="vql:payment.statement_control",
                calculation_method=(
                    "Pending user-approved control. Manual close acknowledges the "
                    "statement as handled and removes it from Chat statement reads "
                    "and payment choices; reopen restores its visibility. "
                    "Carry-forward controls change later payment plans."
                ),
                group="credit_card_proposal",
                metadata=metadata,
            )
            continue
        fields = (
            ("payment_amount", "payment_currency", "Proposed card receipt"),
            ("funding_amount", "funding_currency", "Proposed funding debit"),
        )
        for field, currency_field, label in fields:
            _add_currency_evidence(
                rows,
                label=(f"{account_name} {details['closing_date']} {label}"),
                value=impact[field],
                currency=impact[currency_field],
                locator=f"proposal_group.items.{index}.current_revision.impact_snapshot.{field}",
                api_endpoint="vql:payment.pay_statement",
                calculation_method=(
                    "Proposed payment compared with the selected statement's "
                    "remaining due: under = partial, exact = exact remaining "
                    "balance, over = above remaining balance. State before is "
                    "the preparation snapshot; approval status describes the "
                    "operation, not whether the statement is settled. Actual "
                    "settlement comes from a fresh statement read."
                ),
                group="credit_card_proposal",
                metadata=metadata,
                entity_scope=identity,
                temporal_scope=observed_at,
                measure=f"proposed_{field}",
            )
    return _materialize_observations(rows)


def _append_statement_payment_status_evidence(
    rows: list[dict[str, Any]],
    account: dict[str, Any],
    *,
    locator_prefix: str,
    api_endpoint: str,
) -> None:
    account_id = str(account.get("account_id") or account.get("id") or "")
    name = str(account.get("account_name") or account.get("name") or "Card")
    _add_literal_evidence(
        rows,
        label=f"{name} statement payment status",
        value=account.get("statement_payment_status"),
        datatype="string",
        field_id="statement_payment_status",
        entity_id=account_id,
        locator=f"{locator_prefix}.statement_payment_status",
        api_endpoint=api_endpoint,
        calculation_method="Payment eligibility of assistant-visible statements",
        group="card_statement_summary",
        metadata=_metadata_with_account_identity(
            {"entity_type": "account", "source_record_key": account_id},
            account,
            account_id=account_id,
            account_name=name,
        ),
    )


def _append_account_read_evidence(
    rows: list[dict[str, Any]],
    account: dict[str, Any],
    *,
    locator_prefix: str,
    api_endpoint: str,
) -> None:
    """Account values and classifications with their recorded balance basis."""
    start = len(rows)
    name = _safe_name(account.get("name"), "Account")
    currency = str(account.get("currency_code") or "")
    account_id = str(account.get("id") or "").strip()
    account_metadata = _metadata_with_account_identity(
        {
            "entity_type": "account",
            "source_record_key": account_id,
            "account_type": str(account.get("type") or "").strip(),
            "is_liquid": account.get("is_liquid"),
            "debt_class": account.get("debt_class"),
            "currency": currency,
            "last_activity_date": str(account.get("last_activity_date") or "").strip(),
        },
        account,
        account_id=account_id,
        account_name=name,
    )
    if account.get("type") == "credit_card":
        _append_statement_payment_status_evidence(
            rows, account, locator_prefix=locator_prefix, api_endpoint=api_endpoint
        )
    _add_currency_evidence(
        rows,
        label=f"{name} posted journal balance",
        value=account.get("posted_balance"),
        currency=currency,
        locator=f"{locator_prefix}.posted_balance",
        api_endpoint=api_endpoint,
        calculation_method=(
            "Opening balance plus posted journal movements as of the observation "
            "date; unposted installment commitments are not deducted"
        ),
        group="accounts",
        metadata=account_metadata,
        entity_scope=account_id or name,
        measure="posted_balance",
    )

    _add_currency_evidence(
        rows,
        label=f"{name} account balance",
        value=account.get("current_balance"),
        currency=currency,
        locator=f"{locator_prefix}.current_balance",
        api_endpoint=api_endpoint,
        calculation_method=(
            "Posted ledger balance minus unposted installment commitments; "
            "positive is overpayment, negative is accounting liability"
            if account.get("type") == "credit_card"
            else "Ledger account current balance"
        ),
        group="accounts",
        metadata=account_metadata,
        entity_scope=account_id or name,
        measure="current_balance",
    )

    _add_currency_evidence(
        rows,
        label=f"{name} unposted installment commitments",
        value=account.get("installment_outstanding_amount"),
        currency=currency,
        locator=f"{locator_prefix}.installment_outstanding_amount",
        api_endpoint=api_endpoint,
        calculation_method="Unposted contractual installments in account currency",
        group="accounts",
        metadata=account_metadata,
        entity_scope=account_id or name,
        measure="installment_outstanding_amount",
    )
    _complete_record_evidence(
        rows,
        start=start,
        record=account,
        record_id=account_id,
        entity_type="account",
        prefix=locator_prefix,
        literal_fields={
            "name": "string",
            "type": "string",
            "currency_code": "string",
            "is_liquid": "boolean",
            "debt_class": "string",
            "include_net_worth": "boolean",
            "is_system": "boolean",
            "system_purpose": "string",
            "card_network": "string",
            "card_last4": "identifier",
            "last_activity_date": "date",
            "opening_balance_as_of": "date",
        },
        api_endpoint=api_endpoint,
        group="accounts",
        metadata=account_metadata,
    )


def extract_accounts_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    account_count = payload.get("count")
    if _coerce_decimal(account_count) is not None:
        _add_scalar_evidence(
            rows,
            label="Account count",
            value=account_count,
            display_value=str(account_count),
            unit="count",
            locator="count",
            api_endpoint="GET /accounts/read-summary",
            calculation_method="Count of accounts returned by the ledger query",
            group="account_summary",
            entity_scope="accounts",
            measure="account_count",
        )

    for idx, account in enumerate(payload.get("accounts") or []):
        if not isinstance(account, dict):
            continue
        _append_account_read_evidence(
            rows,
            account,
            locator_prefix=f"accounts.{idx}",
            api_endpoint="GET /accounts/read-summary",
        )

    return _materialize_observations(rows)


def extract_installments_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    endpoint = "GET /installments"
    for status, count in (payload.get("status_counts") or {}).items():
        _add_scalar_evidence(
            rows,
            label=f"{status.replace('_', ' ').title()} installment plan count",
            value=count,
            display_value=str(count),
            unit="count",
            locator=f"status_counts.{status}",
            api_endpoint=endpoint,
            calculation_method="Count of returned installment plans by recorded status",
            group="installments",
            entity_scope=f"installments:{status}",
            measure="installment_count",
        )
    _add_scalar_evidence(
        rows,
        label="Installment plan count",
        value=payload.get("total"),
        display_value=str(payload.get("total")),
        unit="count",
        locator="total",
        api_endpoint=endpoint,
        calculation_method="Count of returned installment plans",
        group="installments",
        entity_scope="installments",
        measure="installment_count",
    )
    for index, plan in enumerate(payload.get("items") or []):
        start = len(rows)
        name, plan_id = plan["name"], plan["id"]
        metadata = {
            "entity_type": "installment",
            "source_record_key": plan_id,
            "name": name,
            "account_id": plan["account_id"],
            "status": plan["status"],
            "frequency": plan["frequency"],
            "progress_basis": plan["progress_basis"],
        }
        for field in (
            "name",
            "status",
            "start_date",
            "next_due_date",
            "last_scheduled_date",
        ):
            _add_literal_evidence(
                rows,
                label=f"{name} next scheduled date"
                if field == "next_due_date"
                else f"{name} {field.replace('_', ' ')}",
                value=plan.get(field),
                datatype="date" if field.endswith("date") else "string",
                field_id=f"installment_{field}",
                entity_id=plan_id,
                locator=f"items.{index}.{field}",
                api_endpoint=endpoint,
                calculation_method="Recorded installment plan field",
                group="installments",
                metadata=metadata,
            )
        for field in (
            "amount",
            "fee_amount",
            "repayment_total",
            "principal_total",
            "fee_total",
            "fee_per_period",
            "regular_payment_amount",
            "final_payment_amount",
            "paid_amount",
            "remaining_amount",
            "remaining_principal",
            "remaining_fee",
        ):
            _add_currency_evidence(
                rows,
                label=(
                    f"{name} remaining scheduled amount"
                    if field == "remaining_amount"
                    else f"{name} recorded schedule progress amount"
                    if field == "paid_amount"
                    else f"{name} {field.replace('_', ' ')}"
                ),
                value=plan.get(field),
                currency=plan["currency"],
                locator=f"items.{index}.{field}",
                api_endpoint=endpoint,
                calculation_method="Canonical installment contract and progress",
                group="installments",
                metadata=metadata,
                entity_scope=f"installment:{plan_id}",
                measure="installment_recorded_progress_amount"
                if field == "paid_amount"
                else f"installment_{field}",
                # The regular scheduled payment is a recurring rate, just like
                # a subscription charge. Principal, remaining debt and the
                # exceptional final payment remain amounts, not rates.
                per_unit={
                    "daily": "day",
                    "weekly": "week",
                    "monthly": "month",
                    "quarterly": "quarter",
                    "yearly": "year",
                    "annual": "year",
                }.get(plan["frequency"])
                if field == "regular_payment_amount"
                else None,
            )
        for field in (
            "installments_total",
            "installments_paid",
            "installments_remaining",
            "contract_version",
            "edit_revision",
        ):
            _add_scalar_evidence(
                rows,
                label=f"{name} recorded schedule progress periods"
                if field == "installments_paid"
                else f"{name} {field.replace('_', ' ')}",
                value=plan.get(field),
                display_value=str(plan.get(field)),
                unit="count",
                locator=f"items.{index}.{field}",
                api_endpoint=endpoint,
                calculation_method="Recorded installment contract field",
                group="installments",
                metadata=metadata,
                entity_scope=f"installment:{plan_id}",
                measure="installment_recorded_progress_periods"
                if field == "installments_paid"
                else field,
            )
        _complete_record_evidence(
            rows,
            start=start,
            record=plan,
            record_id=plan_id,
            entity_type="installment",
            prefix=f"items.{index}",
            literal_fields={
                "frequency": "string",
                "currency": "string",
                "progress_basis": "string",
                "account_name": "string",
                "card_network": "string",
                "card_last4": "identifier",
                "auto_post": "boolean",
                "exclude_from_budget": "boolean",
                "exclude_from_ei": "boolean",
            },
            api_endpoint=endpoint,
            group="installments",
            metadata=metadata,
        )
        for period_index, period in enumerate(plan.get("schedule", ())):
            period_start = len(rows)
            period_id = f"{plan_id}:{period['sequence']}"
            period_prefix = f"items.{index}.schedule.{period_index}"
            period_metadata = {
                **metadata,
                "entity_type": "installment_period",
                "source_record_key": plan_id,
                "installment_id": plan_id,
                "progress": period["progress"],
            }
            for field in ("principal", "fee", "total"):
                _add_currency_evidence(
                    rows,
                    label=f"{name} period {period['sequence']} scheduled {field}",
                    value=period[field],
                    currency=period["currency"],
                    locator=f"{period_prefix}.{field}",
                    api_endpoint=endpoint,
                    calculation_method="Canonical installment contract period amount",
                    group="installment_schedule",
                    metadata=period_metadata,
                    temporal_scope=period["due_date"],
                    entity_scope=f"installment:{plan_id}",
                    measure=f"installment_scheduled_{field}",
                )
            _add_scalar_evidence(
                rows,
                label=f"{name} scheduled period number",
                value=period["sequence"],
                display_value=str(period["sequence"]),
                unit="count",
                locator=f"{period_prefix}.sequence",
                api_endpoint=endpoint,
                calculation_method="Canonical installment schedule ordinal",
                group="installment_schedule",
                metadata=period_metadata,
                entity_scope=f"installment:{plan_id}",
                measure="installment_period_number",
            )
            _complete_record_evidence(
                rows,
                start=period_start,
                record=period,
                record_id=period_id,
                entity_type="installment_period",
                prefix=period_prefix,
                literal_fields={
                    "due_date": "date",
                    "currency": "string",
                    "progress": "string",
                },
                api_endpoint=endpoint,
                group="installment_schedule",
                metadata=period_metadata,
            )
    return _materialize_observations(rows)


def extract_subscriptions_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for state, count in (payload.get("state_counts") or {}).items():
        _add_scalar_evidence(
            rows,
            label=f"{state.title()} subscription count",
            value=count,
            display_value=str(count),
            unit="count",
            locator=f"state_counts.{state}",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method=("Count of returned subscriptions by active state"),
            group="subscription_summary",
            entity_scope=f"subscriptions:{state}",
            measure="subscription_count",
        )

    cadence_units = {
        "daily": "day",
        "weekly": "week",
        "monthly": "month",
        "quarterly": "quarter",
        "yearly": "year",
        "annual": "year",
    }

    subscription_count = payload.get("count")
    if _coerce_decimal(subscription_count) is not None:
        _add_scalar_evidence(
            rows,
            label=(
                "Active subscription count"
                if payload.get("active_only") is True
                else "Subscription count"
            ),
            value=subscription_count,
            display_value=str(subscription_count),
            unit="count",
            locator="count",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method="Count of subscriptions returned by the ledger query",
            group="subscription_summary",
            metadata=_clean_metadata({"active_only": payload.get("active_only")}),
            entity_scope="subscriptions",
            measure="subscription_count",
        )

    for idx, subscription in enumerate(payload.get("subscriptions") or []):
        if not isinstance(subscription, dict):
            continue
        start = len(rows)
        name = _safe_name(subscription.get("name"), "Subscription")
        currency = str(subscription.get("currency") or "")
        subscription_id = str(subscription.get("id") or "").strip()
        frequency = (
            str((subscription.get("schedule") or {}).get("frequency") or "")
            .strip()
            .lower()
        )
        metadata = _metadata_with_account_identity(
            {
                "entity_type": "subscription",
                "source_record_key": subscription_id,
                "source_id": subscription_id,
                "frequency": frequency,
                "source_url": str(subscription.get("source_url") or "").strip(),
            },
            subscription,
        )
        _add_currency_evidence(
            rows,
            label=f"{name} subscription amount",
            value=subscription.get("amount"),
            currency=currency,
            locator=f"subscriptions.{idx}.amount",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method="Ledger subscription recurring amount",
            group="subscriptions",
            metadata=metadata,
            entity_scope=f"subscription:{subscription_id}",
            per_unit=cadence_units.get(frequency),
            measure="cash_flow_amount",
            metric_id="subscription_recurring_charge",
        )

        _complete_record_evidence(
            rows,
            start=start,
            record=subscription,
            record_id=subscription_id,
            entity_type="subscription",
            prefix=f"subscriptions.{idx}",
            literal_fields={
                "name": "string",
                "active": "boolean",
                "next_due_date": "date",
                "currency": "string",
                "account_name": "string",
                "card_network": "string",
                "card_last4": "identifier",
                "auto_post": "boolean",
                "source_url": "string",
                "schedule.frequency": "string",
                "category_name": "string",
                "category_path": "string",
                "schedule.subscription_date": "date",
                "schedule.effective_from": "date",
                "schedule.effective_until": "date",
                "as_of": "date",
                "version": "identifier",
                **{
                    f"schedule_revisions.{revision_idx}.{field}": "date"
                    for revision_idx, _revision in enumerate(
                        subscription.get("schedule_revisions") or []
                    )
                    for field in (
                        "subscription_date",
                        "effective_from",
                        "effective_until",
                    )
                },
                **{
                    f"pause_intervals.{pause_idx}.{field}": "date"
                    for pause_idx, _pause in enumerate(
                        subscription.get("pause_intervals") or []
                    )
                    for field in ("paused_from", "resumed_on")
                },
                **{
                    f"tags.{tag_idx}": "string"
                    for tag_idx, _tag in enumerate(subscription.get("tags") or [])
                },
            },
            api_endpoint="GET /subscriptions/read-summary",
            group="subscriptions",
            metadata=metadata,
        )

    for idx, total in enumerate(payload.get("frequency_currency_totals") or []):
        if not isinstance(total, dict):
            continue
        frequency = str(total.get("frequency") or "").strip().lower()
        currency = str(total.get("currency") or "").strip().upper()
        active = total["active"]
        state = "active" if active else "paused"
        input_locators = tuple(
            f"subscriptions.{subscription_idx}.amount"
            for subscription_idx, subscription in enumerate(
                payload.get("subscriptions") or []
            )
            if isinstance(subscription, dict)
            and str(
                subscription.get("frequency")
                or (subscription.get("schedule") or {}).get("frequency")
                or ""
            )
            .strip()
            .lower()
            == frequency
            and str(subscription.get("currency") or "").strip().upper() == currency
            and (subscription.get("active", True) is not False) == active
            and _coerce_decimal(subscription.get("amount")) is not None
        )
        derivation = (
            {
                "expression": " + ".join(
                    f"x{input_index}" for input_index in range(len(input_locators))
                ),
                "evaluator_version": "decimal-expression-v1",
                "inputs": tuple({"locator": locator} for locator in input_locators),
            }
            if input_locators
            else None
        )
        _add_currency_evidence(
            rows,
            label=f"{state.title()} {frequency} subscription total ({currency})",
            value=total.get("amount"),
            currency=currency,
            locator=f"frequency_currency_totals.{idx}.amount",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method=(
                "Sum of ledger plan charges by active state, cadence and currency"
            ),
            group="subscription_summary",
            kind="derived",
            metadata=_clean_metadata(
                {
                    "frequency": frequency,
                    "currency": currency,
                    "subscription_count": total.get("count"),
                    "active_only": payload.get("active_only"),
                    "active": active,
                }
            ),
            entity_scope=f"subscriptions:{state}:{frequency}:{currency}",
            aggregation="sum",
            per_unit=cadence_units.get(frequency),
            measure="cash_flow_amount",
            metric_id="subscription_recurring_total",
            derivation=derivation,
        )
        total_count = total.get("count")
        if _coerce_decimal(total_count) is not None:
            _add_scalar_evidence(
                rows,
                label=(f"{state.title()} {frequency} subscription count ({currency})"),
                value=total_count,
                display_value=str(total_count),
                unit="count",
                locator=f"frequency_currency_totals.{idx}.count",
                api_endpoint="GET /subscriptions/read-summary",
                calculation_method=(
                    "Count of ledger plans by active state, cadence and currency"
                ),
                group="subscription_summary",
                metadata=_clean_metadata(
                    {
                        "frequency": frequency,
                        "currency": currency,
                        "active_only": payload.get("active_only"),
                        "active": active,
                    }
                ),
                entity_scope=f"subscriptions:{state}:{frequency}:{currency}",
                measure="subscription_count",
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
            subscription_id = str(subscription.get("id") or "").strip()
            frequency = str(subscription.get("frequency") or "").strip().lower()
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
                metadata=_metadata_with_account_identity(
                    {
                        "entity_type": "subscription",
                        "source_record_key": subscription_id,
                        "source_id": subscription_id,
                        "frequency": frequency,
                    },
                    subscription,
                ),
                entity_scope=f"subscription:{subscription_id}",
                per_unit=cadence_units.get(frequency),
                measure="cash_flow_amount",
                metric_id="subscription_recurring_charge",
            )

    return _materialize_observations(rows)


def extract_card_statement_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """One evidence record per assistant-visible statement component."""
    rows: list[dict[str, Any]] = []
    _add_scalar_evidence(
        rows,
        label="Credit-card statement account count",
        value=payload["count"],
        display_value=str(payload["count"]),
        unit="count",
        locator="count",
        api_endpoint="vql:statement",
        calculation_method="Number of credit-card accounts returned",
        group="card_statement_summary",
        entity_scope="credit_cards",
        measure="card_count",
    )
    _add_scalar_evidence(
        rows,
        label="Visible credit-card statement count",
        value=payload["visible_statement_count"],
        display_value=str(payload["visible_statement_count"]),
        unit="count",
        locator="visible_statement_count",
        api_endpoint="vql:statement",
        calculation_method=(
            "Count of assistant-visible statements across returned cards"
        ),
        group="card_statement_summary",
        entity_scope=payload["query_scope"]["entity_scope"],
        measure="visible_statement_count",
    )
    measures = {
        "previous_balance": "carried_balance",
        "new_charges": "cycle_new_charges",
        "payments_credits": "cycle_payment_and_credit_activity",
        "statement_balance": "statement_balance",
        "settled_amount": "post_closing_settlement_amount",
        "cash_paid_amount": "post_closing_cash_payment_amount",
        "remaining_due": "settlement_remaining_due",
        "minimum_payment_due": "minimum_payment_due",
        "excluded_carry_amount": "excluded_carry_amount",
        "excluded_carry_settlement_amount": "excluded_carry_settlement_amount",
        "balance_correction_amount": "balance_correction_amount",
        "cycle_cash_payments": "cycle_cash_payments",
        "statement_credit_amount": "statement_credit_amount",
        "balance_basis_adjustment": "balance_basis_adjustment",
        "ledger_difference": "ledger_difference",
    }
    for card_index, card in enumerate(payload["cards"]):
        start = len(rows)
        _add_scalar_evidence(
            rows,
            label=f"{card['account_name']} visible statement count",
            value=card["visible_statement_count"],
            display_value=str(card["visible_statement_count"]),
            unit="count",
            locator=f"cards.{card_index}.visible_statement_count",
            api_endpoint="vql:statement",
            calculation_method="Count of assistant-visible statements for this card",
            group="card_statement_summary",
            entity_scope=card["account_id"],
            measure="visible_statement_count",
            metadata=_metadata_with_account_identity(
                {"entity_type": "account", "source_record_key": card["account_id"]},
                card,
                account_id=card["account_id"],
                account_name=card["account_name"],
            ),
        )
        _append_statement_payment_status_evidence(
            rows,
            card,
            locator_prefix=f"cards.{card_index}",
            api_endpoint="vql:statement",
        )
        _complete_record_evidence(
            rows,
            start=start,
            record=card,
            record_id=card["account_id"],
            entity_type="account",
            prefix=f"cards.{card_index}",
            literal_fields={
                "account_name": "string",
                "card_network": "string",
                "card_last4": "identifier",
                "currency": "string",
            },
            api_endpoint="vql:statement",
            group="card_statement_summary",
            metadata={
                "entity_type": "account",
                "source_record_key": card["account_id"],
            },
        )
        for index, statement in enumerate(card["statements"]):
            start = len(rows)
            metadata = _metadata_with_account_identity(
                {
                    "entity_type": "statement",
                    "source_record_key": statement["id"],
                    "statement_id": statement["id"],
                    "closing_date": statement["closing_date"],
                    "cycle_start_date": statement["cycle_start_date"],
                    "due_date": statement["due_date"],
                    "cycle_state": statement["cycle_state"],
                    "obligation_state": statement["obligation_state"],
                    "reminder_state": statement["reminder_state"],
                    "is_confirmed": statement["is_confirmed"],
                    "carry_forward_disabled": statement["carry_forward_disabled"],
                    "payment_attribution_basis": statement["payment_attribution_basis"],
                },
                card,
                account_id=card["account_id"],
                account_name=card["account_name"],
            )
            for field, measure in measures.items():
                _add_currency_evidence(
                    rows,
                    label=(
                        f"{card['account_name']} {statement['closing_date']} "
                        f"{field.replace('_', ' ')}"
                    ),
                    value=statement[field],
                    currency=card["currency"],
                    locator=f"cards.{card_index}.statements.{index}.{field}",
                    api_endpoint="vql:statement",
                    calculation_method=STATEMENT_COMPONENT_DEFINITIONS[field],
                    group="card_statement",
                    metadata=metadata,
                    entity_scope=statement["id"],
                    temporal_scope=statement["closing_date"],
                    measure=measure,
                )
            for field, definition in (
                (
                    "obligation_state",
                    "Settlement of this statement: unpaid, partially_paid or paid; "
                    "forecast for an open cycle. Only paid means no remaining "
                    "statement debt. Reminder controls do not change settlement.",
                ),
                (
                    "reminder_state",
                    "Delivery of assistant-visible statement reminders: resolved means "
                    "no remaining "
                    "statement debt; not_eligible is an open-cycle forecast. "
                    "Reopen enables reminders, subject to settlement and cycle state.",
                ),
            ):
                _add_literal_evidence(
                    rows,
                    label=f"{card['account_name']} {statement['closing_date']} {field}",
                    value=statement[field],
                    datatype="string",
                    field_id=field,
                    entity_id=statement["id"],
                    period_id=statement["closing_date"],
                    locator=f"cards.{card_index}.statements.{index}.{field}",
                    api_endpoint="vql:statement",
                    calculation_method=definition,
                    group="card_statement",
                    metadata=metadata,
                )
            progress = statement.get("spending_progress")
            if isinstance(progress, dict):
                for field, measure in (
                    ("credit_limit", "credit_limit"),
                    ("projected_due_date_amount", "projected_cycle_spending"),
                    ("daily_average_amount", "cycle_daily_average_spending"),
                ):
                    if progress.get(field) is None:
                        continue
                    _add_currency_evidence(
                        rows,
                        label=(
                            f"{card['account_name']} "
                            f"{statement['closing_date']} {field}"
                        ),
                        value=progress[field],
                        currency=card["currency"],
                        locator=f"cards.{card_index}.statements.{index}.spending_progress.{field}",
                        api_endpoint="vql:statement",
                        calculation_method=(
                            "Canonical cycle spending progress; "
                            "projections are estimates, not amounts due"
                        ),
                        group="card_statement",
                        metadata=metadata,
                        entity_scope=statement["id"],
                        temporal_scope=progress["as_of_date"],
                        measure=measure,
                        per_unit="day" if field == "daily_average_amount" else None,
                    )
            _complete_record_evidence(
                rows,
                start=start,
                record=statement,
                record_id=statement["id"],
                entity_type="statement",
                prefix=f"cards.{card_index}.statements.{index}",
                literal_fields={
                    "closing_date": "date",
                    "cycle_start_date": "date",
                    "due_date": "date",
                    "cycle_state": "string",
                    "obligation_state": "string",
                    "reminder_state": "string",
                    "reminder_reason": "string",
                    "is_confirmed": "boolean",
                    "carry_forward_disabled": "boolean",
                    "payment_attribution_basis": "string",
                    "payment_eligible": "boolean",
                    "is_current": "boolean",
                    "spending_progress.as_of_date": "date",
                    "spending_progress.exhaustion_date": "date",
                    "recommendation_allowed": "boolean",
                },
                api_endpoint="vql:statement",
                group="card_statement",
                metadata=metadata,
            )
    return _materialize_observations(rows)


def extract_credit_card_payment_options_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Materialize statement-payment intake values with stable source identities."""

    rows: list[dict[str, Any]] = []
    query_scope = (
        payload.get("query_scope")
        if isinstance(payload.get("query_scope"), dict)
        else {}
    )
    scope_fingerprint = str(payload.get("scope_fingerprint") or "").strip()
    scope_metadata = {
        "query_scope": query_scope,
        "query_scope_fingerprint": scope_fingerprint,
        "scope_fingerprint": scope_fingerprint,
        "ledger_id": str(query_scope.get("ledger_id") or ""),
        "as_of": str(query_scope.get("as_of") or payload.get("as_of") or ""),
        "timezone": str(query_scope.get("timezone") or payload.get("timezone") or ""),
    }
    for field, label, measure in (
        ("card_count", "Credit cards available for payment", "card_count"),
        (
            "funding_account_count",
            "Funding accounts available for card payment",
            "funding_account_count",
        ),
    ):
        value = payload.get(field)
        if _coerce_decimal(value) is not None:
            _add_scalar_evidence(
                rows,
                label=label,
                value=value,
                display_value=str(value),
                unit="count",
                locator=field,
                api_endpoint="ledger_credit_card_payment_options_read",
                calculation_method="Count of authoritative payment intake rows",
                group="credit_card_payment_options",
                metadata=scope_metadata,
                entity_scope="credit_card_payment",
                measure=measure,
            )

    for card_idx, card in enumerate(payload.get("cards") or []):
        if not isinstance(card, dict):
            continue
        account_id = str(card.get("account_id") or "")
        account_name = str(card.get("account_name") or "Credit card")
        currency = str(card.get("currency") or "")
        _complete_record_evidence(
            rows,
            start=len(rows),
            record=card,
            record_id=account_id,
            entity_type="account",
            prefix=f"cards.{card_idx}",
            literal_fields={
                "account_name": "string",
                "card_network": "string",
                "card_last4": "identifier",
                "currency": "string",
            },
            api_endpoint="ledger_credit_card_payment_options_read",
            group="credit_card_payment_options",
            metadata={
                **scope_metadata,
                "entity_type": "account",
                "source_record_key": account_id,
            },
        )
        for statement_idx, statement in enumerate(card.get("payable_statements") or []):
            if not isinstance(statement, dict):
                continue
            start = len(rows)
            statement_id = str(statement.get("statement_id") or "")
            metadata = _metadata_with_account_identity(
                {
                    **scope_metadata,
                    "entity_type": "statement",
                    "source_record_key": statement_id,
                    "statement_id": statement_id,
                    "closing_date": str(statement.get("closing_date") or ""),
                    "due_date": str(statement.get("due_date") or ""),
                    "cycle_state": str(statement.get("cycle_state") or ""),
                    "obligation_state": str(statement.get("obligation_state") or ""),
                    "reminder_state": str(statement.get("reminder_state") or ""),
                    "is_confirmed": statement.get("is_confirmed"),
                    "payment_attribution_basis": str(
                        statement.get("payment_attribution_basis") or ""
                    ),
                    "currency": currency,
                },
                card,
                account_id=account_id,
                account_name=account_name,
            )
            prefix = f"cards.{card_idx}.payable_statements.{statement_idx}"
            for field, label_suffix, measure in (
                ("statement_balance", "statement balance", "statement_balance"),
                ("remaining_due", "remaining due", "settlement_remaining_due"),
                (
                    "minimum_payment_due",
                    "minimum payment due",
                    "minimum_payment_due",
                ),
                (
                    "settled_amount",
                    "post-closing settlement including credits and corrections",
                    "post_closing_settlement_amount",
                ),
                (
                    "cash_paid_amount",
                    "post-closing cash payments",
                    "post_closing_cash_payment_amount",
                ),
            ):
                _add_currency_evidence(
                    rows,
                    label=(
                        f"{account_name} {statement['closing_date']} {label_suffix}"
                    ),
                    value=statement.get(field),
                    currency=currency,
                    locator=f"{prefix}.{field}",
                    api_endpoint="ledger_credit_card_payment_options_read",
                    calculation_method=STATEMENT_COMPONENT_DEFINITIONS[field],
                    group="credit_card_payment_statement",
                    metadata=metadata,
                    temporal_scope=str(statement.get("closing_date") or "") or None,
                    entity_scope=statement_id,
                    measure=measure,
                )
            _complete_record_evidence(
                rows,
                start=start,
                record=statement,
                record_id=statement_id,
                entity_type="statement",
                prefix=prefix,
                literal_fields={
                    "closing_date": "date",
                    "cycle_start_date": "date",
                    "due_date": "date",
                    "cycle_state": "string",
                    "obligation_state": "string",
                    "reminder_state": "string",
                    "reminder_reason": "string",
                    "is_confirmed": "boolean",
                    "carry_forward_disabled": "boolean",
                    "payment_attribution_basis": "string",
                    "payment_eligible": "boolean",
                    "recommendation_allowed": "boolean",
                },
                api_endpoint="ledger_credit_card_payment_options_read",
                group="card_statement",
                metadata=metadata,
            )

    for account_idx, account in enumerate(payload.get("funding_accounts") or []):
        if not isinstance(account, dict):
            continue
        start = len(rows)
        funding_id = str(account.get("account_id") or "")
        funding_name = str(account.get("account_name") or "Funding account")
        currency = str(account.get("currency") or "")
        _add_currency_evidence(
            rows,
            label=f"{funding_name} ledger account balance",
            value=account.get("current_balance"),
            currency=currency,
            locator=f"funding_accounts.{account_idx}.current_balance",
            api_endpoint="ledger_credit_card_payment_options_read",
            calculation_method="Current ledger asset-account balance",
            group="credit_card_payment_funding",
            metadata={
                **scope_metadata,
                "entity_type": "account",
                "source_record_key": funding_id,
                "source_id": funding_id,
                "currency": currency,
                "is_liquid": account.get("is_liquid"),
                "managed_by_goal_id": account.get("managed_by_goal_id"),
            },
            entity_scope=funding_id,
            measure="account_balance",
        )
        _complete_record_evidence(
            rows,
            start=start,
            record=account,
            record_id=funding_id,
            entity_type="account",
            prefix=f"funding_accounts.{account_idx}",
            literal_fields={
                "account_name": "string",
                "currency": "string",
                "is_liquid": "boolean",
            },
            api_endpoint="ledger_credit_card_payment_options_read",
            group="credit_card_payment_funding",
            metadata={
                **scope_metadata,
                "entity_type": "account",
                "source_record_key": funding_id,
            },
        )

    return _materialize_observations(rows)


def extract_upcoming_payments_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    query_scope = _upcoming_query_scope(payload)
    query_temporal_scope = _upcoming_temporal_scope(query_scope)
    query_scope_fingerprint = _upcoming_scope_fingerprint(payload)
    obligation_rows: list[tuple[int, dict[str, Any]]] = []
    obligation_count = payload.get("count")
    if _coerce_decimal(obligation_count) is not None:
        _add_scalar_evidence(
            rows,
            label="Known scheduled occurrence count",
            value=obligation_count,
            display_value=str(obligation_count),
            unit="count",
            locator="count",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method=(
                "Count of returned known obligations in the payment query"
            ),
            group="upcoming_payments_summary",
            metadata=_clean_metadata(
                {
                    "query_scope_fingerprint": query_scope_fingerprint,
                    "scope_payload": canonical_scope_payload(query_scope),
                    "availability": payload.get("availability"),
                }
            ),
            temporal_scope=query_temporal_scope,
            entity_scope=str(query_scope.get("entity_scope") or "upcoming_payments"),
            measure="payment_obligation_count",
        )

    for idx, obligation in enumerate(payload.get("obligations") or []):
        if not isinstance(obligation, dict):
            continue
        start = len(rows)
        obligation_rows.append((idx, obligation))
        raw_detail = (
            obligation.get("detail_snapshot")
            or obligation.get("detail")
            or obligation.get("details")
        )
        detail = raw_detail if isinstance(raw_detail, dict) else {}
        name = _safe_name(obligation.get("name"), "Payment")
        due_date = str(_nested_value(obligation, detail, "due_date") or "").strip()
        source_type = str(
            _nested_value(obligation, detail, "source_type") or ""
        ).strip()
        source_id = str(_nested_value(obligation, detail, "source_id") or "").strip()
        occurrence_key = str(
            _nested_value(obligation, detail, "occurrence_key") or ""
        ).strip()
        source_record_key = str(
            _nested_value(obligation, detail, "source_record_key")
            or occurrence_key
            or source_id
            or ""
        ).strip()
        account_id = str(_nested_value(obligation, detail, "account_id") or "").strip()
        account_name = str(
            _nested_value(obligation, detail, "account_name") or ""
        ).strip()
        scope_fingerprint = _upcoming_scope_fingerprint(payload, obligation)
        effect = str(obligation.get("payment_effect") or "unknown")
        label = f"{name} {effect.replace('_', ' ')}"
        if due_date:
            label = f"{label} ({due_date})"
        _add_currency_evidence(
            rows,
            label=label,
            value=obligation.get("amount"),
            currency=str(obligation.get("currency") or ""),
            locator=f"obligations.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method=_obligation_calculation_method(source_type),
            group="upcoming_payments",
            metadata=_metadata_with_account_identity(
                {
                    "entity_type": _obligation_entity_type(source_type),
                    "name": name,
                    "source_record_key": source_record_key,
                    "source_id": source_id,
                    "occurrence_key": occurrence_key,
                    "transaction_id": _nested_value(
                        obligation, detail, "transaction_id"
                    ),
                    "due_date": due_date,
                    "status": str(
                        _nested_value(obligation, detail, "status") or ""
                    ).strip(),
                    "source_type": source_type,
                    "source_status": _nested_value(obligation, detail, "source_status"),
                    "account_type": obligation.get("account_type"),
                    "payment_effect": effect,
                    "projected_statement_date": obligation.get(
                        "projected_statement_date"
                    ),
                    "projected_payment_due_date": obligation.get(
                        "projected_payment_due_date"
                    ),
                    "currency": str(obligation.get("currency") or "").strip(),
                    "frequency": _nested_value(obligation, detail, "frequency"),
                    "category_id": _nested_value(obligation, detail, "category_id"),
                    "category": (
                        _nested_value(obligation, detail, "category")
                        or _nested_value(obligation, detail, "category_path")
                        or _nested_value(obligation, detail, "category_name")
                    ),
                    "category_name": _nested_value(obligation, detail, "category_name"),
                    "category_path": _nested_value(obligation, detail, "category_path"),
                    "tags": _nested_value(obligation, detail, "tags"),
                    "auto_post": _nested_value(obligation, detail, "auto_post"),
                    "query_scope_fingerprint": scope_fingerprint,
                    "scope_fingerprint": scope_fingerprint,
                    "scope_kind": "obligation_query",
                    "scope_payload": canonical_scope_payload(query_scope),
                    "as_of": query_scope.get("as_of"),
                    "horizon_date": query_scope.get("horizon_date"),
                    "timezone": query_scope.get("timezone"),
                    "include_overdue": query_scope.get("include_overdue"),
                    "source_types": query_scope.get("source_types"),
                    "schedule": _nested_value(obligation, detail, "schedule"),
                    "source_url": _nested_value(obligation, detail, "source_url"),
                    "active": _nested_value(obligation, detail, "active"),
                    "payment_number": _nested_value(
                        obligation, detail, "payment_number"
                    ),
                    "exclude_from_budget": detail.get("exclude_from_budget"),
                    "exclude_from_ei": detail.get("exclude_from_ei"),
                    "installments_total": _nested_value(
                        obligation, detail, "installments_total"
                    ),
                    "installments_paid": _nested_value(
                        obligation, detail, "installments_paid"
                    ),
                    "remaining_payments": _nested_value(
                        obligation, detail, "remaining_payments"
                    ),
                    "total_amount": _nested_value(obligation, detail, "total_amount"),
                    "original_amount": _nested_value(
                        obligation, detail, "original_amount"
                    ),
                    "fee_per_period": _nested_value(
                        obligation, detail, "fee_per_period"
                    ),
                    "source_transaction_id": _nested_value(
                        obligation, detail, "source_transaction_id"
                    ),
                    "statement_id": _nested_value(obligation, detail, "statement_id"),
                    "closing_date": _nested_value(obligation, detail, "closing_date"),
                    "statement_balance": _nested_value(
                        obligation, detail, "statement_balance"
                    ),
                    "remaining_due": _nested_value(obligation, detail, "remaining_due"),
                    "minimum_payment_due": _nested_value(
                        obligation, detail, "minimum_payment_due"
                    ),
                    "settled_amount": _nested_value(
                        obligation, detail, "settled_amount"
                    ),
                    "is_confirmed": _nested_value(obligation, detail, "is_confirmed"),
                    "amount_kind": _nested_value(obligation, detail, "amount_kind"),
                    "raw_fields_binding": "source_record",
                    "temporal_source_field": "due_date",
                },
                obligation,
                account_id=account_id,
                account_name=account_name,
            ),
            temporal_scope=due_date or None,
            entity_scope=(
                f"{source_type}:{source_id}"
                if source_type and source_id
                else source_id or name
            ),
            measure="payment_obligation",
            raw_fields=obligation,
        )

        # The source contract owns these quantities, not just the next payment.
        # Keep them individually attributable instead of burying them in metadata.
        money_fields = {
            "total_amount",
            "original_amount",
            "fee_per_period",
            "settlement_remaining_due",
            "remaining_due",
            "statement_balance",
            "minimum_payment_due",
            "settled_amount",
        }
        count_fields = {
            "payment_number",
            "installments_total",
            "installments_paid",
            "remaining_payments",
        }
        for field, value in detail.items():
            if field not in money_fields | count_fields:
                continue
            numeric = _coerce_decimal(value)
            if numeric is None:
                continue
            is_money = field in money_fields
            currency = str(obligation.get("currency") or "") if is_money else None
            rows.append(
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": f"{name}: {field.replace('_', ' ')}",
                    "numeric_value": numeric,
                    "display_value": _fmt_currency(numeric, currency)
                    if is_money
                    else str(value),
                    "unit": "currency" if is_money else "count",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"obligations.{idx}.detail_snapshot.{field}",
                    "api_endpoint": "GET /ledgers/upcoming-payments",
                    "calculation_method": "Recorded payment contract detail",
                    "group": "upcoming_payments",
                    "measure": field,
                    "temporal_scope": query_scope.get("as_of"),
                    "entity_scope": f"{source_type}:{source_id}",
                    "raw_fields": obligation,
                    "metadata": {
                        "source_type": source_type,
                        "source_id": source_id,
                        "source_record_key": source_record_key,
                        "occurrence_key": occurrence_key,
                        "raw_fields_binding": "source_record",
                        "scope_payload": canonical_scope_payload(query_scope),
                        "scope_fingerprint": scope_fingerprint,
                    },
                }
            )
        _complete_record_evidence(
            rows,
            start=start,
            record=obligation,
            record_id=occurrence_key,
            entity_type="payment_occurrence",
            prefix=f"obligations.{idx}",
            literal_fields={
                "due_date": "date",
                "status": "string",
                "projected_statement_date": "date",
                "projected_payment_due_date": "date",
                "name": "string",
                "account_name": "string",
                "payment_effect": "string",
            },
            api_endpoint="GET /ledgers/upcoming-payments",
            group="upcoming_payments",
            metadata={
                "entity_type": _obligation_entity_type(source_type),
                "source_record_key": source_record_key,
                "source_id": source_id,
                "source_type": source_type,
                "occurrence_key": occurrence_key,
                "scope_payload": canonical_scope_payload(query_scope),
                "scope_fingerprint": scope_fingerprint,
            },
        )

    for idx, total in enumerate(payload.get("source_currency_totals") or []):
        if not isinstance(total, dict):
            continue
        currency = str(total.get("currency") or "")
        source_type = _safe_name(total.get("source_type"), "payment")
        effect = str(total.get("payment_effect") or "unknown")
        input_locators = tuple(
            f"obligations.{obligation_idx}.amount"
            for obligation_idx, obligation in obligation_rows
            if str(obligation.get("source_type") or "").strip() == source_type
            and str(obligation.get("payment_effect") or "unknown") == effect
            and str(obligation.get("currency") or "").strip().upper()
            == currency.strip().upper()
            and _coerce_decimal(obligation.get("amount")) is not None
        )
        expected_count = _coerce_decimal(total.get("count"))
        derivation = None
        if input_locators and (
            expected_count is None or expected_count == Decimal(len(input_locators))
        ):
            derivation = {
                "expression": " + ".join(
                    f"x{input_index}" for input_index in range(len(input_locators))
                ),
                "evaluator_version": "decimal-expression-v1",
                "inputs": tuple({"locator": locator} for locator in input_locators),
            }
        summary_entity_scope = f"upcoming:{source_type}:{effect}:{currency.upper()}"
        _add_currency_evidence(
            rows,
            label=f"Known {source_type} {effect.replace('_', ' ')} total ({currency})",
            value=total.get("amount"),
            currency=currency,
            locator=f"source_currency_totals.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method=(
                "Sum of known occurrences by source, payment effect and currency"
            ),
            group="upcoming_payments_summary",
            kind="derived",
            metadata=_clean_metadata(
                {
                    "entity_type": "payment_obligation_summary",
                    "source_type": source_type,
                    "payment_effect": effect,
                    "currency": currency,
                    "obligation_count": total.get("count"),
                    "availability": payload.get("availability"),
                    "query_scope_fingerprint": query_scope_fingerprint,
                    "scope_fingerprint": query_scope_fingerprint,
                    "scope_kind": "obligation_query",
                    "scope_payload": canonical_scope_payload(query_scope),
                    "as_of": query_scope.get("as_of"),
                    "horizon_date": query_scope.get("horizon_date"),
                    "timezone": query_scope.get("timezone"),
                    "include_overdue": query_scope.get("include_overdue"),
                    "source_types": query_scope.get("source_types"),
                    "raw_fields_binding": "source_record",
                }
            ),
            temporal_scope=query_temporal_scope,
            entity_scope=summary_entity_scope,
            aggregation="sum",
            measure="payment_obligation",
            derivation=derivation,
            raw_fields=total,
        )
        if expected_count is not None:
            _add_scalar_evidence(
                rows,
                label=(
                    f"Known {source_type} {effect.replace('_', ' ')} count ({currency})"
                ),
                value=total.get("count"),
                display_value=str(total.get("count")),
                unit="count",
                locator=f"source_currency_totals.{idx}.count",
                api_endpoint="GET /ledgers/upcoming-payments",
                calculation_method=(
                    "Count of known occurrences by source, payment effect and currency"
                ),
                group="upcoming_payments_summary",
                metadata=_clean_metadata(
                    {
                        "source_type": source_type,
                        "payment_effect": effect,
                        "availability": payload.get("availability"),
                        "currency": currency,
                        "query_scope_fingerprint": query_scope_fingerprint,
                        "scope_payload": canonical_scope_payload(query_scope),
                    }
                ),
                temporal_scope=query_temporal_scope,
                entity_scope=summary_entity_scope,
                measure="payment_obligation_count",
            )

    return _materialize_observations(rows)


def extract_merchant_spending_summary_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    raw_scope = payload.get("query_scope")
    query_scope = raw_scope if isinstance(raw_scope, dict) else {}
    start_date = str(query_scope.get("start_date") or "").strip()
    end_date = str(query_scope.get("end_date") or "").strip()
    temporal_scope = (
        f"{start_date}/{end_date}"
        if start_date and end_date
        else start_date or end_date or None
    )
    scope_metadata = {
        "query_scope_fingerprint": payload.get("scope_fingerprint"),
        "scope_payload": canonical_scope_payload(query_scope),
        "source_revision": payload.get("source_revision"),
    }
    matched_count = payload.get("matched_transaction_count")
    if _coerce_decimal(matched_count) is not None:
        _add_scalar_evidence(
            rows,
            label="Merchant-summary transaction count",
            value=matched_count,
            display_value=str(matched_count),
            unit="count",
            locator="matched_transaction_count",
            api_endpoint="vql:merchant",
            calculation_method=(
                "Count of expense rows in the complete merchant frontier"
            ),
            group="merchant_spending_summary",
            metadata=scope_metadata,
            temporal_scope=temporal_scope,
            entity_scope=str(query_scope.get("entity_scope") or "ledger_merchants"),
            measure="transaction_count",
        )
    for field_name, label, measure in (
        ("merchant_count", "Merchant count", "merchant_count"),
        (
            "returned_merchant_count",
            "Returned merchant count",
            "returned_merchant_count",
        ),
        (
            "excluded_unidentified_count",
            "Excluded unidentified transaction count",
            "excluded_transaction_count",
        ),
    ):
        value = payload.get(field_name)
        if _coerce_decimal(value) is None:
            continue
        _add_scalar_evidence(
            rows,
            label=label,
            value=value,
            display_value=str(value),
            unit="count",
            locator=field_name,
            api_endpoint="vql:merchant",
            calculation_method="Count returned by server-side merchant aggregation",
            group="merchant_spending_summary",
            metadata=scope_metadata,
            temporal_scope=temporal_scope,
            entity_scope=str(query_scope.get("entity_scope") or "ledger_merchants"),
            measure=measure,
        )
    for index, total in enumerate(payload.get("currency_totals") or []):
        if not isinstance(total, dict):
            continue
        currency = str(total.get("currency") or "").strip()
        _add_currency_evidence(
            rows,
            label=f"Merchant-summary expense total ({currency})",
            value=total.get("amount"),
            currency=currency,
            locator=f"currency_totals.{index}.amount",
            api_endpoint="vql:merchant",
            calculation_method="Sum of the complete expense frontier by currency",
            group="merchant_spending_summary",
            metadata=scope_metadata,
            temporal_scope=temporal_scope,
            entity_scope=f"ledger_expenses:{currency}",
            aggregation="sum",
            measure="expense_total",
        )
        _add_scalar_evidence(
            rows,
            label=f"Merchant-summary expense count ({currency})",
            value=total.get("count"),
            display_value=str(total.get("count")),
            unit="count",
            locator=f"currency_totals.{index}.count",
            api_endpoint="vql:merchant",
            calculation_method="Count of complete expense rows by currency",
            group="merchant_spending_summary",
            metadata=scope_metadata,
            temporal_scope=temporal_scope,
            entity_scope=f"ledger_expenses:{currency}",
            measure="transaction_count",
        )

    def append_merchant(merchant: dict[str, Any], *, locator_root: str) -> None:
        start = len(rows)
        merchant_key = str(merchant.get("merchant_key") or "").strip()
        merchant_name = _safe_name(merchant.get("merchant"), "Merchant")
        currency = str(merchant.get("currency") or "").strip()
        metadata = _clean_metadata(
            {
                **scope_metadata,
                "merchant_key": merchant_key,
                "rank": merchant.get("rank"),
                "transaction_count": merchant.get("transaction_count"),
                "is_repeated": merchant.get("is_repeated"),
            }
        )
        merchant_entity = f"merchant:{currency}:{merchant_key}"
        _add_scalar_evidence(
            rows,
            label=f"{merchant_name} merchant rank",
            value=merchant.get("rank"),
            display_value=str(merchant.get("rank")),
            unit="count",
            locator=f"{locator_root}.rank",
            api_endpoint="vql:merchant",
            calculation_method="Rank by merchant spend within one currency",
            group="merchant_spending",
            metadata=metadata,
            temporal_scope=temporal_scope,
            entity_scope=merchant_entity,
            measure="merchant_spend_rank",
        )
        _add_currency_evidence(
            rows,
            label=f"{merchant_name} merchant spend",
            value=merchant.get("total_amount"),
            currency=currency,
            locator=f"{locator_root}.total_amount",
            api_endpoint="vql:merchant",
            calculation_method=(
                "Sum of canonical expense amounts for the normalized merchant"
            ),
            group="merchant_spending",
            metadata=metadata,
            temporal_scope=temporal_scope,
            entity_scope=merchant_entity,
            aggregation="sum",
            measure="cash_flow_amount",
            metric_id="merchant_spend",
        )
        _add_scalar_evidence(
            rows,
            label=f"{merchant_name} transaction count",
            value=merchant.get("transaction_count"),
            display_value=str(merchant.get("transaction_count")),
            unit="count",
            locator=f"{locator_root}.transaction_count",
            api_endpoint="vql:merchant",
            calculation_method="Count of expense rows for the normalized merchant",
            group="merchant_spending",
            metadata=metadata,
            temporal_scope=temporal_scope,
            entity_scope=merchant_entity,
            measure="transaction_count",
        )
        for field_name, label_suffix, measure in (
            ("average_amount", "average charge", "average_charge"),
            ("minimum_amount", "minimum charge", "minimum_charge"),
            ("maximum_amount", "maximum charge", "maximum_charge"),
        ):
            _add_currency_evidence(
                rows,
                label=f"{merchant_name} {label_suffix}",
                value=merchant.get(field_name),
                currency=currency,
                locator=f"{locator_root}.{field_name}",
                api_endpoint="vql:merchant",
                calculation_method=(
                    f"Server-calculated {label_suffix} for the normalized merchant"
                ),
                group="merchant_spending",
                metadata=metadata,
                temporal_scope=temporal_scope,
                entity_scope=merchant_entity,
                measure=measure,
            )
        for field_name, label_suffix in (
            ("first_transaction_date", "first transaction date"),
            ("last_transaction_date", "last transaction date"),
        ):
            _add_literal_evidence(
                rows,
                label=f"{merchant_name} {label_suffix}",
                value=merchant.get(field_name),
                datatype="date",
                field_id=field_name,
                entity_id=merchant_entity,
                locator=f"{locator_root}.{field_name}",
                api_endpoint="vql:merchant",
                calculation_method=(
                    "Date boundary from the canonical merchant transaction group"
                ),
                group="merchant_spending",
                metadata=metadata,
                period_id=temporal_scope,
            )
        _complete_record_evidence(
            rows,
            start=start,
            record=merchant,
            record_id=f"{currency}:{merchant_key}",
            entity_type="merchant",
            prefix=locator_root,
            literal_fields={"merchant": "string", "is_repeated": "boolean"},
            api_endpoint="vql:merchant",
            group="merchant_spending",
            metadata=metadata or {},
        )

    for index, merchant in enumerate(payload.get("merchants") or []):
        if not isinstance(merchant, dict):
            continue
        append_merchant(merchant, locator_root=f"merchants.{index}")
    return _materialize_observations(rows)


def _append_budget_forecast_evidence(
    rows, forecast, *, prefix, currency, month, entity_scope, common_metadata
):
    """Bind a calculator output once, at any budget scope, with its same inputs."""
    from vestry.ledger.budget_forecast import FORECAST_OUTPUT_UNITS

    def locator(field):
        return f"{prefix}/{field}"

    calculation = forecast.get("calculation")
    if calculation:
        rows.append(
            {
                "source": "ledger",
                "kind": "context",
                "label": "Budget forecast calculation inputs",
                "display_value": "Captured budget forecast inputs",
                "locator": locator("calculation"),
                "structured": calculation,
                "metadata": common_metadata,
            }
        )
    labels = {
        "expected_amount": "Expected spend to date",
        "projected_month_end_amount": "Projected month-end spend",
        "projected_remaining_spend": "Projected remaining spend",
        "exhaustion_date": "Projected budget exhaustion date",
        "expected_pct": "Expected budget forecast",
        "actual_pct": "Actual budget forecast",
        "delta_pct": "Budget forecast variance",
        "historical_risk_pct": "Budget exhaustion risk",
    }
    for key, unit in FORECAST_OUTPUT_UNITS.items():
        if key not in forecast:
            continue
        value = forecast[key]
        common = {
            "label": labels.get(key, key.replace("_", " ").title()),
            "locator": locator(key),
            "source": "calc",
            "kind": "derived" if calculation else "observation",
            "calculation_method": "Canonical budget forecast projection",
            "group": "budget_plan_forecast",
            "metadata": {**(common_metadata or {}), "metric_type": key},
            "temporal_scope": month or None,
            "entity_scope": entity_scope,
            "derivation": DomainFunctionDerivationDraft(
                inputs=(EvidenceDerivationInput(locator=locator("calculation")),),
                output_path=key,
            )
            if calculation
            else None,
        }
        if value is None or unit in {"date", "string"}:
            lexical = "null" if value is None else str(value)
            rows.append(
                {
                    **common,
                    "display_value": lexical,
                    "literal": CanonicalLiteral(
                        lexical_value=lexical,
                        datatype="null" if value is None else unit,
                        semantic_key=LiteralSemanticKey(
                            field_id=key,
                            entity_id=entity_scope + ":" + month,
                            period_id=month,
                        ),
                    ),
                }
            )
        else:
            numeric = Decimal(str(value))
            _add_scalar_evidence(
                rows,
                **common,
                value=numeric,
                display_value=_fmt_currency(numeric, currency)
                if unit == "currency"
                else f"{numeric:,.2f}%"
                if unit == "percent"
                else str(numeric),
                unit=unit,
                currency=currency if unit == "currency" else None,
                measure="cash_flow_amount" if unit == "currency" else key,
            )


def extract_budget_plan_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Expose complete as-of budget execution as attributable evidence."""

    from vestry.application.services.budget_plan import BudgetAllocationStatistics

    rows: list[dict[str, Any]] = []
    raw_query_scope = payload.get("query_scope")
    query_scope = (
        canonical_scope_payload(raw_query_scope)
        if isinstance(raw_query_scope, dict)
        else {}
    )
    query_scope_fingerprint = str(payload.get("scope_fingerprint") or "").strip()
    scope_metadata = {
        "scope_kind": "financial_query",
        "scope_payload": query_scope,
        "scope_fingerprint": query_scope_fingerprint,
        "ledger_id": str(payload.get("ledger_id") or "").strip(),
    }
    if payload.get("availability") == "unavailable":
        rows.append(
            {
                "source": "ledger",
                "kind": "context",
                "label": "Budget plan availability",
                "display_value": "Unavailable",
                "locator": "availability",
                "scope": "user_financial",
                "temporal_scope": str(payload.get("month") or "").strip() or None,
                "entity_scope": (
                    f"ledger:{payload['ledger_id']}"
                    if payload.get("ledger_id") not in (None, "")
                    else "budget_plan"
                ),
                "metadata": {
                    **scope_metadata,
                    "availability": "unavailable",
                    "unavailable_reason": payload.get("unavailable_reason"),
                },
            }
        )
        return _materialize_observations(rows)
    currency = str(payload.get("currency") or "").strip().upper()
    month = str(payload.get("month") or "").strip()
    if len(currency) != 3:
        return _materialize_observations(rows)

    root_locator = f"/budget-plan/{month or 'current'}"

    def locator(path: str) -> str:
        return f"{root_locator}/{path}"

    common_metadata = _clean_metadata(
        {
            **scope_metadata,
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
            measure="cash_flow_amount",
        )

    for key, label, unit in (
        ("period_month_count", "Budget period months", "month"),
        ("period_day_count", "Budget period length", "day"),
        ("elapsed_day_count", "Budget elapsed days", "day"),
        ("remaining_day_count", "Budget remaining days", "day"),
    ):
        value = _coerce_decimal(payload.get(key))
        if value is None:
            continue
        _add_scalar_evidence(
            rows,
            label=label,
            value=value,
            display_value=f"{value:,.0f} {unit}",
            unit=unit,
            locator=locator(key),
            calculation_method="Calendar duration within the budget month",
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
        expression: str | None,
        input_keys: tuple[str, ...],
        calculation_method: str,
        per_unit: str | None = None,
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
            kind="derived" if expression is not None else "observation",
            metadata=metric_metadata(key),
            temporal_scope=month or None,
            entity_scope="budget_plan",
            measure="cash_flow_amount",
            per_unit=per_unit,
            derivation={
                "expression": expression,
                "evaluator_version": "decimal-expression-v1",
                "rounding_mode": "ROUND_HALF_UP",
                "inputs": tuple(
                    {"locator": locator(input_key)} for input_key in input_keys
                ),
            }
            if expression is not None
            else None,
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
        expression=f"round(x0 / x1, {currency_minor_units(currency)})",
        input_keys=("total_amount", "period_day_count"),
        calculation_method="Monthly budget / budget period days",
        per_unit="day",
    )
    add_derived_currency(
        key="daily_budget_amount",
        label="Remaining daily budget",
        expression=f"round(x0 / x1, {currency_minor_units(currency)})"
        if _coerce_decimal(payload.get("remaining_day_count"))
        else None,
        input_keys=("remaining", "remaining_day_count"),
        calculation_method="Remaining budget / remaining days"
        if _coerce_decimal(payload.get("remaining_day_count"))
        else "Closed budget period: remaining-day allowance is zero",
        per_unit="day",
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

    forecast = payload.get("forecast")
    if isinstance(forecast, dict):
        _append_budget_forecast_evidence(
            rows,
            forecast,
            prefix=locator("forecast"),
            currency=currency,
            month=month,
            entity_scope="budget_plan",
            common_metadata=common_metadata,
        )

        projected = _coerce_decimal(forecast.get("projected_month_end_amount"))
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
                locator=locator("forecast/projected_overspend_amount"),
                calculation_method="Projected month-end spend - monthly budget",
                group="budget_plan_forecast",
                source="calc",
                kind="derived",
                metadata=metric_metadata("projected_overspend_amount"),
                temporal_scope=month or None,
                entity_scope="budget_plan",
                measure="cash_flow_amount",
                derivation={
                    "expression": "x0 - x1",
                    "evaluator_version": "decimal-expression-v1",
                    "inputs": (
                        {"locator": locator("forecast/projected_month_end_amount")},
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
                    "source_record_key": (
                        item.get("category_id")
                        if collection_name == "categories"
                        else item.get("tag")
                    ),
                    "category_id": item.get("category_id"),
                    "tag_key": stable_key if collection_name == "tags" else None,
                }
            )

            def scoped_metric_metadata(
                metric_type: str,
                base_metadata: dict[str, Any] | None = metadata,
            ) -> dict[str, Any] | None:
                return _clean_metadata(
                    {**(base_metadata or {}), "metric_type": metric_type}
                )

            _add_literal_evidence(
                rows,
                label=f"Budget {collection_name} scope name",
                value=item.get(name_key),
                datatype="string",
                field_id=name_key,
                entity_id=entity_scope,
                locator=f"{prefix}/{name_key}",
                api_endpoint="GET /budgets/plan",
                calculation_method="Recorded name of the resolved monthly budget scope",
                group=f"budget_plan_{collection_name}",
                metadata=scoped_metric_metadata(name_key),
                period_id=month or None,
            )

            # Statistics belong to their historical distribution, not to the
            # current plan month. Preserve the producer's category/tag and
            # exact calendar members when projecting its typed values.
            statistics = item.get("allocation_stats") or {}
            from vestry.ledger.budget_statistics import BudgetStatistics

            if statistics:
                rows.append(
                    {
                        "source": "ledger",
                        "kind": "context",
                        "label": f"{name} spending distribution inputs",
                        "display_value": "Complete calendar-month spending",
                        "locator": f"{prefix}/allocation_stats/calculation",
                        "structured": statistics["calculation"],
                        "metadata": metadata,
                    }
                )
            for key in BudgetStatistics.output_units:
                definition = BudgetAllocationStatistics.model_fields[key]
                value = _coerce_decimal(statistics.get(key))
                if value is None:
                    continue
                months = list(statistics.get("months", ()))
                if key == "three_month_average_amount":
                    months = months[-3:]
                period = "/".join((months[0], months[-1])) if months else None
                field_shape = definition.json_schema_extra or {}
                monetary = "currency_field" in field_shape
                unit = "currency" if monetary else field_shape["unit"]
                statistic_metadata = {
                    **(metadata or {}),
                    "budget_plan_month": month,
                    "months": months,
                    "temporal_scope": period,
                    "statistic": key,
                    "respect_budget_exclusion": True,
                    "metric_type": f"budget_allocation_{key}",
                }
                statistic_metadata.pop("month", None)
                _add_scalar_evidence(
                    rows,
                    label=f"{name} {key.replace('_', ' ')}",
                    value=value,
                    display_value=_fmt_currency(value, currency, per_unit="month")
                    if monetary
                    else str(value),
                    unit=unit,
                    currency=currency if monetary else None,
                    per_unit="month" if monetary else None,
                    locator=f"{prefix}/allocation_stats/{key}",
                    api_endpoint="GET /budgets/plan",
                    calculation_method=definition.description
                    or f"{key} of complete-month spending",
                    group=f"budget_plan_{collection_name}_statistics",
                    source="calc",
                    kind="derived",
                    derivation=DomainFunctionDerivationDraft(
                        inputs=(
                            EvidenceDerivationInput(
                                locator=f"{prefix}/allocation_stats/calculation"
                            ),
                        ),
                        output_path=key,
                    ),
                    metadata=statistic_metadata,
                    temporal_scope=period,
                    entity_scope=entity_scope,
                    measure="cash_flow_amount" if monetary else key,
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
                    metadata=scoped_metric_metadata(key),
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="cash_flow_amount",
                )

            forecast = item.get("forecast") or {}
            if isinstance(forecast, dict):
                _append_budget_forecast_evidence(
                    rows,
                    forecast,
                    prefix=f"{prefix}/forecast",
                    currency=currency,
                    month=month,
                    entity_scope=entity_scope,
                    common_metadata=metadata,
                )

            # The repository owns the values and monetary rounding. Evidence
            # records that output and its calculation, without recomputing it.
            allocated = _coerce_decimal(item.get("allocated_amount"))
            total_budget = _coerce_decimal(payload.get("total_amount"))
            period_days = _coerce_decimal(payload.get("period_day_count"))
            remaining_days = _coerce_decimal(payload.get("remaining_day_count"))
            digits = currency_minor_units(currency)
            definitions = (
                (
                    "remaining",
                    "remaining",
                    "currency",
                    None,
                    "x0 - x1",
                    (f"{prefix}/allocated_amount", f"{prefix}/spent"),
                ),
                (
                    "period_daily_budget_amount",
                    "planned daily budget",
                    "currency",
                    "day",
                    f"round(x0 / x1, {digits})" if period_days else None,
                    (f"{prefix}/allocated_amount", locator("period_day_count")),
                ),
                (
                    "daily_budget_amount",
                    "remaining daily budget",
                    "currency",
                    "day",
                    f"round(x0 / x1, {digits})" if remaining_days else None,
                    (f"{prefix}/remaining", locator("remaining_day_count")),
                ),
                (
                    "utilization_pct",
                    "utilization",
                    "percent",
                    None,
                    "round(x0 / x1 * 100, 2)" if allocated else None,
                    (f"{prefix}/spent", f"{prefix}/allocated_amount"),
                ),
                (
                    "allocation_pct",
                    "allocation share",
                    "percent",
                    None,
                    "round(x0 / x1 * 100, 2)" if total_budget else None,
                    (f"{prefix}/allocated_amount", locator("total_amount")),
                ),
                (
                    "overspend_amount",
                    "budget overspend amount",
                    "currency",
                    None,
                    "max(x0 - x1, 0)",
                    (f"{prefix}/spent", f"{prefix}/allocated_amount"),
                ),
                (
                    "overspend_pct",
                    "budget overspend",
                    "percent",
                    None,
                    "max(x0 / 100 - 1, 0) * 100",
                    (f"{prefix}/utilization_pct",),
                ),
            )
            for key, suffix, unit, per_unit, expression, operands in definitions:
                value = _coerce_decimal(item.get(key))
                if value is None:
                    continue
                _add_scalar_evidence(
                    rows,
                    label=f"{name} {suffix}",
                    value=value,
                    display_value=(
                        _fmt_currency(value, currency)
                        if unit == "currency"
                        else f"{value:,.2f}%"
                    ),
                    unit=unit,
                    currency=currency if unit == "currency" else None,
                    per_unit=per_unit,
                    locator=f"{prefix}/{key}",
                    api_endpoint="GET /budgets/plan",
                    calculation_method="Resolved monthly budget plan scope",
                    group=f"budget_plan_{collection_name}",
                    source="calc" if expression else "ledger",
                    kind="derived" if expression else "metric",
                    metadata=scoped_metric_metadata(key),
                    temporal_scope=month or None,
                    entity_scope=entity_scope,
                    measure="cash_flow_amount" if unit == "currency" else key,
                    derivation={
                        "expression": expression,
                        "evaluator_version": "decimal-expression-v1",
                        "rounding_mode": "ROUND_HALF_UP"
                        if unit == "currency"
                        else "ROUND_HALF_EVEN",
                        "inputs": tuple({"locator": operand} for operand in operands),
                    }
                    if expression
                    else None,
                )

    append_scoped_rows("categories", "category_name")
    append_scoped_rows("tags", "tag")
    return _materialize_observations(rows)


def extract_spending_forecast_evidence(payload):
    rows = []
    for index, item in enumerate(payload["items"]):
        prefix = f"/items/{index}"
        calculation = item.get("calculation")
        metadata = {
            "ledger_id": payload["query_scope"]["ledger_id"],
            "scope_payload": payload["query_scope"],
        }
        if calculation:
            rows.append(
                {
                    "source": "ledger",
                    "kind": "context",
                    "label": "Spending forecast inputs",
                    "display_value": "Captured spending forecast inputs",
                    "locator": f"{prefix}/calculation",
                    "structured": calculation,
                    "metadata": metadata,
                }
            )
        for field, output in (
            ("actual_spend", "spent"),
            ("forecast_total_spend", "projected_month_end_amount"),
            ("forecast_remaining_spend", "projected_remaining_spend"),
            ("comparable_spend", None),
        ):
            value = item.get(field)
            if value is None:
                continue
            _add_scalar_evidence(
                rows,
                source="calc" if calculation and output else "ledger",
                kind="derived" if calculation and output else "observation",
                label=f"{item['name']} {item['month']} {field}",
                locator=f"{prefix}/{field}",
                value=Decimal(str(value)),
                display_value=_fmt_currency(value, item["currency"]),
                unit="currency",
                currency=item["currency"],
                temporal_scope=item["month"],
                entity_scope=f"{item['scope']}:{item['identity']}",
                measure="cash_flow_amount",
                metadata=metadata,
                calculation_method="Canonical dated spending forecast",
                group="spending_forecast",
                derivation=DomainFunctionDerivationDraft(
                    inputs=(EvidenceDerivationInput(locator=f"{prefix}/calculation"),),
                    output_path=output,
                )
                if calculation and output
                else None,
            )
    return _materialize_observations(rows)


def extract_budget_history_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Bind each native month amount and posting count at its returned locator."""
    scope = canonical_scope_payload(payload["query_scope"])
    observations = []
    for index, item in enumerate(payload["items"]):
        category = item["category"]
        month = item["month"]
        for field, unit, measure, metric, aggregation in (
            (
                "amount",
                "currency",
                "cash_flow_amount",
                "budget_category_monthly_amount",
                "sum",
            ),
            (
                "source_posting_count",
                "count",
                "count",
                "budget_category_monthly_posting_count",
                "count",
            ),
        ):
            value = Decimal(str(item[field]))
            currency = item["currency"] if unit == "currency" else None
            observations.append(
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": f"Budget history: {category} {month} {field}",
                    "numeric_value": value,
                    "display_value": _fmt_currency(value, currency)
                    if currency
                    else str(value),
                    "unit": unit,
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"items.{index}.{field}",
                    "raw_fields": item,
                    "api_endpoint": "vql://budget/history",
                    "calculation_method": (
                        "PostgreSQL reduction of canonical reported expense postings "
                        "by recorded root category and calendar month"
                    ),
                    "group": "budget_category_history",
                    "metadata": {
                        "scope_kind": "financial_query",
                        "scope_payload": scope,
                        "ledger_id": scope["ledger_id"],
                        "metric_type": metric,
                        "category": category,
                        "category_id": item["category_id"],
                        "start_date": scope["start_date"],
                        "end_date": scope["end_date"],
                    },
                    "temporal_scope": month,
                    "period_id": month,
                    "entity_scope": f"category:{item['category_key']}",
                    "measure": measure,
                    "metric_id": metric,
                    "aggregation": aggregation,
                }
            )
    return _materialize_observations(observations)


def extract_budget_plan_definition_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Expose authored allocations without leaking execution-time quantities."""

    if payload.get("availability") == "unavailable":
        return extract_budget_plan_evidence(payload)
    rows: list[dict[str, Any]] = []
    currency = str(payload.get("currency") or "").strip().upper()
    month = str(payload.get("month") or "").strip()
    prefix = f"/budget-plan/{month or 'current'}"
    scope = canonical_scope_payload(payload.get("query_scope") or {})
    metadata = {
        "scope_kind": "financial_query",
        "scope_payload": scope,
        "scope_fingerprint": payload.get("scope_fingerprint"),
        "ledger_id": payload.get("ledger_id"),
        "month": month,
        "currency": currency,
    }

    def amount(record, field, locator, label, entity_scope, derivation=None):
        _add_currency_evidence(
            rows,
            label=label,
            value=record.get(field),
            currency=currency,
            locator=locator,
            api_endpoint="GET /budgets/plan",
            calculation_method="Authored monthly budget allocation",
            group="budget_plan_definition",
            source="calc" if derivation else "ledger",
            kind="derived" if derivation else "metric",
            metadata={**metadata, "metric_type": field},
            temporal_scope=month or None,
            entity_scope=entity_scope,
            measure="cash_flow_amount",
            derivation=derivation,
        )

    if (duration := payload.get("period_month_count")) is not None:
        _add_scalar_evidence(
            rows,
            label="Budget period months",
            value=Decimal(duration),
            display_value=f"{duration} month",
            unit="month",
            locator=f"{prefix}/period_month_count",
            calculation_method="Calendar duration of the authored monthly budget",
            group="budget_plan_definition",
            metadata=metadata,
            temporal_scope=month or None,
            entity_scope="budget_plan",
        )

    for field, label in (
        ("total_amount", "Monthly budget"),
        ("allocated_amount", "Budget allocated"),
        ("tag_allocated_amount", "Budget tag allocation"),
        ("unallocated_amount", "Budget unallocated"),
    ):
        derivation = None
        if field == "unallocated_amount":
            derivation = {
                "expression": "x0 - x1",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": f"{prefix}/total_amount"},
                    {"locator": f"{prefix}/allocated_amount"},
                ),
            }
        amount(payload, field, f"{prefix}/{field}", label, "budget_plan", derivation)
    for collection, identity, name_field in (
        ("categories", "category_id", "category_name"),
        ("tags", "tag", "tag"),
        ("leaf_allocations", "category_id", "name"),
    ):
        for item in payload.get(collection) or []:
            key = (
                _canonical_tag(item[identity]) if identity == "tag" else item[identity]
            )
            row_prefix = f"{prefix}/{collection}/{_pointer_escape(key)}"
            entity = f"{'budget_tag' if identity == 'tag' else 'category'}:{key}"
            field = "amount" if collection == "leaf_allocations" else "allocated_amount"
            amount(item, field, f"{row_prefix}/{field}", str(item[name_field]), entity)
            _add_literal_evidence(
                rows,
                label=f"Budget {collection} scope name",
                value=item[name_field],
                datatype="string",
                field_id=name_field,
                entity_id=entity,
                locator=f"{row_prefix}/{name_field}",
                api_endpoint="GET /budgets/plan",
                calculation_method="Authored budget scope name",
                group="budget_plan_definition",
                metadata=metadata,
                period_id=month or None,
            )
    return _materialize_observations(rows)


__all__ = [
    "extract_accounts_read_evidence",
    "extract_bookkeeping_defaults_evidence",
    "extract_budget_history_evidence",
    "extract_budget_plan_definition_evidence",
    "extract_budget_plan_evidence",
    "extract_card_statement_read_evidence",
    "extract_credit_card_payment_options_evidence",
    "extract_installments_read_evidence",
    "extract_merchant_spending_summary_evidence",
    "extract_subscriptions_read_evidence",
    "extract_transactions_query_evidence",
    "extract_upcoming_payments_read_evidence",
]


def extract_categories_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    if "total" in payload:
        _add_scalar_evidence(
            rows,
            label="Category count",
            value=payload["total"],
            display_value=str(payload["total"]),
            unit="count",
            locator="total",
            api_endpoint="GET /categories",
            calculation_method="Count of categories in the captured tree",
            group="categories",
            entity_scope=payload["ledger_id"],
            measure="category_count",
        )
    for index, category in enumerate(payload["items"]):
        start = len(rows)
        title = category.get("full_path", category["name"])
        for field, measure, definition in (
            (
                "transaction_count",
                "transaction_count",
                "Posted transactions assigned directly to this category",
            ),
            (
                "depth",
                "category_depth",
                "Depth in the returned category hierarchy; a root is zero",
            ),
            (
                "sort_order",
                "category_sort_order",
                "Stored display position among sibling categories",
            ),
        ):
            if field not in category:
                continue
            _add_scalar_evidence(
                rows,
                label=f"{title} {field.replace('_', ' ')}",
                value=category[field],
                display_value=str(category[field]),
                unit="count",
                locator=f"items.{index}.{field}",
                api_endpoint="GET /categories",
                calculation_method=definition,
                group="categories",
                entity_scope=category["id"],
                measure=measure,
                metadata={
                    "entity_type": "category",
                    "source_record_key": category["id"],
                },
            )
        _complete_record_evidence(
            rows,
            start=start,
            record=category,
            record_id=category["id"],
            entity_type="category",
            prefix=f"items.{index}",
            literal_fields={"name": "string", "full_path": "string"},
            api_endpoint="GET /categories",
            group="categories",
            metadata={
                "entity_type": "category",
                "source_record_key": category["id"],
            },
        )
    return _materialize_observations(rows)
