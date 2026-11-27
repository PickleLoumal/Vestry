"""Native Python client for the execution-owned ledger connection.

Use ``read`` for one relation, ``query`` for a graph and ``describe`` for discovery.
Select one contract with ``describe("transaction", "default")`` or
``describe("subscription", action="change")``.
The host captures committed results; callers never construct evidence bindings.
"""

import json
import os
import socket
import struct
from collections import ChainMap
from datetime import date, datetime
from decimal import Decimal

from .commands import MutationProgram as MutationProgram
from .commands import Write as Write
from .commands import WriteRequest
from .data import RuntimeCatalog as RuntimeCatalog
from .data import RuntimeMissingCell as RuntimeMissingCell
from .data import RuntimeOperation as RuntimeOperation
from .data import RuntimeResult as RuntimeResult
from .data import RuntimeTable as RuntimeTable
from .data import RuntimeValueCell as RuntimeValueCell
from .program import (
    Aggregate as Aggregate,
)
from .program import (
    Analytic as Analytic,
)
from .program import (
    AssumptionInput as AssumptionInput,
)
from .program import (
    DateBucket as DateBucket,
)
from .program import Derive as Derive
from .program import Expression as Expression
from .program import (
    FactInput as FactInput,
)
from .program import Identifier as Identifier
from .program import Inputs as Inputs
from .program import (
    Join as Join,
)
from .program import (
    Metric as Metric,
)
from .program import (
    Order as Order,
)
from .program import (
    Predicate as Predicate,
)
from .program import PredicateGroup as PredicateGroup
from .program import (
    Program as Program,
)
from .program import QuantityUnit as QuantityUnit
from .program import (
    Query as Query,
)
from .program import (
    Reuse as Reuse,
)
from .program import (
    RowExpression as RowExpression,
)
from .program import SetUnion as SetUnion
from .program import SourceAddress as SourceAddress
from .program import (
    View as View,
)
from .program import WindowField as WindowField
from .references import SourceReference as SourceReference
from .references import reference as reference


class VQLError(RuntimeError):
    """A concise diagnostic with structured locations available to code."""

    def __init__(self, error):
        super().__init__(error["message"])
        self.error_type = error["type"]
        self.details = error["details"]


def scalar(table: RuntimeTable, name: str) -> RuntimeValueCell:
    """Select a scalar field from a single-row result, retaining its identity.

    Filter or reduce relations in VQL. A returned cell already has its
    own immutable reference; reference(cell) retains that exact cell identity. Scalar
    identities also serve Program.inputs and Write.bindings.
    """
    (row,) = table["rows"]
    return row[name]


def describe(
    domain: str | None = None,
    view: str | None = None,
    *,
    action: str | None = None,
) -> RuntimeCatalog:
    """Return metadata as plain nested dictionaries without executing a query.

    Use describe('transaction', 'default')['relations']['transaction.default']
    for its parameters, columns and selection (the JSON Schema for read() operators).
    With no view or action, entries contain names and meanings. Selecting a
    view or action adds its executable parameters and result contract.
    Relations describe query(). Commands with execution='proposal' are submitted
    through the vql_propose tool; execution='direct_write' describes write().
    Use documented queries directly. For unfamiliar operations, select a known
    domain/view to inspect its parameters and columns, or list names to discover it.
    """
    return _request(
        {
            "operation": "vql_catalog",
            "domain": domain,
            "view": view,
            "action": action,
        }
    )


def query(program: Program) -> RuntimeResult:
    """Execute a read/calculation plan. Access a named table with result['items'][name].

    Queries bind named domain sources. Views select, filter, order and aggregate;
    joins combine relations; metrics derive values. Program.outputs chooses the
    returned results. The tool publishes result metadata and evidence references;
    print selected rows or cells to expose their values and source links to the
    conversation. Use cell.value for Python selection and data export; printing
    the cell itself retains the source link for dates, text and quantities.
    For Python work, table = result['items'][name], rows = table['rows'],
    cell = rows[index][field], and cell.value is the native value. The record count
    is table['row_count'].value. Joins use qualified fields such as 'left.name'.
    Use selected cells in an authored answer. To embed a result as a table,
    answer_token inserts all its rows and default_columns. Program.reuse with
    table['result_id'] reuses the immutable table across calls. A View selects
    the desired rows and columns for a new table. Filtering a
    Python list selects cells locally; the original result_id retains its scope.
    """
    return _decode_result(_request({"operation": "vql", "program": program}))


