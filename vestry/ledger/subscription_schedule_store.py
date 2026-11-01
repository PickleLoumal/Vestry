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
)


def schedule_revision_from_model(
    row: SubscriptionScheduleRevisionModel,
) -> SubscriptionScheduleRevision:
    return SubscriptionScheduleRevision(
        revision_id=str(row.id),
        effective_from=row.effective_from,
        effective_until=row.effective_until,
        timezone=row.timezone,
        frequency=row.frequency,
        subscription_date=row.subscription_date,
    )


async def load_subscription_schedule_records(
    session: Any, subscription_ids: list[Any]
) -> dict[Any, tuple[list, list, list]]:
    """Read each calendar collection once, as records owned by the caller."""
    states = {identifier: ([], [], []) for identifier in subscription_ids}
    if not states:
        return states
    for index, model in enumerate(
        (
            SubscriptionScheduleRevisionModel,
            SubscriptionOccurrenceBindingModel,
            SubscriptionPauseModel,
        )
    ):
        statement = select(model.__table__).where(
            model.subscription_id.in_(subscription_ids)
        )
        if model is SubscriptionScheduleRevisionModel:
            statement = statement.order_by(
                model.effective_from, model.effective_until.asc().nulls_last()
            )
        elif model is SubscriptionPauseModel:
            statement = statement.order_by(model.paused_from)
        for row in (await session.execute(statement)).mappings():
            states[row["subscription_id"]][index].append(model(**row))
    return states


def subscription_schedule_state(records):
    revisions, bindings, pauses = records
    return (
        tuple(schedule_revision_from_model(row) for row in revisions),
        tuple(bindings),
        tuple(
            SubscriptionPauseInterval(
                paused_from=row.paused_from, resumed_on=row.resumed_on
            )
            for row in pauses
        ),
    )


async def load_subscription_schedule_states(
    session: Any,
    subscription_ids: list[Any],
) -> dict[
    Any,
    tuple[
        tuple[SubscriptionScheduleRevision, ...],
        tuple[SubscriptionOccurrenceBindingModel, ...],
        tuple[SubscriptionPauseInterval, ...],
    ],
]:
    """Load the selected contracts' collections in three set queries."""
    return {
        identifier: subscription_schedule_state(records)
        for identifier, records in (
            await load_subscription_schedule_records(session, subscription_ids)
        ).items()
    }
