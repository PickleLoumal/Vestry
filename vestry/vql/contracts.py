"""Typed VQL requests shared by query and command transports."""

from collections import defaultdict
from decimal import Decimal
from functools import cached_property
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jsonpointer import JsonPointer, JsonPointerException
from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError, to_json

from vestry.domain.cash_projection import (
    DailyBudget,
    PaymentTest,
    PlannedEvent,
    Settlement,
)
from vestry.financial_formulas import PERIODIC_FORMULA_SYNTAX
from vestry.predicates import (
    PredicateOperator,
    comparison_operand,
    predicate_schema,
)
from vestry.quantities.formula_semantics import quantity_unit_syntax

type Identifier = Annotated[
    str,
    Field(
        pattern=r"^[^\W\d]\w*$",
        description=(
            "Local expression identifier: start with a letter or underscore; "
            "continue with letters, digits or underscores."
        ),
    ),
]
type QuantityUnit = Annotated[str, Field(description=quantity_unit_syntax())]
type Expression = Annotated[
    str,
    Field(
        description=(
            "Decimal arithmetic with source-owned units and evidence. Operators: "
            "+ - * / **, abs, round, ln (natural logarithm) and exp. ln/exp take "
            "dimensionless inputs. quantity(6, 'month') constructs a typed "
            "constant; recorded values use source references. Multiplying a "
            "recurring rate by a typed duration produces an amount. "
            "percent_to_ratio changes 3 percent to 0.03 ratio; ratio_to_percent "
            "changes 0.03 ratio to 3 percent. Both retain cadence. "
            "period_equivalent(value, 'month') converts recurring rates within "
            "calendar periods (month/quarter/year) or fixed periods (day/week); "
            "it expresses equivalent cost, not dated cash paid or compound return. "
            "convert_currency(value, 'HKD', fx) uses the named financial.fx "
            "relation and retains currency, cadence and rate evidence. Functions "
            "compose inside arithmetic. " + PERIODIC_FORMULA_SYNTAX
        )
    ),
]
type SourceAddress = Annotated[
    str,
    Field(
        json_schema_extra={
            "x-python-type": (
                "str | vestry.vql.sdk.ledger_client.references.SourceReference"
            )
        }
    ),
]


def decode_parameters[M: BaseModel](model: type[M], parameters: dict[str, Any]) -> M:
    """Validate protocol values as JSON, including strict ISO dates and UUIDs."""
    return model.model_validate_json(to_json(parameters))


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Query(Contract):
    """Bind a data source. Use a View over its name to select, filter and order."""

    name: Identifier
    domain: Literal[
        "transaction",
        "subscription",
        "installment",
        "budget",
        "goal",
        "account",
        "category",
        "payment",
        "financial",
        "ledger",
    ]
    view: str = "default"
    fresh: bool = Field(
        default=False,
        exclude_if=lambda v: not v,
        description="Explicitly start a new projection or refresh the ledger basis.",
    )
    all_rows: bool = Field(
        default=False,
        exclude_if=lambda value: not value,
        description="Allow an intentional full detail export.",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Operation arguments declared by describe(domain, view)['relations']"
            "[domain + '.' + view]['parameters']. Pass a reporting window here when "
            "the relation declares it. View.where filters fields returned by "
            "the relation. For financial.projection use as_of (actual close) and "
            "currency. Omit start_date and end_date for that calendar month. Custom "
            "periods require both inclusive dates. Omit opening to use the ledger. "
            "Standalone scenarios require opening={opening_cash,realized_net}. "
            "daily=[{name,rate},{name,rate,start_date,end_date}] replaces the "
            "undated base on the stated days. Add only new events as an array of "
            "{name,kind,amount,posting_date,cash_date} with positive amounts and "
            "kind income/expense/principal/transfer. Principal affects only cash. "
            "With daily rates put expense keys in included or additional. For a "
            "maximum payment set reserve and payment_test={payment_date}. To "
            "test paying more include the positive increment in payment_test.excess. "
            "The solver checks every close without adding an actual debit."
        ),
    )


