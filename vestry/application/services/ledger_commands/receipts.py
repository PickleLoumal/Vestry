"""Lossless field evidence over domain execution receipts."""

from datetime import datetime
from decimal import Decimal

from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.source_locator import (
    format_source_locator,
    resolve_source_locator_context,
)
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.results import records, source_values


def receipt_fields(results, *, rows=None, columns=None, column_paths=None):
    """Keep scalar result paths and values without inventing financial semantics."""
    fields = []

    def visit(value, *, path, source):
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, path=(*path, str(key)), source=source)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, path=(*path, str(index)), source=source)
        elif value is not None:
            fields.append(
                {
                    "field": format_source_locator(("result", *path)),
                    "source_locator": format_source_locator((*source, *path)),
                    "datatype": "number"
                    if isinstance(value, (int, float, Decimal))
                    and not isinstance(value, bool)
                    else "boolean"
                    if isinstance(value, bool)
                    else "string",
                }
            )

    if rows is not None:
        for coordinate, record in records({"results": results}, rows):
            for name in columns:
                path = (column_paths or {}).get(name, name)
                for suffix, value in source_values(record, path):
                    # The receipt retains its entire source object. Evidence
                    # follows the public result schema, as it does for reads.
                    prefix = tuple(coordinate.split("."))
                    visit(
                        value, path=(*prefix[3:], *suffix.split(".")), source=prefix[:3]
                    )
    else:
        for index, result in enumerate(results):
            visit(
                result["result"],
                path=(),
                source=("results", str(index), "result"),
            )
    return fields


def receipt_evidence(payload, *, columns=None, column_paths=None, rows=None):
    """Bind original values once, with the same field semantics as domain reads."""
    public_names = {path: name for name, path in (column_paths or {}).items()}
    root = rows.split(".") if rows else ()
    row_records = (
        {tuple(path.split(".")): row for path, row in records(payload, rows)}
        if rows
        else {}
    )
    for field in payload["fields"]:
        resolved = resolve_source_locator_context(payload, field["source_locator"])
        value = resolved.value
        command_index = int(resolved.path[1])
        command = f"{command_index}:{payload['results'][command_index]['action']}"
        record = None
        shape = {}
        name = None
        if (
            root
            and len(resolved.path) > len(root)
            and all(
                token == "*" or token == part
                for token, part in zip(root, resolved.path, strict=False)
            )
        ):
            record_path = resolved.path[: len(root)]
            if record_path not in row_records:
                record_path = resolved.path[: len(root) + 1]
            record = row_records[record_path]
            coordinate = ".".join(resolved.path[len(record_path) :])
            name = public_names.get(coordinate, coordinate)
            shape = (columns or {}).get(name, {})
        # Empty cells remain in the captured receipt; they contain no visible literal.
        if value == "":
            continue
        common = {
            "source": "ledger",
            "kind": "observation",
            "label": field["field"],
            "locator": field["source_locator"],
            "metadata": {
                "source_record_key": str(
                    record["id"] if "id" in record else record["transaction_id"]
                )
                if record is not None
                else field["source_locator"],
                "command": command,
                "result_path": field["field"],
            },
        }
        if field["datatype"] == "number":
            currency = shape.get("currency")
            if coordinate := shape.get("currency_field"):
                currency = resolve_source_locator_context(
                    record, (column_paths or {}).get(coordinate, coordinate)
                ).value
            per_unit = shape.get("per_unit")
            if coordinate := shape.get("per_unit_field"):
                period = resolve_source_locator_context(
                    record, (column_paths or {}).get(coordinate, coordinate)
                ).value
                per_unit = shape["per_unit_values"][period]
            amount = Decimal(str(value))
            yield EvidenceObservation(
                **common,
                display_value=format_currency(amount, currency, per_unit=per_unit)
                if currency
                else str(value),
                numeric_value=amount,
                unit="currency" if currency else shape.get("unit", "scalar"),
                currency=currency,
                per_unit=per_unit,
                measure=shape.get("measure") or (name if shape else field["field"]),
            )
        else:
            lexical = str(value).lower() if isinstance(value, bool) else str(value)
            if shape.get("format") == "date-time":
                lexical = datetime.fromisoformat(lexical).isoformat()
            yield EvidenceObservation(
                **common,
                display_value=lexical,
                literal=CanonicalLiteral(
                    lexical_value=lexical,
                    datatype="boolean"
                    if isinstance(value, bool)
                    else {
                        "date": "date",
                        "date-time": "datetime",
                        "uuid": "identifier",
                    }.get(shape.get("format"), "string"),
                    semantic_key=LiteralSemanticKey(
                        field_id=field["field"], entity_id=command
                    ),
                ),
            )
