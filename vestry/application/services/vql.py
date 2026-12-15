"""Bind native VQL relations to ledger services and canonical provenance.

This is the application composition boundary. The VQL library has no knowledge
of agents, tool registries, proposal workflows, or application repositories.
"""

from decimal import Decimal

from pydantic_core import to_jsonable_python

from vestry.application.services import ledger_evidence as provenance
from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
from vestry.application.services.bookkeeping_defaults_contract import (
    BookkeepingDefaultsResult,
    TransactionDefaults,
)
from vestry.application.services.budget_history import budget_history_relation
from vestry.application.services.budget_plan import (
    BudgetPlanAvailable,
    BudgetPlanCategoryItem,
    BudgetPlanDefinitionAvailable,
    BudgetPlanDefinitionCategory,
    BudgetPlanDefinitionTag,
    BudgetPlanLeafAllocation,
    BudgetPlanService,
    BudgetPlanTagItem,
    SpendingForecastRecord,
)
from vestry.application.services.financial_analysis_contract import (
    MonthlyAccountBalance,
)
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.application.services.ledger_read_contract import (
    LedgerAccountsReadResponse,
    LedgerCardStatementHistoryReadResponse,
    LedgerCreditCardPaymentOptionsReadResponse,
    LedgerInstallmentsReadResponse,
    LedgerMerchantSpendingSummaryResponse,
    LedgerSubscriptionsReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.data_contract import columns_for_model
from vestry.domain.goals import goal_factor_catalog_payload
from vestry.financial.evidence import extract_goal_evidence
from vestry.ledger.business_date import get_actor_timezone, ledger_business_date
from vestry.ledger.db import session_scope as relational_session
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.transaction_sources import TransactionSourceRecord
from vestry.presentation.schemas.categories import CategoryResponse
from vestry.presentation.schemas.goals import (
    GoalFactorAssessmentResponse,
    GoalFactorCatalogResponse,
    GoalFactorRuleResponse,
    GoalHealthInputResponse,
    GoalHealthSeriesPoint,
    GoalResponse,
)
from vestry.vql import parameters as p
from vestry.vql.catalog import Catalog, ParentColumn, Relation
from vestry.vql.native_plan import NativeSource


def build_vql_engines(market_data_provider, workspace):
    from vestry.application.services.vql_commands import build_command_executor

    query = build_domain_engine(market_data_provider, workspace)
    return query, build_command_executor(market_data_provider, catalog=query.catalog)


def build_domain_engine(market_data_provider, workspace=None):
    from vestry.application.services.ledger_read_context import ledger_read_context
    from vestry.vql.engine import DomainQueryEngine

    return DomainQueryEngine(
        build_catalog(market_data_provider, workspace),
        session_scope=relational_session,
        read_context=ledger_read_context,
    )


def build_catalog(market_data_provider, workspace=None):
    async def transaction_sources(args):
        repository = LedgerTransactionRepository(
            market_data_provider=market_data_provider
        )
        ledger_id = await repository.resolved_ledger_id()
        return NativeSource(
            repository.source_record_relation(ledger_id, args.transaction_ids),
            ("provider", "account_id", "external_id"),
            unique_keys=(("provider", "account_id", "external_id"),),
            capture=lambda rows: {
                "items": to_jsonable_python(rows),
                "query_scope": {
                    "ledger_id": str(ledger_id),
                    "transaction_ids": args.transaction_ids,
                },
            },
        )

    async def transaction_defaults(args):
        result = await BookkeepingDefaultsService(
            market_data_provider=market_data_provider
        ).suggest(**args.model_dump())
        return {
            **result,
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": result["ledger_id"],
                    "as_of": result["as_of"],
                    "parameters": args.model_dump(mode="json"),
                }
            ),
        }

    from vestry.application.services.vql_record_sources import record_reader

    async def accounts(args, *, selection=None):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.accounts_summary(as_of=args.as_of, selection=selection)

    async def installments(args, *, selection=None):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.installments_summary(
            **args.model_dump(), selection=selection
        )

    async def subscriptions(args, *, selection=None):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.subscriptions_summary(
            **args.model_dump(), selection=selection
        )

    async def payments(args):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.upcoming_payments(**args.model_dump())

    async def categories(args, *, selection=None):
        repo = LedgerCategoryRepository()
        ledger_id = await repo.resolved_ledger_id()
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": ledger_business_date().isoformat(),
            "include_archived": args.include_archived,
        }
        statement = repo.category_relation(ledger_id, **args.model_dump())
        return NativeSource(
            statement,
            ("id",),
            selection=selection,
            unique_keys=(("id",),),
            capture=lambda rows: {
                "items": to_jsonable_python(rows),
                "total": len(rows),
                "ledger_id": str(ledger_id),
                "include_archived": args.include_archived,
                "query_scope": scope,
            },
        )

    async def budget(args):
        plan = await BudgetPlanService(
            LedgerBudgetRepository(market_data_provider=market_data_provider)
        ).get_plan(month=args.month, as_of_date=args.as_of)
        return plan.model_dump(mode="python")

    async def spending_forecast(args):
        result = await BudgetPlanService(
            LedgerBudgetRepository(market_data_provider=market_data_provider)
        ).get_forecast(as_of_date=args.as_of, account_id=args.account_id)
        payload = result.model_dump(mode="python")
        return {
            "query_scope": payload["query_scope"],
            "items": [
                {
                    **point,
                    "scope": series["scope"],
                    "identity": series["identity"] or "",
                    "name": series["name"],
                    "currency": payload["currency"],
                }
                for series in payload["series"]
                for point in series["points"]
            ],
        }

    async def budget_definition(args):
        return (
            await BudgetPlanService(
                LedgerBudgetRepository(market_data_provider=market_data_provider)
            ).get_definition(month=args.month, as_of_date=args.as_of)
        ).model_dump(mode="python")

    async def account_balance_history(args):
        ledger = LedgerAnalyticsRepository(market_data_provider=market_data_provider)
        repository = LedgerAccountRepository(
            ledger_id=str(await ledger.resolved_ledger_id()),
            market_data_provider=market_data_provider,
        )
        data = await repository.get_balance_history(
            args.account_id,
            months=None,
            start_date=args.start_date,
            end_date=args.as_of,
            monthly=True,
        )
        if data is None:
            raise ValueError("Account not found")
        return await scoped(data, ledger, args, args.as_of)

    def balance_history_evidence(data):
        currency = data["currency"]
        for index, point in enumerate(data["points"]):
            for field in ("balance", "change"):
                value = point[field]
                if value is None:
                    continue
                yield EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Account balance"
                    if field == "balance"
                    else "Monthly balance change",
                    numeric_value=Decimal(str(value)),
                    unit=currency,
                    currency=currency,
                    display_value=format_currency(value, currency),
                    entity_scope=f"account:{data['account_id']}",
                    measure=f"account_{field}",
                    temporal_scope=str(point["date"]),
                    locator=f"points.{index}.{field}",
                )

    async def scoped(data, repository, args, as_of, *, selection=None):
        scope = scope_payload_with_fingerprint(
            {
                "ledger_id": str(await repository.resolved_ledger_id()),
                "as_of": as_of.isoformat(),
                "timezone": get_actor_timezone(),
                "reporting_currency": await repository.get_reporting_currency(),
                **args.model_dump(mode="json"),
                "relational_predicates": selection.scope() if selection else [],
            }
        )
        return {
            **data,
            "query_scope": scope,
            "scope_fingerprint": scope["scope_fingerprint"],
        }

    def goal_service():
        # Per invocation: assessment services hold request-local caches.
        repository = LedgerAnalyticsRepository(
            market_data_provider=market_data_provider
        )
        return GoalAssessmentService(
            market_data_provider=market_data_provider,
            goal_repository=LedgerGoalRepository(
                market_data_provider=market_data_provider
            ),
            analytics_repository=repository,
        ), repository

    async def goals(args, *, selection=None):
        service, repo = goal_service()
        data = await service.portfolio(
            goal_ids=tuple(args.goal_ids) if args.goal_ids is not None else None,
            lifecycle_states=tuple(args.lifecycle_states),
            selection=selection,
        )
        return await scoped(data, repo, args, data["as_of"], selection=selection)

    async def goal_history(args):
        service, repo = goal_service()
        data = await service.health_series_batch(**args.model_dump())
        return await scoped(data, repo, args, args.end_date)

    async def goal_catalog(_args):
        return goal_factor_catalog_payload()

    async def statements(args):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.card_statements(**args.model_dump())

    async def payment_options(args):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.credit_card_payment_options(**args.model_dump())

    async def merchants(args):
        ledger = LedgerReadService(market_data_provider=market_data_provider)
        return await ledger.merchant_spending_summary(**args.model_dump())

    relations = []

    stored_fields = {
        "category": (
            "id name type parent_id archived_at notes icon_key color sort_order "
            "is_budgetable created_at"
        ),
        "account": (
            "id name type is_liquid debt_class is_system system_purpose "
            "card_network card_last4 opening_balance_as_of"
        ),
        "installment": (
            "id name status currency account_id category_id frequency start_date "
            "next_due_date installments_total installments_paid amount_basis "
            "fee_basis fee_amount auto_post exclude_from_budget exclude_from_ei notes"
        ),
        "subscription": (
            "id name amount currency account_id category_id auto_post source_url "
            "created_at updated_at"
        ),
        "goal": "id lifecycle_state created_at updated_at",
    }

    def relation(
        domain,
        view,
        producer,
        parameters,
        execute,
        extractor,
        rows,
        keys,
        model,
        schema_path,
        defaults,
        meaning,
        *,
        parents=(),
        element=None,
        fields=None,
        column_paths=None,
    ):
        column_paths = column_paths or {}
        columns = (
            columns_for_model(
                model, schema_path, element=element, column_paths=column_paths
            )
            if model
            else {}
        )
        if fields is not None:
            columns = {name: columns[name] for name in fields}
        columns.update({parent.name: dict(parent.schema) for parent in parents})
        temporal_basis = parameters.temporal_basis
        if producer == "subscriptions":
            for name, shape in columns.items():
                root = name.split(".", 1)[0]
                shape["temporal_basis"] = (
                    "pause_intervals_at_observation_date"
                    if root == "active"
                    else "schedule_projection_at_observation_date"
                    if root
                    in {
                        "next_due_date",
                        "next_due_occurrence_key",
                        "outstanding_occurrence_keys",
                    }
                    else "recorded_schedule_validity"
                    if root == "schedule_revisions"
                    else "recorded_pause_intervals"
                    if root == "pause_intervals"
                    else "posted_occurrence_bindings"
                    if root in {"occurrence_bindings", "posted_occurrence_keys"}
                    else "observation_date"
                    if root == "as_of"
                    else "current_accepted_contract"
                    if root in {"amount", "currency", "frequency", "schedule"}
                    else "current_entity_registry"
                )
        if view == "default" and domain in stored_fields:
            execute = record_reader(
                domain, stored_fields[domain].split(), execute, columns, column_paths
            )
        relations.append(
            Relation(
                domain=domain,
                view=view,
                execution="relation"
                if producer in {"transaction.sources", "categories"}
                else "function",
                temporal_basis=temporal_basis,
                producer=producer,
                parameters=parameters,
                execute=execute,
                effect="projection"
                if producer
                in {
                    "accounts",
                    "payments",
                    "account.statements",
                    "account.payment_options",
                    # Historical assessments materialize missing closed-period
                    # snapshots within the query's owning transaction.
                    "goal.health",
                }
                else "read",
                extractors=(extractor,) if extractor else (),
                rows=rows,
                keys=tuple(keys.split()),
                meaning=meaning,
                columns=columns,
                column_paths=column_paths,
                default_columns=tuple(defaults.split()),
                parents=parents,
                element=element,
            )
        )

    relation(
        "transaction",
        "sources",
        "transaction.sources",
        p.TransactionSources,
        transaction_sources,
        None,
        "items",
        "provider account_id external_id",
        TransactionSourceRecord,
        "",
        "transaction_id provider external_id account_id data_json",
        "Immutable source records linked to transactions, including voided "
        "transactions. Original fields remain in data_json; they are source data, "
        "not interpreted ledger amounts.",
    )
    from vestry.application.services.vql_transactions import transaction_relations

    relations.extend(transaction_relations(market_data_provider))
    relation(
        "account",
        "default",
        "accounts",
        p.Observation,
        accounts,
        provenance.extract_accounts_read_evidence,
        "accounts",
        "id",
        LedgerAccountsReadResponse,
        "accounts",
        "name account_type posted_balance currency_code is_liquid",
        "Current account stock; not period income or cash flow.",
        column_paths={"account_type": "type"},
    )
    ranked_category = columns_for_model(BookkeepingDefaultsResult, "top_categories")
    ranked_tag = columns_for_model(
        BookkeepingDefaultsResult, "suggested_tags", element="tag"
    )
    booking_fields = tuple(
        ParentColumn(
            name=name,
            rows="",
            field=field,
            schema={**shape, "nullable": True},
            key=False,
        )
        for name, field, shape in (
            ("category_id", "top_categories.0.id", ranked_category["id"]),
            ("category_path", "top_categories.0.path", ranked_category["path"]),
            ("budget_tag", "suggested_tags.0", ranked_tag["tag"]),
        )
    )
    for view, rows, keys, defaults in (
        (
            "defaults",
            "",
            "",
            "category_id category_path top_category_confidence "
            "budget_tag tag_confidence",
        ),
        ("candidate_accounts", "top_accounts", "id", "id name count score"),
        (
            "candidate_categories",
            "top_categories",
            "category_id",
            "category_id name path count score",
        ),
        (
            "matching_history",
            "recent_matches",
            "transaction_id",
            "transaction_id description amount currency category source_account budget_tag",
        ),
    ):
        relation(
            "transaction",
            view,
            "transaction.defaults",
            TransactionDefaults,
            transaction_defaults,
            provenance.extract_bookkeeping_defaults_evidence,
            rows,
            keys,
            BookkeepingDefaultsResult,
            rows,
            defaults,
            "History-derived booking suggestions. transaction.defaults returns the "
            "leading category and budget tag, each with its confidence. Candidate "
            "views expose alternatives and matching_history identifies source rows.",
            fields=(
                ("match_count", "match_basis", "top_category_confidence", "tag_confidence",
                 "suggested_title", "title_confidence", "top_account_confidence", "candidate_source")
                if view == "defaults" else None
            ),
            parents=booking_fields if view == "defaults" else (),
            column_paths={"category_id": "id"}
            if view == "candidate_categories"
            else {"category": "category_path", "transaction_date": "date"}
            if view == "matching_history"
            else None,
        )
    relation(
        "transaction",
        "suggested_tags",
        "transaction.defaults",
        TransactionDefaults,
        transaction_defaults,
        provenance.extract_bookkeeping_defaults_evidence,
        "suggested_tags",
        "tag",
        BookkeepingDefaultsResult,
        "suggested_tags",
        "tag",
        "History-derived tag suggestions from the same result as transaction.defaults; "
        "tag_confidence in defaults describes this suggestion set.",
        element="tag",
    )
    relation(
        "category",
        "default",
        "categories",
        p.Categories,
        categories,
        provenance.extract_categories_read_evidence,
        "items",
        "category_id",
        CategoryResponse,
        "",
        "category_id name category_type parent_id",
        "Ledger-scoped hierarchy. Use category_id for joins and transaction proposals.",
        column_paths={"category_id": "id", "category_type": "type"},
    )
    relation(
        "subscription",
        "default",
        "subscriptions",
        p.Subscriptions,
        subscriptions,
        provenance.extract_subscriptions_read_evidence,
        "subscriptions",
        "id",
        LedgerSubscriptionsReadResponse,
        "subscriptions",
        "name account_name category_path amount frequency next_due_date active",
        "Current accepted contract charge and recurrence, including a replacement "
        "before its first charge. as_of observes pause status and the schedule "
        "projection; it does not reconstruct past amounts or contract terms. "
        "Neither a monthly equivalent nor cash already paid. Recorded schedule "
        "revisions are available through subscription.schedule.",
        column_paths={"frequency": "schedule.frequency"},
    )
    from vestry.application.services.vql_subscriptions import (
        subscription_calendar_relations,
    )

    relations.extend(subscription_calendar_relations(market_data_provider))
    relation(
        "installment",
        "default",
        "installments",
        p.Installments,
        installments,
        provenance.extract_installments_read_evidence,
        "items",
        "id",
        LedgerInstallmentsReadResponse,
        "items",
        "name account_name category_path remaining_principal remaining_fee "
        "regular_payment_amount next_due_date status",
        "Current contracts and remaining commitments; arbitrary "
        "historical reconstruction is unavailable.",
    )
    relation(
        "installment",
        "schedule",
        "installments",
        p.Installments,
        installments,
        provenance.extract_installments_read_evidence,
        "items.*.schedule",
        "sequence",
        LedgerInstallmentsReadResponse,
        "items.*.schedule",
        "installment_id sequence due_date principal fee progress",
        "Contract payment schedule; each period belongs to one installment.",
        parents=(
            ParentColumn(
                name="installment_id",
                rows="items.*",
                field="id",
                schema={"type": "string"},
            ),
        ),
    )
    for (
        domain,
        producer,
        parameters,
        execute,
        extractor,
        model,
        root,
        key,
        schema_root,
    ) in (
        (
            "subscription",
            "subscriptions",
            p.Subscriptions,
            subscriptions,
            provenance.extract_subscriptions_read_evidence,
            LedgerSubscriptionsReadResponse,
            "subscriptions",
            "id",
            "subscriptions.*.",
        ),
        (
            "installment",
            "installments",
            p.Installments,
            installments,
            provenance.extract_installments_read_evidence,
            LedgerInstallmentsReadResponse,
            "items",
            "id",
            "items.*.",
        ),
    ):
        parent = f"{domain}_id"
        relation(
            domain,
            "tags",
            producer,
            parameters,
            execute,
            extractor,
            f"{root}.*.tags",
            "tag",
            model,
            f"{schema_root}tags",
            f"{parent} tag",
            "Recorded tags, one row per source element. Empty and null arrays "
            "produce no tag rows; source order and parent identity are preserved.",
            parents=(
                ParentColumn(
                    name=parent, rows=f"{root}.*", field=key, schema={"type": "string"}
                ),
            ),
            element="tag",
        )
    for domain, view, parameters in (
        ("payment", "default", p.Payments),
        ("subscription", "occurrences", p.SubscriptionOccurrences),
        ("installment", "payments", p.InstallmentPayments),
    ):
        relation(
            domain,
            view,
            "payments",
            parameters,
            payments,
            provenance.extract_upcoming_payments_read_evidence,
            "obligations",
            "source_id occurrence_key",
            LedgerUpcomingPaymentsReadResponse,
            "obligations",
            "name due_date amount currency account_name payment_effect",
            "Canonical upcoming obligations with source and occurrence identity "
            "and attributable totals. Card charges and repayments are distinct "
            "effects. Explicitly reminder-suppressed statements are omitted; "
            "never infer an overdue recommendation from those statements.",
        )
    for view, path, model, keys, defaults in (
        (
            "default",
            "",
            BudgetPlanAvailable,
            "month",
            "month total_amount spent remaining availability",
        ),
        (
            "categories",
            "categories",
            BudgetPlanCategoryItem,
            "category_id",
            "category_id category_name allocated_amount spent remaining",
        ),
        (
            "tags",
            "tags",
            BudgetPlanTagItem,
            "tag",
            "tag allocated_amount spent remaining",
        ),
    ):
        relation(
            "budget",
            view,
            "budget.execution",
            p.Budget,
            budget,
            provenance.extract_budget_plan_evidence,
            path,
            keys,
            model,
            "",
            defaults,
            "Effective monthly allocation and execution at the cut-off. "
            "Category and tag scopes overlap and must not be added "
            "together.",
            column_paths={
                "spent": "forecast.spent",
                "utilization_pct": "forecast.actual_pct",
                "daily_budget_amount": "forecast.daily_budget_amount",
                "period_daily_budget_amount": "forecast.even_daily_amount",
            },
            parents=(
                ParentColumn(
                    name="currency",
                    rows="",
                    field="currency",
                    schema={"type": "string"},
                    key=False,
                ),
                ParentColumn(
                    name="period_month_count",
                    rows="",
                    field="period_month_count",
                    schema={"type": "integer", "unit": "month"},
                    key=False,
                ),
            )
            if path
            else (),
        )
    for view, path, model, keys, defaults in (
        (
            "definition",
            "",
            BudgetPlanDefinitionAvailable,
            "month",
            "month total_amount allocated_amount tag_allocated_amount "
            "unallocated_amount currency availability",
        ),
        (
            "definition_categories",
            "categories",
            BudgetPlanDefinitionCategory,
            "category_id",
            "category_id category_name allocated_amount",
        ),
        (
            "definition_tags",
            "tags",
            BudgetPlanDefinitionTag,
            "tag",
            "tag allocated_amount",
        ),
        (
            "definition_leaves",
            "leaf_allocations",
            BudgetPlanLeafAllocation,
            "category_id",
            "category_id parent_category_id name amount",
        ),
    ):
        relation(
            "budget",
            view,
            "budget.definition",
            p.Budget,
            budget_definition,
            provenance.extract_budget_plan_definition_evidence,
            path,
            keys,
            model,
            "",
            defaults,
            "Authored budget definition without execution metrics. "
            "Category, leaf and tag allocations overlap; "
            "do not add these grains together.",
            parents=tuple(
                ParentColumn(name=name, rows="", field=name, schema=schema, key=False)
                for name, schema in (
                    ("currency", {"type": "string"}),
                    ("period_month_count", {"type": "integer", "unit": "month"}),
                )
            )
            if path
            else (),
        )
    relation(
        "budget",
        "forecast",
        "budget.forecast",
        p.SpendingForecast,
        spending_forecast,
        provenance.extract_spending_forecast_evidence,
        "items",
        "scope identity month",
        SpendingForecastRecord,
        "",
        "scope identity month actual_spend forecast_total_spend "
        "forecast_remaining_spend currency",
        "Canonical recorded spending and dated forecasts shared with the UI. "
        "Six completed months, current month and five future months. "
        "Category plus other scopes sum to total; tag and category scopes overlap. "
        "Budget exclusion applies unless account_id selects "
        "the account spending policy. "
        "Forecast amounts are estimates, not booked transactions or amounts due.",
    )
    relations.append(budget_history_relation(market_data_provider))
    from vestry.application.services.vql_goals import (
        goal_definition_relation,
        goal_funding_source_relation,
        goal_rule_relation,
    )

    relations.extend(
        (
            goal_rule_relation(market_data_provider),
            goal_definition_relation(market_data_provider),
            goal_funding_source_relation(market_data_provider),
        )
    )
    goal_columns = columns_for_model(GoalResponse)
    factor_columns = tuple(
        name
        for name in columns_for_model(GoalFactorAssessmentResponse)
        if name
        not in {
            "observation.metric_key",
            "observation.source_kind",
            "observation.source_record_key",
            "observation.source_locator",
            "observation.evaluator_version",
            "observation.calculated_at",
            "observation.captured_at",
        }
    )
    goal_fields = {
        "factors": factor_columns,
        "default": tuple(
            name
            for name in goal_columns
            if not name.startswith(("definition.funding_plan.", "funding."))
        ),
        "funding": tuple(
            name
            for name in goal_columns
            if name
            in {
                "id",
                "lifecycle_state",
                "definition.id",
                "definition.title",
                "definition.effective_from",
            }
            or name.startswith(("definition.funding_plan.", "funding."))
        ),
    }
    for view, path, params, execute, model in (
        ("default", "goals", p.Goals, goals, GoalResponse),
        ("funding", "goals", p.Goals, goals, GoalResponse),
        (
            "factors",
            "goals.*.assessment.factors",
            p.Goals,
            goals,
            GoalFactorAssessmentResponse,
        ),
        (
            "health",
            "series.*.points",
            p.GoalHistory,
            goal_history,
            GoalHealthSeriesPoint,
        ),
    ):
        nested = view in {"factors", "health"}
        relation(
            "goal",
            view,
            "goals" if view in {"default", "funding", "factors"} else "goal." + view,
            params,
            execute,
            extract_goal_evidence,
            path,
            "factor_rule_id"
            if view == "factors"
            else "period_end"
            if view == "health"
            else "id",
            model,
            "",
            "goal_title metric_key health observation.canonical_value observation.unit "
            "observation.window_start observation.window_end "
            "observation.period_state observation.availability shortfall_to_healthy"
            if view == "factors"
            else "goal_title period_end health availability"
            if view == "health"
            else "definition.title lifecycle_state definition.funding_plan.currency "
            "definition.funding_plan.target_amount "
            "definition.funding_plan.target_date "
            "definition.funding_plan.monthly_contribution funding.current_amount"
            if view == "funding"
            else (
                "definition.title lifecycle_state"
            ),
            {
                "funding": "Optional contribution plan and allocated funds. "
                "Its target is a funding amount, independent of metric thresholds.",
                "factors": "Measured goal factors with their observation windows "
                "and gaps to the configured healthy boundaries.",
                "health": "Historical assessments at each period_end in the "
                "requested date range, using that period's effective definition. "
                "Current lifecycle and assessment are in goal.default.",
            }.get(
                view,
                "Goal lifecycle and metric assessment. Rules and measured factors "
                "are in goal.rules and goal.factors; optional contributions are "
                "in goal.funding. Funding-plan absence does not imply missing "
                "assessment or metric targets.",
            ),
            parents=(
                ParentColumn(
                    name="goal_id",
                    rows="goals.*" if view == "factors" else "series.*",
                    field="id" if view == "factors" else "goal_id",
                    schema={"type": "string"},
                ),
                *(
                    (
                        ParentColumn(
                            name="goal_title",
                            rows="series.*",
                            field="title",
                            schema={"type": "string"},
                            key=False,
                        ),
                    )
                    if view == "health"
                    else (
                        ParentColumn(
                            name="goal_title",
                            rows="goals.*",
                            field="definition.title",
                            schema={"type": "string"},
                            key=False,
                        ),
                    )
                    if view == "factors"
                    else ()
                ),
            )
            if nested
            else (),
            fields=goal_fields.get(view),
        )
    for view, path, key, model, defaults, meaning in (
        (
            "health_factors",
            "factors",
            "factor_rule_id",
            GoalFactorAssessmentResponse,
            "goal_title period_end metric_key observation.canonical_value "
            "observation.unit observation.window_start observation.window_end "
            "observation.period_state health shortfall_to_healthy",
            "Historical measured factors evaluated using each period's effective "
            "definition. Goal, period and rule identity distinguish repeated "
            "metrics and observation windows.",
        ),
        (
            "health_rules",
            "factor_rules",
            "id",
            GoalFactorRuleResponse,
            "goal_title period_end metric_key window.kind window.months "
            "healthy_boundary critical_boundary direction",
            "Rules effective at each historical assessment period, "
            "not today's thresholds "
            "applied retrospectively. Join goal.health on goal_id and period_end for "
            "definition_revision_id and definition_effective_from.",
        ),
        (
            "health_inputs",
            "health_inputs",
            "factor_rule_id",
            GoalHealthInputResponse,
            "goal_title period_end metric_key health health_effect availability "
            "is_partial",
            "Complete health aggregation inputs for each historical period. "
            "Includes factors omitted from numeric detail by factor_keys; "
            "do not infer overall health from a subset.",
        ),
    ):
        relation(
            "goal",
            view,
            "goal.health",
            p.GoalHistory,
            goal_history,
            extract_goal_evidence,
            "series.*.points.*." + path,
            key,
            model,
            "",
            defaults,
            meaning,
            fields=factor_columns if view == "health_factors" else None,
            parents=(
                ParentColumn(
                    name="goal_id",
                    rows="series.*",
                    field="goal_id",
                    schema={"type": "string"},
                ),
                ParentColumn(
                    name="goal_title",
                    rows="series.*",
                    field="title",
                    schema={"type": "string"},
                    key=False,
                ),
                ParentColumn(
                    name="period_end",
                    rows="series.*.points.*",
                    field="period_end",
                    schema={"type": "string", "format": "date"},
                ),
            ),
        )
    relation(
        "goal",
        "catalog",
        "goal.catalog",
        p.Parameters,
        goal_catalog,
        None,
        "factors",
        "key",
        GoalFactorCatalogResponse,
        "factors",
        "key label unit_kind",
        "Supported goal factors and legal observation windows.",
    )
    relation(
        "account",
        "balance_history",
        "account.balance_history",
        p.AccountBalanceHistory,
        account_balance_history,
        balance_history_evidence,
        "points",
        "date",
        MonthlyAccountBalance,
        "",
        "date balance change",
        "Account-currency balance at each calendar month end from opening coverage. "
        "Includes the final partial month through as_of and outstanding card installments.",
        parents=(
            ParentColumn(
                name="currency",
                rows="",
                field="currency",
                schema={"type": "string"},
                key=False,
            ),
            ParentColumn(
                name="account_id",
                rows="",
                field="account_id",
                schema={"type": "string"},
            ),
            ParentColumn(
                name="covered_from",
                rows="",
                field="covered_from",
                schema={"type": "string", "format": "date"},
                key=False,
            ),
        ),
    )
    relation(
        "account",
        "statements",
        "account.statements",
        p.Account,
        statements,
        provenance.extract_card_statement_read_evidence,
        "cards.*.statements",
        "id",
        LedgerCardStatementHistoryReadResponse,
        "cards.*.statements",
        "account_id account_name currency closing_date due_date statement_balance "
        "is_confirmed remaining_due obligation_state",
        "Current and historical ledger billing-cycle snapshots in account currency. "
        "is_confirmed identifies cycles with a recorded issuer closing-balance "
        "confirmation; other cycles are calculated from the ledger. "
        "remaining_due is the statement obligation at this query's as_of date, "
        "not the current account exposure. Historical statements can overlap "
        "through carry-forward; payment_options resolves actionable obligations. "
        "User-handled (manually closed) statements are omitted "
        "before evidence generation.",
        parents=(
            ParentColumn(
                name="account_id",
                rows="cards.*",
                field="account_id",
                schema={"type": "string"},
            ),
            *(
                ParentColumn(
                    name=field,
                    rows="cards.*",
                    field=field,
                    schema=columns_for_model(
                        LedgerCardStatementHistoryReadResponse, "cards.*"
                    )[field],
                    key=False,
                )
                for field in ("account_name", "currency", "statement_payment_status")
            ),
        ),
    )
    relation(
        "account",
        "payment_options",
        "account.payment_options",
        p.Account,
        payment_options,
        provenance.extract_credit_card_payment_options_evidence,
        "cards.*.payable_statements",
        "statement_id",
        LedgerCreditCardPaymentOptionsReadResponse,
        "cards.*.payable_statements",
        "account_id account_name currency statement_id due_date remaining_due "
        "minimum_payment_due recommendation_allowed",
        "Canonical payment choices, not additive cash obligations: paying a "
        "newer statement removes the overlap with older statements. User-handled "
        "statements are excluded. recommendation_allowed governs reminders.",
        parents=(
            ParentColumn(
                name="account_id",
                rows="cards.*",
                field="account_id",
                schema={"type": "string"},
            ),
            *(
                ParentColumn(
                    name=field,
                    rows="cards.*",
                    field=field,
                    schema=columns_for_model(
                        LedgerCreditCardPaymentOptionsReadResponse, "cards.*"
                    )[field],
                    key=False,
                )
                for field in ("account_name", "currency")
            ),
        ),
    )
    relation(
        "account",
        "funding",
        "account.payment_options",
        p.Account,
        payment_options,
        provenance.extract_credit_card_payment_options_evidence,
        "funding_accounts",
        "account_id",
        LedgerCreditCardPaymentOptionsReadResponse,
        "funding_accounts",
        "account_name currency current_balance is_liquid",
        "Funding accounts with their recorded liquidity flag; "
        "names do not imply liquidity.",
    )
    relation(
        "transaction",
        "merchants",
        "transaction.merchants",
        p.Merchants,
        merchants,
        provenance.extract_merchant_spending_summary_evidence,
        "merchants",
        "merchant_key currency",
        LedgerMerchantSpendingSummaryResponse,
        "merchants",
        "merchant currency total_amount transaction_count",
        "Canonical merchant aggregation; pagination completeness is explicit.",
    )
    from vestry.application.services.vql_artifacts import artifact_relations
    from vestry.application.services.vql_cash_projection import projection_relations
    from vestry.application.services.vql_financial import financial_relations
    from vestry.application.services.vql_fx import fx_relation

    return Catalog(
        [
            *relations,
            *artifact_relations(market_data_provider, workspace, columns_for_model),
            *financial_relations(market_data_provider, columns_for_model),
            *projection_relations(market_data_provider),
            fx_relation(market_data_provider, columns_for_model),
        ],
        parameter_defaults={"as_of": ledger_business_date},
    )
