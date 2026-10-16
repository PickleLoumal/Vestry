"""Server-owned evidence for committed coding-runtime SQL results."""

import json
from decimal import Decimal, InvalidOperation

from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.references import model_evidence_cell
from vestry.attribution.source_locator import source_record_identifier
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.ledger.currencies import is_supported_currency

_NUMERIC_TYPES = {"numeric", "int2", "int4", "int8", "float4", "float8"}
_LITERAL_TYPES = {
    "date": "date",
    "timestamp": "datetime",
    "timestamptz": "datetime",
    "uuid": "identifier",
    "bool": "boolean",
}


def extract_ledger_execution_evidence(payload):
    observations = []
    for result_index, result in enumerate(payload.get("ledger_results", ())):
        root = f"ledger_results.{result_index}"
        revision = result["source_revision"]
        common = {
            "source": "ledger",
            "source_revision": revision,
            "kind": "observation",
            "api_endpoint": "runtime:ledger.execute",
            "calculation_method": "Committed SQL result set",
        }
        observations.append(
            EvidenceObservation(
                **common,
                label="Committed result row count",
                display_value=str(result["row_count"]),
                numeric_value=Decimal(result["row_count"]),
                unit="count",
                measure="returned_records",
                locator=f"{root}.row_count",
            )
        )
        for currency, amount in result.get("totals", {}).items():
            observations.append(
                EvidenceObservation(
                    **common,
                    label=f"Committed result total ({currency})",
                    display_value=f"{amount} {currency}",
                    numeric_value=Decimal(amount),
                    unit=currency,
                    currency=currency,
                    measure="amount",
                    aggregation="sum",
                    locator=f"{root}.totals.{currency}",
                    metadata={
                        "source_record_keys": [
                            str(r.get("transaction_id") or r.get("id") or i)
                            for i, r in enumerate(result["rows"])
                        ]
                    },
                )
            )
        state = result.get("ledger_state", {})
        for field, value in state.items():
            if not field.endswith("_count"):
                continue
            observations.append(
                EvidenceObservation(
                    **common,
                    label=field.replace("_", " "),
                    display_value=str(value),
                    numeric_value=Decimal(value),
                    unit="count",
                    measure=field,
                    entity_scope=f"ledger:{state['ledger_id']}",
                    temporal_scope=state["captured_at"],
                    locator=f"{root}.ledger_state.{field}",
                )
            )
        # Full committed rows remain in the private source snapshot. Expand
        # their individual facts only when the caller requested row detail.
        if not result.get("include_rows", False):
            continue
        for index, row in enumerate(result["rows"]):
            # SQL may return a join or an aggregate, not a transaction. Its
            # immutable result row is the record boundary; an ID alone cannot
            # merge two joined rows or invent a domain entity.
            identity = source_record_identifier(row)
            record_id = f"{revision}:{index}"
            entity = f"sql_result:{record_id}"
            metadata = {
                **({"source_record_key": identity} if identity else {}),
                "journal_entry_id": row.get("journal_entry_id"),
                "category_id": row.get("category_id"),
                "category_snapshot": row.get("category_snapshot"),
                "account_id": row.get("account_id"),
                "raw_fields_binding": "source_record",
            }
            start = len(observations)
            for field, value in row.items():
                if value is None or isinstance(value, (dict, list)):
                    continue
                locator = f"{root}.rows.{index}.{field}"
                label = f"{row.get('description') or row.get('name') or identity or index} {field}"
                sql_type = result.get("column_types", {}).get(field)
                monetary = field in {
                    "amount",
                    "amount_signed",
                    "balance",
                    "balance_before",
                    "target_balance",
                    "balance_after",
                    "difference_amount",
                    "opening_balance",
                } and is_supported_currency(str(row.get("currency") or ""))
                numeric = not isinstance(value, bool) and (
                    monetary
                    or sql_type in _NUMERIC_TYPES
                    or isinstance(value, (int, float, Decimal))
                )
                if numeric:
                    try:
                        number = Decimal(str(value))
                    except InvalidOperation:
                        continue
                    if not number.is_finite():
                        continue
                    currency = row["currency"] if monetary else None
                    observations.append(
                        EvidenceObservation(
                            **common,
                            label=label,
                            display_value=f"{value} {currency}"
                            if currency
                            else str(value),
                            numeric_value=number,
                            unit=currency or "scalar",
                            currency=currency,
                            locator=locator,
                            entity_scope=entity,
                            measure=field,
                            metadata=metadata,
                        )
                    )
                else:
                    if not str(value):
                        continue
                    observations.append(
                        EvidenceObservation(
                            **common,
                            label=label,
                            display_value=str(value).lower()
                            if isinstance(value, bool)
                            else str(value),
                            locator=locator,
                            metadata=metadata,
                            literal=CanonicalLiteral(
                                lexical_value=str(value).lower()
                                if isinstance(value, bool)
                                else str(value),
                                datatype=_LITERAL_TYPES.get(
                                    sql_type,
                                    "boolean" if isinstance(value, bool) else "string",
                                ),
                                semantic_key=LiteralSemanticKey(
                                    field_id=field, entity_id=entity
                                ),
                            ),
                        )
                    )
            members = observations[start:]
            fields = [
                item.locator.removeprefix(f"{root}.rows.{index}.") for item in members
            ]
            for position, (item, field) in enumerate(zip(members, fields, strict=True)):
                observations[start + position] = item.model_copy(
                    update={
                        "metadata": {
                            **metadata,
                            "authoring_record": {
                                "schema_id": "ledger.sql_result.v1",
                                "record_id": record_id,
                                "field_id": field,
                                "field_label": field,
                                "field_order": position,
                                "required_field_ids": fields,
                            },
                        }
                    }
                )
    return observations


