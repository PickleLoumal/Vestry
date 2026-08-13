"""Canonical query-scope hashing shared by producers and verification."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

_LEGACY_SCOPE_FINGERPRINT_LENGTH = 24
_SHA256_HEX_LENGTH = hashlib.sha256().digest_size * 2
_QUERY_IDENTITY_FIELDS = frozenset({"tool_name", "arguments"})


def canonical_scope_payload(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact JSON object whose identity is fingerprinted."""

    payload = {
        str(key): value
        for key, value in scope.items()
        if str(key) != "scope_fingerprint"
    }
    # Round-trip through canonical JSON so tuples, mapping subclasses, and key
    # ordering cannot make producer and verifier hash different shapes.
    return json.loads(
        json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
    )


def scope_fingerprint(
    scope: Mapping[str, Any],
    *,
    digest_length: int | None = None,
) -> str:
    """Hash a canonical scope, optionally retaining a legacy digest prefix."""

    encoded = json.dumps(
        canonical_scope_payload(scope),
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return digest if digest_length is None else digest[:digest_length]


def scope_payload_with_fingerprint(
    scope: Mapping[str, Any],
    *,
    digest_length: int | None = None,
) -> dict[str, Any]:
    payload = canonical_scope_payload(scope)
    return {
        **payload,
        "scope_fingerprint": scope_fingerprint(
            payload,
            digest_length=digest_length,
        ),
    }


def financial_semantic_scope_payload(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Remove producer-call identity while retaining financial query semantics."""

    payload = canonical_scope_payload(scope)
    return canonical_scope_payload(
        {
            key: value
            for key, value in payload.items()
            if key not in _QUERY_IDENTITY_FIELDS
        }
    )


def formula_scope_payload(
    scopes: Sequence[Mapping[str, Any]],
    *,
    relation: str,
) -> dict[str, Any] | None:
    """Derive a calculation scope from its evidence-backed input scopes."""

    unique: dict[str, dict[str, Any]] = {}
    for scope in scopes:
        payload = canonical_scope_payload(scope)
        fingerprint = str(scope.get("scope_fingerprint") or "").strip()
        if len(fingerprint) not in {
            _LEGACY_SCOPE_FINGERPRINT_LENGTH,
            _SHA256_HEX_LENGTH,
        }:
            raise ValueError("formula input scope fingerprint is invalid")
        expected = scope_fingerprint(
            payload,
            digest_length=len(fingerprint),
        )
        if fingerprint != expected:
            raise ValueError("formula input scope fingerprint is invalid")
        semantic_payload = financial_semantic_scope_payload(payload)
        semantic_fingerprint = scope_fingerprint(semantic_payload)
        unique.setdefault(semantic_fingerprint, semantic_payload)
    normalized_relation = relation.strip().lower()
    if normalized_relation not in {"same_scope", "comparison"}:
        raise ValueError("formula scope relation is invalid")
    if not unique:
        return None
    if len(unique) == 1:
        payload = next(iter(unique.values()))
        return {**payload, "scope_fingerprint": scope_fingerprint(payload)}
    if normalized_relation != "comparison":
        raise ValueError(
            "formula inputs span multiple financial scopes; "
            "declare scope_relation='comparison'"
        )
    ledger_ids = {
        str(scope.get("ledger_id") or "").strip() for scope in unique.values()
    }
    entity_scopes = {
        str(scope.get("entity_scope") or "").strip() for scope in unique.values()
    }
    if len(ledger_ids) != 1 or "" in ledger_ids:
        raise ValueError("formula comparison inputs must belong to one ledger")
    if len(entity_scopes) != 1 or "" in entity_scopes:
        raise ValueError("formula comparison inputs must share one ledger entity scope")
    payload = canonical_scope_payload(
        {
            "scope_kind": "formula_comparison",
            "relation": "comparison",
            "ledger_id": next(iter(ledger_ids)),
            "entity_scope": next(iter(entity_scopes)),
            "input_scopes": [unique[key] for key in sorted(unique)],
            "input_scope_fingerprints": sorted(unique),
        }
    )
    return {**payload, "scope_fingerprint": scope_fingerprint(payload)}


__all__ = [
    "canonical_scope_payload",
    "formula_scope_payload",
    "scope_fingerprint",
    "scope_payload_with_fingerprint",
]
