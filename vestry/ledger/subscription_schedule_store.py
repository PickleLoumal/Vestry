"""Persistence adapter for subscription schedule revisions and occurrence state."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from vestry.ledger.models import (
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.subscription_recurrence import (
    SubscriptionPauseInterval,
    SubscriptionScheduleRevision,
    SubscriptionScheduleRule,
)


def schedule_revision_from_model(
    row: SubscriptionScheduleRevisionModel,
) -> SubscriptionScheduleRevision:
    return SubscriptionScheduleRevision(
        revision_id=str(row.id),
        effective_from=row.effective_from,
        effective_until=row.effective_until,
        timezone=row.timezone,
        rule=SubscriptionScheduleRule(
            frequency=row.frequency,  # type: ignore[arg-type]
            weekday=row.weekday,
            day_mode=row.day_mode,  # type: ignore[arg-type]
            day_of_month=row.day_of_month,
            month_of_year=row.month_of_year,
            quarter_phase_month=row.quarter_phase_month,
        ),
    )


async def load_subscription_schedule_state(
    session: Any,
    subscription_id: Any,
) -> tuple[
    tuple[SubscriptionScheduleRevision, ...],
    tuple[SubscriptionOccurrenceBindingModel, ...],
    tuple[SubscriptionPauseInterval, ...],
]:
    revision_rows = (
        (
            await session.execute(
                select(SubscriptionScheduleRevisionModel)
                .where(
                    SubscriptionScheduleRevisionModel.subscription_id == subscription_id
                )
                .order_by(SubscriptionScheduleRevisionModel.effective_from)
            )
        )
        .scalars()
        .all()
    )
    binding_rows = (
        (
            await session.execute(
                select(SubscriptionOccurrenceBindingModel).where(
                    SubscriptionOccurrenceBindingModel.subscription_id
                    == subscription_id
                )
            )
        )
        .scalars()
        .all()
    )
    pause_rows = (
        (
            await session.execute(
                select(SubscriptionPauseModel)
                .where(SubscriptionPauseModel.subscription_id == subscription_id)
                .order_by(SubscriptionPauseModel.paused_from)
            )
        )
        .scalars()
        .all()
    )
    return (
        tuple(schedule_revision_from_model(item) for item in revision_rows),
        tuple(binding_rows),
        tuple(
            SubscriptionPauseInterval(
                paused_from=item.paused_from,
                resumed_on=item.resumed_on,
            )
            for item in pause_rows
        ),
    )
