"""Commit-ordered Ledger revision reads for Financial Missions.

Missions do not copy the Ledger. They read live data through the ordinary
Ledger tools and record the mutation-frontier revision they were computed
against, so a later write makes dependent nodes stale without duplicating a
single row.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from vestry.ledger.db import session_scope
from vestry.ledger.models import LedgerModel, LedgerMutationFrontierModel
from vestry.ledger.tenancy import get_ledger_owner_user_id


class LedgerRevisionError(RuntimeError):
    """Base failure for Ledger revision reads."""


class LedgerRevisionNotFoundError(LedgerRevisionError, LookupError):
    """The Ledger does not exist for the active owner."""


class LedgerRevisionOwnerError(LedgerRevisionError):
    """No owner scope is active for the read."""


class LedgerRevisionFrontierError(LedgerRevisionError):
    """The Ledger exists but carries no mutation frontier."""


def _coerce_uuid(value: uuid.UUID | str, *, field: str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid UUID") from exc


def _active_owner_user_id() -> str:
    owner_user_id = str(get_ledger_owner_user_id() or "").strip()
    if not owner_user_id:
        raise LedgerRevisionOwnerError(
            "Ledger revision reads require an active Ledger owner scope"
        )
    return owner_user_id


class LedgerRevisionService:
    """Read the owner-scoped mutation frontier revision of one Ledger."""

    async def current(self, *, ledger_id: uuid.UUID | str) -> int:
        target = _coerce_uuid(ledger_id, field="ledger_id")
        owner_user_id = _active_owner_user_id()
        async with session_scope() as session:
            ledger = await session.scalar(
                select(LedgerModel.id).where(
                    LedgerModel.id == target,
                    LedgerModel.owner_user_id == owner_user_id,
                )
            )
            if ledger is None:
                raise LedgerRevisionNotFoundError("Ledger not found")
            revision = await session.scalar(
                select(LedgerMutationFrontierModel.revision).where(
                    LedgerMutationFrontierModel.ledger_id == target
                )
            )
        if revision is None:
            raise LedgerRevisionFrontierError(
                "Ledger mutation frontier is missing; apply the frontier migration"
            )
        return int(revision)


__all__ = [
    "LedgerRevisionError",
    "LedgerRevisionFrontierError",
    "LedgerRevisionNotFoundError",
    "LedgerRevisionOwnerError",
    "LedgerRevisionService",
]
