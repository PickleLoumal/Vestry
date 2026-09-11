"""Canonical query-scope hashing shared by producers and verification."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from vestry.attribution.contracts import QUANTITY_SEMANTIC_ROLES

_LEGACY_SCOPE_FINGERPRINT_LENGTH = 24
_SHA256_HEX_LENGTH = hashlib.sha256().digest_size * 2
_QUERY_IDENTITY_FIELDS = frozenset({"tool_name", "arguments"})
_SCOPE_NEUTRAL_FORMULA_ROLES = frozenset(
    {"goal_threshold", "policy_threshold", "formula_constant", "conversion_factor"}
)
_UNSCOPED_COMPARISON_AUTHORITIES = frozenset(
    {"user_current_turn", "historical_profile"}
)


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


def formula_evidence_scope_payload(
    inputs: Sequence[Mapping[str, Any]],
    *,
    relation: str,
) -> dict[str, Any] | None:
    """Derive formula scope while preserving source-bound parameter semantics.

    Observations determine the output's financial analysis scope. Goal and policy
    thresholds, typed constants and source-bound conversion factors are parameters:
    they do not import
    their own analysis window into the result. A scoped neutral parameter still
    has to belong to the same ledger as the observations it is applied to.
    """

    bearing_scopes: list[dict[str, Any]] = []
    bearing_has_scoped = False
    bearing_has_unscoped = False
    unscoped_authorities: set[str] = set()
    untrusted_unscoped_input = False
    neutral_ledger_ids: set[str] = set()

    for item in inputs:
        role = str(item.get("semantic_role") or "observation").strip().lower()
        if role not in QUANTITY_SEMANTIC_ROLES:
            raise ValueError("formula input semantic role is invalid")
        payload = item.get("scope_payload")
        fingerprint = str(item.get("scope_fingerprint") or "").strip()
        has_payload = isinstance(payload, Mapping)
        has_fingerprint = bool(fingerprint)
        if has_payload != has_fingerprint:
            raise ValueError("formula input scope fingerprint is invalid")

        scoped_payload: dict[str, Any] | None = None
        if has_payload:
            assert isinstance(payload, Mapping)
            scoped_payload = {
                **canonical_scope_payload(payload),
                "scope_fingerprint": fingerprint,
            }
            # Validate even scope-neutral parameters; neutral is not permission
            # to carry an unauthenticated or malformed scope.
            formula_scope_payload([scoped_payload], relation="same_scope")

        if role in _SCOPE_NEUTRAL_FORMULA_ROLES:
            if scoped_payload is not None:
                ledger_id = str(scoped_payload.get("ledger_id") or "").strip()
                if ledger_id:
                    neutral_ledger_ids.add(ledger_id)
            continue

        if scoped_payload is None:
            bearing_has_unscoped = True
            authority = str(item.get("source_authority") or "").strip().lower()
            if authority in _UNSCOPED_COMPARISON_AUTHORITIES:
                unscoped_authorities.add(authority)
            else:
                untrusted_unscoped_input = True
        else:
            bearing_has_scoped = True
            bearing_scopes.append(scoped_payload)

    # A source-bound user/profile fact has no competing query window to
    # acknowledge. Its authority and the resulting comparison graph are
    # deterministic; another model-authored flag adds no proof. Distinct
    # scoped windows still require comparison in formula_scope_payload.
    if (
        bearing_has_scoped
        and bearing_has_unscoped
        and (untrusted_unscoped_input or not unscoped_authorities)
    ):
        raise ValueError(
            "formula inputs mix scoped and unscoped observations; "
            "unscoped comparison inputs require current-user or historical-profile "
            "authority"
        )

    derived_scope = formula_scope_payload(bearing_scopes, relation=relation)
    derived_ledger_id = (
        str(derived_scope.get("ledger_id") or "").strip()
        if derived_scope is not None
        else ""
    )
    if neutral_ledger_ids and bearing_has_unscoped:
        raise ValueError(
            "formula scope-neutral inputs cannot verify the observation ledger"
        )
    if len(neutral_ledger_ids) > 1 or (
        derived_ledger_id
        and neutral_ledger_ids
        and neutral_ledger_ids != {derived_ledger_id}
    ):
        raise ValueError(
            "formula scope-neutral inputs must belong to the observation ledger"
        )
    if bearing_has_scoped and bearing_has_unscoped:
        assert derived_scope is not None
        ledger_id = str(derived_scope.get("ledger_id") or "").strip()
        entity_scope = str(derived_scope.get("entity_scope") or "").strip()
        if not ledger_id or not entity_scope:
            raise ValueError(
                "scoped comparison inputs require ledger and entity identity"
            )
        scoped_inputs = [
            canonical_scope_payload(scope) for scope in bearing_scopes
        ]
        payload = canonical_scope_payload(
            {
                "scope_kind": "formula_comparison",
                "relation": "comparison",
                "ledger_id": ledger_id,
                "entity_scope": entity_scope,
                "input_scopes": scoped_inputs,
                "unscoped_authorities": sorted(unscoped_authorities),
            }
        )
        return {**payload, "scope_fingerprint": scope_fingerprint(payload)}
    return derived_scope


__all__ = [
    "canonical_scope_payload",
    "formula_evidence_scope_payload",
    "formula_scope_payload",
    "scope_fingerprint",
    "scope_payload_with_fingerprint",
]