def project_ledger_execution_results(payload, *, max_bytes):
    evidence = {
        entry["item"]["locator"]: entry for entry in payload.get("evidence", ())
    }

    def cell(locator):
        entry = evidence.get(locator)
        if entry is None:
            return None
        return model_evidence_cell(entry["model_ref"], entry["item"])

    results = []
    for index, result in enumerate(payload.get("ledger_results", ())):
        root = f"ledger_results.{index}"
        projected = {
            "committed": True,
            "operation": result.get("operation", "sql"),
            "row_count": cell(f"{root}.row_count"),
            "totals": {c: cell(f"{root}.totals.{c}") for c in result.get("totals", {})},
        }
        if state := result.get("ledger_state"):
            projected["ledger_state"] = {
                field: cell(f"{root}.ledger_state.{field}") or value
                for field, value in state.items()
            }
        projected["rows"] = []
        projected["rows_truncated"] = False
        if (
            len(json.dumps([*results, projected], ensure_ascii=False).encode("utf-8"))
            > max_bytes
        ):
            break
        results.append(projected)
    used = len(json.dumps(results, ensure_ascii=False).encode("utf-8"))
    for index, (result, projected) in enumerate(
        zip(payload.get("ledger_results", ()), results, strict=False)
    ):
        if not result.get("include_rows"):
            continue
        for position, row in enumerate(result["rows"]):
            values = {}
            for field, value in row.items():
                bound = cell(f"ledger_results.{index}.rows.{position}.{field}")
                marker = (bound or {}).get("value_marker", value)
                if bound and "value" in bound:
                    marker = {"text": bound["value"], "value_marker": marker}
                values[field] = (
                    value
                    if field == "id"
                    or field.endswith("_id")
                    or result.get("column_types", {}).get(field) == "uuid"
                    else marker
                )
            size = len(json.dumps(values, ensure_ascii=False).encode("utf-8")) + 2
            if used + size > max_bytes:
                projected["rows_truncated"] = True
                break
            projected["rows"].append(values)
            used += size
    return results
