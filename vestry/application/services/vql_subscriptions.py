"""Subscription calendar relations composed before any source rows are read."""

from pydantic_core import to_jsonable_python

from vestry.data_contract import columns_for_model
from vestry.ledger.business_date import get_actor_timezone
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.presentation.schemas.subscriptions import (
    SubscriptionOccurrenceBindingResponse,
    SubscriptionPauseIntervalResponse,
    SubscriptionScheduleRevisionResponse,
)
from vestry.vql.catalog import Relation
from vestry.vql.native_plan import NativeSource
from vestry.vql.parameters import Subscriptions


def subscription_calendar_relations(provider):
    def reader(method, key):
        async def execute(args):
            repository = LedgerSubscriptionRepository(market_data_provider=provider)
            ledger_id = await repository.resolved_ledger_id()
            scope = {
                "ledger_id": str(ledger_id),
                "entity_scope": f"ledger:{ledger_id}",
                "as_of": args.as_of.isoformat(),
                "timezone": get_actor_timezone(),
                "active_only": args.active_only,
            }
            statement = getattr(repository, method)(ledger_id, **args.model_dump())
            return NativeSource(
                statement,
                ("subscription_id", key),
                lambda records: {
                    "items": to_jsonable_python(records),
                    "query_scope": scope,
                },
                unique_keys=(("subscription_id", key),),
            )

        return execute

    return [
        Relation(
            domain="subscription",
            view=view,
            producer="subscription." + view,
            parameters=Subscriptions,
            execution="relation",
            temporal_basis="recorded_schedule_validity_and_pause_intervals",
            execute=reader(method, key),
            extractors=(),
            rows="items",
            keys=("subscription_id", key),
            columns={
                "subscription_id": {"type": "string"},
                **columns_for_model(model),
                **({"pause_id": {"type": "string"}} if view == "pauses" else {}),
            },
            default_columns=tuple(defaults.split()),
            meaning=meaning,
        )
        for view, method, key, model, defaults, meaning in (
            (
                "schedule",
                "schedule_relation",
                "revision_id",
                SubscriptionScheduleRevisionResponse,
                "subscription_id revision_id frequency subscription_date "
                "effective_from effective_until timezone",
                "Versioned recurrence rules, keyed by contract and revision; "
                "effective bounds describe rule validity, not a payment date.",
            ),
            (
                "pauses",
                "pause_relation",
                "pause_id",
                SubscriptionPauseIntervalResponse,
                "subscription_id paused_from resumed_on",
                "Recorded contract pause intervals. A null resumed_on is an open "
                "interval. Identity is the stored pause_id, including zero-day pauses.",
            ),
            (
                "bindings",
                "binding_relation",
                "occurrence_key",
                SubscriptionOccurrenceBindingResponse,
                "subscription_id occurrence_key transaction_id",
                "Persisted bindings of subscription occurrences to posted "
                "transactions; join transaction_id to transaction.transaction_id "
                "for actual cash flows.",
            ),
        )
    ]
