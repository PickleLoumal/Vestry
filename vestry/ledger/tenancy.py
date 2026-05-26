"""Request-scoped ledger ownership context."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_ledger_owner_user_id: ContextVar[str | None] = ContextVar(
    "vestry_ledger_owner_user_id",
    default=None,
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
