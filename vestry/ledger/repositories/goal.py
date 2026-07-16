"""Repository for quantified financial goals."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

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
    GoalEvaluationSnapshotModel,
    GoalFundingSourceModel,
    GoalModel,
    GoalSavingsProfileModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance import compute_account_balances

_GOAL_EDITABLE_FIELDS = {
    "title",
    "kind",
    "status",
    "priority",
    "scope_type",
    "scope_ref_id",
    "scope_value",
    "primary_metric",
    "guardrails",
    "target_date",
    "savings",
    "metadata",
}

_PRIORITY_ORDER = {
    "critical": 0,
    "standard": 1,
    "aspirational": 2,
}


class LedgerGoalRepository(LedgerRepositoryBase):
    """Persistent Goal repository."""

    @staticmethod
    def _to_date_or_none(value: Any) -> date | None:
        if value is None or value == "":
            return None
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))

    @staticmethod
    def _json_list(value: Any) -> list[dict[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("guardrails must be a list")
        return [dict(item) for item in value if isinstance(item, dict)]

    @staticmethod
    def _to_dict(
        row: GoalModel,
        *,
        latest_snapshot: dict[str, Any] | None = None,
        savings: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        target_date = row.target_date.isoformat() if row.target_date else None
        return {
            "id": str(row.id),
            "title": row.title,
            "kind": row.kind or "quantified",
            "template_id": row.template_id,
            "status": row.status,
            "priority": row.priority,
            "scope_type": row.scope_type,
            "scope_ref_id": row.scope_ref_id,
            "scope_value": row.scope_value,
            "primary_metric": dict(row.primary_metric or {})
            if row.primary_metric is not None
            else None,
            "guardrails": list(row.guardrails or []),
            "target_date": target_date,
            "savings": savings,
            "metadata": dict(row.metadata_json or {}),
            "latest_snapshot": latest_snapshot,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _snapshot_to_dict(row: GoalEvaluationSnapshotModel) -> dict[str, Any]:
        health_score = row.health_score
        if isinstance(health_score, Decimal):
            health_score = float(health_score)
        return {
            "id": str(row.id),
            "goal_id": str(row.goal_id),
            "ledger_id": str(row.ledger_id),
            "evaluated_at": row.evaluated_at,
            "primary_metric_value": dict(row.primary_metric_value or {}),
            "guardrail_values": list(row.guardrail_values or []),
            "health_score": health_score,
            "status": row.status,
            "blockers": list(row.blockers or []),
            "quant_meta": dict(row.quant_meta or {}),
            "created_at": row.created_at,
        }

    @staticmethod
    def _validate_patch_keys(patch: dict[str, Any]) -> None:
        unknown = sorted(set(patch) - _GOAL_EDITABLE_FIELDS)
        if unknown:
            raise ValueError(f"Unsupported goal fields: {', '.join(unknown)}")

    def _apply_patch(self, row: GoalModel, patch: dict[str, Any]) -> None:
        self._validate_patch_keys(patch)
        for key, value in patch.items():
            if key == "target_date":
                row.target_date = self._to_date_or_none(value)
            elif key == "kind":
                if value != row.kind:
                    raise ValueError("Goal kind cannot be changed after creation")
            elif key == "savings":
                continue
            elif key == "guardrails":
                row.guardrails = self._json_list(value)
            elif key == "metadata":
                row.metadata_json = dict(value or {})
            elif key == "primary_metric":
                row.primary_metric = dict(value) if value is not None else None
            else:
                setattr(row, key, value)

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
                else await LedgerFxService().get_rate(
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

        from vestry.application.services.transaction_write import (
            TransactionWriteService,
        )

        key = str(idempotency_key or "").strip()
        if not key:
            return None
        row = await session.scalar(
            select(TransactionModel).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.idempotency_key == key,
            )
        )
        if row is None:
            return None

        identity_matches = (
            str(row.source_type or "") == "goal"
            and str(row.source_id or "") == str(goal.id)
            and str(row.account_id) == source_account_id
            and str(row.counter_account_id) == destination_account_id
            and Decimal(row.amount) == amount
        )
        if not identity_matches:
            raise ValueError(
                "idempotency_key was already used for a different Goal transfer"
            )

        service = TransactionWriteService()
        response = await service._build_response(session, row)
        transaction = dict(response.get("transaction") or {})
        requested_settlement = payload.get("settled_amount")
        requested_rate = payload.get("executed_fx_rate")
        requested_fee, requested_fee_currency = self._validate_fx_fee_pair(payload)
        posted_fee_is_set = transaction.get("fx_fee_amount") is not None
        requested_fee_is_set = payload.get("fx_fee_amount") is not None
        if requested_fee_is_set != posted_fee_is_set:
            raise ValueError(
                "idempotency_key was already used with a different FX fee"
            )
        if (
            transaction.get("executed_fx_rate") is not None
            and requested_settlement is None
        ) or (
            requested_settlement is not None
            and self._to_decimal(transaction.get("settled_amount"))
            != self._to_decimal(requested_settlement)
        ):
            raise ValueError(
                "idempotency_key was already used with a different settled amount"
            )
        if (
            requested_fee_is_set
            and self._to_decimal(transaction.get("fx_fee_amount"))
            != requested_fee
        ):
            raise ValueError(
                "idempotency_key was already used with a different FX fee"
            )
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

    async def list(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(GoalModel).where(GoalModel.ledger_id == ledger_id)
            if active_only:
                stmt = stmt.where(GoalModel.status == "active")
            rows = (await session.execute(stmt)).scalars().all()
            latest = await self._latest_snapshots_by_goal_id(
                session,
                [row.id for row in rows],
            )
            savings = await self._savings_by_goal_id(session, ledger_id, rows)
            return sorted(
                (
                    self._to_dict(
                        row,
                        latest_snapshot=latest.get(str(row.id)),
                        savings=savings.get(str(row.id)),
                    )
                    for row in rows
                ),
                key=lambda item: (
                    _PRIORITY_ORDER.get(str(item["priority"]), 99),
                    str(item["title"]).lower(),
                ),
            )

    async def get_by_id(self, goal_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            latest = await self._latest_snapshots_by_goal_id(session, [row.id])
            savings = await self._savings_by_goal_id(session, ledger_id, [row])
            return self._to_dict(
                row,
                latest_snapshot=latest.get(str(row.id)),
                savings=savings.get(str(row.id)),
            )

    async def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._validate_patch_keys(
            {k: v for k, v in payload.items() if k != "template_id"}
        )
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = GoalModel(
                ledger_id=ledger_id,
                title=str(payload["title"]),
                template_id=str(payload["template_id"]),
                kind=str(payload.get("kind") or "quantified"),
                status=str(payload.get("status") or "draft"),
                priority=str(payload.get("priority") or "standard"),
                scope_type=str(payload.get("scope_type") or "ledger"),
                scope_ref_id=payload.get("scope_ref_id"),
                scope_value=payload.get("scope_value"),
                primary_metric=(
                    dict(payload["primary_metric"])
                    if payload.get("primary_metric") is not None
                    else None
                ),
                guardrails=self._json_list(payload.get("guardrails")),
                target_date=self._to_date_or_none(payload.get("target_date")),
                metadata_json=dict(payload.get("metadata") or {}),
            )
            session.add(row)
            await session.flush()
            savings_payload = payload.get("savings")
            if row.kind == "savings":
                await self._create_savings_profile(
                    session=session,
                    ledger_id=ledger_id,
                    goal=row,
                    payload=dict(savings_payload or {}),
                )
            savings = await self._savings_by_goal_id(session, ledger_id, [row])
            return self._to_dict(row, savings=savings.get(str(row.id)))

    async def update(
        self,
        goal_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any] | None:
        self._validate_patch_keys(patch)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            if row.kind == "savings":
                if (
                    row.status == "archived"
                    and "status" in patch
                    and patch.get("status") != "archived"
                ):
                    raise ValueError("An archived savings Goal cannot be reactivated")
                if patch.get("status") == "archived":
                    raise ValueError("Use the savings Goal archive endpoint")
                if "primary_metric" in patch or "guardrails" in patch:
                    raise ValueError(
                        "Savings Goals derive progress from their funding account"
                    )
            savings_patch = patch.get("savings")
            if savings_patch is not None:
                if row.kind != "savings":
                    raise ValueError("Only savings goals accept savings fields")
                profile = await session.get(GoalSavingsProfileModel, row.id)
                if profile is None:
                    raise ValueError("Savings profile not found")
                if "target_amount" in savings_patch:
                    value = savings_patch.get("target_amount")
                    if value is None:
                        profile.target_amount = None
                    else:
                        target_amount = validate_currency_amount_precision(
                            self._to_decimal(value),
                            profile.currency,
                        )
                        if target_amount <= 0:
                            raise ValueError("Savings target must be positive")
                        profile.target_amount = target_amount
            self._apply_patch(row, patch)
            await session.flush()
            await session.refresh(row)
            savings = await self._savings_by_goal_id(session, ledger_id, [row])
            return self._to_dict(row, savings=savings.get(str(row.id)))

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
            profile = await session.get(
                GoalSavingsProfileModel,
                goal.id,
                with_for_update=True,
            )
            if (
                goal.kind != "savings"
                or goal.status == "archived"
                or profile is None
                or not profile.active_binding
            ):
                raise ValueError("Goal is not an active savings goal")
            account = await session.get(AccountModel, profile.funding_account_id)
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
                savings = await self._savings_by_goal_id(session, ledger_id, [goal])
                return {
                    "goal": self._to_dict(
                        goal,
                        savings=savings.get(str(goal.id)),
                    ),
                    "transaction": replay.get("transaction", replay),
                }
            transaction = await self._post_contribution_in_session(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                funding_account=account,
                payload=payload,
                idempotency_key=idempotency_key,
            )
            savings = await self._savings_by_goal_id(session, ledger_id, [goal])
            return {
                "goal": self._to_dict(goal, savings=savings.get(str(goal.id))),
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
        from vestry.application.services.transaction_write import (
            TransactionWriteService,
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
            profile = await session.get(
                GoalSavingsProfileModel,
                goal.id,
                with_for_update=True,
            )
            if (
                goal.kind != "savings"
                or goal.status == "archived"
                or profile is None
                or not profile.active_binding
            ):
                raise ValueError("Goal is not an active savings goal")
            funding_account = await session.get(AccountModel, profile.funding_account_id)
            destination = await session.get(
                AccountModel,
                self._coerce_uuid(payload.get("destination_account_id")),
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
                savings = await self._savings_by_goal_id(session, ledger_id, [goal])
                return {
                    "goal": self._to_dict(
                        goal,
                        savings=savings.get(str(goal.id)),
                    ),
                    "transaction": replay.get("transaction", replay),
                }

            transfer_payload: dict[str, Any] = {
                "transaction_type": "transfer",
                "amount": amount,
                "currency": funding_account.currency,
                "date": ledger_business_date().isoformat(),
                "description": f"Release from {goal.title}",
                "source_account_id": str(funding_account.id),
                "destination_account_id": str(destination.id),
                "source_type": "goal",
                "source_id": str(goal.id),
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

            write_service = TransactionWriteService()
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
            transaction = await write_service.create_transaction(
                transfer_payload,
                session=session,
                ledger_id=ledger_id,
            )

            if profile.funding_mode == "virtual" and not transaction.get(
                "idempotent_replay"
            ):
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
                await session.flush()

            savings = await self._savings_by_goal_id(session, ledger_id, [goal])
            return {
                "goal": self._to_dict(goal, savings=savings.get(str(goal.id))),
                "transaction": transaction.get("transaction", transaction),
            }

    async def archive_savings_goal(
        self,
        goal_id: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        from vestry.application.services.transaction_write import (
            TransactionWriteService,
        )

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
            profile = await session.get(
                GoalSavingsProfileModel,
                goal.id,
                with_for_update=True,
            )
            if goal.kind != "savings" or profile is None:
                raise ValueError("Goal is not a savings goal")
            if not profile.active_binding:
                goal.status = "archived"
                savings = await self._savings_by_goal_id(
                    session,
                    ledger_id,
                    [goal],
                )
                return self._to_dict(goal, savings=savings.get(str(goal.id)))

            funding_account = await session.get(AccountModel, profile.funding_account_id)
            if funding_account is None:
                raise ValueError("Goal funding account not found")
            if profile.funding_mode == "virtual":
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
                        "Goal balance does not match its funding provenance; reconcile before archiving"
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
                            f"Replacement account required for source {row.source_account_name}"
                        )
                    leg_override = dict(
                        overrides.get(source_key)
                        or (overrides.get(account_key) if account_key else {})
                        or {}
                    )
                    if self._to_decimal(leg_override.get("fx_fee_amount")) > 0:
                        raise ValueError(
                            "Archive returns cannot charge an additional Goal-account fee"
                        )
                    leg_payload: dict[str, Any] = {
                        "transaction_type": "transfer",
                        "amount": row.outstanding_amount,
                        "currency": funding_account.currency,
                        "date": ledger_business_date().isoformat(),
                        "description": f"Archive {goal.title}: return funds",
                        "source_account_id": str(funding_account.id),
                        "destination_account_id": str(destination.id),
                        "source_type": "goal",
                        "source_id": str(goal.id),
                        "idempotency_key": f"goal:{goal.id}:archive:{source_key}",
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
                    await TransactionWriteService().create_transaction(
                        leg_payload,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    row.outstanding_amount = Decimal("0")

            profile.active_binding = False
            from datetime import datetime, timezone

            profile.closed_at = datetime.now(timezone.utc)
            goal.status = "archived"
            await session.flush()
            savings = await self._savings_by_goal_id(session, ledger_id, [goal])
            return self._to_dict(goal, savings=savings.get(str(goal.id)))

    async def _create_savings_profile(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        payload: dict[str, Any],
    ) -> None:
        funding_mode = str(payload.get("funding_mode") or "")
        if funding_mode not in {"existing", "virtual"}:
            raise ValueError("Savings funding_mode must be existing or virtual")

        if funding_mode == "existing":
            account = await session.get(
                AccountModel,
                self._coerce_uuid(payload.get("existing_account_id")),
            )
            if account is None or account.ledger_id != ledger_id:
                raise ValueError("Funding account not found in ledger")
            if account.type != "asset" or account.is_system:
                raise ValueError("Existing funding account must be a real asset account")
            existing_binding = await session.scalar(
                select(GoalSavingsProfileModel.goal_id).where(
                    GoalSavingsProfileModel.funding_account_id == account.id,
                    GoalSavingsProfileModel.active_binding.is_(True),
                )
            )
            if existing_binding is not None:
                raise ValueError("Funding account already belongs to another savings goal")
        else:
            currency = str(payload.get("currency") or "").strip().upper()
            if len(currency) != 3:
                raise ValueError("Virtual savings account currency is required")
            account = AccountModel(
                ledger_id=ledger_id,
                name=f"{goal.title} savings ({str(goal.id)[:6]})",
                type="asset",
                subtype="goal_savings",
                currency=currency,
                opening_balance=Decimal("0"),
                include_in_net_worth=True,
                notes=f"Virtual savings account for Goal {goal.id}",
                is_system=True,
                system_purpose="goal_savings",
            )
            session.add(account)
            await session.flush()

        target_amount = payload.get("target_amount")
        normalized_target = None
        if target_amount is not None:
            normalized_target = validate_currency_amount_precision(
                self._to_decimal(target_amount),
                account.currency,
            )
            if normalized_target <= 0:
                raise ValueError("Savings target must be positive")
        session.add(
            GoalSavingsProfileModel(
                goal_id=goal.id,
                ledger_id=ledger_id,
                funding_account_id=account.id,
                funding_mode=funding_mode,
                target_amount=normalized_target,
                currency=account.currency,
                active_binding=True,
            )
        )
        await session.flush()

        initial = payload.get("initial_contribution")
        if funding_mode == "virtual" and isinstance(initial, dict):
            await self._post_contribution_in_session(
                session=session,
                ledger_id=ledger_id,
                goal=goal,
                funding_account=account,
                payload=initial,
                idempotency_key=f"goal:{goal.id}:initial",
            )

    async def _post_contribution_in_session(
        self,
        *,
        session,
        ledger_id,
        goal: GoalModel,
        funding_account: AccountModel,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        from vestry.application.services.transaction_write import (
            TransactionWriteService,
        )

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
            "description": f"Contribution to {goal.title}",
            "source_account_id": str(source.id),
            "destination_account_id": str(funding_account.id),
            "source_type": "goal",
            "source_id": str(goal.id),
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

        result = await TransactionWriteService().create_transaction(
            transaction_payload,
            session=session,
            ledger_id=ledger_id,
        )
        if (
            funding_account.system_purpose != "goal_savings"
            or result.get("idempotent_replay")
        ):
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
        await session.flush()
        return result

    async def _savings_by_goal_id(
        self,
        session,
        ledger_id,
        goals: list[GoalModel],
    ) -> dict[str, dict[str, Any]]:
        savings_goals = [goal for goal in goals if goal.kind == "savings"]
        if not savings_goals:
            return {}
        goal_ids = [goal.id for goal in savings_goals]
        profiles = (
            (
                await session.execute(
                    select(GoalSavingsProfileModel).where(
                        GoalSavingsProfileModel.goal_id.in_(goal_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        account_ids = [profile.funding_account_id for profile in profiles]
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
                    select(GoalFundingSourceModel).where(
                        GoalFundingSourceModel.goal_id.in_(goal_ids),
                        GoalFundingSourceModel.outstanding_amount > 0,
                    )
                )
            )
            .scalars()
            .all()
        )
        sources_by_goal: dict[Any, list[GoalFundingSourceModel]] = {}
        for source in sources:
            sources_by_goal.setdefault(source.goal_id, []).append(source)

        result: dict[str, dict[str, Any]] = {}
        for profile in profiles:
            account = account_by_id.get(profile.funding_account_id)
            if account is None:
                continue
            current = balances.get(account.id, Decimal("0"))
            target = profile.target_amount
            percentage = None
            if target is not None and target > 0:
                percentage = min(100.0, float(current / target * 100))
            result[str(profile.goal_id)] = {
                "funding_mode": profile.funding_mode,
                "funding_account": {
                    "id": str(account.id),
                    "name": account.name,
                    "currency_code": account.currency,
                    "is_virtual": profile.funding_mode == "virtual",
                    "current_balance": float(current),
                },
                "target_amount": float(target) if target is not None else None,
                "current_amount": float(current),
                "percentage": percentage,
                "funded": bool(target is not None and current >= target),
                "source_breakdown": [
                    {
                        "source_id": str(source.id),
                        "account_id": (
                            str(source.source_account_id)
                            if source.source_account_id is not None
                            else None
                        ),
                        "account_name": source.source_account_name,
                        "contributed_amount": float(source.contributed_amount),
                        "outstanding_amount": float(source.outstanding_amount),
                    }
                    for source in sorted(
                        sources_by_goal.get(profile.goal_id, []),
                        key=lambda item: item.source_account_name.lower(),
                    )
                ],
            }
        return result

    async def create_evaluation_snapshot(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if goal is None or goal.ledger_id != ledger_id:
                return None
            row = GoalEvaluationSnapshotModel(
                goal_id=goal.id,
                ledger_id=ledger_id,
                primary_metric_value=dict(payload.get("primary_metric_value") or {}),
                guardrail_values=self._json_list(payload.get("guardrail_values")),
                health_score=payload.get("health_score"),
                status=str(payload.get("status") or "unknown"),
                blockers=self._json_list(payload.get("blockers")),
                quant_meta=dict(payload.get("quant_meta") or {}),
            )
            session.add(row)
            await session.flush()
            return self._snapshot_to_dict(row)

    async def _latest_snapshots_by_goal_id(
        self,
        session: Any,
        goal_ids: list[Any],
    ) -> dict[str, dict[str, Any]]:
        if not goal_ids:
            return {}
        stmt = (
            select(GoalEvaluationSnapshotModel)
            .where(GoalEvaluationSnapshotModel.goal_id.in_(goal_ids))
            .order_by(GoalEvaluationSnapshotModel.evaluated_at.desc())
        )
        snapshots = (await session.execute(stmt)).scalars().all()
        latest: dict[str, dict[str, Any]] = {}
        for snapshot in snapshots:
            goal_id = str(snapshot.goal_id)
            if goal_id not in latest:
                latest[goal_id] = self._snapshot_to_dict(snapshot)
        return latest