class Predicate(Contract):
    model_config = ConfigDict(json_schema_extra=predicate_schema)

    field: str
    op: PredicateOperator = "eq"
    value: Any = Field(default=None, validate_default=True)
    negate: bool = Field(
        default=False, description="Logical NOT of this predicate; SQL null semantics."
    )

    @property
    def fields(self):
        return frozenset((self.field,))

    @field_validator("value")
    @classmethod
    def operand_shape(cls, value, info: ValidationInfo):
        if op := info.data.get("op"):
            comparison_operand(op, value)
        return value


def _predicate_kind(value):
    if isinstance(value, dict):
        return (
            "predicate_group"
            if "predicates" in value or value.get("op") in ("and", "or")
            else "predicate"
        )
    return "predicate_group" if isinstance(value, PredicateGroup) else "predicate"


class PredicateGroup(Contract):
    """Compose relational conditions with SQL three-valued Boolean logic."""

    op: Literal["and", "or"]
    predicates: list["Condition"]
    negate: bool = False

    @property
    def fields(self):
        return frozenset(f for p in self.predicates for f in p.fields)


Condition = Annotated[
    Annotated[Predicate, Tag("predicate")]
    | Annotated[PredicateGroup, Tag("predicate_group")],
    Discriminator(_predicate_kind),
]


class Order(Contract):
    field: str
    descending: bool = False


class Aggregate(Contract):
    name: Identifier
    op: Literal["sum", "mean", "median", "min", "max", "count"]
    field: str | None = None

    @model_validator(mode="after")
    def field_required(self):
        if self.op != "count" and not self.field:
            raise ValueError("Numeric aggregates require a field")
        return self


class DateBucket(Contract):
    name: Identifier
    op: Literal["date_bucket"]
    field: str
    unit: Literal["year", "quarter", "month", "week", "day"]
    timezone: str = Field(
        default="UTC",
        description=(
            "IANA timezone for timestamp-to-calendar conversion. Dates and "
            "timezone-free timestamps retain their calendar date."
        ),
    )

    @field_validator("timezone")
    @classmethod
    def iana_timezone(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("timezone must be an IANA timezone name") from exc
        return value


class PeriodEquivalent(Contract):
    """Compiled period conversion used by the SQL and proof operators."""

    name: Identifier
    op: Literal["period_equivalent"]
    field: str
    per_unit: Literal["month", "quarter", "year", "day", "week"]


class CurrencyConversion(Contract):
    """Compiled currency conversion used by the SQL and proof operators."""

    name: Identifier
    op: Literal["convert_currency"]
    field: str
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rates: str = Field(description="Name of a financial.fx relation in this plan.")


class TextSimilarity(Contract):
    """Lexical relevance in [0,1] after Unicode NFKC and case folding.

    The score preserves digits in merchant names and product codes, using word
    tokens and Chinese n-grams. Compare amounts, card digits, dates and source
    identities using exact typed predicates.
    """

    name: Identifier
    op: Literal["text_similarity"]
    field: str
    query: str = Field(
        min_length=1, description="Literal text to compare to each field value."
    )


class RowExpression(Contract):
    """Arithmetic over the current relation's fields, preserving every row."""

    name: Identifier
    op: Literal["expression"]
    expression: Expression = Field(
        description=(
            "Decimal arithmetic over fields in this row, including nested or joined "
            "names such as reporting_amount.amount or left.amount. Earlier derived "
            "fields are available. min/max compare values in this row; reductions "
            "belong in aggregates or metrics. For example "
            "(income - expense) / income."
        )
    )

    @cached_property
    def bound(self):
        from vestry.vql.metric_expression import bind_expression

        return bind_expression(self.expression, source="")


Derivation = Annotated[
    DateBucket | RowExpression | TextSimilarity,
    Field(discriminator="op"),
]


class Selection(Contract):
    columns: list[str] | None = Field(
        default=None,
        description=(
            "Output projection after derive, where, group_by and aggregates. "
            "For grouped results, names are group keys or aggregate names. "
            "Omit to retain the result's columns."
        ),
    )
    where: list[Condition] = Field(
        default_factory=list,
        description="AND of atomic or nested and/or predicates; SQL null semantics.",
    )
    having: list[Condition] = Field(
        default_factory=list,
        description=(
            "Predicates on grouped/aggregate columns, applied after aggregation."
        ),
    )
    order_by: list[Order] = Field(
        default_factory=list,
        description=(
            "Sort group keys or aggregate names after aggregation, before column "
            "projection; otherwise sort source columns."
        ),
    )
    limit: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Optional row selection after HAVING and ORDER BY. Omit for all rows."
        ),
    )
    group_by: list[str] = Field(default_factory=list)
    aggregates: list[Aggregate] = Field(default_factory=list)
    derive: list[Derivation] = Field(
        default_factory=list,
        description=(
            "Column transformations evaluated in order before filtering/grouping. "
            "expression composes Decimal arithmetic, currency and period "
            "conversions over named fields. "
            "text_similarity scores text on [0,1] for filtering or ranking. "
            "date_bucket groups dates or timestamps into calendar dates "
            "(Monday weeks), using its timezone for timestamp instants. "
            "Every selected row is transformed, with original evidence retained."
        ),
    )


