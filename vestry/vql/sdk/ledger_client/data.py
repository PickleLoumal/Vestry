"""Native VQL query results, independent of document nodes."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, NotRequired, TypedDict

from .presentation import format_quantity_display, value_link


@dataclass(frozen=True, slots=True)
class RuntimeValueCell:
    """An exact typed source value and its immutable evidence identity.

    Printing a cell retains its source-owned display and reference, including
    dates and text. Select rows using cell.value, then print the selected cells
    themselves for use in prose, lists or authored tables.
    Quantity formatting retains that identity: f"{amount:,.0f}" or f"{ratio:.1%}".
    amount.format(".1f", scale="万") changes display scale without new arithmetic.
    value is the exact machine value for data interchange; calculations use VQL
    and reference(cell). Units are resolved from the source's relation metadata.
    """

    ref: str
    value: Decimal | date | datetime | str | bool | dict | list | None
    datatype: str
    answer_token: str | None = None
    unit: str = "1"
    currency: str | None = None
    per_unit: str | None = None

    def __str__(self) -> str:
        return self.answer_token if self.answer_token is not None else str(self.value)

    def __repr__(self) -> str:
        return repr(str(self))

    def __format__(self, format_spec: str) -> str:
        return self.format(format_spec)

    def format(self, format_spec: str = "", *, scale: str = "units") -> str:
        """Present this source directly; formatting never changes its exact value."""
        if not format_spec and scale == "units":
            return str(self)
        if self.datatype != "decimal":
            return format(self.value, format_spec)
        return value_link(
            self.ref,
            format_quantity_display(
                self.value,
                unit=self.currency or self.unit,
                currency=self.currency,
                per_unit=self.per_unit,
                format_spec=format_spec or None,
                scale=scale,
            ),
        )


@dataclass(frozen=True, slots=True)
class RuntimeMissingCell:
    """A declared field absent from this source row, with no invented evidence.

    This differs from an explicit source NULL, whose datatype is 'null' and
    whose ref resolves to that stored NULL observation.
    """

    ref: None = None
    value: None = None
    datatype: Literal["missing"] = "missing"


class RuntimeTable(TypedDict):
    """Immutable rows and evidence for the requested scope, including any row limit."""

    result_id: str
    ref: str
    answer_token: str
    """Embeds all rows and default_columns of this result as an answer table.
    Use selected cells for a synthesis, or query a View over Program.reuse to
    publish a table with the desired rows and columns.
    """
    fact_token: NotRequired[str]
    """Publishes the named scalar's own label, quantity and proof in prose."""
    row_count: RuntimeValueCell
    """Source-owned returned-record count, including zero; .value is the count."""
    columns: dict[str, dict[str, Any]]
    """Complete field schemas and shared evidence."""
    rows: list[dict[str, RuntimeValueCell | RuntimeMissingCell]]
    evidence: NotRequired[dict[str, Any]]
    row_evidence: NotRequired[list[list[dict[str, Any]]]]
    cell_evidence: NotRequired[list[dict[str, dict[str, Any]]]]
    default_columns: list[str]
    grain: list[str]
    meaning: str
    relation: dict[str, str]
    availability: str
    coverage: Literal["complete", "partial"]
    scope: dict[str, Any]


class RuntimeResult(TypedDict):
    """Named tables with exact typed values, financial definitions and references.

    items['balance'] selects the output named balance. Each row maps field names
    to cells with value, datatype and ref. Table ref selects the native table;
    result_id identifies it across calls. Complete evidence stays in the runtime.
    """

    protocol: Literal["vql/1"]
    committed: NotRequired[bool]
    items: dict[str, RuntimeTable]


class RuntimeOperation(TypedDict):
    """An operation index entry, with the full contract for an exact selection."""

    domain: str
    parameters: NotRequired[dict[str, Any]]
    """JSON Schema: properties maps argument names to schemas; required lists
    mandatory arguments. Local $defs resolve references within this document.
    """
    columns: NotRequired[dict[str, dict[str, Any]]]
    """Maps each result field name directly to its schema and financial meaning."""
    detail_output: NotRequired[bool]
    """This detail source requires a scoped read or an explicit full export."""
    default_columns: NotRequired[list[str]]
    grain: NotRequired[list[str]]
    meaning: str
    view: NotRequired[str]
    effect: NotRequired[str]
    effect_when_present: NotRequired[str]
    execution: NotRequired[str]
    tool: NotRequired[Literal["vql_propose"]]
    temporal_basis: NotRequired[str]
    relational_fields: NotRequired[list[str]]
    results: NotRequired[dict[str, dict[str, Any]]]


class RuntimeCatalog(TypedDict):
    """Available read relations keyed by domain.view; select one for its full schema."""

    protocol: Literal["vql/1"]
    selection: NotRequired[dict[str, Any]]
    """Shared read() grammar, available in unscoped catalog discovery."""
    relations: dict[str, RuntimeOperation]
    commands: dict[str, RuntimeOperation]
