"""Proposal-card contracts consume domain commands without changing native writes."""

from dataclasses import dataclass

from vestry.application.services.category_commands import (
    CategoryChanges,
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
from vestry.application.services.ledger_history_action import (
    LedgerHistoryPreviewReference,
)
from vestry.application.services.subscription_commands_contract import (
    SubscriptionChanges,
)
from vestry.presentation.schemas.installments import InstallmentPreviewRequest
from vestry.vql.contracts import CommandInputError

from .catalog import CommandDefinition, resolve_command
from .contracts import (
    AccountChange,
    AccountReconcile,
    BudgetPlan,
    PaymentStatement,
    TransactionChangeArguments,
    TransactionRows,
)


@dataclass(frozen=True, slots=True)
class ProposalCommand(CommandDefinition):
    prepare_method: str

    def describe(self):
        from vestry.vql.catalog import parameter_schema, schema_resource

        return {
            "domain": self.domain,
            "action": self.action,
            "execution": "proposal",
            "tool": "vql_propose",
            "parameters": schema_resource(
                parameter_schema(self.parameters),
                f"proposal/{self.domain}/{self.action}",
            ),
            "meaning": self.meaning,
        }


def _proposal(domain, action, parameters, method):
    return ProposalCommand(
        domain, action, parameters, resolve_command(domain, action).meaning, method
    )


PROPOSAL_COMMANDS = (
    _proposal("transaction", "insert", TransactionRows, "transaction_insert"),
    _proposal(
        "transaction", "revise", TransactionChangeArguments, "transaction_revise"
    ),
    _proposal("account", "change", AccountChange, "account_change"),
    _proposal("account", "reconcile", AccountReconcile, "account_reconcile"),
    ProposalCommand(
        "ledger",
        "repair_history",
        LedgerHistoryPreviewReference,
        "Apply the immutable history reconstruction preview while "
        "preserving current balances.",
        "ledger_repair_history",
    ),
    _proposal("category", "change", CategoryChanges, "category_change"),
    _proposal("payment", "pay_statement", PaymentStatement, "payment_pay_statement"),
    _proposal(
        "payment",
        "statement_control",
        StatementControlArguments,
        "payment_statement_control",
    ),
    _proposal("budget", "plan", BudgetPlan, "budget_plan"),
    _proposal("subscription", "change", SubscriptionChanges, "subscription_change"),
    _proposal("installment", "create", InstallmentPreviewRequest, "installment_create"),
    _proposal("goal", "define", GoalDefinitionCommandParameters, "goal_define"),
    _proposal("goal", "transition", GoalLifecycleCommandParameters, "goal_transition"),
    _proposal("goal", "funding", GoalFundingBindingCommandParameters, "goal_funding"),
    _proposal("goal", "transfer", GoalFundsTransferCommandParameters, "goal_transfer"),
    _proposal("goal", "archive", GoalArchiveCommandParameters, "goal_archive"),
)

_COMMANDS = {(c.domain, c.action): c for c in PROPOSAL_COMMANDS}


def resolve_proposal_command(domain, action):
    try:
        return _COMMANDS[domain, action]
    except KeyError as exc:
        raise CommandInputError(
            f"Unknown VQL proposal command: {domain}.{action}"
        ) from exc