def read(
    domain: str,
    *,
    view: str = "default",
    parameters: dict | None = None,
    **selection,
) -> RuntimeTable:
    """Read one relation. Pass View operators such as where, columns or aggregates.

    The SDK binds name and source. All operators and detail export rules are
    validated by query(). Omit limit for all matches or pass limit for a preview.
    """
    # Keep the published table name used by existing limited reads.
    name = "sample" if selection.get("limit") is not None else "selected"
    selected = View(name=name, source="source", **selection)
    result = query(
        {
            "queries": [
                {
                    "name": "source",
                    "domain": domain,
                    "view": view,
                    "parameters": {} if parameters is None else parameters,
                }
            ],
            "views": [selected],
        }
    )
    return result["items"][name]


def sample(
    domain: str,
    *,
    limit: int,
    view: str = "default",
    parameters: dict | None = None,
    columns: list[str] | None = None,
    where: list[Predicate | PredicateGroup] | None = None,
    order_by: list[Order] | None = None,
) -> RuntimeTable:
    """Read a limited preview. row_count counts the returned rows."""
    if limit is None:
        raise ValueError("sample requires a row limit")
    return read(
        domain,
        view=view,
        parameters=parameters,
        limit=limit,
        **{
            key: value
            for key, value in (
                ("columns", columns), ("where", where), ("order_by", order_by)
            )
            if value is not None
        },
    )


def write(command: WriteRequest) -> RuntimeResult:
    """Execute a VQL command graph atomically; return its committed result fields.

    Use describe('account', action='insert')['commands']['account.insert']
    to inspect the selected command's parameters.
    """
    return _decode_result(_request({"operation": "vql_write", "program": command}))


def _decode_result(result):
    """Decode exact scalar wire types once, retaining the same cell identities."""
    for item in result["items"].values():
        item["row_count"] = _decode_cell(item["row_count"])
        for index, row in enumerate(item["rows"]):
            for field, cell in row.items():
                row[field] = _decode_cell(
                    cell,
                    **_quantity_coordinates(item, index, field),
                )
    return result


def _decode_cell(cell, **coordinates):
    if cell["datatype"] == "missing":
        return RuntimeMissingCell()
    conversions = {
        "decimal": Decimal,
        "date": date.fromisoformat,
        "datetime": datetime.fromisoformat,
    }
    if conversion := conversions.get(cell["datatype"]):
        cell["value"] = conversion(cell["value"])
    return RuntimeValueCell(**cell, **coordinates)


def _quantity_coordinates(item, index, field):
    """Resolve the factored source type once at the SDK decode boundary."""
    column = item.get("columns", {}).get(field, {})
    metadata = ChainMap(
        item["cell_evidence"][index].get(field, {}) if "cell_evidence" in item else {},
        *(
            group["metadata"]
            for group in item["row_evidence"][index]
            if field in group["columns"]
        )
        if "row_evidence" in item
        else (),
        column.get("evidence", {}),
        item.get("evidence", {}),
        column,
    )
    return {
        key: metadata[key]
        for key in ("unit", "currency", "per_unit")
        if key in metadata
    }


def _request(request):
    payload = json.dumps(request, default=_source_json).encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.connect(os.environ["VESTRY_LEDGER_SOCKET"])
        conn.sendall(struct.pack("!Q", len(payload)) + payload)
        stream = conn.makefile("rb")
        size = struct.unpack("!Q", stream.read(8))[0]
        result = json.loads(stream.read(size))
    if isinstance(result, dict) and "error" in result:
        raise VQLError(result["error"])
    return result


def _source_json(value):
    """Encode source identities and exact scalars at the SDK transport boundary."""
    if isinstance(value, (SourceReference, RuntimeValueCell)):
        return value.ref
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not JSON serializable")