class View(Selection):
    name: Identifier
    source: str

    @property
    def is_projection(self) -> bool:
        """Only a column selection or an ordered prefix of the source."""
        return not (
            self.where
            or self.derive
            or self.group_by
            or self.aggregates
            or self.having
            or self.order_by
        )


class Join(Contract):
    name: Identifier
    left: str
    right: str
    on: dict[str, str] = Field(
        min_length=1,
        description=(
            "Map a column in the left input to a column in the right input, "
            "using their existing names before this join. For example "
            "{'currency': 'base_currency'} joins those two input columns."
        ),
    )
    how: Literal["inner", "left", "semi", "anti"] = Field(
        default="left",
        description=(
            "inner/left return both inputs' columns, prefixed left. and right. "
            "respectively; a following view uses left.amount or right.rate. "
            "semi/anti select left rows with/without an exact key match. "
            "They return left columns only, prefixed left.; null keys do not match."
        ),
    )
    cardinality: Literal["one_to_one", "many_to_one", "one_to_many", "many_to_many"]


class SetUnion(Contract):
    """Combine relations by field name, with explicit SQL bag/set semantics."""

    name: Identifier
    sources: list[str] = Field(min_length=2)
    distinct: bool = False


class WindowField(Contract):
    name: Identifier
    op: Literal[
        "sum",
        "mean",
        "min",
        "max",
        "count",
        "lag",
        "lead",
        "first",
        "last",
        "row_number",
        "rank",
        "dense_rank",
    ]
    field: str | None = None
    offset: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def operand(self):
        if (
            self.op not in {"count", "row_number", "rank", "dense_rank"}
            and not self.field
        ):
            raise ValueError(f"{self.op} requires a field")
        return self


class Analytic(Contract):
    """Ordered per-partition analysis; filtering belongs in a following view."""

    name: Identifier
    source: str
    partition_by: list[str] = Field(default_factory=list)
    order_by: list[Order] = Field(min_length=1)
    rows: tuple[int | None, int | None] = Field(
        default=(None, 0),
        description=(
            "SQL ROWS frame: signed offsets, null means unbounded. Default is "
            "unbounded preceding through current row. Peer ranks use only the "
            "declared order; positional operations break ties by owned row identity."
        ),
    )
    functions: list[WindowField] = Field(min_length=1)

    @model_validator(mode="after")
    def frame(self):
        start, end = self.rows
        if start is not None and end is not None and start > end:
            raise ValueError("Window frame start must not follow its end")
        if len({f.name for f in self.functions}) != len(self.functions):
            raise ValueError("Window output names must be unique")
        return self


