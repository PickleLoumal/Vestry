"""Database-backed reads expose composable selection to the VQL planner."""

from dataclasses import dataclass

from vestry.relational import DatabaseSelection


@dataclass(frozen=True)
class DatabaseReader:
    load: object
    fields: dict
    barriers: tuple[str, ...] = ()
    relation: object = None
    native_fields: frozenset[str] = frozenset()
    fixed_fields: frozenset[str] = frozenset()

    def projected_fields(self, fields):
        """The physical source includes identity/proof fields in every projection."""
        return frozenset(fields) | self.fixed_fields

    def accepts(self, parameters):
        # A filter above a page is not equivalent to one below LIMIT/cursor.
        return not any(getattr(parameters, name) is not None for name in self.barriers)

    def source_kind(self, parameters, fields):
        return (
            "relation"
            if self.load is None
            or (
                self.relation is not None
                and self.accepts(parameters)
                and fields is not None
                and fields <= self.native_fields
            )
            else "function"
        )

    async def __call__(self, parameters, *, where=(), fields=None):
        selection = DatabaseSelection(tuple(where), self.fields) if where else None
        if self.source_kind(parameters, fields) == "relation":
            return await self.relation(parameters, fields=fields, selection=selection)

        return await self.load(parameters, selection=selection)
