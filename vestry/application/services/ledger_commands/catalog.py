"""Native ledger command contracts, independent of approval preparation."""

from dataclasses import dataclass, field

from pydantic import BaseModel

from vestry.application.services.category_commands import (
    CategoryMutations,
)
from vestry.application.services.credit_card_statement_control import (
    StatementControlArguments,
)
from vestry.application.services.goal_commands_contract import (
    GoalArchiveCommandParameters,
    GoalDefinitionCommandParameters,
    GoalFundingBindingCommandParameters,
    GoalFundsTransferCommandParameters,
    GoalLifecycleCommandParameters,
)
from vestry.application.services.subscription_commands_contract import (
    SubscriptionChanges,
)
from vestry.presentation.schemas.installments import InstallmentPreviewRequest

from .contracts import (
    AccountInsert,
    AccountMutation,
    AccountReconcile,
    BudgetCommit,
    CategoryInsert,
    LedgerHistoryRepair,
    PaymentWrite,
    TransactionIdentity,
    TransactionInsert,
    TransactionRestore,
    TransactionRevise,
)


@dataclass(frozen=True, slots=True)
class CommandDefinition:
    domain: str
    action: str
    parameters: type[BaseModel]
    meaning: str
    result_view: str | None = field(default=None, kw_only=True)
    result_path: str = field(default="items", kw_only=True)


COMMAND_DEFINITIONS = (
    CommandDefinition(
        "ledger",
        "repair_history",
        LedgerHistoryRepair,
        "Reconstruct historical opening balances from dated intent in one "
        "transaction; preserve current native balances.",
    ),
    CommandDefinition(
        "transaction",
        "insert",
        TransactionInsert,
        "Record one or many journal transactions with booking-time category history.",
    ),
    CommandDefinition(
        "transaction",
        "revise",
        TransactionRevise,
        "Revise an identified posted transaction against its journal revision.",
    ),
    CommandDefinition(
        "account",
        "change",
        AccountMutation,
        "Manage account metadata and lifecycle. Opening balance is distinct from "
        "current balance.",
    ),
    CommandDefinition(
        "account",
        "reconcile",
        AccountReconcile,
        "Reconcile current native account balances to dated targets.",
    ),
    CommandDefinition(
        "category",
        "change",
        CategoryMutations,
        "Manage category definitions and lifecycle and preserve historical "
        "category ancestry.",
        result_view="default",
    ),
    CommandDefinition(
        "payment",
        "pay_statement",
        PaymentWrite,
        "Pay an identified card statement from an asset funding account.",
    ),
    CommandDefinition(
        "payment",
        "statement_control",
        StatementControlArguments,
        "Close, reopen or change carry-forward treatment of a card statement.",
    ),
    CommandDefinition(
        "budget", "plan", BudgetCommit, "Replace a complete monthly budget snapshot."
    ),
    CommandDefinition(
        "subscription",
        "change",
        SubscriptionChanges,
        "Create, update or delete subscriptions. One update combines metadata, "
        "schedule and active state.",
        result_view="default",
    ),
    CommandDefinition(
        "installment",
        "create",
        InstallmentPreviewRequest,
        "Create contractual installment terms with explicit amount and fee bases.",
        result_view="default",
        result_path="",
    ),
    CommandDefinition(
        "goal",
        "define",
        GoalDefinitionCommandParameters,
        "Create or revise a factor-based goal definition; funding is optional and "
        "separate.",
    ),
    CommandDefinition(
        "goal",
        "transition",
        GoalLifecycleCommandParameters,
        "Transition a goal lifecycle against its current operational state.",
    ),
    CommandDefinition(
        "goal",
        "funding",
        GoalFundingBindingCommandParameters,
        "Bind, rebind or unbind a goal funding plan.",
    ),
    CommandDefinition(
        "goal",
        "transfer",
        GoalFundsTransferCommandParameters,
        "Contribute or release goal funds with explicit settlement terms.",
    ),
    CommandDefinition(
        "goal",
        "archive",
        GoalArchiveCommandParameters,
        "Archive a goal and return its funded balances through the domain action.",
    ),
    CommandDefinition(
        "transaction",
        "void",
        TransactionIdentity,
        "Void a posted transaction and reverse its balance effect; retain journal "
        "history and original source identities.",
    ),
    CommandDefinition(
        "transaction",
        "restore",
        TransactionRestore,
        "Restore an identified voided revision as a new posted revision of the "
        "same transaction, retaining its original sources.",
    ),
    CommandDefinition(
        "account",
        "insert",
        AccountInsert,
        "Create one or many account records atomically; returned identities and "
        "fields are the committed records.",
    ),
    CommandDefinition(
        "category",
        "insert",
        CategoryInsert,
        "Create one or many category records atomically; returned identities and "
        "fields are the committed records.",
    ),
)
COMMANDS = {(c.domain, c.action): c for c in COMMAND_DEFINITIONS}


def resolve_command(domain, action):
    try:
        return COMMANDS[domain, action]
    except KeyError as exc:
        raise ValueError(f"Unknown VQL command: {domain}.{action}") from exc