class Reuse(Contract):
    name: Identifier
    result_id: str = Field(
        description=(
            "Table identity at result['items'][output_name]['result_id'] "
            "in query and write results."
        )
    )


class FactInput(Contract):
    """An existing typed fact from any source; its original evidence is retained."""

    name: Identifier
    kind: Literal["reference"]
    ref: SourceAddress


class AssumptionInput(Contract):
    """A new hypothetical quantity proposed for a scenario.

    Recorded targets, budgets and estimates are source facts, even when they
    concern the future. Read their native fields, such as goal.rules healthy_boundary.
    """

    name: Identifier
    kind: Literal["assumption"]
    value: Decimal = Field(allow_inf_nan=False)
    unit: QuantityUnit
    label: str
    scenario_id: str


Input = Annotated[FactInput | AssumptionInput, Field(discriminator="kind")]


class Metric(Contract):
    """A scalar expression, with references to its actual dependencies."""

    name: Identifier
    expression: Expression = Field(
        description=(
            "Decimal expression over literals, named scalar inputs, named metrics "
            "and relation.field references. A constant expression is a scalar "
            "relation with no source dependencies. "
            "A scalar name selects its "
            "value field; "
            "table columns use relation.field. Non-reduced fields address "
            "relations with at most one row; an empty selection produces SQL NULL. "
            "sum, mean, median, min, max and count applied "
            "to a column or same-relation column expression reduce its complete "
            "relation. Conversions compose before or after reductions, e.g. "
            "sum(period_equivalent(convert_currency(subscriptions.amount, "
            "'HKD', fx), 'month')). sum(expenses.amount) / quantity(6, 'month') "
            "is a monthly rate."
        )
    )
    scenario_id: str | None = Field(
        default=None,
        description=(
            "Named conditional interpretation applied by this expression, including "
            "scenarios composed entirely from recorded values. The result belongs "
            "to this scenario; its inputs retain their original basis and evidence. "
            "When omitted, the result inherits its inputs' scenario basis."
        ),
    )

    @cached_property
    def bound(self):
        from vestry.vql.metric_expression import bind_expression

        try:
            return bind_expression(self.expression)
        except ValueError as exc:
            raise ValueError(
                f"Metric {self.name!r} ({self.expression}): {exc}"
            ) from exc


class AssumptionChange(Contract):
    name: Identifier
    unit: QuantityUnit
    value: Decimal | None = Field(
        default=None, allow_inf_nan=False, exclude_if=lambda v: v is None
    )
    ref: SourceAddress | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Use the current user quantity reference for a changed value.",
    )

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.ref is None) == (self.value is None):
            raise ValueError("Supply one current user ref or one hypothetical value")
        return self


class Delivery(Contract):
    """Finish with projection amounts, dates and events. Omit for advice or exploration.

    For alternative dates vary the same named events across program.queries
    and select common fields in program.deliver.
    """

    include_events: bool = Field(
        default=False,
        description="Include each dated occurrence alongside the summary.",
    )

    fields: list[Identifier] = Field(
        min_length=1,
        description=(
            "Use opening_cash and realized_net "
            "for the actual close, ending_surplus and ending_cash for period end, "
            "minimum_cash, minimum_date and first_shortfall for timing. For a "
            "maximum payment select payment_capacity, binding_date and "
            "minimum_at_capacity. If asked about paying more include tested_payment, "
            "tested_minimum and tested_shortfall in this same delivery."
        ),
    )
    language: Literal["zh", "en"]

    @model_validator(mode="after")
    def unique_fields(self):
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("Select each field only once")
        return self


