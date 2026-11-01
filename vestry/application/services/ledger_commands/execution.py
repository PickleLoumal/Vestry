"""Execute typed domain intent in the caller's ledger transaction.

Immediate commands consume locked current state. Approval preparation is a separate
consumer of domain reads and writes; it is never part of this execution path.
"""

from uuid import uuid4

from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository


async def resolve_subscription_changes(provider, args):
    """Resolve cosmetic metadata before acquiring the financial transaction."""
    changes = [
        change.model_dump(mode="python", exclude_unset=True) for change in args.changes
    ]
    updates = [
        change
        for change in changes
        if change["action"] == "update"
        and {"name", "source_url"} & set(change.get("patch") or {})
    ]
    metadata = await LedgerSubscriptionRepository(
        market_data_provider=provider
    ).metadata_for([change["subscription_id"] for change in updates])
    resolved = {}
    for change in changes:
        if change["action"] == "create":
            target, current = change, {}
        elif change["action"] == "update" and {"name", "source_url"} & set(
            change.get("patch") or {}
        ):
            current = metadata.get(str(change["subscription_id"]))
            if current is None:
                raise ValueError("Subscription not found")
            target = change["patch"]
        else:
            continue
        key = (
            target.get("name", current.get("name")),
            target.get("source_url", current.get("source_url")),
        )
        if key not in resolved:
            resolved[key] = await resolve_subscription_icon(*key)
        icon = resolved[key]
        target.update(
            icon_source=icon.icon_source, icon_key=icon.icon_key, icon_url=icon.icon_url
        )
    return {"as_of": args.as_of, "changes": changes}


class LedgerCommandExecutor:
    def __init__(self, provider, *, context, session):
        self.provider = provider
        self.context = context
        self.session = session

    async def ledger_repair_history(self, args):
        from vestry.application.services.ledger_history_repair import (
            LedgerHistoryRepairService,
        )

        return await LedgerHistoryRepairService(
            owner_user_id=self.context.actor,
            market_data_provider=self.provider,
        ).repair(**args.model_dump(mode="python"))

    async def transaction_revise(self, args):
        return await LedgerTransactionModule(market_data_provider=self.provider).revise(
            str(args.transaction_id),
            args.patch.model_dump(mode="python", by_alias=True, exclude_unset=True),
            session=self.session,
        )

    async def transaction_void(self, args):
        removed = await LedgerTransactionModule(
            market_data_provider=self.provider
        ).void(str(args.transaction_id), session=self.session)
        return {"transaction_id": str(args.transaction_id), "voided": removed}

    async def transaction_restore(self, args):
        return await LedgerTransactionModule(
            market_data_provider=self.provider
        ).restore(
            str(args.transaction_id),
            expected_journal_entry_id=str(args.journal_entry_id),
            session=self.session,
        )

    async def account_change(self, args):
        change = args.root
        repo = LedgerAccountRepository(
            market_data_provider=self.provider, owner_user_id=self.context.actor
        )
        if change.action == "delete":
            return {
                "account_id": change.account_id,
                "deleted": await repo.delete_account(change.account_id),
            }
        return await repo.update_account(
            account_id=change.account_id,
            **change.fields.model_dump(mode="python", exclude_unset=True),
        )

    async def account_reconcile(self, args):
        service = AccountReconciliationService(
            market_data_provider=self.provider, owner_user_id=self.context.actor
        )
        return {
            "items": await service.apply_target_balances(
                [
                    {
                        "account_id": item.account_id,
                        "target_balance": str(item.target_balance),
                        "transaction_date": item.date,
                        "notes": item.notes,
                        "trigger_source": "vql",
                    }
                    for item in args.items
                ],
                session=self.session,
            )
        }

    async def category_change(self, args):
        return {
            "items": await LedgerCategoryRepository().apply_changes(
                [
                    change.model_dump(mode="python", exclude_unset=True)
                    for change in args.changes
                ]
            )
        }

    async def payment_pay_statement(self, args):
        return await CreditCardPaymentService(
            market_data_provider=self.provider, owner_user_id=self.context.actor
        ).pay_statement(**args.model_dump(mode="python", exclude={"memo"}))

    async def payment_statement_control(self, args):
        repo = CreditCardStatementRepository(owner_user_id=self.context.actor)
        common = {
            "account_id": args.account_id,
            "statement_id": args.statement_id,
            "note": args.note,
        }
        if args.action in {"close", "reopen"}:
            return await repo.update_manual_close(
                **common, closed=args.action == "close"
            )
        return await repo.update_carry_forward(
            **common, disabled=args.action == "disable_carry_forward"
        )

    async def budget_plan(self, args):
        return await LedgerBudgetRepository(
            market_data_provider=self.provider
        ).save_plan(**args.model_dump(mode="python"))

    async def subscription_change(self, args):
        items = await LedgerSubscriptionRepository(
            market_data_provider=self.provider
        ).apply_changes(args["changes"], as_of=args["as_of"])
        if any(item is None for item in items):
            raise ValueError("Subscription not found")
        return {"items": items}

    async def installment_create(self, args):
        command = InstallmentCommand.from_mapping(
            {**args.model_dump(mode="python"), "idempotency_key": str(uuid4())}
        )
        return await InstallmentLifecycle(market_data_provider=self.provider).create(
            command
        )

    def goals(self):
        return LedgerGoalRepository(market_data_provider=self.provider)

    async def goal_define(self, args):
        change = args.root
        repo = self.goals()
        definition = change.definition.model_dump(mode="python")
        if change.action == "revise":
            return await repo.create_definition_revision(
                change.goal_id, definition, idempotency_key=str(uuid4())
            )
        result = await repo.create(
            {"definition": definition, "idempotency_key": str(uuid4())}
        )
        if change.funding_binding is not None:
            return await repo.bind_funding(
                result["id"],
                {
                    **change.funding_binding.model_dump(mode="python"),
                    "idempotency_key": str(uuid4()),
                },
            )
        return result

    async def goal_transition(self, args):
        return await self.goals().transition_lifecycle(
            args.goal_id,
            to_state=args.to_state,
            reason=args.reason,
            idempotency_key=str(uuid4()),
        )

    async def goal_funding(self, args):
        change = args.root
        payload = change.model_dump(
            mode="python", exclude={"action", "goal_id", "memo"}, exclude_none=True
        )
        payload["idempotency_key"] = str(uuid4())
        repo = self.goals()
        if change.action == "unbind":
            return await repo.unbind_funding(change.goal_id, **payload)
        method = repo.bind_funding if change.action == "bind" else repo.rebind_funding
        return await method(change.goal_id, payload)

    async def goal_transfer(self, args):
        change = args.root
        payload = change.model_dump(
            mode="python", exclude={"action", "goal_id", "memo"}, exclude_none=True
        )
        payload["idempotency_key"] = str(uuid4())
        repo = self.goals()
        method = repo.contribute if change.action == "contribute" else repo.release
        return await method(change.goal_id, payload)

    async def goal_archive(self, args):
        return await self.goals().archive_funded_goal(
            args.goal_id,
            {
                **args.model_dump(mode="python", exclude={"goal_id", "memo"}),
                "idempotency_key": str(uuid4()),
            },
        )
