"""Tool and SDK presentation of a sealed VQL result. No query execution here."""

from dataclasses import dataclass
from functools import cached_property

from pydantic_core import to_jsonable_python

from vestry.attribution.anchors import fact_anchor, result_anchor, value_anchor
from vestry.vql.coordinates import field_reference
from vestry.vql.field_context import (
    ScopeProjector,
    factor_context,
    field_origin,
    observation_context,
)
from vestry.vql.observation_storage import observation_records
from vestry.vql.projection import complete_metric
from vestry.vql.results import _count_value, scalar_value


def publishable_metric(item):
    """A numeric fact can stand alone only when its full basis is available."""
    return (
        complete_metric(item)
        and item["rows"][0].get("value", {}).get("datatype") == "decimal"
    )


def result_cell(observation, reference):
    """Serialize one source-owned value for any result position."""
    numeric = observation.get("numeric_value") is not None
    return {
        "ref": reference,
        "value": to_jsonable_python(scalar_value(observation)),
        "answer_token": value_anchor(reference, observation["display_value"] or None),
        "datatype": (
            "decimal"
            if numeric
            else "json"
            if observation.get("structured") is not None
            else observation["literal"]["datatype"]
            if observation.get("literal")
            else "string"
        ),
    }


def result_cells(item, observations, references, columns):
    """Complete code-readable cells; display defaults do not limit query data."""
    rows = []
    for row in item["rows"]:
        cells = {
            field: result_cell(observations[path], references[path])
            if (path := row["cells"].get(field)) is not None
            else {"ref": None, "value": None, "datatype": "missing"}
            for field in columns
        }
        rows.append(cells)
    scope = ScopeProjector(item["scope"])
    origins = {
        field: field_origin(item, field, column) for field, column in columns.items()
    }
    context = factor_context(
        columns,
        [
            {
                field: observation_context(
                    observations[path], columns[field], scope, origin=origins[field]
                )
                for field, path in row["cells"].items()
            }
            for row in item["rows"]
        ],
    )
    return {
        "rows": rows,
        **context,
    }


@dataclass(frozen=True)
class PublishedResult:
    """One published object; consumers select a projection without republishing."""

    bundle: dict
    references: dict
    proof_refs: tuple

    @cached_property
    def result(self):
        return result_manifest(self.bundle, self.references)

    def preview(self, row_limit):
        if all(
            len(self.bundle["items"][name]["rows"]) <= row_limit
            for name in self.bundle["outputs"]
        ):
            return self.result
        return result_manifest(self.bundle, self.references, row_limit=row_limit)

    def publication_fields(self, items) -> tuple[str, ...]:
        """Return the complete ordered selection or nothing."""
        from vestry.vql.publication import coordinates, selection

        def lookup(target):
            return items[target["name"]]

        def datatype(target, field):
            return lookup(target)["rows"][0][field]["datatype"]

        return coordinates(selection(self.bundle), lookup, datatype)

    @cached_property
    def receipt(self):
        from vestry.vql.activity import project_result_activity

        return {
            "result": project_result_activity(self.preview(0)),
            "proof_refs": list(self.proof_refs),
        }


def result_manifest(bundle, references, *, row_limit=None):
    """Project visible rows while preserving the full count, identity and scope."""
    rows = {
        name: (
            bundle["items"][name]["rows"]
            if row_limit is None
            else bundle["items"][name]["rows"][:row_limit]
        )
        for name in bundle["outputs"]
    }
    required = {
        path
        for visible in rows.values()
        for row in visible
        for path in row["cells"].values()
    }
    observations = (
        {o["locator"]: o for o in observation_records(bundle, locators=required)}
        if required
        else {}
    )
    items = {}
    for name in bundle["outputs"]:
        item = bundle["items"][name]
        receipt = {
            key: item[key]
            for key in (
                "result_id",
                "default_columns",
                "grain",
                "meaning",
                "availability",
                "coverage",
            )
        }
        receipt["scope"] = ScopeProjector(item["scope"]).base
        receipt["relation"] = item.get("relation", {})
        receipt["columns"] = {
            field: dict(schema) for field, schema in item["columns"].items()
        }
        receipt["ref"] = references[f"items.{name}.result_id"]
        receipt["answer_token"] = result_anchor(receipt["ref"])
        count_path = f"items.{name}.row_count"
        receipt["row_count"] = {
            **result_cell(_count_value(item["row_count"]), references[count_path]),
            "unit": "count",
        }
        visible = rows[name]
        if len(visible) < len(item["rows"]):
            receipt["rows_previewed"] = len(visible)
        receipt.update(
            result_cells(
                {**item, "rows": visible}, observations, references, receipt["columns"]
            )
        )
        if publishable_metric(receipt):
            receipt["fact_token"] = fact_anchor(
                field_reference(item["result_id"], 0, "value")
            )
        items[name] = receipt
    return {
        "protocol": "vql/1",
        **({"committed": bundle["committed"]} if "committed" in bundle else {}),
        "items": items,
    }
