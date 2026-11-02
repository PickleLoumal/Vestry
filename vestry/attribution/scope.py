"""Canonical query-scope hashing shared by producers and verification."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.util import immutabledict

from vestry.attribution.contracts import QUANTITY_SEMANTIC_ROLES

_UNSCOPED_PARAMETER_ROLES = frozenset(
    {"goal_threshold", "policy_threshold", "formula_constant", "conversion_factor"}
)
_UNSCOPED_OBSERVATION_AUTHORITIES = frozenset(
    {"user_current_turn", "historical_profile"}
)


def inherited_source_scope(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Retain an owned selection across a value transformation, without hashing.

    This does not assign a new source identity. Additional operands remain
    explicit derivation edges; the primary source population is unchanged.
    """
    return {
        key: metadata[key]
        for key in (
            "scope_payload",
            "scope_fingerprint",
            "source_scope_locator",
            "is_partial",
        )
        if key in metadata
    }


def _scope_json(scope: Mapping[str, Any]) -> bytes:
    def keys(value):
        if isinstance(value, Mapping):
            return {str(k): keys(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [keys(v) for v in value]
        return value

    payload = {
        str(key): keys(value)
        for key, value in scope.items()
        if str(key) != "scope_fingerprint"
    }
    return json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_scope_payload(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact JSON object whose identity is fingerprinted."""
    return json.loads(_scope_json(scope))


class _ScopeList(list):
    """Read-only JSON array; preserve list equality and serializer behavior."""

    def _immutable(self, *_args, **_kwargs):
        raise TypeError("analysis scope is immutable")

    __setitem__ = __delitem__ = __iadd__ = __imul__ = _immutable
    append = clear = extend = insert = pop = remove = reverse = sort = _immutable

    def __deepcopy__(self, memo):
        return self


class FrozenScope(immutabledict):
    """Marker for scopes deeply frozen by ScopePool, including nested arrays."""


class ScopePool:
    """Own equal, deeply immutable scopes for one materialization batch.

    Full canonical bytes are the key, not an unverified supplied fingerprint.
    The pool ends with the batch; it cannot retain data across ledger queries.
    JSON serializers emit ordinary objects/arrays from these containers.
    """

    def __init__(self):
        self._values: dict[bytes, dict[str, Any]] = {}
        self._normalized: dict[int, tuple[FrozenScope, dict[str, Any]]] = {}

    def intern(self, scope: Mapping[str, Any]) -> dict[str, Any]:
        if isinstance(scope, FrozenScope):
            return scope
        # Wrap the value so a fingerprint *inside* a supplied scope remains
        # authenticated source data. Only canonical() strips that field.
        encoded = _scope_json({"value": scope})
        if encoded not in self._values:
            self._values[encoded] = self._freeze(json.loads(encoded)["value"])
        return self._values[encoded]

    def canonical(self, scope: Mapping[str, Any]) -> dict[str, Any]:
        if "scope_fingerprint" not in scope:
            return self.intern(scope)
        return self.intern(
            {
                key: value
                for key, value in scope.items()
                if str(key) != "scope_fingerprint"
            }
        )

    def normalize(self, scope: FrozenScope, normalizer) -> dict[str, Any]:
        """Convert a shared immutable scope once at the tool JSON boundary."""
        identity = id(scope)
        if identity not in self._normalized:
            self._normalized[identity] = (
                scope,
                self.intern(normalizer(dict(scope))),
            )
        return self._normalized[identity][1]

    @classmethod
    def _freeze(cls, value):
        if isinstance(value, dict):
            return FrozenScope({key: cls._freeze(item) for key, item in value.items()})
        if isinstance(value, list):
            return _ScopeList(cls._freeze(item) for item in value)
        return value


def scope_fingerprint(
    scope: Mapping[str, Any],
) -> str:
    """Hash the complete canonical query scope."""

    return hashlib.sha256(_scope_json(scope)).hexdigest()


def scope_payload_with_fingerprint(
    scope: Mapping[str, Any],
) -> dict[str, Any]:
    payload = canonical_scope_payload(scope)
    encoded = _scope_json(payload)
    return {
        **payload,
        "scope_fingerprint": hashlib.sha256(encoded).hexdigest(),
    }


def is_ledger_independent_formula_scope(scope: Mapping[str, Any]) -> bool:
    """Recognize authenticated provenance with no ledger observations.

    Callers must authenticate the payload against its input or source snapshot
    first. This is not permission to trust arbitrary current_run_derivation.
    """
    payload = canonical_scope_payload(scope)
    allowed = {
        "scope_kind",
        "input_scopes",
        "unscoped_authorities",
        "unscoped_parameters",
    }
    authorities = payload.get("unscoped_authorities", [])
    parameters = payload.get("unscoped_parameters", [])
    return (
        payload.get("scope_kind") == "formula_composition"
        and payload.get("input_scopes") == []
        and not set(payload) - allowed
        and isinstance(authorities, list)
        and isinstance(parameters, list)
        and bool(authorities or parameters)
        and all(
            isinstance(value, str) and value in _UNSCOPED_OBSERVATION_AUTHORITIES
            for value in authorities
        )
        and all(
            isinstance(value, str) and value in _UNSCOPED_PARAMETER_ROLES
            for value in parameters
        )
    )


def formula_scope_payload(
    scopes: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Compose authenticated source provenance; the formula graph owns topology.

    Exact source queries retain accounts, filters and dates. Only compositions
    emitted by this module are flattened, so repeated calculations cannot grow
    a duplicate dependency tree. Quantity/domain contracts own comparability.
    """
    sources: dict[bytes, dict[str, Any]] = {}
    ledger_ids: set[str] = set()
    authorities: set[str] = set()
    parameters: set[str] = set()

    def collect(payload: dict[str, Any]) -> None:
        ledger_id = str(payload.get("ledger_id") or "").strip()
        if ledger_id:
            ledger_ids.add(ledger_id)
        if payload.get("scope_kind") != "formula_composition":
            sources.setdefault(_scope_json(payload), payload)
            return
        # Compose explicit scope fields; fingerprints are cache identities.
        children = payload.get("input_scopes")
        allowed = {
            "scope_kind",
            "ledger_id",
            "input_scopes",
            "unscoped_authorities",
            "unscoped_parameters",
        }
        raw_authorities = payload.get("unscoped_authorities", [])
        raw_parameters = payload.get("unscoped_parameters", [])
        if (
            set(payload) - allowed
            or not isinstance(children, list)
            or not isinstance(raw_authorities, list)
            or not isinstance(raw_parameters, list)
            or any(
                not isinstance(value, str)
                or value not in _UNSCOPED_OBSERVATION_AUTHORITIES
                for value in raw_authorities
            )
            or any(
                not isinstance(value, str) or value not in _UNSCOPED_PARAMETER_ROLES
                for value in raw_parameters
            )
            or not (children or raw_authorities or raw_parameters)
        ):
            raise ValueError("formula composition provenance is invalid")
        authorities.update(raw_authorities)
        parameters.update(raw_parameters)
        for child in children:
            if not isinstance(child, Mapping):
                raise ValueError("formula composition input scope is invalid")
            collect(canonical_scope_payload(child))

    for scope in scopes:
        payload = canonical_scope_payload(scope)
        collect(payload)

    missing_ledger = any(
        not str(source.get("ledger_id") or "").strip() for source in sources.values()
    )
    if len(ledger_ids) > 1 or (missing_ledger and (ledger_ids or len(sources) > 1)):
        raise ValueError("formula inputs must belong to one ledger")
    if not sources and ledger_ids:
        raise ValueError("formula composition cannot invent ledger identity")
    if missing_ledger and (authorities or parameters):
        raise ValueError("scoped formula inputs require ledger identity")
    if not sources and not (authorities or parameters):
        return None
    if len(sources) == 1 and not (authorities or parameters):
        return scope_payload_with_fingerprint(next(iter(sources.values())))
    return scope_payload_with_fingerprint(
        {
            "scope_kind": "formula_composition",
            **({"ledger_id": next(iter(ledger_ids))} if ledger_ids else {}),
            # Historical compositions order distinct scopes by their digest.
            # Hash each unique scope once, not every repeated formula operand.
            "input_scopes": [
                sources[key]
                for key in sorted(
                    sources, key=lambda key: hashlib.sha256(key).hexdigest()
                )
            ],
            **({"unscoped_authorities": sorted(authorities)} if authorities else {}),
            **({"unscoped_parameters": sorted(parameters)} if parameters else {}),
        }
    )


def formula_evidence_scope_payload(
    inputs: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Compose source scopes and retain ledger-independent input provenance."""
    scopes: list[dict[str, Any]] = []
    authorities: set[str] = set()
    parameters: set[str] = set()
    untrusted_unscoped_input = False
    for item in inputs:
        role = (
            str(item.get("quantity", {}).get("semantic_role") or "observation")
            .strip()
            .lower()
        )
        if role not in QUANTITY_SEMANTIC_ROLES:
            raise ValueError("formula input semantic role is invalid")
        payload = item.get("scope_payload")
        fingerprint = str(item.get("scope_fingerprint") or "").strip()
        has_payload = isinstance(payload, Mapping)
        if has_payload:
            assert isinstance(payload, Mapping)
            scopes.append(
                {**canonical_scope_payload(payload), "scope_fingerprint": fingerprint}
            )
        elif role in _UNSCOPED_PARAMETER_ROLES:
            parameters.add(role)
        else:
            authority = str(item.get("source_authority") or "").strip().lower()
            if authority in _UNSCOPED_OBSERVATION_AUTHORITIES:
                authorities.add(authority)
            else:
                untrusted_unscoped_input = True

    if untrusted_unscoped_input:
        source_scope = formula_scope_payload(scopes)
        if source_scope is not None and not is_ledger_independent_formula_scope(
            source_scope
        ):
            raise ValueError(
                "formula inputs mix scoped and unscoped observations; "
                "unscoped formula inputs require current-user or historical-profile "
                "authority"
            )
        # Pure unscoped source arithmetic has no ledger affinity. It must never
        # manufacture trusted provenance that could admit it into a ledger later.
        return None
    if authorities or parameters:
        scopes.append(
            scope_payload_with_fingerprint(
                {
                    "scope_kind": "formula_composition",
                    "input_scopes": [],
                    **(
                        {"unscoped_authorities": sorted(authorities)}
                        if authorities
                        else {}
                    ),
                    **(
                        {"unscoped_parameters": sorted(parameters)}
                        if parameters
                        else {}
                    ),
                }
            )
        )
    return formula_scope_payload(scopes)


__all__ = [
    "canonical_scope_payload",
    "formula_evidence_scope_payload",
    "formula_scope_payload",
    "is_ledger_independent_formula_scope",
    "scope_fingerprint",
    "scope_payload_with_fingerprint",
]
