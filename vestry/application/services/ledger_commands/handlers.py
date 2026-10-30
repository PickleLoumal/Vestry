"""Canonical command executors and revision policies, independent of tool transport."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from functools import partial
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.application.services.category_commands import (
    category_revision_content,
    execute_category_change,
    normalize_category_payload,
    patch_category_payload,
)
from vestry.application.services.credit_card_payment import (
    CreditCardPaymentActionCommand,
    CreditCardPaymentService,
)
from vestry.application.services.credit_card_statement_control import (
    execute_statement_control,
    normalize_statement_control,
)
from vestry.application.services.goal_funding_actions import GoalFundingActionService
from vestry.application.services.goal_funding_contract import (
    GoalArchiveWriteCommand,
)
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.subscription import (
    LedgerSubscriptionRepository,
)
from vestry.market.tools import MarketDataProvider
from vestry.presentation.schemas.goals import (
    GoalArchiveRequest,
    GoalResponse,
)

from .context import require_command_execution
from .models import CommandHandlers
from .support import (
    PROPOSAL_EDITABLE_FIELDS,
    _account_change_request,
    _assert_goal_lifecycle_proposal_fresh,
    _budget_plan_revision_content,
    _goal_command_execution_result,
    _goal_exact_json_value,
    _goal_funding_binding_revision_content,
    _goal_lifecycle_revision_content,
    _goal_operational_state,
    _goal_revision_content,
    _goal_transfer_command,
    _installment_revision_content,
    _normalize_budget_plan_payload,
    _normalize_create_goal_patched_payload,
    _normalize_create_goal_payload,
    _normalize_credit_card_payment_payload,
    _normalize_goal_archive_payload,
    _normalize_goal_contribution_payload,
    _normalize_goal_definition_revision_patched_payload,
    _normalize_goal_definition_revision_payload,
    _normalize_goal_funding_bind_payload,
    _normalize_goal_funding_binding_patched_payload,
    _normalize_goal_funding_rebind_payload,
    _normalize_goal_funding_unbind_payload,
    _normalize_goal_lifecycle_patched_payload,
    _normalize_goal_lifecycle_payload,
    _normalize_goal_release_payload,
    _normalize_installment_patched_payload,
    _normalize_installment_payload,
    _normalize_subscription_payload,
    _normalize_transaction_change,
    _normalize_transaction_patched_payload,
    _normalize_transaction_payload,
    _normalize_update_subscription_payload,
    _patch_transaction_change,
    _revision_patch,
    _subscription_revision_content,
    _subscription_update_revision_content,
    _transaction_change_content,
    _transaction_revision_content,
    _validate_goal_definition_catalog,
    _validate_subscription_update_patch,
    _validate_subscription_update_patch_references,
)


def build_command_handlers(
    *, market_data_provider: MarketDataProvider
) -> CommandHandlers:
    async def _revise_transaction(payload: dict[str, Any]) -> dict[str, Any]:
        execution = require_command_execution()
        if execution.session is None:
            raise RuntimeError(
                "Ledger proposal approval requires a PostgreSQL unit of work"
            )
        return await LedgerTransactionModule(
            market_data_provider=market_data_provider
        ).revise(
            payload["transaction_id"],
            {
                **_revision_patch(payload),
                "expected_journal_entry_id": payload["expected_journal_entry_id"],
            },
            session=execution.session,
        )

    async def _create_transaction(payload: dict[str, Any]) -> dict[str, Any]:
        execution = require_command_execution()
        if execution.session is None:
            raise RuntimeError(
                "Ledger proposal approval requires a PostgreSQL unit of work"
            )
        return await LedgerTransactionModule(
            market_data_provider=market_data_provider
        ).create(dict(payload), session=execution.session)

    async def _save_budget_plan(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerBudgetRepository(market_data_provider=market_data_provider)
        source_revision = str(payload.get("_base_source_revision") or "").strip()
        scope_fingerprint = str(payload.get("_scope_fingerprint") or "").strip()
        raw_as_of = str(payload.get("_as_of") or "").strip()
        if not source_revision or not scope_fingerprint or (not raw_as_of):
            raise ValueError(
                "Budget proposal lacks source provenance; create a fresh proposal"
            )
        return await repo.save_plan_if_revision(
            scope=str(payload["scope"]),
            month=str(payload["month"]),
            total_amount=Decimal(str(payload["total_amount"])),
            currency=str(payload.get("currency") or ""),
            expected_source_revision=source_revision,
            expected_scope_fingerprint=scope_fingerprint,
            as_of_date=date.fromisoformat(raw_as_of),
            allocations=[
                {**row, "amount": Decimal(str(row["amount"]))}
                for row in list(payload.get("allocations") or [])
            ],
            tag_allocations=[
                {**row, "amount": Decimal(str(row["amount"]))}
                for row in list(payload.get("tag_allocations") or [])
            ],
        )

    async def _account_change(payload: dict[str, Any]) -> dict[str, Any]:
        execution = require_command_execution()
        if execution.session is None or not execution.actor:
            raise RuntimeError(
                "Account approval requires an actor and PostgreSQL unit of work"
            )
        repo = LedgerAccountRepository(
            market_data_provider=market_data_provider, owner_user_id=execution.actor
        )
        action = str(payload["action"])
        account_id = str(payload.get("account_id") or "")
        if action == "delete":
            if not await repo.delete_account(account_id):
                raise ValueError("Account not found")
            return {"account_id": account_id, "deleted": True}
        request = _account_change_request(action, dict(payload["fields"]))
        fields = request.model_dump(mode="python", exclude_unset=action == "update")
        if action == "create":
            account = await repo.create_account(**fields)
        elif action == "update":
            account = await repo.update_account(account_id=account_id, **fields)
            if account is None:
                raise ValueError("Account not found")
        else:
            raise ValueError("Unknown account action")
        return {
            "account": to_jsonable_python(account),
            "fields": request.model_dump(mode="json", exclude_unset=action == "update"),
        }

    async def _repair_ledger_history(payload: dict[str, Any]) -> dict[str, Any]:
        from vestry.application.services.ledger_history_repair import (
            LedgerHistoryRepairService,
        )

        execution = require_command_execution()
        return await LedgerHistoryRepairService(
            payload["ledger_id"],
            owner_user_id=execution.actor,
            market_data_provider=market_data_provider,
        ).execute(payload)

    async def _reconcile_account_balance(payload: dict[str, Any]) -> dict[str, Any]:
        execution = require_command_execution()
        if execution.session is None:
            raise RuntimeError(
                "Account reconciliation approval requires a PostgreSQL unit of work"
            )
        return await AccountReconciliationService(
            market_data_provider=market_data_provider, owner_user_id=execution.actor
        ).apply_target_balance(
            account_id=str(payload["account_id"]),
            target_balance=str(payload["target_balance"]),
            currency=str(payload["currency"]),
            expected_current_balance=str(payload["expected_current_balance"]),
            expected_source_revision=str(payload["expected_source_revision"]),
            expected_ledger_id=str(payload["ledger_id"]),
            idempotency_key=str(payload["idempotency_key"]),
            transaction_date=date.fromisoformat(str(payload["transaction_date"])),
            notes=str(payload["notes"]) if payload.get("notes") is not None else None,
            trigger_source=str(payload["trigger_source"]),
            session=execution.session,
        )

    async def _create_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository(market_data_provider=market_data_provider)
        source_url = (
            str(payload["source_url"])
            if payload.get("source_url") is not None
            else None
        )
        icon_identity = await resolve_subscription_icon(
            str(payload["name"]), source_url
        )
        return await repo.create(
            name=str(payload["name"]),
            source_url=source_url,
            icon_source=icon_identity.icon_source,
            icon_key=icon_identity.icon_key,
            icon_url=icon_identity.icon_url,
            amount=Decimal(str(payload["amount"])),
            currency=str(payload.get("currency") or ""),
            schedule=dict(payload["schedule"]),
            category_id=str(payload["category_id"])
            if payload.get("category_id") is not None
            else None,
            account_id=str(payload["account_id"]),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            as_of=date.fromisoformat(str(payload["as_of"])),
        )

    async def _subscription_update_patch(payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("patch") is None:
            return {}
        patch = _validate_subscription_update_patch(payload.get("patch"))
        await _validate_subscription_update_patch_references(
            patch, market_data_provider=market_data_provider
        )
        if "amount" in patch:
            patch["amount"] = Decimal(str(patch["amount"]))
        return patch

    async def _update_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        subscription_id = str(payload["subscription_id"])
        repo = LedgerSubscriptionRepository(market_data_provider=market_data_provider)
        patch = await _subscription_update_patch(payload)
        as_of = date.fromisoformat(str(payload["as_of"]))
        if "name" in patch or "source_url" in patch:
            existing = await repo.get_by_id(subscription_id, as_of=as_of)
            if existing is None:
                raise ValueError("Subscription not found")
            icon_identity = await resolve_subscription_icon(
                str(patch.get("name") or existing["name"]),
                str(patch["source_url"])
                if patch.get("source_url") is not None
                else patch.get("source_url", existing.get("source_url")),
            )
            patch.update(
                {
                    "icon_source": icon_identity.icon_source,
                    "icon_key": icon_identity.icon_key,
                    "icon_url": icon_identity.icon_url,
                }
            )
        result = await repo.update(
            subscription_id,
            expected_version=int(payload["expected_version"]),
            as_of=as_of,
            patch=patch,
            active=payload.get("active"),
            schedule_change=dict(payload["schedule_change"])
            if payload.get("schedule_change") is not None
            else None,
        )
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _delete_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository(market_data_provider=market_data_provider)
        subscription_id = str(payload["subscription_id"])
        deleted = await repo.delete(
            subscription_id, expected_version=int(payload["expected_version"])
        )
        if not deleted:
            raise ValueError("Subscription not found")
        return {"success": True}

    async def _create_installment(payload: dict[str, Any]) -> dict[str, Any]:
        return await InstallmentLifecycle(
            market_data_provider=market_data_provider
        ).create(InstallmentCommand.from_mapping(payload))

    async def _create_goal(payload: dict[str, Any]) -> dict[str, Any]:
        _validate_goal_definition_catalog(payload)
        repo = LedgerGoalRepository(market_data_provider=market_data_provider)
        normalized = payload
        command = {
            "idempotency_key": normalized["idempotency_key"],
            "definition": normalized["definition"],
        }
        row = await repo.create(command)
        result = _goal_command_execution_result(row)
        if normalized.get("funding_binding") is not None:
            bound = await repo.bind_funding(
                row["id"],
                {
                    **normalized["funding_binding"],
                    "expected_state": _goal_operational_state(row),
                    "idempotency_key": normalized["idempotency_key"] + ":bind",
                },
            )
            if bound is None:
                raise ValueError("Goal not found during funding binding")
            result["goal"] = _goal_command_execution_result(bound)["goal"]
        return result

    async def _revise_goal_definition(payload: dict[str, Any]) -> dict[str, Any]:
        _validate_goal_definition_catalog(payload)
        repo = LedgerGoalRepository(market_data_provider=market_data_provider)
        normalized = payload
        result = await repo.create_definition_revision(
            str(normalized["goal_id"]),
            dict(normalized["definition"]),
            idempotency_key=str(normalized["idempotency_key"]),
            expected_state=dict(normalized["expected_state"]),
        )
        if result is None:
            raise ValueError("Goal not found")
        return _goal_command_execution_result(result)

    async def _transition_goal_lifecycle(payload: dict[str, Any]) -> dict[str, Any]:
        await _assert_goal_lifecycle_proposal_fresh(
            payload, market_data_provider=market_data_provider
        )
        normalized = payload
        result = await LedgerGoalRepository(
            market_data_provider=market_data_provider
        ).transition_lifecycle(
            str(normalized["goal_id"]),
            to_state=str(normalized["to_state"]),
            reason=normalized.get("reason"),
            idempotency_key=str(normalized["idempotency_key"]),
            expected_state=dict(normalized["expected_state"]),
        )
        if result is None:
            raise ValueError("Goal not found")
        return _goal_command_execution_result(result)

    async def _bind_goal_funding(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        result = await LedgerGoalRepository(
            market_data_provider=market_data_provider
        ).bind_funding(
            str(normalized["goal_id"]),
            {
                key: value
                for key, value in normalized.items()
                if key not in {"goal_id", "action"}
            },
        )
        if result is None:
            raise ValueError("Goal not found")
        return _goal_command_execution_result(result)

    async def _rebind_goal_funding(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        result = await LedgerGoalRepository(
            market_data_provider=market_data_provider
        ).rebind_funding(
            str(normalized["goal_id"]),
            {
                key: value
                for key, value in normalized.items()
                if key not in {"goal_id", "action"}
            },
        )
        if result is None:
            raise ValueError("Goal not found")
        return _goal_command_execution_result(result)

    async def _unbind_goal_funding(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        result = await LedgerGoalRepository(
            market_data_provider=market_data_provider
        ).unbind_funding(
            str(normalized["goal_id"]),
            reason=normalized.get("reason"),
            idempotency_key=str(normalized["idempotency_key"]),
            expected_state=dict(normalized["expected_state"]),
        )
        if result is None:
            raise ValueError("Goal not found")
        return _goal_command_execution_result(result)

    async def _contribute_goal_funds(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        command = _goal_transfer_command(normalized, direction="contribution")
        result = await GoalFundingActionService(
            market_data_provider=market_data_provider
        ).execute_transfer(command, idempotency_key=str(normalized["idempotency_key"]))
        return {
            "goal": GoalResponse.model_validate(result.get("goal")).model_dump(
                mode="json"
            ),
            "transaction": _goal_exact_json_value(
                dict(result.get("transaction") or {})
            ),
        }

    async def _release_goal_funds(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        command = _goal_transfer_command(normalized, direction="release")
        result = await GoalFundingActionService(
            market_data_provider=market_data_provider
        ).execute_transfer(command, idempotency_key=str(normalized["idempotency_key"]))
        return {
            "goal": GoalResponse.model_validate(result.get("goal")).model_dump(
                mode="json"
            ),
            "transaction": _goal_exact_json_value(
                dict(result.get("transaction") or {})
            ),
        }

    async def _archive_goal(payload: dict[str, Any]) -> dict[str, Any]:
        normalized = payload
        request = GoalArchiveRequest.model_validate(normalized)
        command = GoalArchiveWriteCommand.model_validate(
            request.write_payload.model_dump(mode="python")
        )
        result = await GoalFundingActionService(
            market_data_provider=market_data_provider
        ).execute_archive(command, idempotency_key=request.idempotency_key)
        return _goal_command_execution_result(result)

    async def _pay_credit_card_statement(payload: dict[str, Any]) -> dict[str, Any]:
        command = CreditCardPaymentActionCommand.model_validate(payload)
        payload = command.model_dump(mode="json")
        raw_custom_amount = payload.get("custom_amount")
        raw_funding_amount = payload.get("funding_amount")
        return await CreditCardPaymentService(
            market_data_provider=market_data_provider
        ).pay_statement(
            account_id=str(payload["account_id"]),
            statement_id=str(payload["statement_id"]),
            mode=str(payload["mode"]),
            custom_amount=None
            if raw_custom_amount is None
            else Decimal(str(raw_custom_amount)),
            funding_account_id=str(payload["funding_account_id"]),
            funding_amount=None
            if raw_funding_amount is None
            else Decimal(str(raw_funding_amount)),
            payment_date=date.fromisoformat(str(payload["payment_date"])),
            idempotency_key=str(payload["idempotency_key"]),
            approved_payment_amount=Decimal(str(payload["approved_payment_amount"])),
            expected_snapshot_fingerprint=str(payload["expected_snapshot_fingerprint"]),
            expected_card_currency=str(payload["card_currency"]),
            expected_funding_currency=str(payload["funding_currency"]),
            expected_funding_balance=Decimal(str(payload["funding_balance"])),
            expected_options_scope=dict(payload["payment_options_scope"]),
        )

    return CommandHandlers(
        executors={
            "category_change": execute_category_change,
            "create_transaction": _create_transaction,
            "revise_transaction": _revise_transaction,
            "reconcile_account_balance": _reconcile_account_balance,
            "repair_ledger_history": _repair_ledger_history,
            "account_change": _account_change,
            "save_budget_plan": _save_budget_plan,
            "create_subscription": _create_subscription,
            "update_subscription": _update_subscription,
            "delete_subscription": _delete_subscription,
            "create_installment": _create_installment,
            "create_goal": _create_goal,
            "revise_goal_definition": _revise_goal_definition,
            "transition_goal_lifecycle": _transition_goal_lifecycle,
            "bind_goal_funding": _bind_goal_funding,
            "rebind_goal_funding": _rebind_goal_funding,
            "unbind_goal_funding": _unbind_goal_funding,
            "contribute_goal_funds": _contribute_goal_funds,
            "release_goal_funds": _release_goal_funds,
            "archive_goal": _archive_goal,
            "pay_credit_card_statement": _pay_credit_card_statement,
            "set_credit_card_statement_control": execute_statement_control,
        },
        revision_builders={
            "revise_transaction": partial(
                _transaction_change_content, market_data_provider=market_data_provider
            ),
            "category_change": category_revision_content,
            "create_transaction": partial(
                _transaction_revision_content, market_data_provider=market_data_provider
            ),
            "save_budget_plan": _budget_plan_revision_content,
            "create_subscription": partial(
                _subscription_revision_content,
                market_data_provider=market_data_provider,
            ),
            "update_subscription": partial(
                _subscription_update_revision_content,
                market_data_provider=market_data_provider,
            ),
            "create_installment": partial(
                _installment_revision_content, market_data_provider=market_data_provider
            ),
            "create_goal": partial(
                _goal_revision_content, market_data_provider=market_data_provider
            ),
            "revise_goal_definition": partial(
                _goal_revision_content, market_data_provider=market_data_provider
            ),
            "transition_goal_lifecycle": partial(
                _goal_lifecycle_revision_content,
                market_data_provider=market_data_provider,
            ),
            "bind_goal_funding": partial(
                _goal_funding_binding_revision_content,
                market_data_provider=market_data_provider,
            ),
            "rebind_goal_funding": partial(
                _goal_funding_binding_revision_content,
                market_data_provider=market_data_provider,
            ),
            "unbind_goal_funding": partial(
                _goal_funding_binding_revision_content,
                market_data_provider=market_data_provider,
            ),
        },
        payload_normalizers={
            "revise_transaction": _normalize_transaction_change,
            "category_change": normalize_category_payload,
            "create_transaction": partial(
                _normalize_transaction_payload,
                market_data_provider=market_data_provider,
            ),
            "save_budget_plan": _normalize_budget_plan_payload,
            "create_subscription": partial(
                _normalize_subscription_payload,
                market_data_provider=market_data_provider,
            ),
            "update_subscription": partial(
                _normalize_update_subscription_payload,
                market_data_provider=market_data_provider,
            ),
            "create_installment": partial(
                _normalize_installment_payload,
                market_data_provider=market_data_provider,
            ),
            "create_goal": _normalize_create_goal_payload,
            "revise_goal_definition": partial(
                _normalize_goal_definition_revision_payload,
                market_data_provider=market_data_provider,
            ),
            "transition_goal_lifecycle": partial(
                _normalize_goal_lifecycle_payload,
                market_data_provider=market_data_provider,
            ),
            "bind_goal_funding": partial(
                _normalize_goal_funding_bind_payload,
                market_data_provider=market_data_provider,
            ),
            "rebind_goal_funding": partial(
                _normalize_goal_funding_rebind_payload,
                market_data_provider=market_data_provider,
            ),
            "unbind_goal_funding": partial(
                _normalize_goal_funding_unbind_payload,
                market_data_provider=market_data_provider,
            ),
            "contribute_goal_funds": _normalize_goal_contribution_payload,
            "release_goal_funds": _normalize_goal_release_payload,
            "archive_goal": _normalize_goal_archive_payload,
            "pay_credit_card_statement": _normalize_credit_card_payment_payload,
            "set_credit_card_statement_control": normalize_statement_control,
        },
        payload_patch_normalizers={
            "revise_transaction": partial(
                _patch_transaction_change, market_data_provider=market_data_provider
            ),
            "category_change": patch_category_payload,
            "create_transaction": partial(
                _normalize_transaction_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "create_installment": partial(
                _normalize_installment_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "create_goal": _normalize_create_goal_patched_payload,
            "revise_goal_definition": partial(
                _normalize_goal_definition_revision_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "transition_goal_lifecycle": partial(
                _normalize_goal_lifecycle_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "bind_goal_funding": partial(
                _normalize_goal_funding_binding_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "rebind_goal_funding": partial(
                _normalize_goal_funding_binding_patched_payload,
                market_data_provider=market_data_provider,
            ),
            "unbind_goal_funding": partial(
                _normalize_goal_funding_binding_patched_payload,
                market_data_provider=market_data_provider,
            ),
        },
        editable_fields=PROPOSAL_EDITABLE_FIELDS,
    )
