"""Database-backed reads expose composable selection to the VQL planner."""

from dataclasses import dataclass, field, replace

from vestry.relational import DatabaseSelection


@dataclass(frozen=True)
class DatabaseReader:
    load: object
    fields: frozenset[str]
    barriers: tuple[str, ...] = ()
    relation: object = None
    native_fields: frozenset[str] = frozenset()
    fixed_fields: frozenset[str] = frozenset()
    limit_keys: tuple[str, ...] = ()
    column_paths: dict[str, str] = field(default_factory=dict)
    model_columns: dict = field(default_factory=dict)

    def projected_fields(self, fields):
        """The physical source includes identity/proof fields in every projection."""
        return (
            frozenset(self.column_paths.get(name, name) for name in fields)
            | self.fixed_fields
        )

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

    async def __call__(
        self, parameters, *, source_name, where=(), fields=None, limit=None
    ):
        selection = (
            DatabaseSelection(
                source_name,
                tuple(where),
                self.column_paths,
                self.model_columns,
                limit,
                self.limit_keys,
            )
            if where or limit is not None
            else None
        )
        if self.source_kind(parameters, fields) == "relation":
            result = await self.relation(
                parameters,
                fields=self.projected_fields(fields)
                if self.column_paths and fields is not None
                else fields,
                selection=selection,
            )
        else:
            result = await self.load(parameters, selection=selection)
        if self.column_paths:
            from vestry.vql.native_plan import NativeSource

            if isinstance(result, NativeSource):
                physical = dict(result.fields) or {
                    name: name for name, _ in result.statement.selected_columns.items()
                }
                return replace(
                    result,
                    fields={
                        **physical,
                        **{
                            name: physical[path]
                            for name, path in self.column_paths.items()
                            if path in physical
                        },
                    },
                )
        return result