class ScenarioRevision(Contract):
    """Change only the requested assumptions on the frozen ledger or scenario.

    Omit result_id for the unique current projection. Use changes to edit named
    amounts with the original unit (currency/day for rates), daily for new rates,
    settlements for changed cash dates and add_events for new payments.
    """

    result_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    payment_test: PaymentTest | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    daily: list[DailyBudget] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Add named daily budgets. Edit existing rates with changes.",
    )
    changes: list[AssumptionChange] = Field(default_factory=list)
    settlements: list[Settlement] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Set a future cash date by occurrence key or event name.",
    )
    add_events: list[PlannedEvent] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="New events. Classify eligible expenses by membership.",
    )
    included: list[str] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Place new or existing expenses inside their daily budget.",
    )
    additional: list[str] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Place new or existing expenses outside their daily budget.",
    )
    branch: bool = Field(
        default=False,
        exclude_if=lambda v: not v,
        description="Create an alternative from a superseded projection.",
    )

    @model_validator(mode="after")
    def unique_changes(self):
        if len({s.occurrence_key for s in self.settlements}) != len(self.settlements):
            raise ValueError("A settlement can change only once")
        membership = self.included + self.additional
        if self.branch and not self.result_id:
            raise ValueError("A branch requires an explicit result_id")
        if not (
            self.payment_test
            or self.daily
            or self.changes
            or self.add_events
            or self.settlements
            or membership
        ):
            raise ValueError("Change an amount, settlement, event or budget membership")
        if len(set(membership)) != len(membership):
            raise ValueError("An occurrence can have only one budget membership")
        if len({change.name for change in self.changes}) != len(self.changes):
            raise ValueError("Each assumption can change only once per revision")
        return self


class Program(Contract):
    deliver: Delivery | None = Field(default=None, exclude_if=lambda v: v is None)
    queries: list[Query] = Field(default_factory=list)
    reuse: list[Reuse] = Field(default_factory=list)
    inputs: list[Input] = Field(
        default_factory=list,
        description=(
            "Named single-row relations with a value field. References preserve "
            "published source types; assumptions explicitly declare a scenario "
            "quantity and its unit (e.g. HKD or month). Metrics compose these "
            "relations with queried or reused results."
        ),
    )
    joins: list[Join] = Field(default_factory=list)
    unions: list[SetUnion] = Field(default_factory=list)
    windows: list[Analytic] = Field(default_factory=list)
    views: list[View] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    outputs: list[str] | None = Field(
        default=None,
        description=(
            "Named relations to return. Omit to return terminal relations "
            "(those not consumed by another operator)."
        ),
    )

    publish: dict[Identifier, Annotated[str, Field(min_length=1, max_length=160)]] = (
        Field(
            default_factory=dict,
            exclude_if=lambda values: not values,
            description=(
                "Finish a numbers-only request with these computed metrics. Map each "
                "requested metric name to its short display label in the user's "
                "language. For financial projection fields use zh or en to select "
                "the producer label. The server publishes those values and their "
                "evidence. "
                "Use the user's stated premises directly. Omit while exploring or "
                "when an assumption you introduced needs an explanation."
            ),
        )
    )

    def relation_groups(self):
        return (
            (name, getattr(self, name))
            for name in (
                "queries",
                "reuse",
                "inputs",
                "joins",
                "unions",
                "windows",
                "views",
                "metrics",
            )
        )

    @model_validator(mode="after")
    def unique_names(self):
        names = defaultdict(list)
        for group, relations in self.relation_groups():
            for index, relation in enumerate(relations):
                names[relation.name].append((group, index, "name"))
        duplicates = [
            {
                "type": PydanticCustomError(
                    "duplicate_relation",
                    "Plan names must be unique; repeated: {name}",
                    {"name": name},
                ),
                "loc": path,
                "input": name,
            }
            for name, paths in names.items()
            if len(paths) > 1
            for path in paths
        ]
        if duplicates:
            raise ValidationError.from_exception_data("VQL relation names", duplicates)
        if self.deliver:
            if (
                self.publish
                or not self.queries
                or self.outputs is not None
                or any(
                    group for name, group in self.relation_groups() if name != "queries"
                )
                or any(
                    q.domain != "financial" or q.view != "projection"
                    for q in self.queries
                )
            ):
                raise ValueError(
                    "deliver selects complete financial.projection queries only"
                )
            if self.deliver.include_events and len(self.queries) != 1:
                raise ValueError("Select one projection for event details")
        if self.publish:
            if any(
                not label.strip() or len(label.splitlines()) > 1
                for label in self.publish.values()
            ):
                raise ValueError("publish labels must be nonblank single lines")
            if self.publish.keys() - {metric.name for metric in self.metrics}:
                raise ValueError("publish selects named scalar metrics in this program")
            if self.outputs is None:
                self.outputs = list(self.publish)
            elif self.publish.keys() - set(self.outputs):
                raise ValueError("published metrics must be in outputs")
        if not names:
            raise ValueError("Provide at least one named relation")
        for view in self.views:
            if view.columns == []:
                raise ValueError("A projection requires at least one column")
            if view.having and not (view.group_by or view.aggregates):
                raise ValueError("HAVING requires a grouped or aggregate view")
            if len({d.name for d in view.derive}) != len(view.derive):
                raise ValueError("Derived field names must be unique")
            if len(view.group_by) != len(set(view.group_by)):
                raise ValueError("Group fields must be unique")
            outputs = view.group_by + [a.name for a in view.aggregates]
            if len(outputs) != len(set(outputs)):
                raise ValueError("Aggregate output names must be unique")
        return self


