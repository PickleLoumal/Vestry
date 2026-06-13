"""Repository for public landing-page access requests (waitlist leads).

Global, non-owner-scoped store. Submission is idempotent on the normalized
(lower-cased, trimmed) email via an ``ON CONFLICT DO NOTHING`` upsert so a
repeated address resolves to the original row instead of raising.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from vestry.ledger.db import session_scope
from vestry.ledger.models import LandingAccessRequestModel


def normalize_email(email: str) -> str:
    """Canonical form used for idempotency (lower-cased, trimmed)."""
    return email.strip().lower()


@dataclass(frozen=True)
class AccessRequestRecord:
    id: str
    email: str
    source: str
    user_agent: str | None
    referrer: str | None
    created_at: datetime


@dataclass(frozen=True)
class AccessRequestResult:
    record: AccessRequestRecord
    created: bool


class LandingAccessRequestRepository:
    """Persistent store for marketing-site "Request access" leads."""

    @staticmethod
    def _to_record(row: LandingAccessRequestModel) -> AccessRequestRecord:
        return AccessRequestRecord(
            id=str(row.id),
            email=row.email,
            source=row.source,
            user_agent=row.user_agent,
            referrer=row.referrer,
            created_at=row.created_at,
        )

    async def create(
        self,
        *,
        email: str,
        source: str = "landing",
        user_agent: str | None = None,
        referrer: str | None = None,
    ) -> AccessRequestResult:
        """Insert a lead, or no-op when the normalized email already exists.

        Returns the resolved row plus whether this call actually created it.
        """
        normalized = normalize_email(email)
        async with session_scope() as session:
            insert_stmt = (
                pg_insert(LandingAccessRequestModel)
                .values(
                    email=email.strip(),
                    email_normalized=normalized,
                    source=source,
                    user_agent=user_agent,
                    referrer=referrer,
                )
                .on_conflict_do_nothing(
                    index_elements=[LandingAccessRequestModel.email_normalized]
                )
                .returning(LandingAccessRequestModel.id)
            )
            inserted_id = (await session.execute(insert_stmt)).scalar_one_or_none()
            created = inserted_id is not None

            row = await session.scalar(
                select(LandingAccessRequestModel).where(
                    LandingAccessRequestModel.email_normalized == normalized
                )
            )
            if row is None:  # pragma: no cover - defensive; row always exists post-upsert
                raise RuntimeError("access request row vanished after upsert")
            return AccessRequestResult(record=self._to_record(row), created=created)

    async def list_recent(
        self, *, limit: int = 200, offset: int = 0
    ) -> tuple[list[AccessRequestRecord], int]:
        """Return newest-first leads plus the total count (for admin retrieval)."""
        async with session_scope() as session:
            total = await session.scalar(
                select(func.count()).select_from(LandingAccessRequestModel)
            )
            rows = (
                await session.scalars(
                    select(LandingAccessRequestModel)
                    .order_by(LandingAccessRequestModel.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
            return [self._to_record(row) for row in rows], int(total or 0)
