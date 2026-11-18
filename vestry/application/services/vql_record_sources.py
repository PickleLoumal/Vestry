"""SQL bindings for stored domain fields, before any assessment or schedule expansion.

The logical planner chooses these fields from the existing domain catalog. Domain
functions still own financial forecasts/assessments; selecting identities or
aggregating stored contract amounts does not invoke those functions.
"""

from pydantic_core import to_jsonable_python
from sqlalchemy import String, cast, func, select

from vestry.ledger.business_date import get_actor_timezone, ledger_business_date
from vestry.ledger.category_visibility import INTERNAL_CATEGORY_NAMES
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    GoalDefinitionRevisionModel,
    GoalModel,
    InstallmentModel,
    SubscriptionModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.vql.native_plan import NativeSource


def nested_records(root, scope):
    """Capture selected SQL fields under their declared logical object paths."""

    def capture(records):
        rows = []
        for record in to_jsonable_python(records):
            row = {}
            for field, value in record.items():
                parent = row
                parts = field.split(".")
                for part in parts[:-1]:
                    parent = parent.setdefault(part, {})
                parent[parts[-1]] = value
            rows.append(row)
        return {root: rows, "query_scope": scope}

    return capture


def record_source(domain, names):
    """Return SQL field capabilities and their one lazy source factory."""
    model = {
        "account": AccountModel,
        "category": CategoryModel,
        "subscription": SubscriptionModel,
        "installment": InstallmentModel,
        "goal": GoalModel,
    }[domain]
    expressions = {name: getattr(model, name) for name in names if hasattr(model, name)}
    if domain == "account":
        expressions.update(
            currency_code=model.currency,
            include_net_worth=model.include_in_net_worth,
        )
    elif domain == "subscription":
        revision = SubscriptionScheduleRevisionModel
        expressions["frequency"] = revision.frequency
        expressions["schedule.revision_id"] = revision.id
        for field in (
            "frequency",
            "timezone",
            "subscription_date",
            "effective_from",
            "effective_until",
        ):
            expressions[f"schedule.{field}"] = getattr(revision, field)
    elif domain == "installment":
        expressions.update(
            amount=model.input_amount, progress_basis=model.progress_basis
        )
    elif domain == "goal":
        for name in (
            "id",
            "title",
            "purpose",
            "priority",
            "effective_from",
            "revision_number",
            "recorded_at",
        ):
            expressions["definition." + name] = getattr(
                GoalDefinitionRevisionModel, name
            )
    # Capture identity and money coordinates directly with the selected fields.
    required = {
        "account": ("name", "type", "currency_code", "card_network", "card_last4"),
        "category": ("name", "type"),
        "subscription": ("name", "currency", "account_id", "frequency"),
        "installment": (
            "name",
            "account_id",
            "status",
            "frequency",
            "currency",
            "progress_basis",
            "amount_basis",
            "fee_basis",
        ),
        "goal": ("definition.id", "definition.title"),
    }[domain]
    for name in required:
        if name not in expressions:
            expressions[name] = getattr(model, name)
    expressions.setdefault("id", model.id)
    available = frozenset(expressions)

    async def source(args, *, fields, selection):
        ledger_id = await LedgerRepositoryBase().resolved_ledger_id()
        selected_fields = fields | set(required) | {"id"}
        selected = {
            name: (
                cast(expression, String)
                if str(expression.type) == "UUID"
                else expression
            ).label(name)
            for name, expression in expressions.items()
            if name in selected_fields
        }
        statement = (
            select(*selected.values())
            .select_from(model)
            .where(model.ledger_id == ledger_id)
        )
        if domain == "account":
            statement = statement.where(
                LedgerAccountRepository._account_visibility_predicate(
                    include_goal_virtual=True, archived=False
                )
            )
        elif domain == "category":
            statement = statement.where(
                func.lower(func.btrim(model.name)).not_in(INTERNAL_CATEGORY_NAMES)
            )
            if not args.include_archived:
                statement = statement.where(model.archived_at.is_(None))
        elif domain == "subscription":
            statement = statement.join(
                SubscriptionScheduleRevisionModel,
                (SubscriptionScheduleRevisionModel.subscription_id == model.id)
                & SubscriptionScheduleRevisionModel.effective_until.is_(None),
            )
            if args.active_only:
                statement = statement.where(
                    LedgerSubscriptionRepository.active_at(args.as_of)
                )
        elif domain == "installment":
            if args.active_only:
                statement = statement.where(model.status == "active")
        else:
            statement = statement.join(
                GoalDefinitionRevisionModel,
                GoalDefinitionRevisionModel.goal_id == model.id,
            ).where(
                GoalDefinitionRevisionModel.id.in_(
                    LedgerGoalRepository.definition_ids(
                        ledger_id, as_of=ledger_business_date(), **args.model_dump()
                    )
                ),
            )
        if selection is not None:
            statement = selection.project(statement).columns(
                *statement.selected_columns
            )
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": getattr(args, "as_of", ledger_business_date()).isoformat(),
            "timezone": get_actor_timezone(),
            **args.model_dump(mode="json"),
            **({"relational_predicates": selection.scope()} if selection else {}),
        }
        root = {
            "account": "accounts",
            "category": "items",
            "subscription": "subscriptions",
            "installment": "items",
            "goal": "goals",
        }[domain]

        return NativeSource(
            statement,
            ("id",),
            nested_records(root, scope),
            scope=scope,
            unique_keys=(("id",),),
        )

    return available, source, frozenset(required) | {"id"}
