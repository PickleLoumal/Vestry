"""Repository for revisioned, factor-driven financial Goals."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import String, cast, func, inspect, select
from sqlalchemy.dialects.postgresql import insert

from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.attribution.scope import scope_fingerprint
from vestry.domain.fx import MissingFxRatesError
from vestry.domain.goals import (
    GoalCommandStateConflictError,
    GoalIdempotencyConflictError,
    allowed_goal_lifecycle_targets,
    canonical_goal_factor_window,
    factor_rule_identity,
    validate_factor_rule,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    currency_quantum,
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CurrentTransactionModel,
    FxExecutionContextModel,
    GoalAssessmentSnapshotModel,
    GoalCommandReceiptModel,
    GoalDefinitionRevisionModel,
    GoalFactorRuleModel,
    GoalFundingBindingEventModel,
    GoalFundingBindingModel,
    GoalFundingOccurrenceBindingModel,
    GoalFundingRuleModel,
    GoalFundingSourceModel,
    GoalLifecycleEventModel,
    GoalModel,
    LedgerModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.market.tools import MarketDataProvider

_PRIORITY_ORDER = {
    "urgent": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
    "none": 4,
}


class LedgerGoalRepository(LedgerRepositoryBase):
    """Persistent Goal repository."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    @staticmethod
    def _to_date_or_none(value: Any) -> date | None:
        if value is None or value == "":
            return None
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))

    @staticmethod
    def _validate_db_decimal(
        value: Any,
        *,
        precision: int,
        scale: int,
        label: str,
    ) -> Decimal:
        parsed = Decimal(str(value))
        if not parsed.is_finite():
            raise ValueError(f"{label} must be finite")
        _, digits, exponent = parsed.as_tuple()
        fractional_digits = max(-exponent, 0)
        integer_digits = max(len(digits) + exponent, 0)
        if fractional_digits > scale or integer_digits > precision - scale:
            raise ValueError(f"{label} exceeds Numeric({precision}, {scale}) precision")
        return parsed

    async def _begin_command(
        self,
        *,
        session,
        ledger_id,
        idempotency_key: str,
        command_kind: str,
        command_payload: dict[str, Any],
    ) -> tuple[GoalCommandReceiptModel, dict[str, Any] | None]:
        key = str(idempotency_key).strip()
        if len(key) < 8 or len(key) > 255:
            raise ValueError("Goal command idempotency_key must be 8-255 characters")
        fingerprint = scope_fingerprint(
            {
                "command_kind": command_kind,
                "payload": to_jsonable_python(command_payload),
            }
        )
        receipt_id = uuid.uuid4()
        inserted_id = await session.scalar(
            insert(GoalCommandReceiptModel)
            .values(
                id=receipt_id,
                ledger_id=ledger_id,
                idempotency_key=key,
                command_kind=command_kind,
                payload_fingerprint=fingerprint,
            )
            .on_conflict_do_nothing(
                index_elements=(
                    GoalCommandReceiptModel.ledger_id,
                    GoalCommandReceiptModel.idempotency_key,
                )
            )
            .returning(GoalCommandReceiptModel.id)
        )
        if inserted_id is not None:
            receipt = await session.get(GoalCommandReceiptModel, inserted_id)
            if receipt is None:
                raise RuntimeError("Goal command receipt was not reserved")
            return receipt, None

        receipt = await session.scalar(
            select(GoalCommandReceiptModel)
            .where(
                GoalCommandReceiptModel.ledger_id == ledger_id,
                GoalCommandReceiptModel.idempotency_key == key,
            )
            .with_for_update()
        )
        if receipt is None:
            raise RuntimeError("Goal command receipt conflict was not readable")
        if (
            receipt.command_kind != command_kind
            or receipt.payload_fingerprint != fingerprint
        ):
            raise GoalIdempotencyConflictError(
                "Goal idempotency_key was already used for a different command"
            )
        if receipt.result_json is None or receipt.completed_at is None:
            raise RuntimeError("Committed Goal command receipt is incomplete")
        replay = dict(receipt.result_json)
        replay["_command_receipt"] = self._command_receipt_dict(
            receipt,
            replayed=True,
        )
        return receipt, replay

    @staticmethod
    def _command_receipt_dict(
        receipt: GoalCommandReceiptModel,
        *,
        replayed: bool,
    ) -> dict[str, Any]:
        if receipt.completed_at is None:
            raise RuntimeError("Goal command receipt is not complete")
        return {
            "idempotency_key": receipt.idempotency_key,
            "command_kind": receipt.command_kind,
            "payload_fingerprint": receipt.payload_fingerprint,
            "replayed": replayed,
            "completed_at": receipt.completed_at,
        }

    async def _complete_command(
        self,
        *,
        session,
        receipt: GoalCommandReceiptModel,
        goal_id,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        completed_at = datetime.now(UTC)
        receipt.goal_id = goal_id
        receipt.result_json = to_jsonable_python(result)
        receipt.completed_at = completed_at
        await session.flush()
        response = dict(result)
        response["_command_receipt"] = self._command_receipt_dict(
            receipt,
            replayed=False,
        )
        return response

    @staticmethod
    def _factor_to_dict(row: GoalFactorRuleModel) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "identity_key": row.identity_key,
            "metric_key": row.metric_key,
            "enabled": row.enabled,
            "label": row.label,
            "unit": row.unit,
            "scope": dict(row.scope_json or {}),
            "window": dict(row.window_json or {}),
            "presentation_role": row.presentation_role,
            "health_effect": row.health_effect,
            "direction": row.direction,
            "healthy_boundary": Decimal(row.healthy_boundary),
            "critical_boundary": Decimal(row.critical_boundary),
            "position": row.position,
        }

    @classmethod
    def _to_dict(
        cls,
        row: GoalModel,
        revision: GoalDefinitionRevisionModel,
        factors: list[GoalFactorRuleModel],
        *,
        funding_plan: dict[str, Any] | None = None,
        funding: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "ledger_id": str(row.ledger_id),
            "lifecycle_state": row.lifecycle_state,
            "allowed_lifecycle_targets": list(
                allowed_goal_lifecycle_targets(
                    row.lifecycle_state,
                    has_funding=funding is not None,
                )
            ),
            "definition": {
                "id": str(revision.id),
                "revision_number": revision.revision_number,
                "title": revision.title,
                "purpose": revision.purpose,
                "priority": revision.priority,
                "effective_from": revision.effective_from,
                "factors": [cls._factor_to_dict(factor) for factor in factors],
                "funding_plan": funding_plan,
                "metadata": dict(revision.metadata_json or {}),
                "recorded_at": revision.recorded_at,
            },
            "assessment": None,
            "funding": funding,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    async def _project_goals_batch(
        self,
        session,
        ledger_id,
        goals: list[GoalModel],
    ) -> list[dict[str, Any]]:
        if not goals:
            return []
        for goal in goals:
            expired = inspect(goal).expired_attributes
            timestamp_fields = expired.intersection({"created_at", "updated_at"})
            if timestamp_fields:
                await session.refresh(
                    goal,
                    attribute_names=sorted(timestamp_fields),
                )
        revision_ids = [
            goal.current_definition_revision_id
            for goal in goals
            if goal.current_definition_revision_id is not None
        ]
        if len(revision_ids) != len(goals):
            raise RuntimeError("Every Goal requires a current definition revision")
        revisions = (
            (
                await session.execute(
                    select(GoalDefinitionRevisionModel).where(
                        GoalDefinitionRevisionModel.id.in_(revision_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        revision_by_id = {revision.id: revision for revision in revisions}
        factors = (
            (
                await session.execute(
                    select(GoalFactorRuleModel)
                    .where(GoalFactorRuleModel.definition_revision_id.in_(revision_ids))
                    .order_by(
                        GoalFactorRuleModel.definition_revision_id,
                        GoalFactorRuleModel.position,
                    )
                )
            )
            .scalars()
            .all()
        )
        factors_by_revision: dict[Any, list[GoalFactorRuleModel]] = {}
        for factor in factors:
            factors_by_revision.setdefault(
                factor.definition_revision_id,
                [],
            ).append(factor)
        funding_rules = (
            (
                await session.execute(
                    select(GoalFundingRuleModel).where(
                        GoalFundingRuleModel.definition_revision_id.in_(revision_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        funding_rule_by_revision = {
            rule.definition_revision_id: rule for rule in funding_rules
        }
        funding_by_goal = await self._funding_by_goal_id(
            session,
            ledger_id,
            goals,
        )
        projected: list[dict[str, Any]] = []
        for goal in goals:
            revision = revision_by_id.get(goal.current_definition_revision_id)
            if revision is None or revision.goal_id != goal.id:
                raise RuntimeError(f"Goal {goal.id} current definition is invalid")
            funding_rule = funding_rule_by_revision.get(revision.id)
            projected.append(
                self._to_dict(
                    goal,
                    revision,
                    factors_by_revision.get(revision.id, []),
                    funding_plan=self._funding_plan_to_dict(funding_rule),
                    funding=funding_by_goal.get(str(goal.id)),
                )
            )
        return projected

    def _validate_fx_fee_pair(
        self,
        payload: dict[str, Any],
    ) -> tuple[Decimal, str | None]:
        """Return a canonical optional FX fee without accepting half a money value."""

        amount_is_set = payload.get("fx_fee_amount") is not None
        raw_currency = payload.get("fx_fee_currency")
        currency_is_set = raw_currency is not None
        if amount_is_set != currency_is_set:
            raise ValueError(
                "fx_fee_amount and fx_fee_currency must be provided together"
            )
        if not amount_is_set:
            return Decimal("0"), None

        amount = self._to_decimal(payload.get("fx_fee_amount"))
        if amount < 0:
            raise ValueError("FX fee cannot be negative")
        currency = normalize_currency_code(str(raw_currency))
        return amount, currency

    def _normalize_transfer_fee(
        self,
        payload: dict[str, Any],
        *,
        debit_currency: str,
        currency_error: str,
    ) -> Decimal:
        amount, currency = self._validate_fx_fee_pair(payload)
        if currency is None:
            return Decimal("0")
        normalized_debit_currency = str(debit_currency).upper()
        if currency != normalized_debit_currency:
            raise ValueError(currency_error)
        amount = validate_currency_amount_precision(amount, normalized_debit_currency)
        payload["fx_fee_amount"] = amount
        payload["fx_fee_currency"] = currency
        return amount

    async def _with_transfer_settlement(
        self,
        *,
        session,
        ledger_id,
        payload: dict[str, Any],
        source_account: AccountModel,
        destination_account: AccountModel,
        allow_system_quote: bool = False,
    ) -> dict[str, Any]:
        """Validate a Goal transfer settlement, quoting only archive return legs.

        Contribution, release, and initial-contribution writes must carry the
        settlement frozen by their preview or proposal. Archive return legs are
        the one exception: they may request a system quote at archive time.
        """

        next_payload = dict(payload)
        source_currency = str(source_account.currency).upper()
        destination_currency = str(destination_account.currency).upper()
        next_payload["currency"] = source_currency
        if source_currency == destination_currency:
            return next_payload

        amount = self._to_decimal(next_payload.get("amount"))
        if amount <= 0:
            raise ValueError("Transfer amount must be positive")
        explicit_rate = next_payload.get("executed_fx_rate")
        explicit_settlement = next_payload.get("settled_amount")
        if explicit_settlement is None:
            if not allow_system_quote:
                raise ValueError(
                    "Cross-currency Goal transfer requires explicit settled_amount"
                )
            rate = (
                self._to_decimal(explicit_rate)
                if explicit_rate is not None
                else await LedgerFxService(
                    market_data_provider=self._market_data_provider,
                    owner_user_id=self._owner_user_id,
                ).get_rate(
                    source_currency,
                    destination_currency,
                    as_of=self._to_date(next_payload.get("date")),
                    session=session,
                    ledger_id=ledger_id,
                )
            )
            if rate <= 0:
                raise ValueError("FX rate must be positive")
            next_payload["settled_amount"] = quantize_currency_amount(
                amount * rate,
                destination_currency,
            )
            next_payload["executed_fx_rate"] = rate
            next_payload["fx_rate_source"] = (
                "user_override" if explicit_rate is not None else "fx_rates"
            )
        else:
            settled_amount = validate_currency_amount_precision(
                self._to_decimal(explicit_settlement),
                destination_currency,
            )
            if settled_amount <= 0:
                raise ValueError("settled_amount must be positive")
            next_payload["settled_amount"] = settled_amount
            if explicit_rate is not None and self._to_decimal(explicit_rate) <= 0:
                raise ValueError("FX rate must be positive")
            next_payload.setdefault("fx_rate_source", "actual_received_amount")
        next_payload["settled_currency"] = destination_currency
        return next_payload

    async def _replay_goal_transfer_if_exists(
        self,
        *,
        session,
        ledger_id,
        idempotency_key: str,
        goal: GoalModel,
        source_account_id: str,
        destination_account_id: str,
        amount: Decimal,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Replay a posted Goal transfer before date or FX values are regenerated."""

        key = str(idempotency_key or "").strip()
        if not key:
            return None
        response = await LedgerTransactionModule(
            ledger_id=str(ledger_id),
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        ).get_by_idempotency_key(
            key,
            session=session,
            ledger_id=ledger_id,
        )
        if response is None:
            return None
        transaction = dict(response.get("transaction") or {})

        identity_matches = (
            str(transaction.get("source_type") or "") == "goal"
            and str(transaction.get("source_id") or "") == str(goal.id)
            and str(transaction.get("account_id")) == source_account_id
            and str(transaction.get("counter_account_id")) == destination_account_id
            and self._to_decimal(transaction.get("amount")) == amount
        )
        if not identity_matches:
            raise ValueError(
                "idempotency_key was already used for a different Goal transfer"
            )

        requested_settlement = payload.get("settled_amount")
        requested_rate = payload.get("executed_fx_rate")
        requested_fee, requested_fee_currency = self._validate_fx_fee_pair(payload)
        posted_fee_is_set = transaction.get("fx_fee_amount") is not None
        requested_fee_is_set = payload.get("fx_fee_amount") is not None
        if requested_fee_is_set != posted_fee_is_set:
            raise ValueError("idempotency_key was already used with a different FX fee")
        if requested_settlement is not None and self._to_decimal(
            transaction.get("settled_amount")
        ) != self._to_decimal(requested_settlement):
            raise ValueError(
                "idempotency_key was already used with a different settled amount"
            )
        if (
            requested_fee_is_set
            and self._to_decimal(transaction.get("fx_fee_amount")) != requested_fee
        ):
            raise ValueError("idempotency_key was already used with a different FX fee")
        if (
            requested_rate is not None
            and requested_settlement is None
            and self._to_decimal(transaction.get("executed_fx_rate"))
            != self._to_decimal(requested_rate)
        ):
            raise ValueError(
                "idempotency_key was already used with a different FX rate"
            )
        posted_fee_currency = str(transaction.get("fx_fee_currency") or "").upper()
        if (
            requested_fee_currency is not None
            and requested_fee_currency != posted_fee_currency
        ):
            raise ValueError(
                "idempotency_key was already used with a different FX fee currency"
            )
        response["idempotent_replay"] = True
        return response

    @staticmethod
    def definition_ids(
        ledger_id, *, as_of, known_at=None, goal_ids=None, lifecycle_states=None
    ):
        """Applicable immutable definitions over independent valid/recorded times.

        Revisions are ordered by their domain revision number, including
        multiple corrections with the same effective date or DB timestamp.
        """
        revision = GoalDefinitionRevisionModel
        statement = select(revision.id).where(
            revision.ledger_id == ledger_id, revision.effective_from <= as_of
        )
        if known_at is not None:
            statement = statement.where(revision.recorded_at <= known_at)
        if goal_ids is not None:
            statement = statement.where(
                revision.goal_id.in_(uuid.UUID(str(i)) for i in goal_ids)
            )
        if lifecycle_states is not None:
            statement = statement.join(
                GoalModel,
                (GoalModel.id == revision.goal_id)
                & (GoalModel.ledger_id == revision.ledger_id),
            ).where(GoalModel.lifecycle_state.in_(lifecycle_states))
        return statement.distinct(revision.goal_id).order_by(
            revision.goal_id,
            revision.effective_from.desc(),
            revision.revision_number.desc(),
        )

    def rule_relation(
        self, ledger_id, *, as_of, known_at=None, goal_ids=None, lifecycle_states=None
    ):
        """Applicable immutable rules, without funding or financial assessment reads."""
        goal, revision, rule = (
            GoalModel,
            GoalDefinitionRevisionModel,
            GoalFactorRuleModel,
        )
        statement = (
            select(
                cast(goal.id, String).label("goal_id"),
                goal.lifecycle_state,
                revision.title.label("goal_title"),
                cast(revision.id, String).label("definition_revision_id"),
                revision.effective_from,
                cast(rule.id, String).label("id"),
                rule.identity_key,
                rule.metric_key,
                rule.enabled,
                rule.label,
                rule.unit,
                rule.scope_json["type"].as_string().label("scope.type"),
                rule.window_json["kind"].as_string().label("window.kind"),
                rule.window_json["months"].as_integer().label("window.months"),
                rule.presentation_role,
                rule.health_effect,
                rule.direction,
                rule.healthy_boundary,
                rule.critical_boundary,
                rule.position,
            )
            .select_from(goal)
            .join(
                revision,
                revision.id.in_(
                    self.definition_ids(
                        ledger_id,
                        as_of=as_of,
                        known_at=known_at,
                        goal_ids=goal_ids,
                        lifecycle_states=lifecycle_states,
                    )
                )
                & (revision.goal_id == goal.id)
                & (revision.ledger_id == goal.ledger_id),
            )
            .join(
                rule,
                (rule.definition_revision_id == revision.id)
                & (rule.ledger_id == revision.ledger_id),
            )
            .where(goal.ledger_id == ledger_id)
        )
        return statement

    async def list(
        self,
        *,
        goal_ids: tuple[str, ...] | None = None,
        lifecycle_states: tuple[str, ...] | None = None,
        selection=None,
    ) -> list[dict[str, Any]]:
        if lifecycle_states is not None:
            unknown = sorted(
                set(lifecycle_states) - {"draft", "active", "paused", "archived"}
            )
            if unknown:
                raise ValueError(f"Unknown Goal lifecycle states: {', '.join(unknown)}")
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(GoalModel).where(GoalModel.ledger_id == ledger_id)
            if goal_ids is not None:
                stmt = stmt.where(
                    GoalModel.id.in_(self._coerce_uuid(value) for value in goal_ids)
                )
            if lifecycle_states is not None:
                stmt = stmt.where(GoalModel.lifecycle_state.in_(lifecycle_states))
            if selection is not None:
                stmt = selection.apply(stmt, GoalModel)
            rows = (await session.execute(stmt)).scalars().all()
            projected = await self._project_goals_batch(
                session,
                ledger_id,
                list(rows),
            )
            return sorted(
                projected,
                key=lambda item: (
                    _PRIORITY_ORDER.get(str(item["definition"]["priority"]), 99),
                    str(item["definition"]["title"]).lower(),
                ),
            )

    async def get_by_id(self, goal_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return await self._project_goal(session, ledger_id, row)

    async def funding_history(self, goal_id: str) -> dict[str, Any] | None:
        """Return the immutable, Goal-owned funding movement ledger."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal_uuid = self._coerce_uuid(goal_id)
            goal = await session.get(GoalModel, goal_uuid)
            if goal is None or goal.ledger_id != ledger_id:
                return None
            rows = (
                (
                    await session.execute(
                        select(GoalFundingOccurrenceBindingModel)
                        .where(
                            GoalFundingOccurrenceBindingModel.ledger_id == ledger_id,
                            GoalFundingOccurrenceBindingModel.goal_id == goal_uuid,
                        )
                        .order_by(
                            GoalFundingOccurrenceBindingModel.created_at,
                            GoalFundingOccurrenceBindingModel.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            transactions = (
                (
                    await session.execute(
                        select(CurrentTransactionModel).where(
                            CurrentTransactionModel.ledger_id == ledger_id,
                            CurrentTransactionModel.id.in_(
                                [row.transaction_id for row in rows]
                            ),
                        )
                    )
                )
                .scalars()
                .all()
                if rows
                else []
            )
            transaction_by_id = {row.id: row for row in transactions}
            account_ids = {
                account_id
                for transaction in transactions
                for account_id in (
                    transaction.account_id,
                    transaction.counter_account_id,
                )
                if account_id is not None
            }
            accounts = (
                (
                    await session.execute(
                        select(AccountModel).where(
                            AccountModel.ledger_id == ledger_id,
                            AccountModel.id.in_(account_ids),
                        )
                    )
                )
                .scalars()
                .all()
                if account_ids
                else []
            )
            account_by_id = {row.id: row for row in accounts}
            journal_entry_ids = [row.journal_entry_id for row in transactions]
            fx_rows = (
                (
                    await session.execute(
                        select(FxExecutionContextModel).where(
                            FxExecutionContextModel.ledger_id == ledger_id,
                            FxExecutionContextModel.journal_entry_id.in_(
                                journal_entry_ids
                            ),
                        )
                    )
                )
                .scalars()
                .all()
                if journal_entry_ids
                else []
            )
            fx_by_journal_id = {row.journal_entry_id: row for row in fx_rows}
            movements: list[dict[str, Any]] = []
            unavailable_occurrence_ids: list[str] = []
            for occurrence in rows:
                transaction = transaction_by_id.get(occurrence.transaction_id)
                if transaction is None or transaction.counter_account_id is None:
                    unavailable_occurrence_ids.append(str(occurrence.id))
                    continue
                source = account_by_id.get(transaction.account_id)
                destination = account_by_id.get(transaction.counter_account_id)
                if source is None or destination is None:
                    unavailable_occurrence_ids.append(str(occurrence.id))
                    continue
                fx_context = fx_by_journal_id.get(transaction.journal_entry_id)
                movements.append(
                    {
                        "occurrence_key": occurrence.occurrence_key,
                        "movement_kind": occurrence.movement_kind,
                        "binding_revision": occurrence.binding_revision,
                        "transaction_id": str(transaction.id),
                        "date": transaction.date,
                        "amount": Decimal(transaction.amount),
                        "currency": transaction.currency,
                        "settled_amount": (
                            Decimal(fx_context.settled_amount)
                            if fx_context is not None
                            else Decimal(transaction.amount)
                        ),
                        "settled_currency": (
                            fx_context.settled_currency
                            if fx_context is not None
                            else transaction.currency
                        ),
                        "source_account_id": str(source.id),
                        "source_account_name": source.name,
                        "destination_account_id": str(destination.id),
                        "destination_account_name": destination.name,
                    }
                )
            movements.sort(
                key=lambda movement: (
                    movement["date"],
                    movement["occurrence_key"],
                )
            )
            as_of = ledger_business_date()
            captured_at = datetime.now(UTC)
            evaluator_version = "goal-funding-history@1"
            scope_payload = {
                "scope_kind": "goal_funding_history",
                "ledger_id": str(ledger_id),
                "goal_id": str(goal_uuid),
                "as_of": as_of.isoformat(),
                "evaluator_version": evaluator_version,
            }
            source_record_key = f"goal-funding-history:{goal_uuid}"
            source_revision = scope_fingerprint(
                {
                    "source_record_key": source_record_key,
                    "movements": [
                        {
                            **movement,
                            "date": movement["date"].isoformat(),
                            "amount": format(movement["amount"], "f"),
                            "settled_amount": format(
                                movement["settled_amount"],
                                "f",
                            ),
                        }
                        for movement in movements
                    ],
                    "unavailable_occurrence_ids": unavailable_occurrence_ids,
                }
            )
            return {
                "goal_id": str(goal_uuid),
                "movements": movements,
                "availability": (
                    "partial" if unavailable_occurrence_ids else "available"
                ),
                "as_of": as_of,
                "captured_at": captured_at,
                "source_record_key": source_record_key,
                "source_revision": source_revision,
                "scope_payload": scope_payload,
                "scope_fingerprint": scope_fingerprint(scope_payload),
                "evaluator_version": evaluator_version,
            }

    async def active_funding_binding_owner(
        self,
        account_id: str,
    ) -> str | None:
        """Return the tenant-scoped Goal owning one actively bound account."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            owner = await session.scalar(
                select(GoalFundingBindingModel.goal_id).where(
                    GoalFundingBindingModel.ledger_id == ledger_id,
                    GoalFundingBindingModel.funding_account_id
                    == self._coerce_uuid(account_id),
                    GoalFundingBindingModel.active_binding.is_(True),
                )
            )
            return str(owner) if owner is not None else None

    async def list_definition_revisions(
        self,
        goal_id: str,
    ) -> list[dict[str, Any]] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal_uuid = self._coerce_uuid(goal_id)
            goal = await session.get(GoalModel, goal_uuid)
            if goal is None or goal.ledger_id != ledger_id:
                return None
            revisions = (
                (
                    await session.execute(
                        select(GoalDefinitionRevisionModel)
                        .where(GoalDefinitionRevisionModel.goal_id == goal_uuid)
                        .order_by(
                            GoalDefinitionRevisionModel.effective_from,
                            GoalDefinitionRevisionModel.revision_number,
                        )
                    )
                )
                .scalars()
                .all()
            )
            result: list[dict[str, Any]] = []
            for revision in revisions:
                factors = (
                    (
                        await session.execute(
                            select(GoalFactorRuleModel)
                            .where(
                                GoalFactorRuleModel.definition_revision_id
                                == revision.id
                            )
                            .order_by(GoalFactorRuleModel.position)
                        )
                    )
                    .scalars()
                    .all()
                )
                funding_rule = await session.get(GoalFundingRuleModel, revision.id)
                result.append(
                    {
                        "id": str(revision.id),
                        "revision_number": revision.revision_number,
                        "title": revision.title,
                        "purpose": revision.purpose,
                        "priority": revision.priority,
                        "effective_from": revision.effective_from,
                        "factors": [self._factor_to_dict(row) for row in factors],
                        "funding_plan": self._funding_plan_to_dict(funding_rule),
                        "metadata": dict(revision.metadata_json or {}),
                        "recorded_at": revision.recorded_at,
                    }
                )
            return result

    async def load_health_series_batch(
        self,
        *,
        goal_ids: tuple[str, ...],
        period_ends: tuple[date, ...],
        evaluator_version: str,
    ) -> dict[str, Any]:
        """Load every Goal-series relational input and snapshot in one session."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise RuntimeError("Goal series ledger is unavailable")
            goal_uuids = [self._coerce_uuid(goal_id) for goal_id in goal_ids]
            goal_rows = (
                (
                    await session.execute(
                        select(GoalModel).where(
                            GoalModel.ledger_id == ledger_id,
                            GoalModel.id.in_(goal_uuids),
                        )
                    )
                )
                .scalars()
                .all()
            )
            goal_by_id = {str(goal.id): goal for goal in goal_rows}
            missing = [goal_id for goal_id in goal_ids if goal_id not in goal_by_id]
            if missing:
                raise KeyError(missing[0])

            revision_rows = (
                (
                    await session.execute(
                        select(GoalDefinitionRevisionModel)
                        .where(GoalDefinitionRevisionModel.goal_id.in_(goal_uuids))
                        .order_by(
                            GoalDefinitionRevisionModel.goal_id,
                            GoalDefinitionRevisionModel.effective_from,
                            GoalDefinitionRevisionModel.revision_number,
                        )
                    )
                )
                .scalars()
                .all()
            )
            revision_ids = [revision.id for revision in revision_rows]
            factor_rows = (
                (
                    await session.execute(
                        select(GoalFactorRuleModel)
                        .where(
                            GoalFactorRuleModel.definition_revision_id.in_(revision_ids)
                        )
                        .order_by(
                            GoalFactorRuleModel.definition_revision_id,
                            GoalFactorRuleModel.position,
                        )
                    )
                )
                .scalars()
                .all()
                if revision_ids
                else []
            )
            factors_by_revision: dict[Any, list[GoalFactorRuleModel]] = {}
            for factor in factor_rows:
                factors_by_revision.setdefault(
                    factor.definition_revision_id,
                    [],
                ).append(factor)
            funding_rule_rows = (
                (
                    await session.execute(
                        select(GoalFundingRuleModel).where(
                            GoalFundingRuleModel.definition_revision_id.in_(
                                revision_ids
                            )
                        )
                    )
                )
                .scalars()
                .all()
                if revision_ids
                else []
            )
            funding_rule_by_revision = {
                rule.definition_revision_id: rule for rule in funding_rule_rows
            }

            revisions_by_goal: dict[str, list[dict[str, Any]]] = {
                goal_id: [] for goal_id in goal_ids
            }
            revision_by_id = {revision.id: revision for revision in revision_rows}
            for revision in revision_rows:
                funding_rule = funding_rule_by_revision.get(revision.id)
                revisions_by_goal[str(revision.goal_id)].append(
                    {
                        "id": str(revision.id),
                        "revision_number": revision.revision_number,
                        "title": revision.title,
                        "purpose": revision.purpose,
                        "priority": revision.priority,
                        "effective_from": revision.effective_from,
                        "factors": [
                            self._factor_to_dict(factor)
                            for factor in factors_by_revision.get(revision.id, [])
                        ],
                        "funding_plan": self._funding_plan_to_dict(funding_rule),
                        "metadata": dict(revision.metadata_json or {}),
                        "recorded_at": revision.recorded_at,
                    }
                )
            for goal_id, revisions in revisions_by_goal.items():
                if not revisions:
                    raise RuntimeError(f"Goal {goal_id} has no definition revisions")

            goals: list[dict[str, Any]] = []
            for goal_id in goal_ids:
                goal = goal_by_id[goal_id]
                revision = revision_by_id.get(goal.current_definition_revision_id)
                if revision is None:
                    raise RuntimeError(f"Goal {goal_id} current definition is invalid")
                funding_rule = funding_rule_by_revision.get(revision.id)
                goals.append(
                    self._to_dict(
                        goal,
                        revision,
                        factors_by_revision.get(revision.id, []),
                        funding_plan=self._funding_plan_to_dict(funding_rule),
                        funding=None,
                    )
                )

            snapshot_rows = (
                (
                    await session.execute(
                        select(GoalAssessmentSnapshotModel).where(
                            GoalAssessmentSnapshotModel.ledger_id == ledger_id,
                            GoalAssessmentSnapshotModel.goal_id.in_(goal_uuids),
                            GoalAssessmentSnapshotModel.period_end.in_(period_ends),
                            GoalAssessmentSnapshotModel.evaluator_version
                            == evaluator_version,
                        )
                    )
                )
                .scalars()
                .all()
                if period_ends
                else []
            )
            return {
                "ledger": {
                    "id": str(ledger_id),
                    "reporting_currency": ledger.reporting_currency,
                },
                "goals": goals,
                "revisions_by_goal": revisions_by_goal,
                "snapshots": [
                    {
                        "goal_id": str(snapshot.goal_id),
                        "point": self._assessment_snapshot_to_dict(snapshot),
                    }
                    for snapshot in snapshot_rows
                ],
            }

    @staticmethod
    def _assessment_snapshot_to_dict(
        row: GoalAssessmentSnapshotModel,
    ) -> dict[str, Any]:
        assessment = dict(row.assessment_json or {})
        assessment.update(
            {
                "snapshot_id": str(row.id),
                "origin": "closed_period_snapshot",
                "period_start": row.period_start,
                "period_end": row.period_end,
                "definition_revision_id": str(row.definition_revision_id),
                "evaluator_version": row.evaluator_version,
                "availability": row.availability,
                "scope_payload": dict(row.scope_payload_json or {}),
                "scope_fingerprint": row.scope_fingerprint,
                "source_revision": row.source_revision,
                "captured_at": row.captured_at,
                "period_state": "closed",
            }
        )
        return assessment

    async def save_assessment_snapshots_batch(
        self,
        items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Insert missing immutable snapshots and read them back in one query."""

        if not items:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            values: list[dict[str, Any]] = []
            for item in items:
                point = dict(item["point"])
                source_identity = {
                    str(factor["factor_rule_id"]): {
                        "source_record_key": factor["observation"]["source_record_key"],
                        "source_revision": factor["observation"]["source_revision"],
                        "source_locator": factor["observation"]["source_locator"],
                    }
                    for factor in point.get("factors") or []
                }
                values.append(
                    {
                        "id": uuid.uuid4(),
                        "goal_id": self._coerce_uuid(item["goal_id"]),
                        "ledger_id": ledger_id,
                        "definition_revision_id": self._coerce_uuid(
                            item["definition_revision_id"]
                        ),
                        "period_start": point["period_start"],
                        "period_end": point["period_end"],
                        "evaluator_version": point["evaluator_version"],
                        "scope_payload": to_jsonable_python(point["scope_payload"]),
                        "scope_fingerprint": point["scope_fingerprint"],
                        "source_revision": point["source_revision"],
                        "source_identity": source_identity,
                        "availability": point["availability"],
                        "assessment": to_jsonable_python(point),
                        "captured_at": point["captured_at"],
                    }
                )
            statement = (
                insert(GoalAssessmentSnapshotModel)
                .values(values)
                .on_conflict_do_nothing(
                    index_elements=(
                        GoalAssessmentSnapshotModel.goal_id,
                        GoalAssessmentSnapshotModel.definition_revision_id,
                        GoalAssessmentSnapshotModel.period_end,
                        GoalAssessmentSnapshotModel.evaluator_version,
                        GoalAssessmentSnapshotModel.scope_fingerprint,
                        GoalAssessmentSnapshotModel.source_revision,
                    ),
                )
            )
            await session.execute(statement)
            goal_ids = {value["goal_id"] for value in values}
            period_ends = {value["period_end"] for value in values}
            evaluator_versions = {value["evaluator_version"] for value in values}
            rows = (
                (
                    await session.execute(
                        select(GoalAssessmentSnapshotModel).where(
                            GoalAssessmentSnapshotModel.ledger_id == ledger_id,
                            GoalAssessmentSnapshotModel.goal_id.in_(goal_ids),
                            GoalAssessmentSnapshotModel.period_end.in_(period_ends),
                            GoalAssessmentSnapshotModel.evaluator_version.in_(
                                evaluator_versions
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            expected = {
                (
                    value["goal_id"],
                    value["definition_revision_id"],
                    value["period_end"],
                    value["evaluator_version"],
                    value["scope_fingerprint"],
                    value["source_revision"],
                )
                for value in values
            }
            persisted = [
                row
                for row in rows
                if (
                    row.goal_id,
                    row.definition_revision_id,
                    row.period_end,
                    row.evaluator_version,
                    row.scope_fingerprint,
                    row.source_revision,
                )
                in expected
            ]
            if len(persisted) != len(expected):
                raise RuntimeError("Goal assessment snapshot batch was not persisted")
            return [
                {
                    "goal_id": str(row.goal_id),
                    "point": self._assessment_snapshot_to_dict(row),
                }
                for row in persisted
            ]

    async def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        unexpected = set(payload) - {"idempotency_key", "definition"}
        if unexpected:
            raise ValueError(
                "Unknown Goal create fields: " + ", ".join(sorted(unexpected))
            )
        definition = dict(payload["definition"])
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=str(payload.get("idempotency_key") or ""),
                command_kind="create",
                command_payload={"definition": definition},
            )
            if replay is not None:
                return replay
            row = GoalModel(
                ledger_id=ledger_id,
                lifecycle_state="active",
            )
            session.add(row)
            await session.flush()
            revision = await self._create_revision(
                session=session,
                ledger_id=ledger_id,
                goal=row,
                definition=definition,
                revision_number=1,
            )
            row.current_definition_revision_id = revision.id
            session.add(
                GoalLifecycleEventModel(
                    goal_id=row.id,
                    ledger_id=ledger_id,
                    from_state=None,
                    to_state=row.lifecycle_state,
                    reason="Goal created",
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, row)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=row.id,
                result=result,
            )

    async def create_definition_revision(
        self,
        goal_id: str,
        definition: dict[str, Any],
        *,
        idempotency_key: str,
        expected_state: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                GoalModel, self._coerce_uuid(goal_id), with_for_update=True
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
                command_kind="definition_revision",
                command_payload={
                    "goal_id": goal_id,
                    "expected_state": expected_state,
                    "definition": definition,
                },
            )
            if replay is not None:
                return replay
            current_binding = await self._active_funding_binding(
                session,
                row.id,
                for_update=True,
            )
            self._assert_expected_operational_state(
                goal=row,
                binding=current_binding,
                expected_state=expected_state,
            )
            if row.lifecycle_state == "archived":
                raise ValueError("Archived Goals cannot receive new definitions")
            current_revision = await session.get(
                GoalDefinitionRevisionModel,
                row.current_definition_revision_id,
            )
            if current_revision is None:
                raise RuntimeError("Goal current definition is unavailable")
            effective_from = self._to_date_or_none(definition.get("effective_from"))
            if effective_from is None:
                raise ValueError("effective_from is required")
            if effective_from < current_revision.effective_from:
                raise ValueError(
                    "A Goal definition revision cannot predate its current definition"
                )
            if effective_from > ledger_business_date():
                raise ValueError(
                    "A Goal definition revision cannot take effect in the future"
                )
            if current_binding is not None:
                next_plan = definition.get("funding_plan")
                if not isinstance(next_plan, dict):
                    raise ValueError(
                        "Unbind Goal funding before removing its funding plan"
                    )
                current_plan = await session.get(
                    GoalFundingRuleModel,
                    current_revision.id,
                )
                if current_plan is None:
                    raise RuntimeError(
                        "Active Goal funding binding has no revisioned funding plan"
                    )
                next_currency = normalize_currency_code(
                    str(next_plan.get("currency") or "")
                )
                if (
                    next_currency != current_plan.currency
                    or next_currency != current_binding.currency
                ):
                    raise ValueError(
                        "Unbind Goal funding before changing its funding-plan currency"
                    )
            latest_number = await session.scalar(
                select(func.max(GoalDefinitionRevisionModel.revision_number)).where(
                    GoalDefinitionRevisionModel.goal_id == row.id
                )
            )
            revision = await self._create_revision(
                session=session,
                ledger_id=ledger_id,
                goal=row,
                definition=definition,
                revision_number=int(latest_number or 0) + 1,
            )
            row.current_definition_revision_id = revision.id
            await session.flush()
            result = await self._project_goal(session, ledger_id, row)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=row.id,
                result=result,
            )

    async def transition_lifecycle(
        self,
        goal_id: str,
        *,
        to_state: str,
        reason: str | None = None,
        idempotency_key: str,
        expected_state: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                GoalModel, self._coerce_uuid(goal_id), with_for_update=True
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
                command_kind="lifecycle_transition",
                command_payload={
                    "goal_id": goal_id,
                    "to_state": to_state,
                    "reason": reason,
                    "expected_state": expected_state,
                },
            )
            if replay is not None:
                return replay
            binding = await self._active_funding_binding(
                session,
                row.id,
                for_update=True,
            )
            self._assert_expected_operational_state(
                goal=row,
                binding=binding,
                expected_state=expected_state,
            )
            targets = allowed_goal_lifecycle_targets(
                row.lifecycle_state,
                has_funding=binding is not None,
            )
            if to_state not in targets:
                raise ValueError(
                    "Invalid Goal lifecycle transition: "
                    f"{row.lifecycle_state} -> {to_state}"
                )
            previous = row.lifecycle_state
            row.lifecycle_state = to_state
            session.add(
                GoalLifecycleEventModel(
                    goal_id=row.id,
                    ledger_id=ledger_id,
                    from_state=previous,
                    to_state=to_state,
                    reason=reason,
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, row)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=row.id,
                result=result,
            )

    @staticmethod
    def _funding_plan_to_dict(
        rule: GoalFundingRuleModel | None,
    ) -> dict[str, Any] | None:
        if rule is None:
            return None
        return {
            "currency": rule.currency,
            "target_amount": rule.target_amount,
            "start_date": rule.start_date,
            "target_date": rule.target_date,
            "monthly_contribution": rule.monthly_contribution,
        }

    async def _create_revision(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        definition: dict[str, Any],
        revision_number: int,
    ) -> GoalDefinitionRevisionModel:
        unexpected = set(definition) - {
            "title",
            "purpose",
            "priority",
            "effective_from",
            "factors",
            "funding_plan",
        }
        if unexpected:
            raise ValueError(
                "Unknown Goal definition fields: " + ", ".join(sorted(unexpected))
            )
        ledger = await session.get(LedgerModel, ledger_id)
        if ledger is None:
            raise ValueError("Ledger not found")
        effective_from = self._to_date_or_none(definition.get("effective_from"))
        if effective_from is None:
            raise ValueError("effective_from is required")
        if effective_from > ledger_business_date():
            raise ValueError("A Goal definition cannot take effect in the future")
        revision = GoalDefinitionRevisionModel(
            goal_id=goal.id,
            ledger_id=ledger_id,
            revision_number=revision_number,
            title=str(definition["title"]),
            purpose=definition.get("purpose"),
            priority=str(definition.get("priority") or "none"),
            effective_from=effective_from,
            metadata_json={},
        )
        session.add(revision)
        await session.flush()
        for position, raw_rule in enumerate(definition.get("factors") or []):
            rule = dict(raw_rule)
            canonical_window = canonical_goal_factor_window(rule.get("window"))
            rule["window"] = canonical_window
            factor_definition = validate_factor_rule(rule)
            healthy_boundary = self._validate_db_decimal(
                rule["healthy_boundary"],
                precision=24,
                scale=6,
                label="healthy_boundary",
            )
            critical_boundary = self._validate_db_decimal(
                rule["critical_boundary"],
                precision=24,
                scale=6,
                label="critical_boundary",
            )
            unit = (
                ledger.reporting_currency
                if factor_definition.unit_kind == "reporting_currency"
                else factor_definition.unit_kind
            )
            session.add(
                GoalFactorRuleModel(
                    definition_revision_id=revision.id,
                    ledger_id=ledger_id,
                    metric_key=factor_definition.key,
                    identity_key=factor_rule_identity(rule),
                    enabled=bool(rule.get("enabled", True)),
                    label=factor_definition.label,
                    unit=unit,
                    scope_json=dict(rule.get("scope") or {"type": "ledger"}),
                    window_json=canonical_window,
                    presentation_role=str(
                        rule.get("presentation_role") or "supporting"
                    ),
                    health_effect=str(rule.get("health_effect") or "required"),
                    direction=factor_definition.direction,
                    healthy_boundary=healthy_boundary,
                    critical_boundary=critical_boundary,
                    position=position,
                )
            )
        funding_plan = definition.get("funding_plan")
        if isinstance(funding_plan, dict):
            currency = normalize_currency_code(str(funding_plan.get("currency") or ""))
            target = funding_plan.get("target_amount")
            target_amount = (
                validate_currency_amount_precision(
                    self._validate_db_decimal(
                        target,
                        precision=24,
                        scale=4,
                        label="funding target_amount",
                    ),
                    currency,
                )
                if target is not None
                else None
            )
            session.add(
                GoalFundingRuleModel(
                    definition_revision_id=revision.id,
                    ledger_id=ledger_id,
                    currency=currency,
                    target_amount=target_amount,
                    start_date=date.fromisoformat(str(funding_plan["start_date"]))
                    if funding_plan.get("start_date")
                    else None,
                    target_date=date.fromisoformat(str(funding_plan["target_date"]))
                    if funding_plan.get("target_date")
                    else None,
                    monthly_contribution=Decimal(
                        str(funding_plan["monthly_contribution"])
                    )
                    if funding_plan.get("monthly_contribution") is not None
                    else None,
                )
            )
        await session.flush()
        return revision

    async def _project_goal(
        self,
        session,
        ledger_id,
        goal: GoalModel,
    ) -> dict[str, Any]:
        return (await self._project_goals_batch(session, ledger_id, [goal]))[0]

    @staticmethod
    async def _goal_funding_amounts(
        *,
        session,
        goal: GoalModel,
        binding: GoalFundingBindingModel,
        funding_account_balance: Decimal,
    ) -> tuple[Decimal, Decimal]:
        attributed_amount = await session.scalar(
            select(
                func.coalesce(func.sum(GoalFundingSourceModel.outstanding_amount), 0)
            ).where(
                GoalFundingSourceModel.goal_id == goal.id,
                GoalFundingSourceModel.outstanding_amount > 0,
            )
        )
        attributed = Decimal(attributed_amount or 0)
        current = (
            funding_account_balance
            if binding.funding_mode == "existing" and binding.include_account_balance
            else attributed
        )
        return current, attributed

    async def _assert_frozen_transfer_state(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        binding: GoalFundingBindingModel,
        funding_account: AccountModel,
        counterparty: AccountModel,
        direction: str,
        payload: dict[str, Any],
    ) -> None:
        expected = payload.get("_expected_goal_funding")
        if expected is None:
            return
        checks = (
            (
                str(goal.current_definition_revision_id),
                str(expected.get("expected_definition_revision_id") or ""),
                "definition revision",
            ),
            (
                goal.lifecycle_state,
                str(expected.get("expected_lifecycle_state") or ""),
                "lifecycle state",
            ),
            (
                str(funding_account.id),
                str(expected.get("expected_funding_account_id") or ""),
                "funding account",
            ),
            (
                str(binding.revision_number),
                str(expected.get("expected_binding_revision") or ""),
                "binding revision",
            ),
        )
        for actual, frozen, label in checks:
            if actual != frozen:
                raise GoalCommandStateConflictError(
                    f"Goal funding quote is stale: {label} changed"
                )

        accounts = [funding_account]
        if counterparty.id != funding_account.id:
            accounts.append(counterparty)
        balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=accounts,
        )
        funding_balance = balances.get(funding_account.id, Decimal("0"))
        current_funding_amount, attributed_amount = await self._goal_funding_amounts(
            session=session,
            goal=goal,
            binding=binding,
            funding_account_balance=funding_balance,
        )
        expected_funding = self._to_decimal(expected.get("expected_funding_amount"))
        if current_funding_amount != expected_funding:
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: funding balance changed"
            )
        source_balance = (
            balances.get(counterparty.id, Decimal("0"))
            if direction == "contribution"
            else attributed_amount
        )
        if source_balance != self._to_decimal(
            expected.get("expected_source_available_balance")
        ):
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: source balance changed"
            )

        source_currency = (
            counterparty.currency
            if direction == "contribution"
            else funding_account.currency
        )
        destination_currency = (
            funding_account.currency
            if direction == "contribution"
            else counterparty.currency
        )
        if normalize_currency_code(source_currency) != str(
            expected.get("expected_source_currency") or ""
        ):
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: source currency changed"
            )
        if normalize_currency_code(destination_currency) != str(
            expected.get("expected_destination_currency") or ""
        ):
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: destination currency changed"
            )
        quote_date = self._to_date_or_none(expected.get("expected_quote_date"))
        if quote_date is None:
            raise ValueError("Goal funding quote date is required")
        if quote_date != ledger_business_date():
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: business date changed"
            )
        try:
            current_rate = await LedgerFxService(
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).get_rate(
                source_currency,
                destination_currency,
                as_of=quote_date,
                session=session,
                ledger_id=ledger_id,
            )
        except MissingFxRatesError as exc:
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: FX source is unavailable"
            ) from exc
        if current_rate != self._to_decimal(expected.get("expected_system_fx_rate")):
            raise GoalCommandStateConflictError(
                "Goal funding quote is stale: FX source revision changed"
            )

    async def _assert_frozen_archive_state(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        binding: GoalFundingBindingModel,
        funding_account: AccountModel,
        source_rows: list[GoalFundingSourceModel],
        payload: dict[str, Any],
    ) -> None:
        expected = payload.get("_expected_goal_funding")
        if expected is None:
            return
        checks = (
            (
                str(goal.current_definition_revision_id),
                str(expected.get("expected_definition_revision_id") or ""),
                "definition revision",
            ),
            (
                goal.lifecycle_state,
                str(expected.get("expected_lifecycle_state") or ""),
                "lifecycle state",
            ),
            (
                str(funding_account.id),
                str(expected.get("expected_funding_account_id") or ""),
                "funding account",
            ),
            (
                str(binding.revision_number),
                str(expected.get("expected_binding_revision") or ""),
                "binding revision",
            ),
        )
        for actual, frozen, label in checks:
            if actual != frozen:
                raise GoalCommandStateConflictError(
                    f"Goal archive preview is stale: {label} changed"
                )
        balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=[funding_account],
        )
        funding_balance = balances.get(funding_account.id, Decimal("0"))
        current, _attributed = await self._goal_funding_amounts(
            session=session,
            goal=goal,
            binding=binding,
            funding_account_balance=funding_balance,
        )
        if current != self._to_decimal(expected.get("expected_funding_amount")):
            raise GoalCommandStateConflictError(
                "Goal archive preview is stale: funding balance changed"
            )

        actual_sources = {
            str(row.id): Decimal(row.outstanding_amount) for row in source_rows
        }
        expected_sources = {
            str(key): self._to_decimal(value)
            for key, value in dict(
                expected.get("expected_source_outstanding_amounts") or {}
            ).items()
        }
        if actual_sources != expected_sources:
            raise GoalCommandStateConflictError(
                "Goal archive preview is stale: funding provenance changed"
            )

        replacements = dict(payload.get("replacement_account_ids") or {})
        expected_currencies = {
            str(key): normalize_currency_code(str(value))
            for key, value in dict(
                expected.get("expected_replacement_currencies") or {}
            ).items()
        }
        if set(replacements) != set(expected_currencies):
            raise GoalCommandStateConflictError(
                "Goal archive preview is stale: replacement accounts changed"
            )
        overrides = dict(payload.get("fx_overrides") or {})
        expected_rates = {
            str(key): self._to_decimal(value)
            for key, value in dict(
                expected.get("expected_system_fx_rates") or {}
            ).items()
        }
        if set(replacements) != set(expected_rates):
            raise GoalCommandStateConflictError(
                "Goal archive preview is stale: FX quote identity changed"
            )
        quote_date = self._to_date_or_none(expected.get("expected_quote_date"))
        if quote_date is None:
            raise ValueError("Goal archive quote date is required")
        if quote_date != ledger_business_date():
            raise GoalCommandStateConflictError(
                "Goal archive preview is stale: business date changed"
            )
        for source_id, destination_id in replacements.items():
            destination = await session.get(
                AccountModel,
                self._coerce_uuid(destination_id),
                with_for_update=True,
            )
            if (
                destination is None
                or destination.ledger_id != ledger_id
                or destination.type != "asset"
                or destination.is_system
            ):
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: replacement account changed"
                )
            destination_currency = normalize_currency_code(destination.currency)
            if destination_currency != expected_currencies[source_id]:
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: replacement currency changed"
                )
            cross_currency = (
                normalize_currency_code(funding_account.currency)
                != destination_currency
            )
            try:
                current_rate = await LedgerFxService(
                    market_data_provider=self._market_data_provider,
                    owner_user_id=self._owner_user_id,
                ).get_rate(
                    funding_account.currency,
                    destination_currency,
                    as_of=quote_date,
                    session=session,
                    ledger_id=ledger_id,
                )
            except MissingFxRatesError as exc:
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: FX source is unavailable"
                ) from exc
            if current_rate != expected_rates[source_id]:
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: FX source revision changed"
                )
            if cross_currency and source_id not in overrides:
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: frozen FX settlement missing"
                )
            if not cross_currency and source_id in overrides:
                raise GoalCommandStateConflictError(
                    "Goal archive preview is stale: unexpected FX settlement"
                )

    async def contribute(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            binding = await session.get(
                GoalFundingBindingModel,
                goal.id,
                with_for_update=True,
            )
            if (
                goal.lifecycle_state == "archived"
                or binding is None
                or not binding.active_binding
            ):
                raise ValueError("Goal has no active funding binding")
            account = await session.get(
                AccountModel,
                binding.funding_account_id,
                with_for_update=True,
            )
            if account is None:
                raise ValueError("Goal funding account not found")
            idempotency_key = str(payload.get("idempotency_key") or "").strip()
            if not idempotency_key:
                raise ValueError("idempotency_key is required")
            amount = self._to_decimal(payload.get("amount"))
            if amount <= 0:
                raise ValueError("Contribution amount must be positive")
            self._validate_fx_fee_pair(payload)
            replay = await self._replay_goal_transfer_if_exists(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
                goal=goal,
                source_account_id=str(payload.get("source_account_id") or ""),
                destination_account_id=str(account.id),
                amount=amount,
                payload=payload,
            )
            if replay is not None:
                return {
                    "goal": await self._project_goal(session, ledger_id, goal),
                    "transaction": replay.get("transaction", replay),
                }
            source_account = await session.get(
                AccountModel,
                self._coerce_uuid(payload.get("source_account_id")),
                with_for_update=True,
            )
            if (
                source_account is None
                or source_account.ledger_id != ledger_id
                or source_account.type != "asset"
                or source_account.is_system
            ):
                raise ValueError("Contribution source must be a real asset account")
            await self._assert_frozen_transfer_state(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding=binding,
                funding_account=account,
                counterparty=source_account,
                direction="contribution",
                payload=payload,
            )
            transaction = await self._post_contribution_in_session(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding=binding,
                funding_account=account,
                payload=payload,
                idempotency_key=idempotency_key,
            )
            return {
                "goal": await self._project_goal(session, ledger_id, goal),
                "transaction": transaction.get("transaction", transaction),
            }

    async def release(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        from vestry.application.services.goal_funding_math import (
            allocate_proportional_release,
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            binding = await session.get(
                GoalFundingBindingModel,
                goal.id,
                with_for_update=True,
            )
            if (
                goal.lifecycle_state == "archived"
                or binding is None
                or not binding.active_binding
            ):
                raise ValueError("Goal has no active funding binding")
            funding_account = await session.get(
                AccountModel,
                binding.funding_account_id,
                with_for_update=True,
            )
            destination = await session.get(
                AccountModel,
                self._coerce_uuid(payload.get("destination_account_id")),
                with_for_update=True,
            )
            if funding_account is None:
                raise ValueError("Goal funding account not found")
            if (
                destination is None
                or destination.ledger_id != ledger_id
                or destination.type != "asset"
                or destination.is_system
            ):
                raise ValueError("Release destination must be a real asset account")
            amount = validate_currency_amount_precision(
                self._to_decimal(payload.get("amount")),
                funding_account.currency,
            )
            if amount <= 0:
                raise ValueError("Release amount must be positive")
            self._validate_fx_fee_pair(payload)
            idempotency_key = str(payload.get("idempotency_key") or "").strip()
            if not idempotency_key:
                raise ValueError("idempotency_key is required")
            replay = await self._replay_goal_transfer_if_exists(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
                goal=goal,
                source_account_id=str(funding_account.id),
                destination_account_id=str(destination.id),
                amount=amount,
                payload=payload,
            )
            if replay is not None:
                return {
                    "goal": await self._project_goal(session, ledger_id, goal),
                    "transaction": replay.get("transaction", replay),
                }
            await self._assert_frozen_transfer_state(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding=binding,
                funding_account=funding_account,
                counterparty=destination,
                direction="release",
                payload=payload,
            )

            transfer_payload: dict[str, Any] = {
                "transaction_type": "transfer",
                "amount": amount,
                "currency": funding_account.currency,
                "date": ledger_business_date().isoformat(),
                "description": f"Release from {await self._goal_title(session, goal)}",
                "source_account_id": str(funding_account.id),
                "destination_account_id": str(destination.id),
                "source_type": "goal",
                "source_id": str(goal.id),
                "source_occurrence_id": idempotency_key,
                "idempotency_key": idempotency_key,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
            }
            for key in (
                "settled_amount",
                "executed_fx_rate",
                "fx_fee_amount",
                "fx_fee_currency",
            ):
                if payload.get(key) is not None:
                    transfer_payload[key] = payload[key]
            transfer_payload = await self._with_transfer_settlement(
                session=session,
                ledger_id=ledger_id,
                payload=transfer_payload,
                source_account=funding_account,
                destination_account=destination,
            )

            fee_amount = self._normalize_transfer_fee(
                transfer_payload,
                debit_currency=funding_account.currency,
                currency_error="FX fee must use the Goal account currency",
            )
            debit_amount = amount + fee_amount
            balances = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=[funding_account],
            )
            if debit_amount > balances.get(funding_account.id, Decimal("0")):
                raise ValueError("Release exceeds the Goal account balance")
            transaction = await LedgerTransactionModule(
                ledger_id=str(ledger_id),
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).create(
                transfer_payload,
                session=session,
                ledger_id=ledger_id,
            )

            if not transaction.get("idempotent_replay"):
                source_rows = (
                    (
                        await session.execute(
                            select(GoalFundingSourceModel).where(
                                GoalFundingSourceModel.goal_id == goal.id,
                                GoalFundingSourceModel.outstanding_amount > 0,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                allocation = allocate_proportional_release(
                    {
                        str(row.id): Decimal(row.outstanding_amount)
                        for row in source_rows
                    },
                    debit_amount,
                    quantum=currency_quantum(funding_account.currency),
                )
                for row in source_rows:
                    row.outstanding_amount -= allocation[str(row.id)]
                await self._record_funding_occurrence(
                    session=session,
                    ledger_id=ledger_id,
                    goal=goal,
                    binding_revision=binding.revision_number,
                    occurrence_key=idempotency_key,
                    movement_kind="release",
                    transaction_id=str(transaction["transaction"]["id"]),
                )
                await session.flush()

            return {
                "goal": await self._project_goal(session, ledger_id, goal),
                "transaction": transaction.get("transaction", transaction),
            }

    async def archive_funded_goal(
        self,
        goal_id: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        payload = payload or {}
        replacements = dict(payload.get("replacement_account_ids") or {})
        overrides = dict(payload.get("fx_overrides") or {})
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=str(payload.get("idempotency_key") or ""),
                command_kind="funded_archive",
                command_payload={
                    "goal_id": goal_id,
                    **{
                        key: value
                        for key, value in payload.items()
                        if key != "idempotency_key"
                    },
                },
            )
            if replay is not None:
                return replay
            binding = await self._active_funding_binding(
                session,
                goal.id,
                for_update=True,
            )
            if binding is None:
                raise ValueError("Goal has no active funding binding")

            funding_account = await session.get(
                AccountModel,
                binding.funding_account_id,
                with_for_update=True,
            )
            if funding_account is None:
                raise ValueError("Goal funding account not found")
            source_rows = (
                (
                    await session.execute(
                        select(GoalFundingSourceModel).where(
                            GoalFundingSourceModel.goal_id == goal.id,
                            GoalFundingSourceModel.outstanding_amount > 0,
                        )
                    )
                )
                .scalars()
                .all()
            )
            await self._assert_frozen_archive_state(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding=binding,
                funding_account=funding_account,
                source_rows=list(source_rows),
                payload=payload,
            )
            if binding.funding_mode == "virtual":
                balances = await compute_account_balances(
                    session=session,
                    ledger_id=ledger_id,
                    accounts=[funding_account],
                )
                current = balances.get(funding_account.id, Decimal("0"))
                attributed = sum(
                    (Decimal(row.outstanding_amount) for row in source_rows),
                    start=Decimal("0"),
                )
                if current != attributed:
                    raise ValueError(
                        "Goal balance does not match its funding provenance; "
                        "reconcile before archiving"
                    )
                for row in source_rows:
                    source_key = str(row.id)
                    account_key = (
                        str(row.source_account_id)
                        if row.source_account_id is not None
                        else None
                    )
                    destination_id = (
                        replacements.get(source_key)
                        or (replacements.get(account_key) if account_key else None)
                        or row.source_account_id
                    )
                    destination = await session.get(
                        AccountModel,
                        self._coerce_uuid(destination_id),
                    )
                    if (
                        destination is None
                        or destination.ledger_id != ledger_id
                        or destination.type != "asset"
                        or destination.is_system
                    ):
                        raise ValueError(
                            "Replacement account required for source "
                            f"{row.source_account_name}"
                        )
                    leg_override = dict(
                        overrides.get(source_key)
                        or (overrides.get(account_key) if account_key else {})
                        or {}
                    )
                    if self._to_decimal(leg_override.get("fx_fee_amount")) > 0:
                        raise ValueError(
                            "Archive returns cannot charge an additional "
                            "Goal-account fee"
                        )
                    leg_idempotency_key = f"goal:{goal.id}:archive:{source_key}"
                    leg_payload: dict[str, Any] = {
                        "transaction_type": "transfer",
                        "amount": row.outstanding_amount,
                        "currency": funding_account.currency,
                        "date": ledger_business_date().isoformat(),
                        "description": (
                            f"Archive {await self._goal_title(session, goal)}: "
                            "return funds"
                        ),
                        "source_account_id": str(funding_account.id),
                        "destination_account_id": str(destination.id),
                        "source_type": "goal",
                        "source_id": str(goal.id),
                        "source_occurrence_id": leg_idempotency_key,
                        "idempotency_key": leg_idempotency_key,
                        "exclude_from_budget": True,
                        "exclude_from_ei": True,
                    }
                    for key in (
                        "settled_amount",
                        "executed_fx_rate",
                        "fx_fee_amount",
                        "fx_fee_currency",
                    ):
                        if leg_override.get(key) is not None:
                            leg_payload[key] = leg_override[key]
                    leg_payload = await self._with_transfer_settlement(
                        session=session,
                        ledger_id=ledger_id,
                        payload=leg_payload,
                        source_account=funding_account,
                        destination_account=destination,
                        allow_system_quote=True,
                    )
                    await LedgerTransactionModule(
                        ledger_id=str(ledger_id),
                        market_data_provider=self._market_data_provider,
                        owner_user_id=self._owner_user_id,
                    ).create(
                        leg_payload,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    row.outstanding_amount = Decimal("0")

            previous_binding = self._binding_snapshot(binding)
            binding.revision_number += 1
            binding.active_binding = False
            binding.closed_at = datetime.now(UTC)
            if binding.funding_mode == "virtual":
                funding_account.archived_at = binding.closed_at
            previous_state = goal.lifecycle_state
            goal.lifecycle_state = "archived"
            session.add(
                GoalFundingBindingEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    revision_number=binding.revision_number,
                    event_type="archived",
                    previous_binding_json=previous_binding,
                    current_binding_json=None,
                    reason="Funding binding archived with Goal",
                )
            )
            session.add(
                GoalLifecycleEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    from_state=previous_state,
                    to_state="archived",
                    reason="Funding binding archived",
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, goal)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=goal.id,
                result=result,
            )

    @staticmethod
    async def _active_funding_binding(
        session,
        goal_id,
        *,
        for_update: bool = False,
    ) -> GoalFundingBindingModel | None:
        stmt = select(GoalFundingBindingModel).where(
            GoalFundingBindingModel.goal_id == goal_id,
            GoalFundingBindingModel.active_binding.is_(True),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return await session.scalar(stmt)

    @staticmethod
    def _assert_expected_operational_state(
        *,
        goal: GoalModel,
        binding: GoalFundingBindingModel | None,
        expected_state: dict[str, Any] | None = None,
    ) -> None:
        if expected_state is None:
            return
        current = {
            "definition_revision_id": str(goal.current_definition_revision_id),
            "lifecycle_state": goal.lifecycle_state,
            "funding_binding_revision": (
                binding.revision_number if binding is not None else None
            ),
        }
        expected = {
            "definition_revision_id": str(
                expected_state.get("definition_revision_id") or ""
            ),
            "lifecycle_state": str(expected_state.get("lifecycle_state") or ""),
            "funding_binding_revision": expected_state.get("funding_binding_revision"),
        }
        if expected != current:
            raise GoalCommandStateConflictError(
                "Goal changed after this command was prepared; refresh and try again"
            )

    @staticmethod
    def _binding_snapshot(binding: GoalFundingBindingModel) -> dict[str, Any]:
        return {
            "funding_account_id": str(binding.funding_account_id),
            "funding_mode": binding.funding_mode,
            "currency": binding.currency,
            "include_account_balance": bool(binding.include_account_balance),
            "active_binding": binding.active_binding,
            "revision_number": binding.revision_number,
        }

    @staticmethod
    async def _current_funding_plan(
        session,
        goal: GoalModel,
    ) -> GoalFundingRuleModel:
        if goal.current_definition_revision_id is None:
            raise RuntimeError("Goal has no current definition revision")
        plan = await session.get(
            GoalFundingRuleModel,
            goal.current_definition_revision_id,
        )
        if plan is None:
            raise ValueError("Goal definition has no funding plan")
        return plan

    async def _resolve_funding_account(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        title: str,
        plan: GoalFundingRuleModel,
        payload: dict[str, Any],
    ) -> AccountModel:
        funding_mode = str(payload.get("funding_mode") or "")
        if funding_mode not in {"existing", "virtual"}:
            raise ValueError("Goal funding_mode must be existing or virtual")

        if funding_mode == "existing":
            account = await session.get(
                AccountModel,
                self._coerce_uuid(payload.get("existing_account_id")),
                with_for_update=True,
            )
            if account is None or account.ledger_id != ledger_id:
                raise ValueError("Funding account not found in ledger")
            if account.type != "asset" or account.is_system:
                raise ValueError(
                    "Existing funding account must be a real asset account"
                )
            if normalize_currency_code(account.currency) != plan.currency:
                raise ValueError(
                    "Funding account currency must match the current Goal funding plan"
                )
            existing_binding = await session.scalar(
                select(GoalFundingBindingModel.goal_id).where(
                    GoalFundingBindingModel.funding_account_id == account.id,
                    GoalFundingBindingModel.active_binding.is_(True),
                    GoalFundingBindingModel.goal_id != goal.id,
                )
            )
            if existing_binding is not None:
                raise GoalCommandStateConflictError(
                    "Funding account already belongs to another Goal"
                )
        else:
            currency = plan.currency
            account = AccountModel(
                ledger_id=ledger_id,
                name=f"{title} Goal ({str(goal.id)[:6]})",
                type="asset",
                is_liquid=False,
                currency=currency,
                opening_balance=Decimal("0"),
                include_in_net_worth=True,
                notes=f"Virtual funding account for Goal {goal.id}",
                is_system=True,
                system_purpose="goal_funding",
            )
            session.add(account)
            await session.flush()
        return account

    async def _assert_binding_can_close(
        self,
        *,
        session,
        ledger_id,
        binding: GoalFundingBindingModel,
        allow_attributed_settlement: bool = False,
    ) -> AccountModel:
        account = await session.get(AccountModel, binding.funding_account_id)
        if account is None or account.ledger_id != ledger_id:
            raise ValueError("Goal funding account not found")
        if binding.funding_mode == "virtual" and not allow_attributed_settlement:
            balances = await compute_account_balances(
                session=session,
                ledger_id=ledger_id,
                accounts=[account],
            )
            if balances.get(account.id, Decimal("0")) != 0:
                raise ValueError(
                    "Release all virtual Goal funds before unbinding or rebinding"
                )
        return account

    async def bind_funding(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=str(payload.get("idempotency_key") or ""),
                command_kind="funding_bind",
                command_payload={
                    "goal_id": goal_id,
                    **{
                        key: value
                        for key, value in payload.items()
                        if key != "idempotency_key"
                    },
                },
            )
            if replay is not None:
                return replay
            active_binding = await self._active_funding_binding(
                session,
                goal.id,
                for_update=True,
            )
            self._assert_expected_operational_state(
                goal=goal,
                binding=active_binding,
                expected_state=payload.get("expected_state"),
            )
            if goal.lifecycle_state == "archived":
                raise ValueError("Archived Goals cannot receive a funding binding")
            plan = await self._current_funding_plan(session, goal)
            binding = await session.get(
                GoalFundingBindingModel,
                goal.id,
                with_for_update=True,
            )
            if binding is not None and binding.active_binding:
                raise ValueError("Goal already has an active funding binding")
            account = await self._resolve_funding_account(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                title=await self._goal_title(session, goal),
                plan=plan,
                payload=payload,
            )
            revision_number = (binding.revision_number + 1) if binding else 1
            include_account_balance = (
                bool(payload.get("include_account_balance", True))
                if str(payload["funding_mode"]) == "existing"
                else False
            )
            if binding is None:
                binding = GoalFundingBindingModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    funding_account_id=account.id,
                    funding_mode=str(payload["funding_mode"]),
                    currency=account.currency,
                    include_account_balance=include_account_balance,
                    revision_number=revision_number,
                    active_binding=True,
                )
                session.add(binding)
            else:
                binding.funding_account_id = account.id
                binding.funding_mode = str(payload["funding_mode"])
                binding.currency = account.currency
                binding.include_account_balance = include_account_balance
                binding.revision_number = revision_number
                binding.active_binding = True
                binding.closed_at = None
            session.add(
                GoalFundingBindingEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    revision_number=revision_number,
                    event_type="bound",
                    previous_binding_json=None,
                    current_binding_json=self._binding_snapshot(binding),
                    reason="Goal funding bound",
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, goal)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=goal.id,
                result=result,
            )

    async def rebind_funding(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=str(payload.get("idempotency_key") or ""),
                command_kind="funding_rebind",
                command_payload={
                    "goal_id": goal_id,
                    **{
                        key: value
                        for key, value in payload.items()
                        if key != "idempotency_key"
                    },
                },
            )
            if replay is not None:
                return replay
            if goal.lifecycle_state == "archived":
                raise ValueError("Archived Goals cannot rebind funding")
            binding = await self._active_funding_binding(
                session,
                goal.id,
                for_update=True,
            )
            if binding is None:
                raise ValueError("Goal has no active funding binding")
            self._assert_expected_operational_state(
                goal=goal,
                binding=binding,
                expected_state=payload.get("expected_state"),
            )
            if "expected_funding_source_revision" in payload:
                current_funding = (
                    await self._funding_by_goal_id(session, ledger_id, [goal])
                ).get(str(goal.id))
                if current_funding is None:
                    raise ValueError("Goal funding projection is unavailable")
                if str(payload.get("expected_funding_source_revision") or "") != str(
                    current_funding.get("source_revision") or ""
                ):
                    raise GoalCommandStateConflictError(
                        "Goal funding changed after this rebind was prepared; "
                        "refresh and try again"
                    )
            old_account = await self._assert_binding_can_close(
                session=session,
                ledger_id=ledger_id,
                binding=binding,
                allow_attributed_settlement=True,
            )
            previous = self._binding_snapshot(binding)
            plan = await self._current_funding_plan(session, goal)
            account = await self._resolve_funding_account(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                title=await self._goal_title(session, goal),
                plan=plan,
                payload=payload,
            )
            next_mode = str(payload["funding_mode"])
            if (
                account.id == binding.funding_account_id
                and next_mode == binding.funding_mode
            ):
                raise ValueError("Rebind must select a different funding binding")
            revision_number = binding.revision_number + 1
            source_rows = (
                (
                    await session.execute(
                        select(GoalFundingSourceModel).where(
                            GoalFundingSourceModel.goal_id == goal.id,
                            GoalFundingSourceModel.outstanding_amount > 0,
                        )
                    )
                )
                .scalars()
                .all()
            )
            await self._settle_rebind_funds(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                old_account=old_account,
                new_account=account,
                next_binding_revision=revision_number,
                source_rows=list(source_rows),
                disposition=str(payload.get("funds_disposition") or ""),
                idempotency_key=str(payload.get("idempotency_key") or ""),
            )
            binding.funding_account_id = account.id
            binding.funding_mode = next_mode
            binding.currency = account.currency
            binding.include_account_balance = (
                bool(payload.get("include_account_balance", True))
                if next_mode == "existing"
                else False
            )
            binding.revision_number = revision_number
            binding.closed_at = None
            if previous["funding_mode"] == "virtual":
                old_account.archived_at = datetime.now(UTC)
            session.add(
                GoalFundingBindingEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    revision_number=revision_number,
                    event_type="rebound",
                    previous_binding_json=previous,
                    current_binding_json=self._binding_snapshot(binding),
                    reason=payload.get("reason"),
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, goal)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=goal.id,
                result=result,
            )

    async def _settle_rebind_funds(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        old_account: AccountModel,
        new_account: AccountModel,
        next_binding_revision: int,
        source_rows: list[GoalFundingSourceModel],
        disposition: str,
        idempotency_key: str,
    ) -> None:
        if disposition not in {"transfer", "return"}:
            raise ValueError("funds_disposition must be transfer or return")
        outstanding = sum(
            (Decimal(row.outstanding_amount) for row in source_rows),
            start=Decimal("0"),
        )
        if outstanding <= 0:
            return
        balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=[old_account],
        )
        if outstanding > balances.get(old_account.id, Decimal("0")):
            raise ValueError(
                "Funding account balance is below its Goal-attributed balance; "
                "reconcile before changing the funding account"
            )

        title = await self._goal_title(session, goal)
        if disposition == "transfer":
            occurrence_key = f"{idempotency_key}:migration"
            transfer_payload = {
                "transaction_type": "transfer",
                "amount": outstanding,
                "currency": old_account.currency,
                "date": ledger_business_date().isoformat(),
                "description": f"Move {title} funding",
                "source_account_id": str(old_account.id),
                "destination_account_id": str(new_account.id),
                "source_type": "goal",
                "source_id": str(goal.id),
                "source_occurrence_id": occurrence_key,
                "idempotency_key": occurrence_key,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
            }
            transfer_payload = await self._with_transfer_settlement(
                session=session,
                ledger_id=ledger_id,
                payload=transfer_payload,
                source_account=old_account,
                destination_account=new_account,
                allow_system_quote=True,
            )
            result = await LedgerTransactionModule(
                ledger_id=str(ledger_id),
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).create(
                transfer_payload,
                session=session,
                ledger_id=ledger_id,
            )
            await self._record_funding_occurrence(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding_revision=next_binding_revision,
                occurrence_key=occurrence_key,
                movement_kind="migration",
                transaction_id=str(result["transaction"]["id"]),
            )
            return

        for source_row in source_rows:
            if source_row.source_account_id is None:
                raise ValueError(
                    "Original source account is unavailable for "
                    f"{source_row.source_account_name}"
                )
            destination = await session.get(
                AccountModel,
                source_row.source_account_id,
                with_for_update=True,
            )
            if (
                destination is None
                or destination.ledger_id != ledger_id
                or destination.type != "asset"
                or destination.is_system
            ):
                raise ValueError(
                    "Original source account is unavailable for "
                    f"{source_row.source_account_name}"
                )
            occurrence_key = f"{idempotency_key}:return:{source_row.id}"
            return_payload = {
                "transaction_type": "transfer",
                "amount": Decimal(source_row.outstanding_amount),
                "currency": old_account.currency,
                "date": ledger_business_date().isoformat(),
                "description": f"Return {title} funding",
                "source_account_id": str(old_account.id),
                "destination_account_id": str(destination.id),
                "source_type": "goal",
                "source_id": str(goal.id),
                "source_occurrence_id": occurrence_key,
                "idempotency_key": occurrence_key,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
            }
            return_payload = await self._with_transfer_settlement(
                session=session,
                ledger_id=ledger_id,
                payload=return_payload,
                source_account=old_account,
                destination_account=destination,
                allow_system_quote=True,
            )
            result = await LedgerTransactionModule(
                ledger_id=str(ledger_id),
                market_data_provider=self._market_data_provider,
                owner_user_id=self._owner_user_id,
            ).create(
                return_payload,
                session=session,
                ledger_id=ledger_id,
            )
            await self._record_funding_occurrence(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                binding_revision=next_binding_revision,
                occurrence_key=occurrence_key,
                movement_kind="return",
                transaction_id=str(result["transaction"]["id"]),
            )
            source_row.outstanding_amount = Decimal("0")

    async def set_funding_balance_inclusion(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=str(payload.get("idempotency_key") or ""),
                command_kind="funding_balance_inclusion",
                command_payload={
                    "goal_id": goal_id,
                    "include_account_balance": bool(
                        payload.get("include_account_balance")
                    ),
                    "expected_state": dict(payload.get("expected_state") or {}),
                },
            )
            if replay is not None:
                return replay
            if goal.lifecycle_state == "archived":
                raise ValueError("Archived Goals cannot change funding settings")
            binding = await self._active_funding_binding(
                session,
                goal.id,
                for_update=True,
            )
            if binding is None:
                raise ValueError("Goal has no active funding binding")
            self._assert_expected_operational_state(
                goal=goal,
                binding=binding,
                expected_state=payload.get("expected_state"),
            )
            if binding.funding_mode != "existing":
                raise ValueError(
                    "Virtual Goal accounts always use Goal-attributed funds"
                )
            next_value = bool(payload.get("include_account_balance"))
            if binding.include_account_balance == next_value:
                raise ValueError("Balance inclusion setting is unchanged")
            previous = self._binding_snapshot(binding)
            binding.include_account_balance = next_value
            binding.revision_number += 1
            session.add(
                GoalFundingBindingEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    revision_number=binding.revision_number,
                    event_type="balance_inclusion_changed",
                    previous_binding_json=previous,
                    current_binding_json=self._binding_snapshot(binding),
                    reason="Changed Goal account balance inclusion",
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, goal)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=goal.id,
                result=result,
            )

    async def unbind_funding(
        self,
        goal_id: str,
        *,
        reason: str | None = None,
        idempotency_key: str,
        expected_state: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(
                GoalModel,
                self._coerce_uuid(goal_id),
                with_for_update=True,
            )
            if goal is None or goal.ledger_id != ledger_id:
                return None
            receipt, replay = await self._begin_command(
                session=session,
                ledger_id=ledger_id,
                idempotency_key=idempotency_key,
                command_kind="funding_unbind",
                command_payload={
                    "goal_id": goal_id,
                    "reason": reason,
                    "expected_state": expected_state,
                },
            )
            if replay is not None:
                return replay
            if goal.lifecycle_state == "archived":
                raise ValueError("Archived Goals cannot change funding bindings")
            binding = await self._active_funding_binding(
                session,
                goal.id,
                for_update=True,
            )
            if binding is None:
                raise ValueError("Goal has no active funding binding")
            self._assert_expected_operational_state(
                goal=goal,
                binding=binding,
                expected_state=expected_state,
            )
            account = await self._assert_binding_can_close(
                session=session,
                ledger_id=ledger_id,
                binding=binding,
            )
            previous = self._binding_snapshot(binding)
            binding.revision_number += 1
            binding.active_binding = False
            binding.closed_at = datetime.now(UTC)
            if binding.funding_mode == "virtual":
                account.archived_at = binding.closed_at
            session.add(
                GoalFundingBindingEventModel(
                    goal_id=goal.id,
                    ledger_id=ledger_id,
                    revision_number=binding.revision_number,
                    event_type="unbound",
                    previous_binding_json=previous,
                    current_binding_json=None,
                    reason=reason,
                )
            )
            await session.flush()
            result = await self._project_goal(session, ledger_id, goal)
            return await self._complete_command(
                session=session,
                receipt=receipt,
                goal_id=goal.id,
                result=result,
            )

    async def _post_contribution_in_session(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        binding: GoalFundingBindingModel,
        funding_account: AccountModel,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        source = await session.get(
            AccountModel,
            self._coerce_uuid(payload.get("source_account_id")),
            with_for_update=True,
        )
        if source is None or source.ledger_id != ledger_id:
            raise ValueError("Contribution source account not found in ledger")
        if source.type != "asset" or source.is_system:
            raise ValueError("Contribution source must be a real asset account")
        if source.id == funding_account.id:
            raise ValueError("Contribution source and Goal account must differ")
        amount = validate_currency_amount_precision(
            self._to_decimal(payload.get("amount")),
            source.currency,
        )
        if amount <= 0:
            raise ValueError("Contribution amount must be positive")

        transaction_payload: dict[str, Any] = {
            "transaction_type": "transfer",
            "amount": amount,
            "currency": source.currency,
            "date": ledger_business_date().isoformat(),
            "description": f"Contribution to {await self._goal_title(session, goal)}",
            "source_account_id": str(source.id),
            "destination_account_id": str(funding_account.id),
            "source_type": "goal",
            "source_id": str(goal.id),
            "source_occurrence_id": idempotency_key,
            "idempotency_key": idempotency_key,
            "exclude_from_budget": True,
            "exclude_from_ei": True,
        }
        for key in (
            "settled_amount",
            "executed_fx_rate",
            "fx_fee_amount",
            "fx_fee_currency",
        ):
            if payload.get(key) is not None:
                transaction_payload[key] = payload[key]
        transaction_payload = await self._with_transfer_settlement(
            session=session,
            ledger_id=ledger_id,
            payload=transaction_payload,
            source_account=source,
            destination_account=funding_account,
        )
        fee_amount = self._normalize_transfer_fee(
            transaction_payload,
            debit_currency=source.currency,
            currency_error="FX fee must use the source account currency",
        )
        source_balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=[source],
        )
        if amount + fee_amount > source_balances.get(source.id, Decimal("0")):
            raise ValueError("Contribution exceeds the source account balance")

        result = await LedgerTransactionModule(
            ledger_id=str(ledger_id),
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        ).create(
            transaction_payload,
            session=session,
            ledger_id=ledger_id,
        )
        if result.get("idempotent_replay"):
            return result
        credited = self._to_decimal(
            result.get("transaction", {}).get("settled_amount")
            or payload.get("settled_amount")
            or payload.get("amount")
        )
        source_row = await session.scalar(
            select(GoalFundingSourceModel).where(
                GoalFundingSourceModel.goal_id == goal.id,
                GoalFundingSourceModel.source_account_id == source.id,
            )
        )
        if source_row is None:
            source_row = GoalFundingSourceModel(
                ledger_id=ledger_id,
                goal_id=goal.id,
                source_account_id=source.id,
                source_account_name=source.name,
                contributed_amount=Decimal("0"),
                outstanding_amount=Decimal("0"),
            )
            session.add(source_row)
        source_row.contributed_amount += credited
        source_row.outstanding_amount += credited
        await self._record_funding_occurrence(
            session=session,
            ledger_id=ledger_id,
            goal=goal,
            binding_revision=binding.revision_number,
            occurrence_key=idempotency_key,
            movement_kind="contribution",
            transaction_id=str(result["transaction"]["id"]),
        )
        await session.flush()
        return result

    async def _record_funding_occurrence(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        binding_revision: int,
        occurrence_key: str,
        movement_kind: str,
        transaction_id: str,
    ) -> GoalFundingOccurrenceBindingModel:
        transaction_uuid = self._coerce_uuid(transaction_id)
        existing = await session.scalar(
            select(GoalFundingOccurrenceBindingModel).where(
                GoalFundingOccurrenceBindingModel.transaction_id == transaction_uuid
            )
        )
        if existing is not None:
            if (
                existing.goal_id != goal.id
                or existing.occurrence_key != occurrence_key
                or existing.movement_kind != movement_kind
                or existing.binding_revision != binding_revision
            ):
                raise GoalIdempotencyConflictError(
                    "Goal funding occurrence identity conflicts with an existing "
                    "transaction"
                )
            return existing
        identity = await session.scalar(
            select(TransactionSourceIdentityModel).where(
                TransactionSourceIdentityModel.ledger_id == ledger_id,
                TransactionSourceIdentityModel.transaction_id == transaction_uuid,
                TransactionSourceIdentityModel.provider == "goal",
                TransactionSourceIdentityModel.entity_id == str(goal.id),
                TransactionSourceIdentityModel.external_id == occurrence_key,
                TransactionSourceIdentityModel.is_primary.is_(True),
            )
        )
        if identity is None:
            raise RuntimeError(
                "Goal funding transaction has no canonical occurrence identity"
            )
        row = GoalFundingOccurrenceBindingModel(
            ledger_id=ledger_id,
            goal_id=goal.id,
            occurrence_key=occurrence_key,
            movement_kind=movement_kind,
            binding_revision=binding_revision,
            transaction_id=transaction_uuid,
        )
        session.add(row)
        return row

    async def _goal_title(self, session, goal: GoalModel) -> str:
        if goal.current_definition_revision_id is None:
            raise RuntimeError("Goal has no current definition revision")
        title = await session.scalar(
            select(GoalDefinitionRevisionModel.title).where(
                GoalDefinitionRevisionModel.id == goal.current_definition_revision_id
            )
        )
        if not title:
            raise RuntimeError("Goal current definition is unavailable")
        return str(title)

    @staticmethod
    def funding_source_relation(ledger_id, *, goal_ids=None, lifecycle_states=None):
        """Outstanding contributions at their stored Goal/source-account grain."""
        source, binding, goal, definition = (
            GoalFundingSourceModel,
            GoalFundingBindingModel,
            GoalModel,
            GoalDefinitionRevisionModel,
        )
        statement = (
            select(
                cast(source.id, String).label("source_id"),
                cast(source.goal_id, String).label("goal_id"),
                definition.title.label("goal_title"),
                goal.lifecycle_state,
                cast(source.source_account_id, String).label("account_id"),
                source.source_account_name.label("account_name"),
                cast(binding.funding_account_id, String).label("funding_account_id"),
                binding.currency,
                source.contributed_amount,
                source.outstanding_amount,
            )
            .select_from(source)
            .join(goal, goal.id == source.goal_id)
            .join(definition, definition.id == goal.current_definition_revision_id)
            .join(
                binding,
                (binding.goal_id == source.goal_id) & binding.active_binding.is_(True),
            )
            .where(source.ledger_id == ledger_id, source.outstanding_amount > 0)
            .order_by(func.lower(source.source_account_name), source.id)
        )
        if goal_ids is not None:
            statement = statement.where(
                source.goal_id.in_(uuid.UUID(str(i)) for i in goal_ids)
            )
        if lifecycle_states is not None:
            statement = statement.where(goal.lifecycle_state.in_(lifecycle_states))
        return statement

    async def _funding_by_goal_id(
        self,
        session,
        ledger_id,
        goals: list[GoalModel],
    ) -> dict[str, dict[str, Any]]:
        if not goals:
            return {}
        goal_ids = [goal.id for goal in goals]
        bindings = (
            (
                await session.execute(
                    select(GoalFundingBindingModel).where(
                        GoalFundingBindingModel.goal_id.in_(goal_ids),
                        GoalFundingBindingModel.active_binding.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        account_ids = [binding.funding_account_id for binding in bindings]
        accounts = (
            (
                await session.execute(
                    select(AccountModel).where(AccountModel.id.in_(account_ids))
                )
            )
            .scalars()
            .all()
        )
        account_by_id = {account.id: account for account in accounts}
        balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=accounts,
        )
        sources = (
            (
                await session.execute(
                    self.funding_source_relation(ledger_id, goal_ids=goal_ids)
                )
            )
            .mappings()
            .all()
        )
        sources_by_goal: dict[str, list[Any]] = {}
        for source in sources:
            sources_by_goal.setdefault(source["goal_id"], []).append(source)

        result: dict[str, dict[str, Any]] = {}
        current_revision_by_goal = {
            goal.id: goal.current_definition_revision_id for goal in goals
        }
        funding_rules = (
            (
                await session.execute(
                    select(GoalFundingRuleModel).where(
                        GoalFundingRuleModel.definition_revision_id.in_(
                            [
                                revision_id
                                for revision_id in current_revision_by_goal.values()
                                if revision_id is not None
                            ]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        plan_by_revision = {rule.definition_revision_id: rule for rule in funding_rules}
        as_of = ledger_business_date()
        captured_at = datetime.now(UTC)
        evaluator_version = "goal-funding-progress@1"
        for binding in bindings:
            account = account_by_id.get(binding.funding_account_id)
            if account is None:
                continue
            account_balance = balances.get(account.id, Decimal("0"))
            goal_sources = sources_by_goal.get(str(binding.goal_id), [])
            attributed_amount = sum(
                (Decimal(source["outstanding_amount"]) for source in goal_sources),
                start=Decimal("0"),
            )
            include_account_balance = bool(binding.include_account_balance) and (
                binding.funding_mode == "existing"
            )
            current = account_balance if include_account_balance else attributed_amount
            plan = plan_by_revision.get(current_revision_by_goal.get(binding.goal_id))
            if plan is None:
                raise RuntimeError("Active Goal funding binding has no funding plan")
            target = plan.target_amount
            if target is None:
                funding_status = "open_ended"
            elif current >= target:
                funding_status = "funded"
            else:
                funding_status = "below_target"
            source_breakdown = [
                {
                    name: source[name]
                    for name in (
                        "source_id",
                        "account_id",
                        "account_name",
                        "contributed_amount",
                        "outstanding_amount",
                    )
                }
                for source in goal_sources
            ]
            definition_revision_id = current_revision_by_goal.get(binding.goal_id)
            if definition_revision_id is None:
                raise RuntimeError("Active Goal has no current definition revision")
            scope_payload = {
                "scope_kind": "goal_funding_progress",
                "ledger_id": str(ledger_id),
                "goal_id": str(binding.goal_id),
                "definition_revision_id": str(definition_revision_id),
                "binding_revision": binding.revision_number,
                "funding_account_id": str(account.id),
                "currency": account.currency,
                "as_of": as_of.isoformat(),
                "evaluator_version": evaluator_version,
            }
            source_record_key = (
                f"goal-funding-progress:{binding.goal_id}:"
                f"{binding.revision_number}:{as_of.isoformat()}"
            )
            source_revision = scope_fingerprint(
                {
                    "source_record_key": source_record_key,
                    "definition_revision_id": str(definition_revision_id),
                    "funding_account": {
                        "id": str(account.id),
                        "currency": account.currency,
                        "account_balance": format(account_balance, "f"),
                        "attributed_amount": format(attributed_amount, "f"),
                        "include_account_balance": include_account_balance,
                    },
                    "target_amount": (
                        format(Decimal(target), "f") if target is not None else None
                    ),
                    "source_breakdown": [
                        {
                            **item,
                            "contributed_amount": format(
                                item["contributed_amount"], "f"
                            ),
                            "outstanding_amount": format(
                                item["outstanding_amount"], "f"
                            ),
                        }
                        for item in source_breakdown
                    ],
                }
            )
            result[str(binding.goal_id)] = {
                "binding_revision": binding.revision_number,
                "funding_mode": binding.funding_mode,
                "funding_account": {
                    "id": str(account.id),
                    "name": account.name,
                    "currency_code": account.currency,
                    "is_virtual": binding.funding_mode == "virtual",
                    "current_balance": account_balance,
                },
                "current_amount": current,
                "attributed_amount": attributed_amount,
                "include_account_balance": include_account_balance,
                "status": funding_status,
                "source_breakdown": source_breakdown,
                "availability": "available",
                "as_of": as_of,
                "captured_at": captured_at,
                "source_record_key": source_record_key,
                "source_revision": source_revision,
                "scope_payload": scope_payload,
                "scope_fingerprint": scope_fingerprint(scope_payload),
                "evaluator_version": evaluator_version,
            }
        return result
