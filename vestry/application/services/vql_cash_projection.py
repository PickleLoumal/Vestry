"""Project one captured ledger or explicit opening into three composable relations."""

from decimal import Decimal

from vestry.attribution.contracts import (
    CanonicalLiteral,
    DomainFunctionDerivationDraft,
    EvidenceDerivationInput,
    LiteralSemanticKey,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.data_contract import columns_for_model
from vestry.domain.cash_projection import (
    TABLES,
    VERSION,
    Projection,
    ProjectionBasis,
    project,
    projection_unit,
)
from vestry.quantities.display import format_currency
from vestry.vql import VqlQueryError
from vestry.vql.catalog import Relation


def _capture(plan, basis, *, parent=None, lineage=None):
    report = project(plan, basis).model_dump(mode="json")
    arguments = {
        "currency": plan.currency,
        "plan": plan.model_dump(mode="json"),
        "basis": basis.model_dump(mode="json"),
    }
    issues = report["summary"]["issues"]
    scenario_id = scope_fingerprint(arguments)
    scope = {
        **basis.query_scope,
        "projection_id": scope_fingerprint(
            {"scenario": scenario_id, "parent": lineage, "evaluator": VERSION}
        ),
        "scope_kind": "cash_projection",
        "scenario_id": scenario_id,
        "start_date": plan.start_date.isoformat(),
        "as_of": plan.as_of.isoformat(),
        "end_date": plan.end_date.isoformat(),
        "reporting_currency": plan.currency,
        "settlement_grain": "daily_close",
        "daily_budget": "pooled_per_rate_same_day_then_later_then_earlier",
        "assumptions": plan.model_dump(
            mode="json",
            exclude={"opening", "start_date", "as_of", "end_date", "currency"},
        ),
        "issues": issues,
        "budget_occurrences": [
            row["occurrence_key"]
            for row in report["events"]
            if row["kind"] == "expense"
            and not row["exclude_from_budget"]
            and plan.as_of.isoformat()
            < row["posting_date"]
            <= plan.end_date.isoformat()
        ],
    }
    if parent:
        scope["parent_result_id"] = parent
        scope["parent_projection_id"] = lineage
    return {
        **report,
        "calculation": {"evaluator_version": VERSION, "arguments": arguments},
        "availability": "partial" if issues else "available",
        "query_scope": scope,
    }


def _revise(data, revision):
    invocation = data["calculation"]
    if invocation["evaluator_version"] != VERSION:
        raise ValueError("The selected projection requires a fresh basis")
    arguments = invocation["arguments"]
    if revision.settlements:
        dates = {row["occurrence_key"]: row["cash_date"] for row in data["events"]}
        for timing in revision.settlements:
            if dates.get(timing.occurrence_key) == timing.cash_date.isoformat():
                raise ValueError(
                    f"{timing.occurrence_key} already settles on that date"
                )
    plan = Projection.model_validate(arguments["plan"]).revise(revision)
    basis = ProjectionBasis.model_validate(arguments["basis"])
    return plan, _capture(
        plan,
        basis,
        parent=revision.result_id,
        lineage=data["query_scope"]["projection_id"],
    )


def _evidence(data):
    yield EvidenceObservation(
        locator="calculation",
        source="calc",
        kind="context",
        label="Cash projection inputs",
        display_value="Dated events and budget assumptions",
        structured=data["calculation"],
        source_authority="parametric_unattributed"
        if data["calculation"]["arguments"]["plan"]["opening"]
        else "current_run_derivation",
    )


def _cell(data, row, field, path):
    table = path.partition(".")[0]
    unit = projection_unit(table, field)
    if unit is None:
        return None
    scope = data["query_scope"]
    identity = scope["scenario_id"]
    currency = scope["reporting_currency"]
    value = row[field]
    shape = TABLES[table].model_fields[field].json_schema_extra or {}
    common = {
        "source": "calc",
        "kind": "derived",
        "source_authority": "current_run_derivation",
        "locator": path,
        "label": shape.get("label", field),
        "scenario_id": identity,
        "calculation_method": VERSION,
        "metadata": {
            "metric_type": field,
            **(
                {"labels": {"en": shape["label"], **shape["labels"]}}
                if shape.get("labels")
                else {}
            ),
        },
        "derivation": DomainFunctionDerivationDraft(
            inputs=(EvidenceDerivationInput(locator="calculation"),),
            output_path=path,
        ),
    }
    if value is None or unit == "date":
        lexical = "null" if value is None else value
        return EvidenceObservation(
            **common,
            display_value=lexical,
            literal=CanonicalLiteral(
                lexical_value=lexical,
                datatype="null" if value is None else "date",
                semantic_key=LiteralSemanticKey(
                    field_id=field,
                    entity_id=identity + ":" + path,
                    scenario_id=identity,
                ),
            ),
        )
    day = row.get("date") or (
        row.get("cash_date") if field == "cash_change" else row.get("posting_date")
    )
    if table == "summary":
        day = {
            "opening_cash": scope["as_of"],
            "realized_net": scope["start_date"] + "/" + scope["as_of"],
            "ending_cash": scope["end_date"],
            "ending_surplus": scope["start_date"] + "/" + scope["end_date"],
            "minimum_cash": row["minimum_date"],
            "reserve_headroom": row["minimum_date"],
            "minimum_at_capacity": row["binding_date"],
            "tested_minimum": row["binding_date"],
            "payment_capacity": (scope["assumptions"].get("payment_test") or {}).get(
                "payment_date"
            ),
            "tested_payment": (scope["assumptions"].get("payment_test") or {}).get(
                "payment_date"
            ),
        }.get(field)
    numeric = Decimal(value)
    return EvidenceObservation(
        **common,
        display_value=format_currency(numeric, currency),
        numeric_value=numeric,
        currency=currency,
        unit="currency",
        measure=shape["measure"],
        metric_id=field,
        temporal_scope=day,
        entity_scope=scope.get("entity_scope") or "scenario:" + identity,
    )


def projection_relations(provider):
    async def execute(plan):
        if plan.opening:
            basis = ProjectionBasis(
                currency=plan.currency,
                **plan.opening.model_dump(),
                query_scope={"opening_basis": "hypothetical"},
            )
        else:
            from vestry.application.services.vql_projection import read_projection_basis

            try:
                basis = await read_projection_basis(
                    provider=provider,
                    start_date=plan.start_date,
                    as_of=plan.as_of,
                    end_date=plan.end_date,
                )
            except ValueError as exc:
                raise VqlQueryError(str(exc)) from exc
        try:
            return _capture(plan, basis)
        except ValueError as exc:
            raise VqlQueryError(str(exc)) from exc

    for table, view, keys, defaults, meaning in (
        (
            "summary",
            "projection",
            (),
            "ending_surplus ending_cash minimum_cash minimum_date first_shortfall "
            "reserve_headroom reserve opening_cash realized_net payment_capacity "
            "binding_date minimum_at_capacity tested_payment tested_minimum "
            "tested_shortfall "
            "currency issues",
            "Period net and closing liquid cash. Principal affects only cash. Minimum "
            "and first breach use future daily closes. Review issues before "
            "interpreting nulls.",
        ),
        (
            "days",
            "projection_days",
            ("date",),
            "date budget allocated uncommitted_spend net_change cash_change surplus "
            "cash_balance payment_capacity binding_date currency",
            "One row per future day. Rate windows replace base dates. Included "
            "obligations displace discretionary spend in the same rate pool, on their "
            "day first, then later and earlier days. Payment capacity is the largest "
            "extra one-time debit on that date preserving every projected closing "
            "reserve. binding_date is the earliest limiting close from that date. "
            "Both are null for an already infeasible or unknown cash path.",
        ),
        (
            "events",
            "projection_events",
            ("occurrence_key",),
            "occurrence_key source kind posting_date cash_date amount net_change "
            "cash_change included posted currency",
            "One booked or planned occurrence. Use keys for daily budget membership. "
            "Unknown settlement leaves the cash path unavailable.",
        ),
    ):
        fields = columns_for_model(TABLES[table])
        if table == "summary":
            fields["issues"] = {"type": "array", "items": {"type": "string"}}
        yield Relation(
            domain="financial",
            view=view,
            producer="financial.projection",
            parameters=Projection,
            execute=execute,
            extractors=(_evidence,),
            cell_extractor=_cell,
            rows=table,
            keys=keys,
            columns=fields,
            default_columns=tuple(defaults.split()),
            meaning=meaning,
            temporal_basis="current_contract_with_dated_projection",
            revise=_revise,
        )
