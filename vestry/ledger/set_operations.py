"""Typed PostgreSQL record sets for one-statement domain mutations.

The caller owns validation and the transaction. A JSONB record parameter avoids
per-row SQL, parameter-count limits and lossy float serialization.
"""

from pydantic_core import to_jsonable_python
from sqlalchemy import bindparam, column, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert


def record_set(table, rows, fields):
    return (
        func.jsonb_to_recordset(
            bindparam("record_set", to_jsonable_python(rows), type_=JSONB)
        )
        .table_valued(*(column(name, table.c[name].type) for name in fields))
        .render_derived(name="records", with_types=True)
    )


async def insert_records(session, model, rows):
    if not rows:
        return []
    table = model.__table__
    fields = tuple(rows[0])
    records = record_set(table, rows, fields)
    statement = insert(table).from_select(
        fields, select(*(records.c[name] for name in fields))
    )
    return [
        dict(row)
        for row in (await session.execute(statement.returning(table))).mappings()
    ]


async def update_records(session, model, rows, *, key="id", where=()):
    if not rows:
        return []
    table = model.__table__
    fields = tuple(rows[0])
    records = record_set(table, rows, fields)
    statement = (
        update(model)
        .where(table.c[key] == records.c[key], *where)
        .values({name: records.c[name] for name in fields if name != key})
    )
    # RETURNING hydrates identities already held by this transaction. This avoids
    # stale ORM state and implicit async reloads without another SELECT.
    returned = await session.scalars(
        statement.returning(model).execution_options(populate_existing=True)
    )
    return [
        {column.name: getattr(row, column.name) for column in table.columns}
        for row in returned
    ]
