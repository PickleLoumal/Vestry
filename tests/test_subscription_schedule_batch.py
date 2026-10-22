"""Bulk reads preserve complete, independently ordered recurrence histories."""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.ledger.subscription_schedule_store import (
    load_subscription_schedule_state,
    load_subscription_schedule_states,
)


@pytest.mark.asyncio
async def test_batch_keeps_subscriptions_separate_and_preserves_empty_and_string_ids():
    one, two, empty = uuid4(), uuid4(), uuid4()
    revisions = [
        SimpleNamespace(
            subscription_id=one,
            id=uuid4(),
            effective_from=date(2026, 1, 1),
            effective_until=date(2026, 5, 1),
            timezone="Asia/Hong_Kong",
            frequency="monthly",
            subscription_date=date(2026, 1, 1),
        ),
        SimpleNamespace(
            subscription_id=two,
            id=uuid4(),
            effective_from=date(2026, 2, 2),
            effective_until=None,
            timezone="Asia/Hong_Kong",
            frequency="yearly",
            subscription_date=date(2026, 2, 2),
        ),
        SimpleNamespace(
            subscription_id=one,
            id=uuid4(),
            effective_from=date(2026, 5, 1),
            effective_until=None,
            timezone="Asia/Hong_Kong",
            frequency="weekly",
            subscription_date=date(2026, 5, 1),
        ),
    ]
    bindings = [SimpleNamespace(subscription_id=two, due_date=date(2026, 2, 2))]
    pauses = [
        SimpleNamespace(
            subscription_id=one,
            paused_from=date(2026, 3, 1),
            resumed_on=date(2026, 4, 1),
        ),
        SimpleNamespace(
            subscription_id=two, paused_from=date(2026, 4, 1), resumed_on=None
        ),
    ]
    data = {
        "subscription_schedule_revisions": revisions,
        "subscription_occurrence_bindings": bindings,
        "subscription_pauses": pauses,
    }

    class Session:
        calls = 0

        async def execute(self, statement):
            self.calls += 1
            ids = {str(i) for i in next(iter(statement.compile().params.values()))}
            rows = [
                row
                for row in data[statement.get_final_froms()[0].name]
                if str(row.subscription_id) in ids
            ]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    session = Session()
    assert await load_subscription_schedule_states(session, ()) == {}
    assert session.calls == 0
    batch = await load_subscription_schedule_states(session, (one, str(two), empty))
    assert session.calls == 3
    assert [r.frequency for r in batch[one][0]] == ["monthly", "weekly"]
    assert batch[str(two)][1] == tuple(bindings)
    assert batch[one][1] == ()
    assert batch[one][2][0].resumed_on == date(2026, 4, 1)
    assert batch[str(two)][2][0].resumed_on is None
    assert batch[empty] == ((), (), ())
    assert await load_subscription_schedule_state(session, str(two)) == batch[str(two)]
