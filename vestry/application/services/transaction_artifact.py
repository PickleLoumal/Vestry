"""One verified artifact reader for batch classification and transaction proposals."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from vestry.application.services.transaction_import_source import normalize_import_item
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    normalize_transaction_tags_for_write,
)


def transaction_items_hash(items):
    return hashlib.sha256(
        json.dumps(
            items,
            sort_keys=True,
            ensure_ascii=False,
            default=str,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def apply_resolutions(items, resolutions):
    """Apply explicit user category/tag answers without rebuilding source rows."""
    updated = [dict(item) for item in items]
    seen = set()
    for resolution in resolutions:
        fields = {k: v for k, v in resolution.items() if k != "rows"}
        if not fields or set(fields) - {"category_id", "tags"}:
            raise ValueError("Only category_id and tags can resolve classification")
        for index in resolution["rows"]:
            if not 1 <= index <= len(updated):
                raise ValueError("Resolution row is outside the transaction artifact")
            for field, value in fields.items():
                if (index, field) in seen:
                    raise ValueError("Duplicate classification resolution")
                seen.add((index, field))
                if field == "tags":
                    value = normalize_transaction_tags_for_write(
                        [
                            *(
                                tag
                                for tag in updated[index - 1].get("tags", [])
                                if tag not in CANONICAL_LEDGER_TAGS
                            ),
                            *value,
                        ]
                    )
                updated[index - 1][field] = value
    return updated


def apply_classification(items, result, *, select_rows=True):
    """Apply bound suggestions through the existing proposal validation path."""
    if result.get("input_sha256") != transaction_items_hash(items):
        raise ValueError("Classification belongs to a different transaction artifact")
    updated = apply_resolutions(items, result.get("resolutions", []))
    for group in result["suggestions"]:
        for index in group["rows"]:
            if not 1 <= index <= len(updated):
                raise ValueError(
                    "Classification row is outside the transaction artifact"
                )
            row = updated[index - 1]
            if not row.get("category_id") and group.get("category_id"):
                row["category_id"] = group["category_id"]
            if group.get("tags"):
                row["tags"] = list(
                    dict.fromkeys([*(row.get("tags") or []), *group["tags"]])
                )
    if select_rows and "selected_rows" in result:
        return [updated[index - 1] for index in result["selected_rows"]]
    return updated


def read_transaction_items(workspace, ref, scope):
    artifact, handle = workspace.resolve_artifact(
        **ref, expected_session_scope_id=scope
    )
    with handle:
        content = handle.read(25 * 1024 * 1024 + 1)
    if artifact.mime_type != "application/json" or len(content) > 25 * 1024 * 1024:
        raise ValueError("Transaction artifact must be application/json up to 25 MiB")
    if (
        len(content) != artifact.byte_length
        or hashlib.sha256(content).hexdigest() != artifact.sha256
    ):
        raise ValueError("Transaction artifact changed after execution")
    document = json.loads(content, parse_float=Decimal)
    if not isinstance(document, dict) or set(document) != {"items"}:
        raise ValueError("Transaction artifact must contain only an items array")
    items = document["items"]
    if not isinstance(items, list) or not items or len(items) > 10000:
        raise ValueError("Transaction artifact requires 1-10000 items")
    normalized = []
    for index, item in enumerate(items, 1):
        try:
            normalized.append(normalize_import_item(item))
        except ValueError as exc:
            raise ValueError(f"Row {index}: {exc}") from exc
    return normalized
