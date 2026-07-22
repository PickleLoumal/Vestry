"""Resolve Dream ownership exclusively from authenticated runtime scopes."""

from __future__ import annotations

from collections.abc import Callable

from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.runtime_context import get_runtime_user_id


class DreamIdentityError(RuntimeError):
    """Raised when Dream and ledger runtime ownership cannot be proven equal."""


def resolve_runtime_dream_identity(
    *,
    runtime_user_resolver: Callable[[], str | None] = get_runtime_user_id,
    ledger_owner_resolver: Callable[[], str | None] = get_ledger_owner_user_id,
) -> str:
    """Return the authenticated owner; model-supplied identifiers are forbidden."""

    runtime_user_id = _normalize(runtime_user_resolver())
    if runtime_user_id is None:
        raise DreamIdentityError("Dream tools require an authenticated runtime owner")

    ledger_owner_id = _normalize(ledger_owner_resolver())
    if ledger_owner_id is not None and ledger_owner_id != runtime_user_id:
        raise DreamIdentityError("Dream and ledger runtime owners do not match")
    return runtime_user_id


def _normalize(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


__all__ = ["DreamIdentityError", "resolve_runtime_dream_identity"]
