"""Source relations for revisioned Goal definitions."""

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB

from vestry.agents.quant.evidence import extract_goal_evidence
from vestry.application.services.vql_record_sources import nested_records
from vestry.data_contract import columns_for_model
from vestry.ledger.business_date import get_actor_timezone, ledger_business_date
from vestry.ledger.models import (
    GoalDefinitionRevisionModel,
    GoalFundingRuleModel,
    GoalModel,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.presentation.schemas.goals import (
    GoalDefinitionResponse,
    GoalFactorRuleResponse,
    GoalFundingSourceResponse,
)
from vestry.vql import parameters as p
from vestry.vql.catalog import Relation
from vestry.vql.native_plan import NativeSource


def goal_funding_source_relation(provider):
    columns = columns_for_model(GoalFundingSourceResponse)
    columns.update(
        {
            name: {"type": "string"}
            for name in (
                "goal_id",
                "goal_title",
                "lifecycle_state",
                "funding_account_id",
                "currency",
            )
        }
    )
    for name in ("contributed_amount", "outstanding_amount"):
        columns[name] = {
            **columns[name],
            "currency_field": "currency",
            "measure": "goal_funding_" + name,
        }
    columns["account_id"]["description"] = "Stored originating account identity."
    columns["funding_account_id"]["description"] = (
        "Account holding the allocated funds."
    )

    async def execute(args):
        repository = LedgerGoalRepository(market_data_provider=provider)
        ledger_id = await repository.resolved_ledger_id()
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": ledger_business_date().isoformat(),
            "timezone": get_actor_timezone(),
            **args.model_dump(mode="json"),
        }
        return NativeSource(
            repository.funding_source_relation(ledger_id, **args.model_dump()),
            ("goal_id", "source_id"),
            nested_records("items", scope),
            scope=scope,
            unique_keys=(("goal_id", "source_id"),),
        )

    return Relation(
        domain="goal",
        view="funding_sources",
        producer="goal.funding_sources",
        parameters=p.Goals,
        execution="relation",
        temporal_basis="current_funding_allocation",
        execute=execute,
        extractors=(),
        rows="items",
        keys=("goal_id", "source_id"),
        columns=columns,
        default_columns=(
            "goal_title",
            "account_name",
            "contributed_amount",
            "outstanding_amount",
            "currency",
        ),
        meaning="Outstanding allocated contributions, one row per stored Goal and "
        "source account. goal_id and source_id identify the allocation; account_id "
        "is its origin and funding_account_id its destination. Amounts use the "
        "funding currency. Current funding allocation is separate from the "
        "funding account's total balance and from configured health thresholds.",
    )


def goal_rule_relation(provider):
    columns = {
        **columns_for_model(GoalFactorRuleResponse),
        **{
            name: {"type": "string"}
            for name in (
                "goal_id",
                "goal_title",
                "lifecycle_state",
                "definition_revision_id",
            )
        },
        "effective_from": {"type": "string", "format": "date"},
    }
    for name, shape in columns.items():
        shape["temporal_basis"] = (
            "current_entity_registry"
            if name == "lifecycle_state"
            else "definition_valid_and_recorded_time"
        )
    fields = {name: name.replace(".", "_") for name in columns}

    async def execute(args):
        repository = LedgerGoalRepository(market_data_provider=provider)
        ledger_id = await repository.resolved_ledger_id()
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": ledger_business_date().isoformat(),
            "timezone": get_actor_timezone(),
            **args.model_dump(mode="json"),
        }

        def capture(records):
            return {
                "query_scope": scope,
                "rules": [
                    {
                        **{
                            k: v
                            for k, v in record.items()
                            if k not in {"scope_type", "window_kind", "window_months"}
                        },
                        "scope": {"type": record["scope_type"]},
                        "window": {
                            "kind": record["window_kind"],
                            "months": record["window_months"],
                        },
                    }
                    for record in records
                ],
            }

        return NativeSource(
            repository.rule_relation(ledger_id, **args.model_dump()),
            ("goal_id", "id"),
            capture,
            fields,
        )

    return Relation(
        domain="goal",
        view="rules",
        producer="goal.rules",
        execution="relation",
        parameters=p.GoalRules,
        temporal_basis="definition_valid_and_recorded_time",
        execute=execute,
        extractors=(extract_goal_evidence,),
        rows="rules",
        keys=("goal_id", "id"),
        columns=columns,
        default_columns=(
            "goal_id",
            "goal_title",
            "metric_key",
            "enabled",
            "window.kind",
            "window.months",
            "direction",
            "healthy_boundary",
            "critical_boundary",
            "unit",
            "health_effect",
        ),
        meaning="Rules from definitions effective on as_of and recorded by "
        "optional known_at. Lifecycle state and lifecycle_states use the current "
        "Goal registry. Thresholds are configured targets, independent of "
        "measured factors and optional funding plans.",
    )


