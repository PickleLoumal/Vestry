"""Persistence adapter for subscription schedule revisions and occurrence state."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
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


async def load_subscription_schedule_state(
    session: Any,
    subscription_id: Any,
) -> tuple[
    tuple[SubscriptionScheduleRevision, ...],
    tuple[SubscriptionOccurrenceBindingModel, ...],
    tuple[SubscriptionPauseInterval, ...],
]:
    return (await load_subscription_schedule_states(session, (subscription_id,)))[
        subscription_id
    ]


async def load_subscription_schedule_states(
    session: Any, subscription_ids: Collection[Any]
) -> dict[
    Any,
    tuple[
        tuple[SubscriptionScheduleRevision, ...],
        tuple[SubscriptionOccurrenceBindingModel, ...],
        tuple[SubscriptionPauseInterval, ...],
    ],
]:
    """Read complete schedules for already owner-scoped subscriptions in bulk.

    Preserve per-subscription ordering and every binding. Results belong only
    to this read; no cross-request or process cache is introduced.
    """
    if not subscription_ids:
        return {}
    revision_rows = (
        (
            await session.execute(
                select(SubscriptionScheduleRevisionModel)
                .where(
                    SubscriptionScheduleRevisionModel.subscription_id.in_(
                        subscription_ids
                    )
                )
                .order_by(
                    SubscriptionScheduleRevisionModel.effective_from,
                    SubscriptionScheduleRevisionModel.effective_until.asc().nulls_last(),
                )
            )
        )
        .scalars()
        .all()
    )
    binding_rows = (
        (
            await session.execute(
                select(SubscriptionOccurrenceBindingModel).where(
                    SubscriptionOccurrenceBindingModel.subscription_id.in_(
                        subscription_ids
                    )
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
                .where(SubscriptionPauseModel.subscription_id.in_(subscription_ids))
                .order_by(SubscriptionPauseModel.paused_from)
            )
        )
        .scalars()
        .all()
    )
    revisions = defaultdict(list)
    bindings = defaultdict(list)
    pauses = defaultdict(list)
    for item in revision_rows:
        revisions[str(item.subscription_id)].append(schedule_revision_from_model(item))
    for item in binding_rows:
        bindings[str(item.subscription_id)].append(item)
    for item in pause_rows:
        pauses[str(item.subscription_id)].append(
            SubscriptionPauseInterval(
                paused_from=item.paused_from, resumed_on=item.resumed_on
            )
        )
    return {
        identity: (
            tuple(revisions[str(identity)]),
            tuple(bindings[str(identity)]),
            tuple(pauses[str(identity)]),
        )
        for identity in subscription_ids
    }
