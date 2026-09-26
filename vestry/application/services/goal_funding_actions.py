"""Canonical actionability and quote producer for Goal funding commands."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from vestry.application.services.goal_command_contract import (
    GoalExpectedOperationalState,
)
from vestry.application.services.goal_funding_contract import (
    GoalArchiveActionability,
    GoalArchiveFxOverride,
    GoalArchivePreview,
    GoalArchiveReturnLeg,
    GoalArchiveWriteCommand,
    GoalFundingBindingActionability,
    GoalFundsDirection,
    GoalTransferPreview,
    GoalTransferQuote,
    GoalTransferWriteCommand,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    normalize_currency_code,
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.market.tools import MarketDataProvider


class GoalNotFoundError(LookupError):
    """The tenant-scoped Goal does not exist."""


def require_goal_real_asset_account(
    account: dict[str, Any] | None,
    *,
    role: str,
) -> dict[str, Any]:
    """Return one eligible Goal counterparty or fail with the canonical reason."""

    if (
        account is None
        or str(account.get("type") or "") != "asset"
        or bool(account.get("is_system"))
    ):
        raise ValueError(f"{role.capitalize()} must be a real asset account")
    return account


class GoalFundingActionService:
    """Single producer shared by REST and Goal proposal generation."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        goal_repository: LedgerGoalRepository | None = None,
        account_repository: LedgerAccountRepository | None = None,
        fx_service: LedgerFxService | None = None,
    ) -> None:
        self._goals = goal_repository or LedgerGoalRepository(
            market_data_provider=market_data_provider
        )
        self._accounts = account_repository or LedgerAccountRepository(
            market_data_provider=market_data_provider
        )
        self._fx = fx_service or LedgerFxService(
            market_data_provider=market_data_provider
        )

    async def preview_binding(
        self,
        *,
        goal_id: str,
        action: Literal["bind", "rebind", "unbind"],
        funding_mode: Literal["existing", "virtual"] | None = None,
        existing_account_id: str | None = None,
        include_account_balance: bool | None = None,
        funds_disposition: Literal["transfer", "return"] | None = None,
    ) -> GoalFundingBindingActionability:
        """Resolve binding eligibility from the same owners used at execution."""

        if action == "unbind" and (
            funding_mode is not None
            or existing_account_id is not None
            or include_account_balance is not None
            or funds_disposition is not None
        ):
            raise ValueError(
                "Funding unbind preview does not accept a replacement binding"
            )
        if action != "unbind" and funding_mode is None:
            raise ValueError("funding_mode is required for bind and rebind")
        if funding_mode == "existing" and not existing_account_id:
            raise ValueError("existing_account_id is required for existing funding")
        if funding_mode == "virtual" and existing_account_id is not None:
            raise ValueError("existing_account_id is invalid for virtual funding")
        if funding_mode == "virtual" and include_account_balance:
            raise ValueError("include_account_balance is invalid for virtual funding")
        if action == "rebind" and funds_disposition not in {"transfer", "return"}:
            raise ValueError("funds_disposition is required for funding rebind")
        goal = await self._goals.get_by_id(goal_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        definition = dict(goal.get("definition") or {})
        lifecycle_state = str(goal.get("lifecycle_state") or "")
        funding = goal.get("funding")
        current_binding_revision = (
            int(funding.get("binding_revision") or 0)
            if isinstance(funding, dict)
            else None
        )
        current_amount = (
            Decimal(str(funding.get("current_amount") or 0))
            if isinstance(funding, dict)
            else Decimal("0")
        )
        attributed_amount = (
            Decimal(str(funding.get("attributed_amount") or 0))
            if isinstance(funding, dict)
            else Decimal("0")
        )
        expected_state = GoalExpectedOperationalState(
            definition_revision_id=str(definition.get("id") or ""),
            lifecycle_state=lifecycle_state,
            funding_binding_revision=current_binding_revision,
        )
        plan = definition.get("funding_plan")
        plan_currency = (
            normalize_currency_code(str(plan.get("currency") or ""))
            if isinstance(plan, dict)
            else None
        )
        blockers: list[str] = []
        if plan_currency is None:
            blockers.append("Goal definition has no funding plan.")
        if lifecycle_state == "archived":
            blockers.append("Archived Goals cannot change funding bindings.")
        if action == "bind" and isinstance(funding, dict):
            blockers.append("Goal already has an active funding binding.")
        if action == "rebind" and not isinstance(funding, dict):
            blockers.append("Goal has no active funding binding to replace.")
        if action == "unbind" and not isinstance(funding, dict):
            blockers.append("Goal has no active funding binding to remove.")
        if (
            action == "unbind"
            and isinstance(funding, dict)
            and str(funding.get("funding_mode") or "") == "virtual"
            and attributed_amount != 0
        ):
            blockers.append("Release all virtual Goal funds before unbinding.")

        account: dict[str, Any] | None = None
        account_currency: str | None = None
        if funding_mode == "existing" and existing_account_id is not None:
            raw_account = await self._accounts.get_account_by_id(existing_account_id)
            try:
                account = require_goal_real_asset_account(
                    raw_account,
                    role="funding account",
                )
            except ValueError as exc:
                blockers.append(str(exc) + ".")
            if account is not None:
                account_currency = normalize_currency_code(
                    str(account.get("currency_code") or account.get("currency") or "")
                )
                if plan_currency is not None and account_currency != plan_currency:
                    blockers.append(
                        "Funding account currency must match the Goal funding plan."
                    )
                owner = await self._goals.active_funding_binding_owner(
                    existing_account_id
                )
                if owner is not None and owner != goal_id:
                    blockers.append("Funding account already belongs to another Goal.")
                if (
                    action == "rebind"
                    and isinstance(funding, dict)
                    and str((funding.get("funding_account") or {}).get("id") or "")
                    == existing_account_id
                    and str(funding.get("funding_mode") or "") == "existing"
                ):
                    blockers.append("Rebind must select a different funding binding.")

        return GoalFundingBindingActionability(
            goal_id=goal_id,
            goal_title=str(definition.get("title") or goal_id),
            action=action,
            funding_mode=(
                str(funding.get("funding_mode") or "")
                if action == "unbind" and isinstance(funding, dict)
                else funding_mode
            ),
            plan_currency=plan_currency,
            selected_account_id=(
                str(account.get("id") or existing_account_id)
                if account is not None
                else existing_account_id
            ),
            selected_account_name=(
                str(account.get("name") or "") if account is not None else None
            ),
            selected_account_currency=account_currency,
            current_binding_revision=current_binding_revision,
            current_funding_amount=current_amount,
            current_attributed_amount=attributed_amount,
            current_funding_source_revision=(
                str(funding.get("source_revision") or "") or None
                if isinstance(funding, dict)
                else None
            ),
            expected_state=expected_state,
            can_execute=not blockers,
            blockers=blockers,
        )

    async def quote_transfer(
        self,
        *,
        goal_id: str,
        direction: GoalFundsDirection,
        counterparty_account_id: str,
        amount: Decimal,
        settled_amount: Decimal | None = None,
        executed_fx_rate: Decimal | None = None,
        fx_fee_amount: Decimal | None = None,
        fx_fee_currency: str | None = None,
        as_of: date | None = None,
    ) -> GoalTransferQuote:
        """Resolve actionability and freeze a contribution or release quote."""

        if direction not in {"contribution", "release"}:
            raise ValueError("Goal funding direction must be contribution or release")
        goal = await self._goals.get_by_id(goal_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        if str(goal.get("lifecycle_state") or "") == "archived":
            raise ValueError("Goal funding binding is archived")
        funding = goal.get("funding")
        if not isinstance(funding, dict):
            raise ValueError("Goal has no active funding binding")
        funding_account = funding.get("funding_account")
        if not isinstance(funding_account, dict):
            raise ValueError("Goal funding account not found")
        definition = goal.get("definition")
        if not isinstance(definition, dict) or not definition.get("id"):
            raise RuntimeError("Goal current definition is unavailable")
        lifecycle_state = str(goal.get("lifecycle_state") or "")
        funding_id = str(funding_account.get("id") or "")
        if not funding_id:
            raise ValueError("Goal funding account not found")
        counterparty = require_goal_real_asset_account(
            await self._accounts.get_account_by_id(counterparty_account_id),
            role="source" if direction == "contribution" else "destination",
        )

        counterparty_id = str(counterparty.get("id") or counterparty_account_id)
        if funding_id == counterparty_id:
            raise ValueError(
                "Transfer source and destination must be different accounts"
            )

        funding_currency = normalize_currency_code(
            str(funding_account.get("currency_code") or "")
        )
        counterparty_currency = normalize_currency_code(
            str(counterparty.get("currency_code") or counterparty.get("currency") or "")
        )
        if direction == "contribution":
            source = counterparty
            source_id = counterparty_id
            source_currency = counterparty_currency
            source_balance = Decimal(str(counterparty.get("current_balance") or 0))
            destination_id = funding_id
            destination_name = str(funding_account.get("name") or "Goal account")
            destination_currency = funding_currency
        else:
            source = funding_account
            source_id = funding_id
            source_currency = funding_currency
            source_balance = Decimal(str(funding.get("attributed_amount") or 0))
            destination_id = counterparty_id
            destination_name = str(counterparty.get("name") or "Account")
            destination_currency = counterparty_currency

        source_amount = validate_currency_amount_precision(amount, source_currency)
        if source_amount <= 0:
            raise ValueError("Goal transfer amount must be positive")
        fee_amount, fee_currency = self._normalize_fee(
            amount=fx_fee_amount,
            currency=fx_fee_currency,
            debit_currency=source_currency,
        )
        if source_amount + fee_amount > source_balance:
            if direction == "contribution":
                raise ValueError("Contribution exceeds the source account balance")
            raise ValueError("Release exceeds the Goal account balance")

        quote_date = as_of or ledger_business_date()
        cross_currency = source_currency != destination_currency
        system_rate = Decimal("1")
        system_settlement = source_amount
        selected_rate = Decimal("1")
        selected_settlement = source_amount
        settlement_source = "identity"
        rate_source = "identity"
        if cross_currency:
            system_rate = await self._fx.get_rate(
                source_currency,
                destination_currency,
                as_of=quote_date,
            )
            if system_rate <= 0:
                raise ValueError("FX rate must be positive")
            rate_source = "ledger_fx"
            system_settlement = quantize_currency_amount(
                source_amount * system_rate,
                destination_currency,
            )
            selected_rate, selected_settlement, settlement_source = (
                self._select_cross_currency_settlement(
                    amount=source_amount,
                    destination_currency=destination_currency,
                    system_rate=system_rate,
                    settled_amount=settled_amount,
                    executed_fx_rate=executed_fx_rate,
                )
            )
        elif settled_amount is not None or executed_fx_rate is not None:
            raise ValueError(
                "Same-currency Goal transfers cannot carry FX settlement fields"
            )

        return GoalTransferQuote(
            preview=GoalTransferPreview(
                goal_id=goal_id,
                goal_title=str(definition.get("title") or goal_id),
                definition_revision_id=str(definition["id"]),
                lifecycle_state=lifecycle_state,
                binding_revision=int(funding.get("binding_revision") or 0),
                funding_account_id=funding_id,
                funding_amount=Decimal(str(funding.get("current_amount") or 0)),
                direction=direction,
                source_account_id=source_id,
                source_account_name=str(source.get("name") or "Account"),
                source_currency=source_currency,
                source_available_balance=source_balance,
                destination_account_id=destination_id,
                destination_account_name=destination_name,
                destination_currency=destination_currency,
                source_amount=source_amount,
                system_fx_rate=system_rate,
                estimated_settled_amount=system_settlement,
                executed_fx_rate=selected_rate,
                settled_amount=selected_settlement,
                is_cross_currency=cross_currency,
                requires_settlement_confirmation=(
                    cross_currency and settlement_source == "system_quote"
                ),
                rate_source=rate_source,
                settlement_source=settlement_source,
                quote_date=quote_date,
                fx_fee_amount=(fee_amount if fee_currency is not None else None),
                fx_fee_currency=fee_currency,
            ),
            write_payload=GoalTransferWriteCommand(
                goal_id=goal_id,
                direction=direction,
                counterparty_account_id=counterparty_id,
                amount=source_amount,
                expected_definition_revision_id=str(definition["id"]),
                expected_lifecycle_state=lifecycle_state,
                expected_funding_account_id=funding_id,
                expected_binding_revision=int(funding.get("binding_revision") or 0),
                expected_funding_amount=Decimal(
                    str(funding.get("current_amount") or 0)
                ),
                expected_source_available_balance=source_balance,
                expected_source_currency=source_currency,
                expected_destination_currency=destination_currency,
                expected_quote_date=quote_date,
                expected_system_fx_rate=system_rate,
                settled_amount=(selected_settlement if cross_currency else None),
                executed_fx_rate=(selected_rate if cross_currency else None),
                fx_fee_amount=(fee_amount if fee_currency is not None else None),
                fx_fee_currency=fee_currency,
            ),
        )

    async def preview_archive(
        self,
        *,
        goal_id: str,
        replacement_account_ids: Mapping[str, str],
        fx_overrides: (
            Mapping[str, GoalArchiveFxOverride | Mapping[str, Decimal]] | None
        ) = None,
        as_of: date | None = None,
    ) -> GoalArchiveActionability:
        """Resolve every funded-archive return leg and freeze its FX quote."""

        goal = await self._goals.get_by_id(goal_id)
        if goal is None:
            raise GoalNotFoundError(goal_id)
        if str(goal.get("lifecycle_state") or "") == "archived":
            raise ValueError("Goal is already archived")
        funding = goal.get("funding")
        if not isinstance(funding, dict):
            raise ValueError("Goal has no active funding binding")
        funding_account = funding.get("funding_account")
        if not isinstance(funding_account, dict):
            raise ValueError("Goal funding account not found")
        definition = goal.get("definition")
        if not isinstance(definition, dict) or not definition.get("id"):
            raise RuntimeError("Goal current definition is unavailable")
        lifecycle_state = str(goal.get("lifecycle_state") or "")
        funding_id = str(funding_account.get("id") or "")
        if not funding_id:
            raise ValueError("Goal funding account not found")

        funding_mode = str(funding.get("funding_mode") or "")
        currency = normalize_currency_code(
            str(funding_account.get("currency_code") or "")
        )
        current = Decimal(str(funding.get("current_amount") or 0))
        quote_date = as_of or ledger_business_date()
        base_preview = {
            "goal_id": goal_id,
            "goal_title": str(definition.get("title") or goal_id),
            "definition_revision_id": str(definition["id"]),
            "lifecycle_state": lifecycle_state,
            "binding_revision": int(funding.get("binding_revision") or 0),
            "funding_account_id": funding_id,
            "funding_mode": funding_mode,
            "current_amount": current,
            "currency": currency,
            "quote_date": quote_date,
        }
        if funding_mode == "existing":
            return GoalArchiveActionability(
                preview=GoalArchivePreview(
                    **base_preview,
                    can_archive=True,
                    return_legs=[],
                    blockers=[],
                ),
                write_payload=GoalArchiveWriteCommand(
                    goal_id=goal_id,
                    replacement_account_ids={},
                    fx_overrides={},
                    expected_definition_revision_id=str(definition["id"]),
                    expected_lifecycle_state=lifecycle_state,
                    expected_funding_account_id=funding_id,
                    expected_binding_revision=int(funding.get("binding_revision") or 0),
                    expected_funding_amount=current,
                    expected_source_outstanding_amounts={},
                    expected_replacement_currencies={},
                    expected_quote_date=quote_date,
                    expected_system_fx_rates={},
                ),
            )
        if funding_mode != "virtual":
            raise ValueError("Goal funding mode is invalid")

        sources = [
            dict(source)
            for source in funding.get("source_breakdown") or []
            if isinstance(source, dict)
        ]
        attributed = sum(
            (Decimal(str(source.get("outstanding_amount") or 0)) for source in sources),
            start=Decimal("0"),
        )
        blockers: list[str] = []
        if current != attributed:
            blockers.append(
                "Goal balance does not match its funding sources; "
                "reconcile it before archiving."
            )

        return_legs: list[GoalArchiveReturnLeg] = []
        resolved_replacements: dict[str, str] = {}
        replacement_currencies: dict[str, str] = {}
        system_fx_rates: dict[str, Decimal] = {}
        frozen_fx: dict[str, GoalArchiveFxOverride] = {}
        provided_fx = dict(fx_overrides or {})
        consumed_replacement_keys: set[str] = set()
        consumed_fx_keys: set[str] = set()
        for source in sources:
            source_id = str(source.get("source_id") or "")
            original_account_id = (
                str(source["account_id"])
                if source.get("account_id") is not None
                else None
            )
            original_name = str(source.get("account_name") or "Funding source")
            source_destination = replacement_account_ids.get(source_id)
            account_destination = (
                replacement_account_ids.get(original_account_id)
                if original_account_id
                else None
            )
            if (
                source_destination
                and account_destination
                and source_destination != account_destination
            ):
                raise ValueError(
                    f"Conflicting replacement accounts for Goal source {source_id}"
                )
            if source_id in replacement_account_ids:
                consumed_replacement_keys.add(source_id)
            if (
                original_account_id is not None
                and original_account_id in replacement_account_ids
            ):
                consumed_replacement_keys.add(original_account_id)
            destination_candidate = (
                source_destination or account_destination or original_account_id
            )
            source_fx = provided_fx.get(source_id)
            account_fx = (
                provided_fx.get(original_account_id) if original_account_id else None
            )
            if (
                source_fx is not None
                and account_fx is not None
                and GoalArchiveFxOverride.model_validate(source_fx)
                != GoalArchiveFxOverride.model_validate(account_fx)
            ):
                raise ValueError(
                    f"Conflicting FX overrides for Goal source {source_id}"
                )
            if source_id in provided_fx:
                consumed_fx_keys.add(source_id)
            if original_account_id is not None and original_account_id in provided_fx:
                consumed_fx_keys.add(original_account_id)
            raw_fx = source_fx if source_fx is not None else account_fx
            selected_override = (
                GoalArchiveFxOverride.model_validate(raw_fx)
                if raw_fx is not None
                else None
            )
            destination = (
                await self._accounts.get_account_by_id(destination_candidate)
                if destination_candidate
                else None
            )
            destination_is_real_asset = destination is not None
            if destination is not None:
                try:
                    destination = require_goal_real_asset_account(
                        destination,
                        role="replacement destination",
                    )
                except ValueError:
                    destination_is_real_asset = False
            amount = Decimal(str(source.get("outstanding_amount") or 0))
            if not destination_is_real_asset:
                blockers.append(f"Choose a replacement account for {original_name}.")
                return_legs.append(
                    GoalArchiveReturnLeg(
                        source_id=source_id,
                        original_account_id=original_account_id,
                        original_account_name=original_name,
                        source_amount=amount,
                        source_currency=currency,
                        requires_replacement=True,
                    )
                )
                continue

            destination_id = str(destination.get("id") or destination_candidate or "")
            if destination_id == str(funding_account.get("id") or ""):
                raise ValueError(
                    "Archive return destination cannot be the Goal account"
                )
            destination_currency = normalize_currency_code(
                str(
                    destination.get("currency_code")
                    or destination.get("currency")
                    or ""
                )
            )
            cross_currency = currency != destination_currency
            system_rate = Decimal("1")
            if cross_currency:
                system_rate = await self._fx.get_rate(
                    currency,
                    destination_currency,
                    as_of=quote_date,
                )
                if system_rate <= 0:
                    raise ValueError("FX rate must be positive")
            estimated = quantize_currency_amount(
                amount * system_rate,
                destination_currency,
            )
            if cross_currency:
                selected_rate, selected_settlement, settlement_source = (
                    self._select_cross_currency_settlement(
                        amount=amount,
                        destination_currency=destination_currency,
                        system_rate=system_rate,
                        settled_amount=(
                            selected_override.settled_amount
                            if selected_override is not None
                            else None
                        ),
                        executed_fx_rate=(
                            selected_override.executed_fx_rate
                            if selected_override is not None
                            else None
                        ),
                    )
                )
            else:
                if selected_override is not None:
                    raise ValueError(
                        "Same-currency Goal archive legs cannot carry FX overrides"
                    )
                selected_rate = Decimal("1")
                selected_settlement = amount
                settlement_source = "identity"
            resolved_replacements[source_id] = destination_id
            replacement_currencies[source_id] = destination_currency
            system_fx_rates[source_id] = system_rate
            if cross_currency:
                frozen_fx[source_id] = GoalArchiveFxOverride(
                    settled_amount=selected_settlement,
                    executed_fx_rate=selected_rate,
                )
            return_legs.append(
                GoalArchiveReturnLeg(
                    source_id=source_id,
                    original_account_id=original_account_id,
                    original_account_name=original_name,
                    destination_account_id=destination_id,
                    destination_account_name=str(destination.get("name") or "Account"),
                    source_amount=amount,
                    source_currency=currency,
                    destination_currency=destination_currency,
                    system_fx_rate=system_rate,
                    estimated_settled_amount=estimated,
                    executed_fx_rate=selected_rate,
                    settled_amount=selected_settlement,
                    settlement_source=settlement_source,
                    is_cross_currency=cross_currency,
                    requires_settlement_confirmation=(
                        cross_currency and settlement_source == "system_quote"
                    ),
                    requires_replacement=False,
                )
            )

        unknown_replacements = sorted(
            set(replacement_account_ids) - consumed_replacement_keys
        )
        if unknown_replacements:
            raise ValueError(
                "Replacement accounts reference unknown Goal funding sources: "
                + ", ".join(unknown_replacements)
            )
        unknown_fx = sorted(set(provided_fx) - consumed_fx_keys)
        if unknown_fx:
            raise ValueError(
                "FX overrides reference unknown Goal funding sources: "
                + ", ".join(unknown_fx)
            )

        return GoalArchiveActionability(
            preview=GoalArchivePreview(
                **base_preview,
                can_archive=not blockers,
                return_legs=return_legs,
                blockers=blockers,
            ),
            write_payload=(
                None
                if blockers
                else GoalArchiveWriteCommand(
                    goal_id=goal_id,
                    replacement_account_ids=resolved_replacements,
                    fx_overrides=frozen_fx,
                    expected_definition_revision_id=str(definition["id"]),
                    expected_lifecycle_state=lifecycle_state,
                    expected_funding_account_id=funding_id,
                    expected_binding_revision=int(funding.get("binding_revision") or 0),
                    expected_funding_amount=current,
                    expected_source_outstanding_amounts={
                        str(source.get("source_id") or ""): Decimal(
                            str(source.get("outstanding_amount") or 0)
                        )
                        for source in sources
                    },
                    expected_replacement_currencies=replacement_currencies,
                    expected_quote_date=quote_date,
                    expected_system_fx_rates=system_fx_rates,
                )
            ),
        )

    async def execute_transfer(
        self,
        command: GoalTransferWriteCommand,
        *,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Atomically validate frozen identity and post a Goal transfer."""

        key = str(idempotency_key).strip()
        if not key:
            raise ValueError("idempotency_key is required")
        payload: dict[str, Any] = dict(command.executable_payload())
        goal_id = str(payload.pop("goal_id"))
        payload["idempotency_key"] = key
        payload["_expected_goal_funding"] = command.model_dump(
            mode="python",
            include={
                "expected_definition_revision_id",
                "expected_lifecycle_state",
                "expected_funding_account_id",
                "expected_binding_revision",
                "expected_funding_amount",
                "expected_source_available_balance",
                "expected_source_currency",
                "expected_destination_currency",
                "expected_quote_date",
                "expected_system_fx_rate",
            },
        )
        if command.direction == "contribution":
            result = await self._goals.contribute(goal_id, payload)
        else:
            result = await self._goals.release(goal_id, payload)
        if result is None:
            raise GoalNotFoundError(goal_id)
        return result

    async def execute_archive(
        self,
        command: GoalArchiveWriteCommand,
        *,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Atomically validate frozen funded-archive identity and execute it."""

        payload: dict[str, Any] = dict(command.executable_payload())
        goal_id = str(payload.pop("goal_id"))
        key = str(idempotency_key).strip()
        if not key:
            raise ValueError("idempotency_key is required")
        payload["idempotency_key"] = key
        payload["_expected_goal_funding"] = command.model_dump(
            mode="python",
            include={
                "expected_definition_revision_id",
                "expected_lifecycle_state",
                "expected_funding_account_id",
                "expected_binding_revision",
                "expected_funding_amount",
                "expected_source_outstanding_amounts",
                "expected_replacement_currencies",
                "expected_quote_date",
                "expected_system_fx_rates",
            },
        )
        result = await self._goals.archive_funded_goal(goal_id, payload)
        if result is None:
            raise GoalNotFoundError(goal_id)
        return result

    @staticmethod
    def _normalize_fee(
        *,
        amount: Decimal | None,
        currency: str | None,
        debit_currency: str,
    ) -> tuple[Decimal, str | None]:
        if (amount is None) != (currency is None):
            raise ValueError(
                "fx_fee_amount and fx_fee_currency must be provided together"
            )
        if amount is None:
            return Decimal("0"), None
        normalized_currency = normalize_currency_code(str(currency))
        if normalized_currency != debit_currency:
            raise ValueError("FX fee must use the debited account currency")
        normalized_amount = validate_currency_amount_precision(
            amount,
            normalized_currency,
        )
        if normalized_amount < 0:
            raise ValueError("FX fee cannot be negative")
        return normalized_amount, normalized_currency

    @staticmethod
    def _select_cross_currency_settlement(
        *,
        amount: Decimal,
        destination_currency: str,
        system_rate: Decimal,
        settled_amount: Decimal | None,
        executed_fx_rate: Decimal | None,
    ) -> tuple[Decimal, Decimal, str]:
        if settled_amount is None:
            selected_rate = executed_fx_rate or system_rate
            if selected_rate <= 0:
                raise ValueError("FX rate must be positive")
            selected_settlement = quantize_currency_amount(
                amount * selected_rate,
                destination_currency,
            )
            return (
                selected_rate,
                selected_settlement,
                "user_rate_override"
                if executed_fx_rate is not None
                else "system_quote",
            )

        selected_settlement = validate_currency_amount_precision(
            settled_amount,
            destination_currency,
        )
        if selected_settlement <= 0:
            raise ValueError("settled_amount must be positive")
        if executed_fx_rate is not None:
            if executed_fx_rate <= 0:
                raise ValueError("FX rate must be positive")
            expected = quantize_currency_amount(
                amount * executed_fx_rate,
                destination_currency,
            )
            if expected != selected_settlement:
                raise ValueError("executed_fx_rate does not match settled_amount")
            return executed_fx_rate, selected_settlement, "user_settlement_override"
        derived_rate = (selected_settlement / amount).quantize(Decimal("0.0000000001"))
        return derived_rate, selected_settlement, "user_settlement_override"
