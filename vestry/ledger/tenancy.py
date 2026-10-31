"""Request-scoped ledger ownership context."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

_ledger_owner_user_id: ContextVar[str | None] = ContextVar(
    "vestry_ledger_owner_user_id",
    default=None,
)


@dataclass(frozen=True, slots=True)
class ResolvedLedger:
    """Persisted identity and reporting unit for one coordinated read."""

    owner_user_id: str | None
    ledger_id: UUID
    reporting_currency: str


_resolved_ledger: ContextVar[ResolvedLedger | None] = ContextVar(
    "resolved_ledger", default=None
)


@contextmanager
def resolved_ledger_scope(ledger: ResolvedLedger):
    token = _resolved_ledger.set(ledger)
    try:
        yield
    finally:
        _resolved_ledger.reset(token)


def get_resolved_ledger(owner_user_id: str | None) -> ResolvedLedger | None:
    ledger = _resolved_ledger.get()
    return (
        ledger if ledger is not None and ledger.owner_user_id == owner_user_id else None
    )


def set_ledger_owner_user_id(user_id: str | None) -> None:
    _ledger_owner_user_id.set(user_id)


@contextmanager
def ledger_owner_scope(user_id: str | None) -> Iterator[None]:
    token = _ledger_owner_user_id.set(user_id)
    try:
        yield
    finally:
        _ledger_owner_user_id.reset(token)


def get_ledger_owner_user_id() -> str | None:
    return _ledger_owner_user_id.get()
