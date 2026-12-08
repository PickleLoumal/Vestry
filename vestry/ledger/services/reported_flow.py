"""Compose reporting-currency projections over the canonical posted relation.

Only distinct FX requirements cross the database boundary before execution.
Amounts, historical category identities and aggregate membership stay in SQL.
The FX service still owns quote selection; PostgreSQL applies ISO minor units.
"""

from decimal import Decimal

from sqlalchemy import (
    JSON,
    Date,
    Numeric,
    String,
    bindparam,
    case,
    cast,
    column,
    func,
    select,
    text,
    true,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY

from vestry.ledger.currencies import currency_minor_units


def reporting_rate_join(source, *, currency, date_field, rates):
    """Join the canonical dated quotes to any posted monetary relation."""
    rate = Decimal(1)
    relation = source
    if rates:
        quotes = (
            func.unnest(
                bindparam(
                    "fx_currencies", [row[0] for row in rates], type_=ARRAY(String)
                ),
                bindparam("fx_dates", [row[1] for row in rates], type_=ARRAY(Date)),
                bindparam("fx_rates", [row[2] for row in rates], type_=ARRAY(Numeric)),
            )
            .table_valued(
                column("currency", String), column("day", Date), column("rate", Numeric)
            )
            .render_derived(name="reporting_quotes")
        )
        relation = source.outerjoin(
            quotes,
            (func.upper(source.c.currency) == quotes.c.currency)
            & (source.c[date_field] == quotes.c.day),
        )
        rate = case(
            (func.upper(source.c.currency) == currency, Decimal(1)),
            else_=quotes.c.rate,
        )
    return relation, rate


def reported_amount(amount, rate, currency):
    """Use the ledger's per-entry minor-unit rounding before aggregation."""
    return func.round(
        func.abs(amount) * rate, currency_minor_units(currency), type_=Numeric
    )


def reported_flow_relation(flows, *, currency, rates):
    source = flows.subquery("economic_flows")
    relation, rate = reporting_rate_join(
        source, currency=currency, date_field="occurred_at", rates=rates
    )
    category = source.c.category_snapshot
    return select(
        cast(source.c.transaction_id, String).label("id"),
        cast(source.c.journal_entry_id, String).label("journal_entry_id"),
        source.c.occurred_at.label("transaction_date"),
        source.c.description,
        category["id"].astext.label("category_id"),
        category["root_id"].astext.label("root_category_id"),
        func.coalesce(category["root_name"].astext, "Uncategorized").label(
            "root_category_name"
        ),
        func.coalesce(category["name"].astext, "Uncategorized").label("category_name"),
        func.coalesce(category["path"].astext, "Uncategorized").label("category_path"),
        category["icon_key"].astext.label("category_icon_key"),
        source.c.flow_type.label("type"),
        reported_amount(source.c.amount_signed, rate, currency).label("amount_base"),
        source.c.tags,
        source.c.exclude_from_budget,
        source.c.exclude_from_ei,
        (
            source.c.category_id.is_not(None)
            & (category.is_(None) | (category == JSON.NULL))
        ).label("missing_category_history"),
    ).select_from(relation)


def monthly_cashflow_relation(flows):
    """Reduce the source before materializing its monthly calendar series."""
    period = flows.transaction_date.strftime("%Y-%m")
    return flows.aggregate(
        income=flows.amount_base.sum(where=flows.type == "income").fill_null(0),
        expense=flows.amount_base.sum(where=flows.type == "expense").fill_null(0),
        transaction_count=flows.count(),
        by={"period": period},
    ).order_by("period")


def mtd_comparison_relation(flows, periods):
    return flows.aggregate(
        **{
            f"{period}_mtd_{kind}": flows.amount_base.sum(
                where=(flows.type == kind) & flows.transaction_date.between(start, end)
            ).fill_null(0)
            for period, (start, end) in periods.items()
            for kind in ("income", "expense")
        }
    )


def mtd_comparison_records(row, periods):
    dates = {
        f"{period}_period": {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        for period, (start, end) in periods.items()
    }
    return {
        kind: {
            **dates,
            **{
                f"{period}_mtd_{kind}": row[f"{period}_mtd_{kind}"]
                for period in periods
            },
        }
        for kind in ("income", "expense")
    }


def category_month_statement(flows, categories, *, start, end, currency):
    """Recorded root-category expenses on a complete calendar-month grid.

    The registry owns current labels; historical postings retain category IDs
    and supply labels for roots no longer in that registry. Zero months remain
    observations of recorded activity, not assertions of complete bookkeeping.
    """
    from sqlalchemy import Integer, literal

    source = flows.cte("history_flows")
    key = func.coalesce(
        source.c.root_category_id, "name:" + source.c.root_category_name
    )
    roots = categories.subquery("history_registry")
    candidates = union_all(
        select(
            roots.c.category_id.label("category_key"),
            roots.c.category_id,
            roots.c.category,
            literal(0).label("priority"),
        ),
        select(
            key.label("category_key"),
            source.c.root_category_id.label("category_id"),
            source.c.root_category_name.label("category"),
            literal(1).label("priority"),
        ),
    ).subquery("history_category_candidates")
    registry = (
        select(
            candidates.c.category_key, candidates.c.category_id, candidates.c.category
        )
        .distinct(candidates.c.category_key)
        .order_by(
            candidates.c.category_key, candidates.c.priority, candidates.c.category
        )
        .subquery("history_categories")
    )
    month = func.to_char(source.c.transaction_date, "YYYY-MM", type_=String)
    totals = (
        select(
            key.label("category_key"),
            month.label("month"),
            func.sum(source.c.amount_base).label("amount"),
            func.count().label("source_posting_count"),
            func.bool_or(source.c.missing_category_history).label(
                "missing_category_history"
            ),
        )
        .group_by(key, month)
        .subquery("history_monthly_totals")
    )
    months = (
        func.generate_series(
            cast(start, Date), cast(end, Date), text("interval '1 month'")
        )
        .table_valued(column("month", Date))
        .render_derived(name="history_months")
    )
    label = func.to_char(months.c.month, "YYYY-MM", type_=String)
    return select(
        registry.c.category_key,
        registry.c.category_id,
        registry.c.category,
        label.label("month"),
        func.coalesce(totals.c.amount, Decimal(0)).label("amount"),
        literal(currency, type_=String).label("currency"),
        func.coalesce(totals.c.source_posting_count, 0)
        .cast(Integer)
        .label("source_posting_count"),
        func.coalesce(totals.c.missing_category_history, False).label(
            "missing_category_history"
        ),
    ).select_from(
        registry.join(months, true()).outerjoin(
            totals,
            (registry.c.category_key == totals.c.category_key)
            & (label == totals.c.month),
        )
    )


def interval_cashflow_relation(flows, buckets):
    """Aggregate bounded observation intervals before reading their values."""
    import ibis

    interval = ibis.cases(
        *(
            (flows.transaction_date.between(start, end), ordinal)
            for ordinal, (start, end) in enumerate(buckets)
        ),
        else_=None,
    )
    return flows.aggregate(
        income=flows.amount_base.sum(where=flows.type == "income").fill_null(0),
        expense=flows.amount_base.sum(where=flows.type == "expense").fill_null(0),
        by={"interval": interval},
    )


def category_breakdown_relation(flows, category_view):
    """Group by historical identity; equal leaf names stay separate."""
    from vestry.ledger.analysis_scope import CategoryView

    if category_view is CategoryView.ROOT:
        identifier, name = flows.root_category_id, flows.root_category_name
        path = name
    else:
        identifier = flows.category_id
        name = (
            flows.category_name
            if category_view is CategoryView.LEAF
            else flows.category_path
        )
        path = flows.category_path
    return flows.aggregate(
        amount=flows.amount_base.sum(),
        transaction_count=flows.count(),
        missing_category_history=flows.missing_category_history.any(),
        by={
            "category_id": identifier,
            "root_category_id": flows.root_category_id,
            "name": name,
            "path": path,
        },
    ).order_by(lambda t: t.amount.desc())


def select_reporting_flows(
    flows, *, categories, exclude_categories, category_match, min_amount, max_amount
):
    """Compose category and reporting-amount predicates before materialization."""
    import ibis

    path = flows.category_path.lower()
    predicates = []
    for names, exclude in ((categories, False), (exclude_categories, True)):
        if names:
            matches = [
                (path == name.lower())
                | (
                    path.startswith(name.lower() + " / ")
                    if category_match == "root"
                    else ibis.literal(False)
                )
                for name in names
            ]
            match = ibis.or_(*matches)
            predicates.append(~match if exclude else match)
    if min_amount is not None:
        predicates.append(flows.amount_base >= Decimal(str(min_amount)))
    if max_amount is not None:
        predicates.append(flows.amount_base <= Decimal(str(max_amount)))
    return flows.filter(predicates) if predicates else flows


def period_breakdown_relation(flows, *, group_by, category_view, sort_by, top_n):
    """Reduce complete selected members; LIMIT applies only to display groups."""
    if group_by in {"day", "week", "month"}:
        day = flows.transaction_date
        period = (
            day.iso_year().cast("string")
            + "-W"
            + day.week_of_year().cast("string").lpad(2, "0")
            if group_by == "week"
            else day.strftime({"day": "%Y-%m-%d", "month": "%Y-%m"}[group_by])
        )
        return flows.aggregate(
            amount=flows.amount_base.sum(), by={"period": period}
        ).order_by("period")
    groups = category_breakdown_relation(flows, category_view)
    groups = groups.order_by(
        [groups.name, groups.category_id]
        if sort_by == "name"
        else [groups.amount.desc(), groups.category_id]
    )
    return groups.limit(top_n) if top_n > 0 else groups


def category_records(rows, scope):
    records = []
    for row in rows:
        record = dict(row)
        if record.pop("missing_category_history"):
            raise ValueError(
                "Posted category history is missing; run the category history migration"
            )
        records.append(
            {
                **record,
                "amount": float(record["amount"]),
                "currency": scope.reporting_currency,
                "category_view": scope.category_view.value,
            }
        )
    return records


def monthly_records(rows, window):
    """Expand only calendar gaps; financial reductions already ran in SQL."""
    periods = {row["period"]: row for row in rows}
    return [
        {
            "period": period,
            "income": (row := periods.get(period, {})).get("income", Decimal(0)),
            "expense": row.get("expense", Decimal(0)),
            "net": row.get("income", Decimal(0)) - row.get("expense", Decimal(0)),
            "transaction_count": row.get("transaction_count", 0),
            "is_partial": window.is_partial(period),
        }
        for period in window.periods
    ]