def goal_definition_relation(provider):
    """Authored facts at a valid date and recorded cutoff; no health/funding state."""
    columns = {
        "id": {"type": "string", "format": "uuid"},
        "lifecycle_state": {"type": "string"},
        **{
            "definition." + name: shape
            for name, shape in columns_for_model(GoalDefinitionResponse).items()
            if name != "factors" and not name.startswith("factors.")
        },
    }
    for name, measure, period in (
        ("target_amount", "goal_funding_target_amount", None),
        ("monthly_contribution", "goal_monthly_contribution", "month"),
    ):
        field = "definition.funding_plan." + name
        columns[field] = {
            **columns[field],
            "type": "quantity",
            "unit": "currency",
            "currency_field": "definition.funding_plan.currency",
            "measure": measure,
            "per_unit": period,
        }
    columns["definition.funding_plan"] = {
        "type": "object",
        "nullable": True,
        "additionalProperties": False,
    }
    for name, shape in columns.items():
        shape["temporal_basis"] = (
            "current_entity_registry"
            if name == "lifecycle_state"
            else "definition_valid_and_recorded_time"
        )
    revision, funding = GoalDefinitionRevisionModel, GoalFundingRuleModel
    definition_fields = {
        name: getattr(revision, "metadata_json" if name == "metadata" else name)
        for name in (
            "id",
            "revision_number",
            "title",
            "purpose",
            "priority",
            "effective_from",
            "metadata",
            "recorded_at",
        )
    }
    plan = case(
        (funding.definition_revision_id.is_(None), cast(None, JSONB)),
        else_=func.jsonb_build_object(
            "currency",
            funding.currency,
            "target_amount",
            cast(funding.target_amount, String),
            "monthly_contribution",
            cast(funding.monthly_contribution, String),
            "start_date",
            cast(funding.start_date, String),
            "target_date",
            cast(funding.target_date, String),
        ),
    )

    async def execute(args):
        repository = LedgerGoalRepository(market_data_provider=provider)
        ledger_id = await repository.resolved_ledger_id()
        statement = (
            select(
                cast(revision.goal_id, String).label("id"),
                GoalModel.lifecycle_state,
                *(
                    (cast(value, String) if name == "id" else value).label(
                        "definition." + name
                    )
                    for name, value in definition_fields.items()
                ),
                plan.label("definition.funding_plan"),
            )
            .select_from(revision)
            .join(GoalModel, GoalModel.id == revision.goal_id)
            .outerjoin(funding, funding.definition_revision_id == revision.id)
            .where(
                revision.id.in_(
                    repository.definition_ids(ledger_id, **args.model_dump())
                )
            )
        )
        scope = {
            "ledger_id": str(ledger_id),
            "timezone": get_actor_timezone(),
            **args.model_dump(mode="json"),
        }
        return NativeSource(
            statement,
            ("id", "definition.id"),
            nested_records("goals", scope),
            scope=scope,
            unique_keys=(("id",),),
        )

    return Relation(
        domain="goal",
        view="definitions",
        producer="goal.definitions",
        execution="relation",
        parameters=p.GoalDefinitions,
        temporal_basis="definition_valid_and_recorded_time",
        execute=execute,
        extractors=(extract_goal_evidence,),
        rows="goals",
        keys=("id", "definition.id"),
        columns=columns,
        default_columns=(
            "definition.title",
            "lifecycle_state",
            "definition.effective_from",
            "definition.funding_plan.target_amount",
        ),
        meaning="Immutable Goal definitions and authored funding plans effective "
        "on as_of, restricted to revisions recorded by optional known_at. "
        "Lifecycle state and lifecycle_states use the current Goal registry. "
        "Amounts are configured targets, not funded balances or measured health. "
        "Omitting known_at includes later-recorded corrections.",
    )