class ResultRow(Contract):
    key: str
    cells: dict[str, str]


class ResultItem(Contract):
    result_id: str
    rows: list[ResultRow]
    source_paths: list[str]
    columns: dict[str, dict[str, Any]]
    default_columns: list[str] = Field(default_factory=list)
    grain: list[str]
    meaning: str
    relation: dict[str, str] = Field(default_factory=dict)
    availability: Literal["available", "partial", "unavailable", "empty"]
    coverage: Literal["complete", "partial"]
    scope: dict[str, Any]
    row_count: int = Field(ge=0)


class ColumnarObservations(Contract):
    format: Literal["arrow-ipc/1"]
    data: str


class ResultBundle(Contract):
    protocol: Literal["vql/1"]
    calculation_id: str | None = None
    sources: list[dict[str, Any]]
    read_sources: list[int] = Field(default_factory=list)
    items: dict[str, ResultItem]
    observations: ColumnarObservations
    evidence_bindings: dict[str, str] = Field(default_factory=dict)
    plan: dict[str, Any]
    outputs: list[str]
    committed: bool | None = None
    reads: dict[str, int] = Field(default_factory=dict)


def validate_bundle(value):
    return ResultBundle.model_validate(value).model_dump(mode="json", exclude_none=True)


class CommandInputError(ValueError):
    """A command name or source binding needs correction before execution."""


class Write(Contract):
    """One domain command; its rows form one transaction at the domain owner."""

    name: Identifier = "written"
    domain: str
    action: str
    parameters: dict[str, Any]
    bindings: dict[str, SourceAddress] = Field(
        default_factory=dict,
        description=(
            "JSON Pointers within parameters mapped to owned VQL field references. "
            "The executor resolves these values before the command is validated; "
            "code never copies source values."
        ),
    )

    def decode_parameters(self, model, resolve_reference=None):
        """Bind source operands and decode the command once at either transport."""
        from copy import deepcopy

        values = deepcopy(self.parameters) if self.bindings else self.parameters
        if self.bindings and resolve_reference is None:
            raise CommandInputError("VQL bindings require an owned source resolver")
        for pointer, reference in self.bindings.items():
            value = resolve_reference(reference)
            try:
                JsonPointer(pointer).set(values, value)
            except (JsonPointerException, ValueError) as exc:
                raise CommandInputError(
                    f"Invalid binding target {pointer!r} within VQL parameters"
                ) from exc
        return decode_parameters(model, values)


class MutationProgram(Contract):
    """Named domain commands and field dependencies in one ledger transaction."""

    commands: list[Write] = Field(min_length=1)
    outputs: list[str] | None = None

    @model_validator(mode="after")
    def names(self):
        names = [command.name for command in self.commands]
        if len(set(names)) != len(names):
            raise ValueError("Mutation command names must be unique")
        return self
