"""Deterministic structured-source locator resolution shared by capture and replay."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_SCOPE_CONTAINER_KEYS = frozenset({"scope_payload", "query_scope", "derived_scope"})


@dataclass(frozen=True, slots=True)
class ResolvedSourceLocator:
    """One resolved field plus its distinct record and scope owners."""

    value: Any
    field_parent: Mapping[str, Any] | None
    source_record: Mapping[str, Any] | None
    scope_record: Mapping[str, Any] | None


def source_record_identifier(value: Mapping[str, Any]) -> str | None:
    """Return the strongest stable entity identifier present on a source row."""

    for key in (
        "transaction_id",
        "occurrence_key",
        "statement_id",
        "source_record_key",
        "snapshot_id",
        "source_id",
        "id",
    ):
        candidate = value.get(key)
        if candidate not in (None, ""):
            return str(candidate)
    looks_like_scope = "scope_kind" in value or (
        "scope_fingerprint" in value
        and any(
            key in value
            for key in (
                "ledger_id",
                "entity_scope",
                "tool_name",
                "as_of",
                "start_date",
                "end_date",
            )
        )
    )
    if looks_like_scope:
        return None
    for key in (
        "factor_rule_id",
        "definition_revision_id",
        "goal_id",
        "account_id",
        "category_id",
        "tag",
        "key",
        "name",
    ):
        candidate = value.get(key)
        if candidate not in (None, ""):
            return str(candidate)
    return None


def _locator_tokens(locator: str) -> list[str]:
    if locator.startswith("/"):
        return [
            token.replace("~1", "/").replace("~0", "~")
            for token in locator.split("/")[1:]
            if token
        ]
    normalized = re.sub(r"\[([^\]]+)\]", r".\1", locator)
    return [token for token in normalized.split(".") if token]


def resolve_source_locator_context(
    payload: Mapping[str, Any],
    locator: str,
    *,
    record_key: str | None = None,
) -> ResolvedSourceLocator:
    """Resolve a field and its declared record within the same source path.

    A nested field can contain another entity ID without changing the record
    the producer cited. Explicit record identities select an ancestor on the
    resolved path; they never search unrelated records elsewhere in the result.
    Anonymous list rows remain records for full raw-field comparison.
    """

    tokens = _locator_tokens(locator)
    if tokens[:1] == ["budget-plan"]:
        tokens = tokens[2:]
    current: Any = payload
    field_parent: Mapping[str, Any] | None = payload
    source_record: Mapping[str, Any] | None = (
        payload if source_record_identifier(payload) is not None else None
    )
    record_candidates: list[Mapping[str, Any]] = [payload]
    scope_record: Mapping[str, Any] | None = (
        payload if isinstance(payload.get("scope_payload"), Mapping) else None
    )
    inside_scope_container = False
    for token in tokens:
        selected_list_row = isinstance(current, list)
        if isinstance(current, Mapping):
            if token not in current:
                raise KeyError(token)
            current = current[token]
            if token in _SCOPE_CONTAINER_KEYS:
                inside_scope_container = True
        elif isinstance(current, list):
            if token.isdigit():
                current = current[int(token)]
            else:
                canonical_token = unicodedata.normalize("NFC", token).casefold()
                match = next(
                    (
                        entry
                        for entry in current
                        if isinstance(entry, Mapping)
                        and (
                            source_record_identifier(entry) == token
                            or (
                                entry.get("tag") not in (None, "")
                                and unicodedata.normalize(
                                    "NFC", str(entry["tag"]).strip()
                                ).casefold()
                                == canonical_token
                            )
                        )
                    ),
                    None,
                )
                if match is None:
                    raise KeyError(token)
                current = match
        else:
            raise KeyError(token)
        if isinstance(current, Mapping):
            field_parent = current
            if not inside_scope_container:
                record_candidates.append(current)
                if selected_list_row or source_record_identifier(current) is not None:
                    source_record = current
            if isinstance(current.get("scope_payload"), Mapping):
                scope_record = current
    if record_key not in (None, ""):
        source_record = next(
            (
                record
                for record in reversed(record_candidates)
                if source_record_identifier(record) == str(record_key)
            ),
            None,
        )
    return ResolvedSourceLocator(
        value=current,
        field_parent=field_parent,
        source_record=source_record,
        scope_record=scope_record,
    )


def resolve_source_locator(
    payload: Mapping[str, Any],
    locator: str,
) -> tuple[Any, Mapping[str, Any] | None]:
    """Resolve a generation-time locator without consulting live state."""

    resolved = resolve_source_locator_context(payload, locator)
    return resolved.value, resolved.field_parent


__all__ = [
    "ResolvedSourceLocator",
    "resolve_source_locator",
    "resolve_source_locator_context",
    "source_record_identifier",
]
