"""Prepare domain commands for review in the existing proposal card."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.application.services.category_commands import (
    category_revision_content,
    prepare_category_change,
)
from vestry.application.services.credit_card_payment import (
    CreditCardPaymentActionCommand,
    CreditCardPaymentService,
)
from vestry.application.services.credit_card_statement_control import (
    prepare_statement_control,
)
from vestry.application.services.goal_funding_actions import GoalFundingActionService
from vestry.application.services.ledger_read_contract import (
    LedgerCreditCardPaymentOptionsReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    resolve_payment_amount,
)

from .context import CommandRequestContext
from .models import PreparedCommand
from .support import (
    _FORBIDDEN_USER_TRANSACTION_FIELDS,
    _account_change_request,
    _account_display_name,
    _budget_plan_baseline_from_plan,
    _budget_plan_display_content,
    _build_installment_display_details,
    _build_transaction_display_details,
    _category_display_name,
    _goal_details_with_snapshot,
    _goal_exact_json_value,
    _goal_funding_binding_actionability,
    _goal_funding_binding_details,
    _goal_transfer_details,
    _goal_transfer_payload,
    _new_goal_command_idempotency_key,
    _normalize_budget_plan_snapshot,
    _normalize_create_goal_payload,
    _normalize_goal_archive_payload,
    _normalize_goal_definition_revision_payload,
    _normalize_goal_funding_bind_payload,
    _normalize_goal_funding_rebind_payload,
    _normalize_goal_funding_unbind_payload,
    _normalize_goal_lifecycle_payload,
    _normalize_installment_payload,
    _normalize_subscription_payload,
    _normalize_transaction_payload,
    _normalize_update_subscription_payload,
    _prepare_transaction_change,
    _proposal_group_memo_from_arguments,
    _resolve_installment_references,
    _resolve_subscription_references,
    _settings_reporting_currency,
    _subscription_changed_metadata_patch,
    _subscription_create_details,
    _transaction_change_content,
    _TransactionBatchReferences,
    _validate_subscription_update_patch_references,
)


class LedgerCommandPreparer:
    def __init__(self, provider, workspace=None, context: CommandRequestContext = None):
        self.provider = provider
        self.workspace = workspace
        self.context = context

    async def _validate_and_build_transaction_entry(
        self,
        txn_arguments: dict[str, Any],
        *,
        batch: _TransactionBatchReferences | None,
    ) -> dict[str, Any]:
        forbidden = sorted(_FORBIDDEN_USER_TRANSACTION_FIELDS & txn_arguments.keys())
        if forbidden:
            raise ValueError(
                "Transaction proposals cannot set internal ledger fields: "
                + ", ".join(forbidden)
            )
        batch = batch or _TransactionBatchReferences()
        resolved_arguments = await _normalize_transaction_payload(
            txn_arguments, market_data_provider=self.provider, batch=batch
        )
        accounts, categories = batch.catalog
        if not resolved_arguments.get("sources"):
            resolved_arguments["idempotency_key"] = (
                f"proposal:transaction:{uuid.uuid4().hex}"
            )
        display_details = _build_transaction_display_details(
            resolved_arguments, accounts=accounts, categories=categories
        )
        return {
            "action_type": "create_transaction",
            "payload": dict(resolved_arguments),
            "impact_snapshot": {},
            "summary": str(resolved_arguments.get("description") or "").strip()
            or "Transaction",
            "details": display_details,
        }

    async def payment_statement_control(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        prepared = await prepare_statement_control(
            arguments, market_data_provider=self.provider
        )
        return PreparedCommand.single(
            action_type="set_credit_card_statement_control",
            kind="credit_card_statement_control",
            title=prepared["summary"],
            summary="",
            item_summary=prepared["summary"],
            payload=prepared["payload"],
            details=prepared["details"],
            impact_snapshot=prepared["details"],
        )

    async def payment_pay_statement(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        account_id = str(arguments.get("account_id") or "").strip()
        statement_id = str(arguments.get("statement_id") or "").strip()
        funding_account_id = str(arguments.get("funding_account_id") or "").strip()
        if not account_id or not statement_id or (not funding_account_id):
            raise ValueError(
                "account_id, statement_id, and funding_account_id are required"
            )
        payment_date = date.fromisoformat(str(arguments.get("payment_date") or ""))
        as_of = date.fromisoformat(str(arguments.get("as_of") or ""))
        provided_scope_fingerprint = str(
            arguments.get("scope_fingerprint") or ""
        ).strip()
        if not provided_scope_fingerprint:
            raise ValueError("scope_fingerprint is required")
        mode = str(arguments.get("mode") or "").strip().lower()
        if mode not in {"minimum", "full", "custom"}:
            raise ValueError("mode must be minimum, full, or custom")
        custom_amount = arguments.get("custom_amount")
        if mode == "custom" and custom_amount is None:
            raise ValueError("custom_amount is required when mode='custom'")
        if mode != "custom" and custom_amount is not None:
            raise ValueError("custom_amount is only valid when mode='custom'")
        options = LedgerCreditCardPaymentOptionsReadResponse.model_validate(
            await LedgerReadService(
                market_data_provider=self.provider
            ).credit_card_payment_options(account_id=account_id, as_of=as_of)
        ).model_dump(mode="json")
        if str(options.get("scope_fingerprint") or "") != provided_scope_fingerprint:
            raise ValueError(
                "Payment-options scope changed; read payment options again"
            )
        card = next(
            (
                row
                for row in options.get("cards") or []
                if str(row.get("account_id") or "") == account_id
            ),
            None,
        )
        if card is None:
            raise ValueError("Credit-card account not found")
        statement = next(
            (
                row
                for row in card.get("payable_statements") or []
                if str(row.get("statement_id") or "") == statement_id
            ),
            None,
        )
        if statement is None:
            raise ValueError(
                "Statement is not a payable obligation for this card; read "
                "payment options again"
            )
        funding = next(
            (
                row
                for row in options.get("funding_accounts") or []
                if str(row.get("account_id") or "") == funding_account_id
            ),
            None,
        )
        if funding is None:
            raise ValueError("Funding account is not an eligible asset account")
        card_currency = str(card.get("currency") or "").upper()
        funding_currency = str(funding.get("currency") or "").upper()
        resolved_amount = resolve_payment_amount(
            mode=mode,
            custom_amount=None
            if custom_amount is None
            else Decimal(str(custom_amount)),
            minimum_due=Decimal(str(statement["minimum_payment_due"])),
            statement_balance=Decimal(str(statement["statement_balance"])),
            paid_amount=Decimal(str(statement["paid_amount"])),
            minimum_paid_amount=Decimal(str(statement["cash_paid_amount"])),
            currency=card_currency,
        )
        if resolved_amount <= Decimal("0"):
            if mode == "minimum":
                raise ValueError("Minimum payment is already satisfied")
            raise ValueError("Payment amount must be greater than zero")
        remaining_due = Decimal(str(statement["remaining_due"]))
        payment_kind = classify_payment(
            paid_amount=resolved_amount,
            statement_balance=remaining_due,
            currency=card_currency,
        )
        funding_amount = arguments.get("funding_amount")
        source_amount = CreditCardPaymentService._resolve_funding_amount(
            payment_amount=resolved_amount,
            card_currency=card_currency,
            funding_amount=None
            if funding_amount is None
            else Decimal(str(funding_amount)),
            funding_currency=funding_currency,
        )
        payload = {
            "action_contract_ref": "payment.pay_statement@1",
            "account_id": account_id,
            "statement_id": statement_id,
            "mode": mode,
            "custom_amount": None
            if custom_amount is None
            else format(Decimal(str(custom_amount)), "f"),
            "funding_account_id": funding_account_id,
            "funding_amount": None
            if funding_amount is None
            else format(Decimal(str(funding_amount)), "f"),
            "card_currency": card_currency,
            "funding_currency": funding_currency,
            "funding_balance": format(Decimal(str(funding["current_balance"])), "f"),
            "payment_date": payment_date.isoformat(),
            "approved_payment_amount": str(resolved_amount),
            "expected_snapshot_fingerprint": str(
                statement["payment_snapshot_fingerprint"]
            ),
            "payment_options_scope": dict(options["query_scope"]),
            "idempotency_key": f"proposal:credit-card-payment:{uuid.uuid4().hex}",
        }
        payload = CreditCardPaymentActionCommand.model_validate(payload).model_dump(
            mode="json"
        )
        details = {
            "card_account_id": account_id,
            "card_account": str(card.get("account_name") or account_id),
            "card_network": card.get("card_network"),
            "card_last4": card.get("card_last4"),
            "statement_id": statement_id,
            "closing_date": statement.get("closing_date"),
            "due_date": statement.get("due_date"),
            "cycle_state": statement.get("cycle_state"),
            "obligation_state": statement.get("obligation_state"),
            "payment_attribution_basis": statement.get("payment_attribution_basis"),
            "mode": mode,
            "payment_amount": format(resolved_amount, "f"),
            "payment_currency": card_currency,
            "payment_kind": payment_kind,
            "funding_account_id": funding_account_id,
            "funding_account": str(funding.get("account_name") or funding_account_id),
            "funding_amount": format(source_amount, "f"),
            "funding_currency": funding_currency,
            "payment_date": payment_date.isoformat(),
        }
        return PreparedCommand.single(
            action_type="pay_credit_card_statement",
            kind="credit_card_payment",
            title="Credit-card payment ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=f"Pay {card.get('account_name') or 'credit card'} statement",
            payload=payload,
            details=details,
            impact_snapshot={
                "payment_amount": format(resolved_amount, "f"),
                "payment_currency": card_currency,
                "funding_amount": format(source_amount, "f"),
                "funding_currency": funding_currency,
            },
        )

    async def transaction_revise(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        payload = await _prepare_transaction_change(
            arguments, market_data_provider=self.provider
        )
        content = await _transaction_change_content(
            payload, None, market_data_provider=self.provider
        )
        return PreparedCommand.single(
            action_type="revise_transaction",
            kind="transaction_change",
            title="Transaction change",
            summary="",
            item_summary=content.summary,
            payload=payload,
            details=content.details,
            impact_snapshot=content.impact_snapshot,
        )

    async def transaction_insert(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        raw_items = arguments["rows"]
        entries: list[dict[str, Any]] = []
        batch = _TransactionBatchReferences()
        for row_number, it in enumerate(raw_items, 1):
            if not isinstance(it, dict):
                raise ValueError(f"Row {row_number}: each item must be an object")
            try:
                entries.append(
                    await self._validate_and_build_transaction_entry(it, batch=batch)
                )
            except ValueError as exc:
                raise ValueError(f"Row {row_number}: {exc}") from exc
        n = len(entries)
        title = f"{n} transactions ready" if n > 1 else "1 transaction ready"
        return PreparedCommand(
            kind="transaction_batch", title=title, summary="", entries=entries
        )

    async def account_change(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        if not self.context.actor:
            raise ValueError("Account changes require an authenticated actor")
        if arguments.keys() - {"action", "account_id", "fields"}:
            raise ValueError("Unsupported account change arguments")
        action = arguments.get("action")
        if action not in {"create", "update", "delete"}:
            raise ValueError("action must be create, update or delete")
        account_id = str(arguments.get("account_id") or "").strip()
        fields = arguments.get("fields", {})
        if not isinstance(fields, dict):
            raise ValueError("fields must be an object")
        current = None
        if action == "create":
            if account_id:
                raise ValueError("Creating an account does not accept account_id")
        else:
            if not account_id:
                raise ValueError("account_id is required")
            current = await LedgerAccountRepository(
                market_data_provider=self.provider, owner_user_id=self.context.actor
            ).get_account_by_id(account_id)
            if current is None:
                raise ValueError("Account not found")
            if current.get("is_system"):
                raise ValueError("System accounts are managed by their owning feature")
        if action == "delete":
            if fields:
                raise ValueError("Deleting an account does not accept fields")
        else:
            if action == "update" and (not fields):
                raise ValueError("Choose at least one account field to update")
            fields = _account_change_request(action, fields).model_dump(
                mode="json", exclude_unset=True
            )
        name = str(fields.get("name") or (current or {}).get("name") or account_id)
        summary = f"{action.capitalize()} account {name}"
        return PreparedCommand.single(
            action_type="account_change",
            kind="account_change",
            title=summary,
            summary=summary,
            item_summary=summary,
            payload={"action": action, "account_id": account_id, "fields": fields},
            details={
                "action": action,
                "account_name": name,
                "fields": fields,
                "card_network": fields.get(
                    "card_network", (current or {}).get("card_network", "generic")
                ),
                "card_last4": fields.get(
                    "card_last4", (current or {}).get("card_last4")
                ),
            },
            impact_snapshot={},
        )

    async def ledger_repair_history(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        from vestry.application.services.ledger_history_action import (
            LedgerHistoryPreviewReference,
            prepare_ledger_history,
        )

        return await prepare_ledger_history(
            LedgerHistoryPreviewReference.model_validate(arguments),
            owner=self.context.actor,
            session_id=self.context.session_id,
        )

    async def account_reconcile(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        items = arguments["items"]
        account_ids: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Each reconciliation item must be an object")
            account_id = str(item.get("account_id") or "").strip()
            if account_id in account_ids:
                raise ValueError(
                    "Each account may appear only once per reconciliation batch"
                )
            account_ids.add(account_id)
        reconciliation = AccountReconciliationService(
            market_data_provider=self.provider, owner_user_id=self.context.actor
        )
        entries = []
        for item in items:
            account_id = str(item.get("account_id") or "").strip()
            if not account_id:
                raise ValueError("account_id is required")
            transaction_date = date.fromisoformat(str(item.get("date") or ""))
            snapshot = await reconciliation.get_target_balance_snapshot(
                account_id=account_id, as_of=transaction_date
            )
            currency = snapshot.currency
            try:
                target_balance = Decimal(str(item.get("target_balance") or "").strip())
                validate_currency_amount_precision(target_balance, currency)
                target_balance = quantize_currency_amount(target_balance, currency)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"target_balance: {exc}") from exc
            notes = str(item.get("notes") or "").strip() or None
            payload = {
                "account_id": snapshot.account_id,
                "target_balance": format(target_balance, "f"),
                "currency": currency,
                "expected_current_balance": snapshot.current_balance,
                "expected_source_revision": snapshot.source_revision,
                "ledger_id": snapshot.ledger_id,
                "idempotency_key": "proposal:account-reconciliation:"
                f"{uuid.uuid4().hex}",
                "transaction_date": transaction_date.isoformat(),
                "notes": notes,
                "trigger_source": "chat_account_reconciliation",
            }
            details = {
                "account_id": snapshot.account_id,
                "account_name": snapshot.account_name,
                "account_type": snapshot.account_type,
                "currency": currency,
                "balance_before": snapshot.current_balance,
                "target_balance": format(target_balance, "f"),
                "difference_amount": format(
                    quantize_currency_amount(
                        target_balance - Decimal(snapshot.current_balance), currency
                    ),
                    "f",
                ),
                "transaction_date": transaction_date.isoformat(),
                "notes": notes,
            }
            entries.append(
                {
                    "action_type": "reconcile_account_balance",
                    "summary": f"Reconcile {snapshot.account_name}",
                    "payload": payload,
                    "details": details,
                    "impact_snapshot": {
                        "balance_before": snapshot.current_balance,
                        "target_balance": format(target_balance, "f"),
                        "difference_amount": details["difference_amount"],
                        "currency": currency,
                        "source_revision": snapshot.source_revision,
                    },
                }
            )
        return PreparedCommand(
            kind="account_reconciliation",
            title="Account reconciliation ready"
            if len(entries) == 1
            else f"{len(entries)} account reconciliations ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            entries=entries,
        )

    async def budget_plan(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        month = str(arguments.get("month") or "").strip()
        raw_scenarios = arguments.get("scenarios")
        if not isinstance(raw_scenarios, list) or not raw_scenarios:
            raise ValueError("scenarios must be a non-empty array")
        scenarios: list[dict[str, Any]] = []
        for raw in raw_scenarios:
            if not isinstance(raw, dict):
                raise ValueError("each scenario must be an object")
            scenarios.append(
                _normalize_budget_plan_snapshot(
                    {**raw, "month": month}, allow_missing_currency=True
                )
            )
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        as_of = date.fromisoformat(raw_as_of)
        if any(not scenario["currency"] for scenario in scenarios):
            reporting_currency = await _settings_reporting_currency()
            for scenario in scenarios:
                if not scenario["currency"]:
                    scenario["currency"] = reporting_currency
        entries: list[dict[str, Any]] = []
        repo = LedgerBudgetRepository(market_data_provider=self.provider)
        current_plan = await repo.get_plan(month=month, as_of_date=as_of)
        availability = current_plan.get("availability")
        if availability not in {"available", "unavailable"}:
            raise ValueError(
                "budget plan availability is invalid; read the VQL budget "
                "definition again"
            )
        is_initial_plan = availability == "unavailable"
        if is_initial_plan:
            expected_revision = repo.NO_EFFECTIVE_PLAN_REVISION
        else:
            expected_revision = str(current_plan.get("source_revision") or "").strip()
        expected_scope = str(current_plan.get("scope_fingerprint") or "").strip()
        if not expected_revision or not expected_scope:
            raise ValueError(
                "budget plan provenance is incomplete; read the VQL budget "
                "definition again"
            )
        provided_revision = str(arguments.get("base_source_revision") or "").strip()
        provided_scope = str(arguments.get("scope_fingerprint") or "").strip()
        if is_initial_plan and provided_revision not in {
            "",
            repo.NO_EFFECTIVE_PLAN_REVISION,
        }:
            raise ValueError(
                "budget plan source revision does not match the empty "
                "plan; read the VQL budget definition again"
            )
        if not is_initial_plan and provided_revision != expected_revision:
            raise ValueError(
                "budget plan source revision is stale; read the VQL budget "
                "definition again"
            )
        if provided_scope != expected_scope:
            raise ValueError(
                "budget plan scope fingerprint does not match; read the "
                "VQL budget definition again"
            )
        baseline = (
            {
                "total_amount": 0.0,
                "currency": scenarios[0]["currency"],
                "allocations": [],
                "tag_allocations": [],
            }
            if is_initial_plan
            else _budget_plan_baseline_from_plan(current_plan)
        )
        required_category_ids = {
            str(row.get("category_id") or "").strip() for row in baseline["allocations"]
        }
        required_tags = {
            str(row.get("tag") or "").strip() for row in baseline["tag_allocations"]
        }
        recent_averages = await repo.get_recent_allocation_averages(
            month=month, months=3
        )
        recent_stats = await repo.get_recent_allocation_stats(month=month, months=6)
        for scenario in scenarios:
            scenario_category_ids = {
                str(row.get("category_id") or "").strip()
                for row in scenario["allocations"]
            }
            scenario_tags = {
                str(row.get("tag") or "").strip() for row in scenario["tag_allocations"]
            }
            if not is_initial_plan and scenario_category_ids != required_category_ids:
                raise ValueError(
                    "each scenario must contain the complete root-category snapshot"
                )
            if not is_initial_plan and scenario_tags != required_tags:
                raise ValueError(
                    "each scenario must contain the complete budget-tag snapshot"
                )
            scenario["_base_source_revision"] = expected_revision
            scenario["_scope_fingerprint"] = expected_scope
            scenario["_as_of"] = as_of.isoformat()
            details, impact = _budget_plan_display_content(
                scenario,
                baseline=baseline,
                recent_averages=recent_averages,
                recent_stats=recent_stats,
            )
            entries.append(
                {
                    "action_type": "save_budget_plan",
                    "payload": scenario,
                    "impact_snapshot": impact,
                    "summary": str(scenario.get("title") or "Budget plan"),
                    "details": details,
                }
            )
        n = len(entries)
        return PreparedCommand(
            kind="budget_plan",
            title=f"{n} budget plan options ready" if n > 1 else "1 budget plan ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            entries=entries,
        )

    async def _validate_and_build_subscription_change_entry(
        self, change: dict[str, Any], *, as_of: date
    ) -> dict[str, Any]:
        def _subscription_current_summary(row: dict[str, Any]) -> dict[str, Any]:
            summary_fields = (
                "id",
                "name",
                "source_url",
                "amount",
                "currency",
                "schedule",
                "schedule_revisions",
                "next_due_date",
                "category_id",
                "account_id",
                "tags",
                "auto_post",
                "active",
                "version",
                "as_of",
            )
            return {key: to_jsonable_python(row.get(key)) for key in summary_fields}

        async def _existing_subscription_details(
            *, action: str, subscription_id: str, patch: dict[str, Any] | None = None
        ) -> tuple[dict[str, Any], dict[str, Any] | None]:
            current = await LedgerSubscriptionRepository(
                market_data_provider=self.provider
            ).get_by_id(subscription_id, as_of=as_of)
            if current is None:
                raise ValueError("Subscription not found")
            patch_dict = (
                _subscription_changed_metadata_patch(current, patch or {})
                if action == "update"
                else {}
            )
            needs_rows = bool(
                str(current.get("account_id") or "").strip()
                or str(current.get("category_id") or "").strip()
                or "account_id" in patch_dict
                or ("category_id" in patch_dict)
            )
            accounts: list[dict[str, Any]] = []
            categories: list[dict[str, Any]] = []
            if needs_rows:
                repo = LedgerTransactionRepository(market_data_provider=self.provider)
                accounts = await repo.get_account_identities()
                categories = await repo.get_categories()

            def _augment(values: dict[str, Any]) -> dict[str, Any]:
                enriched = dict(values)
                if needs_rows and "account_id" in values:
                    enriched["account_display"] = _account_display_name(
                        str(values.get("account_id") or ""), accounts
                    )
                if needs_rows and "category_id" in values:
                    enriched["category_display"] = _category_display_name(
                        str(values.get("category_id") or ""), categories
                    )
                return enriched

            current_summary = _augment(_subscription_current_summary(current))
            details: dict[str, Any] = {
                "subscription_id": subscription_id,
                "current_subscription": current_summary,
            }
            if action == "update" and patch_dict:
                details["before"] = _augment(
                    {key: current.get(key) for key in patch_dict}
                )
                details["after"] = _augment(patch_dict)
            if action == "delete":
                details["before"] = current_summary
                details["after"] = {"deleted": True}
                details["guardrail"] = (
                    "Approval deletes only the subscription plan. It does "
                    "not delete historical transactions or journal entries."
                )
            return (details, patch_dict if action == "update" else None)

        action = change["action"]
        if action != "create":
            subscription_id = change["subscription_id"]
            normalized_patch = None
            if action == "update" and isinstance(change.get("patch"), dict):
                normalized_patch = dict(change["patch"])
                (
                    normalized_patch,
                    _patch_accounts,
                    _patch_categories,
                ) = await _resolve_subscription_references(
                    normalized_patch, market_data_provider=self.provider
                )
                await _validate_subscription_update_patch_references(
                    normalized_patch, market_data_provider=self.provider
                )
            payload = {
                key: value
                for key, value in change.items()
                if key in {"subscription_id", "patch", "schedule_change", "active"}
            }
            if normalized_patch is not None:
                payload["patch"] = normalized_patch
            summary = f"{action.title()} subscription {subscription_id}"
            details, changed_patch = await _existing_subscription_details(
                action=action,
                subscription_id=subscription_id,
                patch=payload.get("patch")
                if isinstance(payload.get("patch"), dict)
                else None,
            )
            if action == "update":
                if changed_patch:
                    payload["patch"] = changed_patch
                else:
                    payload.pop("patch", None)
                if (
                    "patch" not in payload
                    and payload.get("active") is None
                    and (not isinstance(payload.get("schedule_change"), dict))
                ):
                    raise ValueError("subscription update contains no changes")
            payload.update(
                {
                    "expected_version": int(details["current_subscription"]["version"]),
                    "as_of": as_of.isoformat(),
                }
            )
            if action == "update":
                payload = await _normalize_update_subscription_payload(
                    payload, market_data_provider=self.provider
                )
                if payload.get("schedule_change") is not None:
                    preview = await LedgerSubscriptionRepository(
                        market_data_provider=self.provider
                    ).preview_schedule_change(
                        subscription_id,
                        expected_version=int(payload["expected_version"]),
                        as_of=as_of,
                        schedule_change=dict(payload["schedule_change"]),
                    )
                    details["before_schedule"] = details["current_subscription"].get(
                        "schedule"
                    )
                    details["after_schedule"] = preview["schedule"]
                    details["before_next_due_date"] = details[
                        "current_subscription"
                    ].get("next_due_date")
                    details["after_next_due_date"] = preview["next_due_date"]
            return {
                "action_type": f"{action}_subscription",
                "payload": payload,
                "impact_snapshot": {},
                "summary": summary,
                "details": details,
            }
        payload = {key: value for key, value in change.items() if key != "action"}
        payload["as_of"] = as_of.isoformat()
        payload, accounts, categories = await _resolve_subscription_references(
            payload, market_data_provider=self.provider
        )
        normalized = await _normalize_subscription_payload(
            payload, market_data_provider=self.provider
        )
        account_id = str(normalized.get("account_id") or "")
        category_id = str(normalized.get("category_id") or "")
        if (account_id and (not accounts)) or (category_id and (not categories)):
            display_repo = LedgerTransactionRepository(
                market_data_provider=self.provider
            )
            if account_id and (not accounts):
                accounts = await display_repo.get_account_identities()
            if category_id and (not categories):
                categories = await display_repo.get_categories()
        return {
            "action_type": "create_subscription",
            "payload": normalized,
            "impact_snapshot": {"monthly_commitment": normalized.get("amount")},
            "summary": str(normalized.get("name") or "Subscription").strip()
            or "Subscription",
            "details": _subscription_create_details(
                normalized, accounts=accounts, categories=categories
            ),
        }

    async def category_change(self, arguments) -> PreparedCommand:
        validated = arguments
        entries = []
        for change in validated.changes:
            payload = await prepare_category_change(
                change.model_dump(mode="json", exclude_unset=True)
            )
            content = await category_revision_content(payload)
            entries.append(
                {
                    "action_type": "category_change",
                    "payload": payload,
                    "summary": content.summary,
                    "details": content.details,
                    "impact_snapshot": content.impact_snapshot,
                }
            )
        return PreparedCommand(
            kind="category_change",
            title=f"{len(entries)} category changes ready",
            summary="",
            entries=entries,
        )

    async def subscription_change(self, arguments) -> PreparedCommand:
        validated = arguments
        raw_changes = [
            change.model_dump(mode="json", exclude_unset=True)
            for change in validated.changes
        ]
        as_of = validated.as_of
        entries: list[dict[str, Any]] = []
        for change in raw_changes:
            entries.append(
                await self._validate_and_build_subscription_change_entry(
                    change, as_of=as_of
                )
            )
        n = len(entries)
        return PreparedCommand(
            kind="subscription_change",
            title=f"{n} subscription changes ready"
            if n > 1
            else "1 subscription change ready",
            summary="",
            entries=entries,
        )

    async def installment_create(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", by_alias=True, exclude_unset=True)
        (
            resolved_arguments,
            _accounts,
            _categories,
        ) = await _resolve_installment_references(
            arguments, market_data_provider=self.provider
        )
        resolved_arguments = await _normalize_installment_payload(
            resolved_arguments, market_data_provider=self.provider
        )
        action_type = "create_installment"
        kind = "create_installment"
        title = "1 installment ready"
        group_summary = "Review and approve the installment in the proposal card."
        details = _build_installment_display_details(
            resolved_arguments, accounts=_accounts, categories=_categories
        )
        return PreparedCommand.single(
            action_type=action_type,
            kind=kind,
            title=title,
            summary=group_summary,
            item_summary=str(resolved_arguments.get("name") or "Installment").strip()
            or "Installment",
            payload=dict(resolved_arguments),
            details=details,
            impact_snapshot={"total_amount": resolved_arguments.get("total_amount")},
        )

    async def goal_transfer(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", exclude_none=True)
        action = str(arguments["action"])
        goal_id = str(arguments["goal_id"])
        if action == "contribute":
            direction = "contribution"
            counterparty_account_id = str(
                arguments.get("source_account_id") or ""
            ).strip()
            action_type = "contribute_goal_funds"
            title = "1 Goal contribution ready"
            item_summary = "Contribute to Goal"
        else:
            direction = "release"
            counterparty_account_id = str(
                arguments.get("destination_account_id") or ""
            ).strip()
            action_type = "release_goal_funds"
            title = "1 Goal release ready"
            item_summary = "Release from Goal"
        quote = await GoalFundingActionService(
            market_data_provider=self.provider
        ).quote_transfer(
            goal_id=goal_id,
            direction=direction,
            counterparty_account_id=counterparty_account_id,
            amount=Decimal(str(arguments.get("amount"))),
            settled_amount=Decimal(str(arguments["settled_amount"]))
            if arguments.get("settled_amount") is not None
            else None,
            executed_fx_rate=Decimal(str(arguments["executed_fx_rate"]))
            if arguments.get("executed_fx_rate") is not None
            else None,
            fx_fee_amount=Decimal(str(arguments["fx_fee_amount"]))
            if arguments.get("fx_fee_amount") is not None
            else None,
            fx_fee_currency=str(arguments["fx_fee_currency"])
            if arguments.get("fx_fee_currency") is not None
            else None,
        )
        payload = _goal_transfer_payload(
            quote,
            idempotency_key=_new_goal_command_idempotency_key(action, goal_id=goal_id),
        )
        details = _goal_transfer_details(quote)
        return PreparedCommand.single(
            action_type=action_type,
            kind="goal_funds",
            title=title,
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=item_summary,
            payload=payload,
            details=details,
            impact_snapshot={
                "direction": direction,
                "source_amount": details["source_amount"],
                "source_currency": details["source_currency"],
                "settled_amount": details["settled_amount"],
                "destination_currency": details["destination_currency"],
                "binding_revision": details["binding_revision"],
            },
        )

    async def goal_define(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", exclude_none=True)
        action = str(arguments["action"])
        if action == "create":
            payload = await _normalize_create_goal_payload(
                {
                    "idempotency_key": _new_goal_command_idempotency_key("create"),
                    "definition": arguments.get("definition"),
                    "funding_binding": arguments.get("funding_binding"),
                }
            )
            action_type = "create_goal"
            title = "1 Goal definition ready"
            item_summary = str(payload["definition"]["title"])
        else:
            payload = await _normalize_goal_definition_revision_payload(
                {
                    "goal_id": arguments.get("goal_id"),
                    "idempotency_key": _new_goal_command_idempotency_key(
                        "definition-revision",
                        goal_id=str(arguments.get("goal_id") or ""),
                    ),
                    "definition": arguments.get("definition"),
                },
                market_data_provider=self.provider,
                freeze_expected_state=True,
            )
            action_type = "revise_goal_definition"
            title = "1 Goal definition revision ready"
            item_summary = str(payload["definition"]["title"])
        details = await _goal_details_with_snapshot(
            payload, market_data_provider=self.provider
        )
        return PreparedCommand.single(
            action_type=action_type,
            kind="goal_definition",
            title=title,
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=item_summary,
            payload=payload,
            details=details,
            impact_snapshot={
                "priority": details.get("priority"),
                "factor_count": len(details.get("factors") or []),
                "target_amount": (details.get("funding_plan") or {}).get(
                    "target_amount"
                ),
                "currency": (details.get("funding_plan") or {}).get("currency"),
                "preview_health": (details.get("metric_snapshot") or {}).get("health"),
            },
        )

    async def goal_transition(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", exclude_none=True)
        payload = await _normalize_goal_lifecycle_payload(
            {
                "goal_id": arguments.get("goal_id"),
                "to_state": arguments.get("to_state"),
                "reason": arguments.get("reason"),
                "idempotency_key": _new_goal_command_idempotency_key(
                    "lifecycle-transition", goal_id=str(arguments.get("goal_id") or "")
                ),
            },
            market_data_provider=self.provider,
            freeze_expected_state=True,
        )
        goal = await LedgerGoalRepository(market_data_provider=self.provider).get_by_id(
            payload["goal_id"]
        )
        if goal is None:
            raise ValueError("Goal not found")
        details = {
            "goal_id": goal["id"],
            "title": goal["definition"]["title"],
            "from_state": goal["lifecycle_state"],
            "to_state": payload["to_state"],
            "reason": payload.get("reason"),
        }
        return PreparedCommand.single(
            action_type="transition_goal_lifecycle",
            kind="goal_lifecycle",
            title="1 Goal lifecycle transition ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=f"{details['title']} → {details['to_state']}",
            payload=payload,
            details=details,
            impact_snapshot={
                "from_state": details["from_state"],
                "to_state": details["to_state"],
            },
        )

    async def goal_funding(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", exclude_none=True)
        action = str(arguments["action"])
        normalizers = {
            "bind": _normalize_goal_funding_bind_payload,
            "rebind": _normalize_goal_funding_rebind_payload,
            "unbind": _normalize_goal_funding_unbind_payload,
        }
        normalizer = normalizers[action]
        actionability = await _goal_funding_binding_actionability(
            arguments, action=action, market_data_provider=self.provider
        )
        payload = await normalizer(
            {
                key: arguments.get(key)
                for key in (
                    "goal_id",
                    "funding_mode",
                    "existing_account_id",
                    "include_account_balance",
                    "reason",
                    "funds_disposition",
                )
                if arguments.get(key) is not None
            }
            | {
                "idempotency_key": _new_goal_command_idempotency_key(
                    f"funding-{action}", goal_id=str(arguments.get("goal_id") or "")
                )
            },
            market_data_provider=self.provider,
            freeze_expected_state=True,
            actionability=actionability,
        )
        details = _goal_funding_binding_details(
            actionability, reason=payload.get("reason")
        )
        action_type = {
            "bind": "bind_goal_funding",
            "rebind": "rebind_goal_funding",
            "unbind": "unbind_goal_funding",
        }[action]
        return PreparedCommand.single(
            action_type=action_type,
            kind="goal_funding_binding",
            title="1 Goal funding binding change ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=f"{action.capitalize()} funding for {details['goal_title']}",
            payload=payload,
            details=details,
            impact_snapshot={
                "action": action,
                "plan_currency": details["plan_currency"],
                "funding_mode": details["funding_mode"],
                "selected_account_id": details["selected_account_id"],
                "current_binding_revision": details["current_binding_revision"],
                "current_funding_amount": details["current_funding_amount"],
            },
        )

    async def goal_archive(self, arguments) -> PreparedCommand:
        arguments = arguments.model_dump(mode="json", exclude_none=True)
        goal_id = str(arguments["goal_id"])
        replacements = arguments["replacement_account_ids"]
        overrides = arguments["fx_overrides"]
        actionability = await GoalFundingActionService(
            market_data_provider=self.provider
        ).preview_archive(
            goal_id=goal_id,
            replacement_account_ids={
                str(key): str(value) for key, value in replacements.items()
            },
            fx_overrides={str(key): dict(value) for key, value in overrides.items()},
        )
        details = _goal_exact_json_value(
            actionability.preview.model_dump(mode="python")
        )
        if not actionability.preview.can_archive or actionability.write_payload is None:
            blockers = "; ".join(actionability.preview.blockers)
            raise ValueError(blockers or "Funded Goal cannot be archived")
        payload = {
            "idempotency_key": _new_goal_command_idempotency_key(
                "funded-archive", goal_id=goal_id
            ),
            "write_payload": _goal_exact_json_value(
                actionability.write_payload.model_dump(mode="python")
            ),
        }
        payload = await _normalize_goal_archive_payload(payload)
        return PreparedCommand.single(
            action_type="archive_goal",
            kind="goal_archive",
            title="1 funded Goal archive ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=f"Archive {actionability.preview.goal_title}",
            payload=payload,
            details=details,
            impact_snapshot={
                "current_amount": details["current_amount"],
                "currency": details["currency"],
                "binding_revision": details["binding_revision"],
                "return_leg_count": len(details["return_legs"]),
            },
        )
