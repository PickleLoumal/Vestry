"""Request-scoped ledger ownership context."""

from __future__ import annotations

from contextvars import ContextVar

_ledger_owner_user_id: ContextVar[str | None] = ContextVar(
    "vestry_ledger_owner_user_id",
    default=None,
)


def set_ledger_owner_user_id(user_id: str | None) -> None:
    _ledger_owner_user_id.set(user_id)


def get_ledger_owner_user_id() -> str | None:
    return _ledger_owner_user_id.get()
