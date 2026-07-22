"""Deterministic structured-source locator resolution shared by capture and replay."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any


def source_record_identifier(value: Mapping[str, Any]) -> str | None:
    """Return the strongest stable entity identifier present on a source row."""

    for key in (
        "transaction_id",
        "occurrence_key",
        "statement_id",
        "source_id",
        "id",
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


def resolve_source_locator(
    payload: Mapping[str, Any],
    locator: str,
) -> tuple[Any, Mapping[str, Any] | None]:
    """Resolve a generation-time locator without consulting live state."""

    tokens = _locator_tokens(locator)
    if tokens[:1] == ["budget-plan"]:
        tokens = tokens[2:]
    current: Any = payload
    parent_record: Mapping[str, Any] | None = payload
    for token in tokens:
        if isinstance(current, Mapping):
            if token not in current:
                raise KeyError(token)
            current = current[token]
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
            parent_record = current
    return current, parent_record


__all__ = ["resolve_source_locator", "source_record_identifier"]
