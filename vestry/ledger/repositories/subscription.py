"""Repository for versioned subscription schedules and occurrence bindings."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import exists, inspect, select

from vestry.application.services.recurring_journal import (
    build_subscription_charge_payload,
)
from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CurrentTransactionModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.subscription_recurrence import (
    ScheduleFrequency,
    SubscriptionOccurrence,
    SubscriptionPauseInterval,
    SubscriptionScheduleRevision,
    project_occurrences,
    project_schedule,
    replace_schedule_revisions,
)
from vestry.ledger.subscription_schedule_store import (
    load_subscription_schedule_state,
    load_subscription_schedule_states,
    schedule_revision_from_model,
)
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider

logger = get_logger(__name__)

SUBSCRIPTION_EDITABLE_METADATA_FIELDS = {
    "name",
    "source_url",
    "icon_source",
    "icon_key",
    "icon_url",
    "amount",
    "currency",
    "category_id",
    "account_id",
    "tags",
    "auto_post",
}


class StaleSubscriptionVersionError(ValueError):
    """The subscription changed after a proposal or edit snapshot was created."""


class InvalidSubscriptionMoneyError(ValueError):
    """Subscription money is not positive canonical ISO 4217 money."""


def normalize_subscription_money(
    amount: Decimal | float | int | str,
    currency: str,
) -> tuple[Decimal, str]:
    """Return the one canonical persisted subscription money representation."""
    try:
        normalized_currency = normalize_currency_code(currency)
        normalized_amount = validate_currency_amount_precision(
            amount if isinstance(amount, Decimal) else Decimal(str(amount)),
            normalized_currency,
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidSubscriptionMoneyError(str(exc)) from exc
    if normalized_amount <= 0:
        raise InvalidSubscriptionMoneyError(
            "Subscription amount must be greater than zero"
        )
    return normalized_amount, normalized_currency


class LedgerSubscriptionRepository(LedgerRepositoryBase):
    """Own subscription metadata, revisioned schedules, and posting identity."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    def _get_transaction_module(self) -> LedgerTransactionModule:
        return LedgerTransactionModule(
            self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(
            market_data_provider=self._market_data_provider,
            ledger_id=self._ledger_id,
            owner_user_id=self._owner_user_id,
        )

    async def list(
        self,
        *,
        as_of: date,
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(SubscriptionModel).where(
                SubscriptionModel.ledger_id == ledger_id
            )
            if active_only:
                stmt = stmt.where(
                    ~exists(
                        select(SubscriptionPauseModel.id).where(
                            SubscriptionPauseModel.subscription_id
                            == SubscriptionModel.id,
                            SubscriptionPauseModel.paused_from <= as_of,
                            (
                                SubscriptionPauseModel.resumed_on.is_(None)
                                | (SubscriptionPauseModel.resumed_on > as_of)
                            ),
                        )
                    )
                )
            rows = (
                (await session.execute(stmt.order_by(SubscriptionModel.name)))
                .scalars()
                .all()
            )
            schedules = await load_subscription_schedule_states(
                session, [row.id for row in rows]
            )
            results = [
                await self._serialize(
                    session=session, row=row, as_of=as_of, schedule=schedules[row.id]
                )
                for row in rows
            ]
            return sorted(
                results,
                key=lambda item: (
                    item.get("next_due_date") is None,
                    item.get("next_due_date") or "",
                ),
            )

    async def get_by_id(
        self,
        subscription_id: str,
        *,
        as_of: date,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            return await self._serialize(session=session, row=row, as_of=as_of)

    async def get_by_occurrence_transactions(
        self,
        transaction_ids: Sequence[str],
        *,
        as_of: date,
    ) -> dict[str, Any] | None:
        """Resolve an import retry by its exact persisted occurrence bindings."""
        requested = {self._coerce_uuid(value) for value in transaction_ids}
        requested.discard(None)
        if not requested:
            return None
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(SubscriptionOccurrenceBindingModel)
                        .join(
                            SubscriptionModel,
                            SubscriptionModel.id
                            == SubscriptionOccurrenceBindingModel.subscription_id,
                        )
                        .where(
                            SubscriptionModel.ledger_id == ledger_id,
                            SubscriptionOccurrenceBindingModel.transaction_id.in_(
                                requested
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(requested):
                return None
            subscription_ids = {row.subscription_id for row in rows}
            if len(subscription_ids) != 1:
                raise ValueError(
                    "Occurrence transactions are already bound to different "
                    "subscriptions"
                )
            subscription = await session.get(
                SubscriptionModel, next(iter(subscription_ids))
            )
            if subscription is None:
                return None
            return await self._serialize(
                session=session,
                row=subscription,
                as_of=as_of,
            )

    async def preview_update(
        self,
        subscription_id: str,
        *,
        expected_version: int,
        as_of: date,
        patch: Mapping[str, Any] | None = None,
        schedule_change: Mapping[str, Any] | None = None,
        active: bool | None = None,
    ) -> dict[str, Any]:
        """Project the complete proposed state without changing persisted rows."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                raise ValueError("Subscription not found")
            self._assert_version(row, expected_version)
            revisions, bindings, pauses = await load_subscription_schedule_state(
                session, row.id
            )
            result = dict(patch or {})
            if active is not None:
                current_pause = next(
                    (
                        item
                        for item in pauses
                        if item.paused_from <= as_of
                        and (item.resumed_on is None or item.resumed_on > as_of)
                    ),
                    None,
                )
                if active:
                    if current_pause is not None and schedule_change is None:
                        schedule_change = SubscriptionScheduleInput(
                            frequency=next(
                                item
                                for item in revisions
                                if item.effective_until is None
                            ).frequency,
                            subscription_date=as_of,
                            timezone=next(
                                item
                                for item in revisions
                                if item.effective_until is None
                            ).timezone,
                        ).model_dump(mode="json")
                    resume_on = (
                        date.fromisoformat(str(schedule_change["subscription_date"]))
                        if schedule_change
                        else as_of
                    )
                    pauses = tuple(
                        SubscriptionPauseInterval(
                            paused_from=min(item.paused_from, resume_on),
                            resumed_on=resume_on,
                        )
                        if item is current_pause
                        else item
                        for item in pauses
                    )
                elif current_pause is not None:
                    pauses = tuple(
                        SubscriptionPauseInterval(
                            paused_from=item.paused_from, resumed_on=None
                        )
                        if item is current_pause
                        else item
                        for item in pauses
                    )
                else:
                    pauses = (
                        *pauses,
                        SubscriptionPauseInterval(paused_from=as_of, resumed_on=None),
                    )
                result["active"] = not any(
                    item.paused_from <= as_of
                    and (item.resumed_on is None or as_of < item.resumed_on)
                    for item in pauses
                )
            if schedule_change is not None:
                frequency, subscription_date, timezone = self._parse_schedule(
                    schedule_change
                )
                revisions = replace_schedule_revisions(
                    revisions,
                    SubscriptionScheduleRevision(
                        revision_id="preview",
                        subscription_date=subscription_date,
                        effective_from=subscription_date,
                        effective_until=None,
                        timezone=timezone,
                        frequency=frequency,
                    ),
                )
                result["schedule"] = {
                    "subscription_date": subscription_date.isoformat(),
                    "timezone": timezone,
                    "frequency": frequency,
                }
            if active is not None or schedule_change is not None:
                projection = project_schedule(
                    subscription_id=self._uuid_str(row.id) or "",
                    revisions=revisions,
                    posted_due_dates={item.due_date for item in bindings},
                    as_of=as_of,
                    pauses=pauses,
                )
                result["next_due_date"] = (
                    projection.next_due.due_date.isoformat()
                    if projection.next_due
                    else None
                )
            return result

    async def list_occurrences(
        self,
        *,
        start: date,
        end: date,
        as_of: date,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        subscriptions = await self.list(as_of=as_of, active_only=active_only)
        rows: list[dict[str, Any]] = []
        for subscription in subscriptions:
            # The calendar shows the current subscription's billing dates,
            # including paid cycles. Posting eligibility remains project_schedule's
            # responsibility; historical transaction dates never add calendar rows.
            revision = self._revision_from_payload(
                next(
                    item
                    for item in subscription["schedule_revisions"]
                    if item["effective_until"] is None
                )
            )
            revisions = (replace(revision, effective_from=revision.subscription_date),)
            pauses = tuple(
                SubscriptionPauseInterval(
                    paused_from=date.fromisoformat(item["paused_from"]),
                    resumed_on=(
                        date.fromisoformat(item["resumed_on"])
                        if item.get("resumed_on")
                        else None
                    ),
                )
                for item in subscription["pause_intervals"]
            )
            for occurrence in project_occurrences(
                subscription_id=subscription["id"],
                revisions=revisions,
                start=start,
                end=end,
                pauses=pauses,
            ):
                rows.append(
                    {
                        "subscription_id": subscription["id"],
                        "subscription_name": subscription["name"],
                        "occurrence_key": occurrence.occurrence_key,
                        "schedule_revision_id": occurrence.schedule_revision_id,
                        "due_date": occurrence.due_date.isoformat(),
                        "amount": subscription["amount"],
                        "currency": subscription["currency"],
                        "account_id": subscription["account_id"],
                        "category_id": subscription["category_id"],
                        "tags": subscription["tags"],
                    }
                )
        return sorted(
            rows, key=lambda item: (item["due_date"], item["subscription_name"])
        )

    async def list_payment_occurrences(
        self, *, start: date, end: date, as_of: date
    ) -> list[dict[str, Any]]:
        """Read posted transactions and currently payable schedule dates.

        Calendar dates deliberately extend the current rule into the past. They
        are not payment facts: closed revisions survive only through bindings,
        and a posted amount belongs to its transaction, not today's plan price.
        """
        rows: list[dict[str, Any]] = []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            subscriptions = (
                (
                    await session.execute(
                        select(SubscriptionModel).where(
                            SubscriptionModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            posted = (
                await session.execute(
                    select(
                        SubscriptionOccurrenceBindingModel,
                        CurrentTransactionModel,
                        SubscriptionModel.name,
                    )
                    .join(
                        CurrentTransactionModel,
                        CurrentTransactionModel.id
                        == SubscriptionOccurrenceBindingModel.transaction_id,
                    )
                    .join(
                        SubscriptionModel,
                        SubscriptionModel.id
                        == SubscriptionOccurrenceBindingModel.subscription_id,
                    )
                    .where(
                        SubscriptionModel.ledger_id == ledger_id,
                        CurrentTransactionModel.ledger_id == ledger_id,
                        SubscriptionOccurrenceBindingModel.due_date >= start,
                        SubscriptionOccurrenceBindingModel.due_date <= end,
                    )
                )
            ).all()
            for binding, transaction, name in posted:
                rows.append(
                    {
                        "subscription_id": str(binding.subscription_id),
                        "subscription_name": name,
                        "due_date": binding.due_date.isoformat(),
                        "status": "posted",
                        "amount": transaction.amount,
                        "currency": transaction.currency,
                        "account_id": str(transaction.account_id),
                        "category_id": self._uuid_str(transaction.category_id),
                        "tags": normalize_tags_for_api(transaction.tags),
                        "transaction_id": str(transaction.id),
                    }
                )
            schedules = await load_subscription_schedule_states(
                session, [row.id for row in subscriptions]
            )
            for subscription in subscriptions:
                revisions, bindings, pauses = schedules[subscription.id]
                if any(
                    pause.paused_from <= as_of
                    and (pause.resumed_on is None or as_of < pause.resumed_on)
                    for pause in pauses
                ):
                    continue
                posted_dates = {binding.due_date for binding in bindings}
                for occurrence in project_occurrences(
                    subscription_id=str(subscription.id),
                    revisions=revisions,
                    start=start,
                    end=end,
                    pauses=pauses,
                ):
                    if occurrence.due_date in posted_dates:
                        continue
                    rows.append(
                        {
                            "subscription_id": str(subscription.id),
                            "subscription_name": subscription.name,
                            "due_date": occurrence.due_date.isoformat(),
                            "status": "overdue"
                            if occurrence.due_date < as_of
                            else "due",
                            "amount": subscription.amount,
                            "currency": subscription.currency,
                            "account_id": str(subscription.account_id),
                            "category_id": self._uuid_str(subscription.category_id),
                            "tags": normalize_tags_for_api(subscription.tags),
                            "transaction_id": None,
                        }
                    )
        return sorted(
            rows, key=lambda item: (item["due_date"], item["subscription_name"])
        )

    async def create(
        self,
        *,
        name: str,
        amount: Decimal,
        currency: str,
        schedule: Mapping[str, Any],
        category_id: str | None,
        account_id: str,
        as_of: date,
        tags: list[str] | None = None,
        auto_post: bool = False,
        source_url: str | None = None,
        icon_source: str | None = None,
        icon_key: str | None = None,
        icon_url: str | None = None,
        occurrence_bindings: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        normalized_amount, normalized_currency = normalize_subscription_money(
            amount,
            currency,
        )
        frequency, subscription_date, timezone = self._parse_schedule(schedule)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            category_uuid = self._coerce_uuid(category_id)
            if category_uuid is not None:
                await self._get_transaction_module().resolve_expense_category_id(
                    session=session,
                    ledger_id=ledger_id,
                    category_id=self._uuid_str(category_uuid),
                )
            account_uuid = await self._resolve_account_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                account_id=account_id,
            )
            row = SubscriptionModel(
                ledger_id=ledger_id,
                name=name,
                source_url=source_url,
                icon_source=icon_source,
                icon_key=icon_key,
                icon_url=icon_url,
                amount=normalized_amount,
                currency=normalized_currency,
                category_id=category_uuid,
                account_id=account_uuid,
                tags=normalize_transaction_tags_for_write(tags or []),
                auto_post=auto_post,
                version=1,
            )
            session.add(row)
            await session.flush()
            revision = self._new_revision_model(
                subscription_id=row.id,
                frequency=frequency,
                subscription_date=subscription_date,
                timezone=timezone,
            )
            session.add(revision)
            await session.flush()
            await self._bind_existing_occurrences(
                session=session,
                ledger_id=ledger_id,
                subscription=row,
                revision=revision,
                frequency=frequency,
                subscription_date=subscription_date,
                timezone=timezone,
                bindings=occurrence_bindings,
            )
            return await self._serialize(session=session, row=row, as_of=as_of)

    async def update(
        self,
        subscription_id: str,
        *,
        expected_version: int,
        as_of: date,
        patch: Mapping[str, Any] | None = None,
        schedule_change: Mapping[str, Any] | None = None,
        active: bool | None = None,
    ) -> dict[str, Any] | None:
        metadata_patch = dict(patch or {})
        unsupported = sorted(
            set(metadata_patch) - SUBSCRIPTION_EDITABLE_METADATA_FIELDS
        )
        if unsupported:
            raise ValueError(
                f"unsupported subscription fields: {', '.join(unsupported)}"
            )
        if not metadata_patch and schedule_change is None and active is None:
            raise ValueError(
                "subscription update requires patch, schedule_change, or active"
            )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = (
                await session.execute(
                    select(SubscriptionModel)
                    .where(
                        SubscriptionModel.id == self._coerce_uuid(subscription_id),
                        SubscriptionModel.ledger_id == ledger_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            self._assert_version(row, expected_version)
            await self._apply_metadata_patch(
                session=session,
                ledger_id=ledger_id,
                row=row,
                patch=metadata_patch,
            )
            if active is True and row.category_id is not None:
                await self._get_transaction_module().resolve_expense_category_id(
                    session=session,
                    ledger_id=ledger_id,
                    category_id=str(row.category_id),
                )
            pause = None
            if active is not None:
                pause = (
                    await session.execute(
                        select(SubscriptionPauseModel)
                        .where(
                            SubscriptionPauseModel.subscription_id == row.id,
                            SubscriptionPauseModel.paused_from <= as_of,
                            (
                                SubscriptionPauseModel.resumed_on.is_(None)
                                | (SubscriptionPauseModel.resumed_on > as_of)
                            ),
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                # Undoing a pause on its business date must not move the billing anchor.
                if (
                    active and pause is not None and schedule_change is None
                    and pause.paused_from != as_of
                ):
                    revisions, _, _ = await load_subscription_schedule_state(
                        session, row.id
                    )
                    schedule_change = SubscriptionScheduleInput(
                        frequency=next(
                            item for item in revisions if item.effective_until is None
                        ).frequency,
                        subscription_date=as_of,
                        timezone=next(
                            item for item in revisions if item.effective_until is None
                        ).timezone,
                    ).model_dump(mode="json")
            if schedule_change is not None:
                await self._replace_schedule(
                    session=session,
                    row=row,
                    schedule_change=schedule_change,
                )
            if active is not None:
                if active and pause is not None:
                    resume_on = (
                        date.fromisoformat(str(schedule_change["subscription_date"]))
                        if schedule_change
                        else as_of
                    )
                    pause.paused_from = min(pause.paused_from, resume_on)
                    pause.resumed_on = resume_on
                elif not active and pause is not None:
                    pause.resumed_on = None
                elif not active:
                    session.add(
                        SubscriptionPauseModel(
                            subscription_id=row.id,
                            paused_from=as_of,
                        )
                    )
            row.version += 1
            await session.flush()
            return await self._serialize(session=session, row=row, as_of=as_of)

    async def delete(
        self,
        subscription_id: str,
        *,
        expected_version: int,
    ) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await self._locked_subscription(session, ledger_id, subscription_id)
            if row is None:
                return False
            self._assert_version(row, expected_version)
            await session.delete(row)
            return True

    async def run_auto_post(self, *, as_of: date | None = None) -> dict[str, Any]:
        run_date = as_of or ledger_business_date()
        posted: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(SubscriptionModel)
                        .where(
                            SubscriptionModel.ledger_id == ledger_id,
                            SubscriptionModel.auto_post.is_(True),
                            ~exists(
                                select(SubscriptionPauseModel.id).where(
                                    SubscriptionPauseModel.subscription_id
                                    == SubscriptionModel.id,
                                    SubscriptionPauseModel.paused_from <= run_date,
                                    (
                                        SubscriptionPauseModel.resumed_on.is_(None)
                                        | (SubscriptionPauseModel.resumed_on > run_date)
                                    ),
                                )
                            ),
                        )
                        .order_by(SubscriptionModel.name)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            transaction_module = self._get_transaction_module()
            fx_service = self._get_fx_service()
            for row in rows:
                subscription_id = self._uuid_str(row.id) or ""
                try:
                    normalize_subscription_money(row.amount, row.currency)
                    (
                        revisions,
                        bindings,
                        pauses,
                    ) = await load_subscription_schedule_state(session, row.id)
                    posted_dates = {binding.due_date for binding in bindings}
                    projection = project_schedule(
                        subscription_id=subscription_id,
                        revisions=revisions,
                        posted_due_dates=posted_dates,
                        as_of=run_date,
                        pauses=pauses,
                    )
                except (InvalidSubscriptionMoneyError, ValueError) as exc:
                    failures.append(
                        self._auto_post_failure(
                            row=row,
                            code="contract_invalid",
                            message=str(exc),
                        )
                    )
                    logger.warning(
                        "subscription_auto_post_contract_invalid",
                        subscription_id=subscription_id,
                        error=str(exc),
                    )
                    continue
                except Exception as exc:
                    failures.append(
                        self._auto_post_failure(
                            row=row,
                            code="posting_failed",
                            message=(
                                "Posting failed and no changes were committed for "
                                "this subscription"
                            ),
                        )
                    )
                    logger.warning(
                        "subscription_auto_post_subscription_failed",
                        subscription_id=subscription_id,
                        error=str(exc),
                    )
                    continue

                account = await session.get(AccountModel, row.account_id)
                if account is None or account.ledger_id != ledger_id:
                    for occurrence in projection.outstanding:
                        failures.append(
                            self._auto_post_failure(
                                row=row,
                                occurrence=occurrence,
                                code="account_unavailable",
                                message="Subscription account is unavailable",
                            )
                        )
                    continue
                for occurrence in projection.outstanding:
                    try:
                        async with session.begin_nested():
                            item = await self._post_occurrence(
                                session=session,
                                ledger_id=ledger_id,
                                row=row,
                                account=account,
                                occurrence=occurrence,
                                transaction_module=transaction_module,
                                fx_service=fx_service,
                                as_of=run_date,
                                revisions=revisions,
                                pauses=pauses,
                                posted_dates=posted_dates,
                            )
                            from vestry.notifications.outbox import (
                                enqueue_recurring_post,
                            )

                            enqueue_recurring_post(
                                session,
                                user_id=self._owner_user_id,
                                ledger_id=ledger_id,
                                category="subscription",
                                item=item,
                            )
                        posted.append(item)
                    except Exception as exc:
                        failures.append(
                            self._auto_post_failure(
                                row=row,
                                occurrence=occurrence,
                                code="posting_failed",
                                message=(
                                    "Posting failed and no changes were committed for "
                                    "this occurrence"
                                ),
                            )
                        )
                        logger.warning(
                            "subscription_auto_post_item_failed",
                            subscription_id=subscription_id,
                            occurrence_key=occurrence.occurrence_key,
                            error=str(exc),
                        )
        status = "available" if not failures else "partial" if posted else "unavailable"
        return {
            "as_of": run_date.isoformat(),
            "status": status,
            "posted_count": len(posted),
            "posted": posted,
            "failure_count": len(failures),
            "failures": failures,
        }

    def _auto_post_failure(
        self,
        *,
        row: SubscriptionModel,
        code: str,
        message: str,
        occurrence: SubscriptionOccurrence | None = None,
    ) -> dict[str, Any]:
        return {
            "subscription_id": self._uuid_str(row.id) or "",
            "occurrence_key": (
                occurrence.occurrence_key if occurrence is not None else None
            ),
            "name": row.name,
            "code": code,
            "message": message,
        }

    async def _post_occurrence(
        self,
        *,
        session: Any,
        ledger_id: Any,
        row: SubscriptionModel,
        account: AccountModel,
        occurrence: SubscriptionOccurrence,
        transaction_module: LedgerTransactionModule,
        fx_service: LedgerFxService,
        as_of: date,
        revisions: Sequence[SubscriptionScheduleRevision],
        pauses: Sequence[SubscriptionPauseInterval],
        posted_dates: set[date],
    ) -> dict[str, Any]:
        settled_amount = None
        executed_fx_rate = None
        if row.currency.upper() != account.currency.upper():
            executed_fx_rate = await fx_service.get_rate(
                row.currency,
                account.currency,
                as_of=occurrence.due_date,
                session=session,
                ledger_id=ledger_id,
            )
            settled_amount = await fx_service.convert_amount(
                row.amount,
                row.currency,
                account.currency,
                as_of=occurrence.due_date,
                session=session,
                ledger_id=ledger_id,
            )
        payload = build_subscription_charge_payload(
            subscription_id=self._uuid_str(row.id) or "",
            occurrence_key=occurrence.occurrence_key,
            name=row.name,
            amount=row.amount,
            billing_currency=row.currency,
            settlement_account_id=self._uuid_str(account.id) or "",
            settlement_currency=account.currency,
            category_id=self._uuid_str(row.category_id),
            posted_date=occurrence.due_date,
            settled_amount=settled_amount,
            executed_fx_rate=executed_fx_rate,
            fx_rate_source="fx_rates",
            tags=normalize_tags_for_api(row.tags),
        )
        result = await transaction_module.create(
            payload, session=session, ledger_id=ledger_id
        )
        transaction_id = self._coerce_uuid(result["transaction"]["id"])
        session.add(
            SubscriptionOccurrenceBindingModel(
                subscription_id=row.id,
                schedule_revision_id=self._coerce_uuid(occurrence.schedule_revision_id),
                occurrence_key=occurrence.occurrence_key,
                due_date=occurrence.due_date,
                transaction_id=transaction_id,
            )
        )
        # Posting changes the next-due/occurrence snapshot a proposal approved.
        row.version += 1
        await session.flush()
        posted_dates.add(occurrence.due_date)
        next_projection = project_schedule(
            subscription_id=self._uuid_str(row.id) or "",
            revisions=revisions,
            posted_due_dates=posted_dates,
            as_of=as_of,
            pauses=pauses,
        )
        return {
            "subscription_id": self._uuid_str(row.id) or "",
            "transaction_id": str(transaction_id),
            "occurrence_key": occurrence.occurrence_key,
            "name": row.name,
            "amount": float(row.amount),
            "currency": row.currency,
            "posted_date": occurrence.due_date.isoformat(),
            "next_due_date": (
                next_projection.next_due.due_date.isoformat()
                if next_projection.next_due is not None
                else None
            ),
        }

    async def _serialize(
        self,
        *,
        session: Any,
        row: SubscriptionModel,
        as_of: date,
        schedule=None,
    ) -> dict[str, Any]:
        await self._refresh_server_managed_fields(session=session, row=row)
        revisions, bindings, pauses = (
            schedule
            if schedule is not None
            else await load_subscription_schedule_state(session, row.id)
        )
        posted_dates = {binding.due_date for binding in bindings}
        projection = project_schedule(
            subscription_id=self._uuid_str(row.id) or "",
            revisions=revisions,
            posted_due_dates=posted_dates,
            as_of=as_of,
            pauses=pauses,
        )
        # The accepted replacement is the current plan, including before its
        # first charge. Closed revisions only preserve historical bindings.
        current = next(
            revision for revision in revisions if revision.effective_until is None
        )
        return {
            "id": self._uuid_str(row.id) or "",
            "name": row.name,
            "source_url": row.source_url,
            "icon_source": row.icon_source,
            "icon_key": row.icon_key,
            "icon_url": row.icon_url,
            "amount": float(row.amount),
            "currency": row.currency,
            "schedule": self._revision_to_payload(current),
            "schedule_revisions": [
                self._revision_to_payload(item) for item in revisions
            ],
            "next_due_date": (
                projection.next_due.due_date.isoformat()
                if projection.next_due is not None
                else None
            ),
            "next_due_occurrence_key": (
                projection.next_due.occurrence_key
                if projection.next_due is not None
                else None
            ),
            "outstanding_occurrence_keys": [
                item.occurrence_key for item in projection.outstanding
            ],
            "posted_occurrence_keys": sorted(
                binding.occurrence_key for binding in bindings
            ),
            "occurrence_bindings": [
                {
                    "occurrence_key": item.occurrence_key,
                    "transaction_id": self._uuid_str(item.transaction_id),
                }
                for item in bindings
            ],
            "pause_intervals": [
                {
                    "paused_from": item.paused_from.isoformat(),
                    "resumed_on": item.resumed_on.isoformat()
                    if item.resumed_on
                    else None,
                }
                for item in pauses
            ],
            "as_of": as_of.isoformat(),
            "version": row.version,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
            "category_id": self._uuid_str(row.category_id),
            "account_id": self._uuid_str(row.account_id),
            "tags": normalize_tags_for_api(row.tags),
            "auto_post": row.auto_post,
            "active": not any(
                item.paused_from <= as_of
                and (item.resumed_on is None or as_of < item.resumed_on)
                for item in pauses
            ),
        }

    @staticmethod
    async def _refresh_server_managed_fields(
        *,
        session: Any,
        row: SubscriptionModel,
    ) -> None:
        """Resolve async ORM expirations before synchronous serialization."""
        expired = inspect(row).expired_attributes.intersection({"updated_at"})
        if expired:
            await session.refresh(row, attribute_names=sorted(expired))

    async def _replace_schedule(
        self,
        *,
        session: Any,
        row: SubscriptionModel,
        schedule_change: Mapping[str, Any],
    ) -> None:
        frequency, subscription_date, timezone = self._parse_schedule(schedule_change)
        revision_rows = (
            await session.scalars(
                select(SubscriptionScheduleRevisionModel)
                .where(SubscriptionScheduleRevisionModel.subscription_id == row.id)
                .with_for_update()
            )
        ).all()
        replacement = self._new_revision_model(
            subscription_id=row.id,
            frequency=frequency,
            subscription_date=subscription_date,
            timezone=timezone,
        )
        projected = replace_schedule_revisions(
            [schedule_revision_from_model(item) for item in revision_rows],
            SubscriptionScheduleRevision(
                revision_id="replacement",
                subscription_date=subscription_date,
                effective_from=subscription_date,
                effective_until=None,
                timezone=timezone,
                frequency=frequency,
            ),
        )
        for stored, changed in zip(revision_rows, projected[:-1], strict=True):
            stored.effective_until = changed.effective_until
        await session.flush()
        session.add(replacement)

    async def _apply_metadata_patch(
        self,
        *,
        session: Any,
        ledger_id: Any,
        row: SubscriptionModel,
        patch: Mapping[str, Any],
    ) -> None:
        if "amount" in patch or "currency" in patch:
            amount, currency = normalize_subscription_money(
                patch.get("amount", row.amount),
                patch.get("currency", row.currency),
            )
            row.amount = amount
            row.currency = currency

        for key, value in patch.items():
            if key in {"name", "icon_source", "icon_key", "icon_url"}:
                setattr(row, key, str(value).strip() if value is not None else None)
            elif key == "source_url":
                row.source_url = str(value).strip() if value else None
            elif key in {"amount", "currency"}:
                continue
            elif key == "category_id":
                category_uuid = self._coerce_uuid(value)
                if category_uuid is not None:
                    await self._get_transaction_module().resolve_expense_category_id(
                        session=session,
                        ledger_id=ledger_id,
                        category_id=self._uuid_str(category_uuid),
                    )
                row.category_id = category_uuid
            elif key == "account_id":
                row.account_id = await self._resolve_account_id_for_ledger(
                    session=session,
                    ledger_id=ledger_id,
                    account_id=str(value),
                )
            elif key == "tags":
                row.tags = normalize_transaction_tags_for_write(list(value or []))
            elif key == "auto_post":
                row.auto_post = bool(value)

    async def _bind_existing_occurrences(
        self,
        *,
        session: Any,
        ledger_id: Any,
        subscription: SubscriptionModel,
        revision: SubscriptionScheduleRevisionModel,
        frequency: ScheduleFrequency,
        subscription_date: date,
        timezone: str,
        bindings: Sequence[Mapping[str, Any]],
    ) -> None:
        if not bindings:
            return
        normalized: list[tuple[date, Any]] = []
        seen_due_dates: set[date] = set()
        seen_transaction_ids: set[Any] = set()
        for item in bindings:
            raw_due_date = item.get("due_date")
            due_date = (
                raw_due_date
                if isinstance(raw_due_date, date)
                else date.fromisoformat(str(raw_due_date))
            )
            transaction_id = self._coerce_uuid(item.get("transaction_id"))
            if transaction_id is None:
                raise ValueError("occurrence binding requires transaction_id")
            if due_date in seen_due_dates or transaction_id in seen_transaction_ids:
                raise ValueError("occurrence bindings must be one-to-one")
            seen_due_dates.add(due_date)
            seen_transaction_ids.add(transaction_id)
            normalized.append((due_date, transaction_id))

        revision_id = self._uuid_str(revision.id) or ""
        subscription_id = self._uuid_str(subscription.id) or ""
        schedule_revision = SubscriptionScheduleRevision(
            revision_id=revision_id,
            subscription_date=subscription_date,
            effective_from=subscription_date,
            effective_until=None,
            timezone=timezone,
            frequency=frequency,
        )
        projected = {
            occurrence.due_date: occurrence
            for occurrence in project_occurrences(
                subscription_id=subscription_id,
                revisions=(schedule_revision,),
                start=subscription_date,
                end=max(due_date for due_date, _ in normalized),
            )
        }
        for due_date, transaction_id in normalized:
            occurrence = projected.get(due_date)
            if occurrence is None:
                raise ValueError(
                    f"{due_date.isoformat()} is not an occurrence of the schedule"
                )
            transaction = await session.get(CurrentTransactionModel, transaction_id)
            if transaction is None or transaction.ledger_id != ledger_id:
                raise ValueError("occurrence transaction was not found in the ledger")
            session.add(
                SubscriptionOccurrenceBindingModel(
                    subscription_id=subscription.id,
                    schedule_revision_id=revision.id,
                    occurrence_key=occurrence.occurrence_key,
                    due_date=occurrence.due_date,
                    transaction_id=transaction.id,
                )
            )
        await session.flush()

    async def _locked_subscription(
        self,
        session: Any,
        ledger_id: Any,
        subscription_id: str,
    ) -> SubscriptionModel | None:
        return (
            await session.execute(
                select(SubscriptionModel)
                .where(
                    SubscriptionModel.id == self._coerce_uuid(subscription_id),
                    SubscriptionModel.ledger_id == ledger_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

    @staticmethod
    def _assert_version(row: SubscriptionModel, expected_version: int) -> None:
        if row.version != expected_version:
            raise StaleSubscriptionVersionError(
                "subscription version changed "
                f"(expected {expected_version}, got {row.version})"
            )

    async def _resolve_account_id_for_ledger(
        self,
        *,
        session: Any,
        ledger_id: Any,
        account_id: str,
    ) -> Any:
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            raise ValueError("account_id is required")
        account = await session.get(AccountModel, account_uuid)
        if account is None or account.ledger_id != ledger_id:
            raise ValueError("Account not found in ledger")
        return account_uuid

    @staticmethod
    def _parse_schedule(
        payload: Mapping[str, Any],
    ) -> tuple[ScheduleFrequency, date, str]:
        schedule = SubscriptionScheduleInput.model_validate(payload)
        return schedule.frequency, schedule.subscription_date, schedule.timezone

    @staticmethod
    def _new_revision_model(
        *,
        subscription_id: Any,
        frequency: ScheduleFrequency,
        subscription_date: date,
        timezone: str,
    ) -> SubscriptionScheduleRevisionModel:
        return SubscriptionScheduleRevisionModel(
            subscription_id=subscription_id,
            frequency=frequency,
            subscription_date=subscription_date,
            effective_from=subscription_date,
            effective_until=None,
            timezone=timezone,
        )

    @staticmethod
    def _revision_to_payload(revision: SubscriptionScheduleRevision) -> dict[str, Any]:
        return {
            "revision_id": revision.revision_id,
            "effective_from": revision.effective_from.isoformat(),
            "effective_until": (
                revision.effective_until.isoformat()
                if revision.effective_until is not None
                else None
            ),
            "timezone": revision.timezone,
            "frequency": revision.frequency,
            "subscription_date": revision.subscription_date.isoformat(),
        }

    @staticmethod
    def _revision_from_payload(
        payload: Mapping[str, Any],
    ) -> SubscriptionScheduleRevision:
        return SubscriptionScheduleRevision(
            revision_id=str(payload["revision_id"]),
            effective_from=date.fromisoformat(str(payload["effective_from"])),
            effective_until=(
                date.fromisoformat(str(payload["effective_until"]))
                if payload.get("effective_until")
                else None
            ),
            timezone=str(payload["timezone"]),
            frequency=payload["frequency"],
            subscription_date=date.fromisoformat(str(payload["subscription_date"])),
        )
