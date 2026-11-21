"""Test-only inspection of canonical field evidence; never sent to a provider."""

from vestry.attribution.anchors import result_anchor, value_anchor
from vestry.attribution.references import model_evidence_cell
from vestry.vql.coordinates import result_reference
from vestry.vql.field_context import (
    ScopeProjector,
    factor_context,
    field_origin,
    observation_context,
)
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import runtime_rows, scalar_value


def runtime_result(bundle, *, run=None, **kwargs):
    """Project a real materialized native bundle for pure relation tests."""
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.vql.results import result_observations

    run = run or AttributionRun.open(run_id="vql-test", session_id="vql-session")
    captured = materialize_tool_evidence(
        "vql",
        bundle,
        ToolEvidenceSpec(extractors=(result_observations,)),
        evidence_id_for_source=run.evidence_id_for_source,
    )
    handles = run.ingest_tool_result(
        tool_name="vql", call_id="query", drafts=captured.drafts
    )
    return inspect_result(
        bundle,
        references={
            draft.locator: handle.model_reference
            for draft, handle in zip(captured.drafts, handles, strict=True)
        },
        **kwargs,
    )


def runtime_datasets(bundle, *, names=None, **kwargs):
    data = runtime_result(bundle, **kwargs)["items"]
    return {name: data[name] for name in names} if names is not None else data


def evidence_projection(payload):
    include_cells = True
    by_locator = (
        {
            (e.get("locator") or e["item"]["locator"]): e
            for e in payload.get("evidence", [])
        }
        if include_cells
        else {}
    )
    items = {}
    # A row literal is a projected column even when its domain extractor
    # classifies it as context. Only source availability belongs outside rows.
    context_locators = {
        o["locator"]
        for o in (observation_records(payload) if include_cells else ())
        if o["kind"] == "context"
        and not o.get("literal")
        and o.get("numeric_value") is None
    }
    outputs = set(payload["outputs"])
    observations = (
        {o["locator"]: o for o in observation_records(payload)} if include_cells else {}
    )
    for name, item in payload.get("items", {}).items():
        if name not in outputs:
            continue
        selected = list(item.get("default_columns") or item["columns"])
        scope_projection = ScopeProjector(item["scope"])
        items[name] = {
            "result_id": item["result_id"],
            "ref": result_reference(item["result_id"]),
            "answer_token": result_anchor(result_reference(item["result_id"])),
            "columns": {field: dict(item["columns"][field]) for field in selected},
            "available_columns": list(item["columns"]),
            "default_columns": item["default_columns"],
            "scope": scope_projection.base,
            "grain": item["grain"],
            "meaning": item["meaning"],
            "availability": item["availability"],
            "coverage": item["coverage"],
            "row_count": item["row_count"],
        }

        def cells(row, selected=selected, scope=scope_projection):
            return {
                field: _query_cell(
                    by_locator[row["cells"][field]]["model_ref"],
                    by_locator[row["cells"][field]]["item"],
                    scope,
                )
                if field in row["cells"]
                else {"state": "unavailable"}
                for field in selected
            }

        if include_cells:
            rows = [cells(row) for row in item["rows"]]
            items[name]["rows"] = runtime_rows(
                item, observations, columns=set(selected)
            )
            items[name].update(factor_context(items[name]["columns"], rows))
    return {
        "protocol": "vql/1",
        "items": items,
        "context": [
            model_evidence_cell(entry["model_ref"], entry["item"])
            for entry in payload.get("evidence", [])
            if include_cells
            and (entry.get("locator") or entry["item"]["locator"]) in context_locators
        ],
        **({"committed": payload["committed"]} if "committed" in payload else {}),
        "render": (
            "Tables use their "
            "answer_token as a standalone Markdown paragraph. "
            "Rows and columns belong to the VQL view. "
            "Rows contain the same scalar values as the coding runtime. "
            "Table and column evidence apply to their populated cells; metadata "
            "objects combine recursively. row_evidence has the "
            "same row order as rows; each entry applies its metadata to its listed "
            "columns. cell_evidence carries remaining field metadata. "
            "Field scope is its complete source scope; result scope describes "
            "the selected relation. "
            "Values and evidence are rendered by the server."
        ),
        "cell_references": {
            "value": (
                "[value:<dataset ref>#/rows/<row>/<column>] inserts the exact "
                "source value and citation in prose. RFC6901: ~ becomes ~0, "
                "/ becomes ~1; URI-encode the fragment. "
                "[value:<dataset ref>#/row_count] inserts the count."
            ),
            "citation": "[cite:<field ref>] cites a source for an interpretation.",
        },
    }


def _query_cell(reference, item, result_scope):
    """Field metadata is independent of scalar values and native coordinates."""
    cell = model_evidence_cell(reference, item)
    for field in ("ref", "value", "value_marker", "citation_marker"):
        cell.pop(field, None)
    # Native rows already carry their entity fields and column labels. A
    # per-cell display label repeats both, while the canonical proof retains it.
    cell.pop("label", None)
    cell.update(result_scope(item.get("metadata")))
    return cell


def scalar_datasets(bundle, *, names=None):
    """Inspect arithmetic assertions while preserving the native cell protocol."""
    from tests.support.vql_projection import runtime_datasets

    return {
        name: {
            **table,
            "rows": [
                {field: cell["value"] for field, cell in row.items()}
                for row in table["rows"]
            ],
        }
        for name, table in runtime_datasets(bundle, names=names).items()
    }


def inspect_fields(bundle, *, references, names=None):
    """The code-owned value and field-address contract; proofs stay in the host."""
    observations = {o["locator"]: o for o in observation_records(bundle)}
    datasets = {}
    for name in bundle["outputs"] if names is None else names:
        item = bundle["items"][name]
        selected = item["columns"]
        columns = {field: dict(item["columns"][field]) for field in selected}
        scope_projection = ScopeProjector(item["scope"])
        dataset = {
            "result_id": item["result_id"],
            "ref": references[f"items.{name}.result_id"],
            "answer_token": result_anchor(references[f"items.{name}.result_id"]),
            "row_count": item["row_count"],
            "default_columns": item["default_columns"],
            "grain": item["grain"],
            "meaning": item["meaning"],
            "availability": item["availability"],
            "coverage": item["coverage"],
            "scope": scope_projection.base,
        }
        datasets[name] = dataset
        dataset["columns"] = columns
        context = factor_context(
            columns,
            [
                {
                    field: observation_context(
                        observations[path],
                        columns[field],
                        scope_projection,
                        origin=field_origin(item, field, columns[field]),
                    )
                    for field, path in row["cells"].items()
                    if field in columns
                }
                for ordinal, row in enumerate(item["rows"])
            ],
        )
        cells = context.pop("cell_evidence", [])
        dataset.update(
            rows=[
                {
                    field: {
                        "value": scalar_value(observations[locator]),
                        "ref": references[locator],
                        "answer_token": value_anchor(references[locator]),
                        **(
                            {"evidence": metadata}
                            if (
                                metadata := cells[ordinal].get(field) if cells else None
                            )
                            else {}
                        ),
                    }
                    for field, locator in row["cells"].items()
                    if field in columns
                }
                for ordinal, row in enumerate(item["rows"])
            ],
            **context,
        )
    return datasets


def inspect_result(bundle, *, references):
    """Return completed data to the calling program, once."""
    return {
        **({"committed": bundle["committed"]} if "committed" in bundle else {}),
        "items": inspect_fields(bundle, references=references),
    }


def inspect_publication(publication):
    """Host-only inspection of complete evidence; not an application interface."""
    return inspect_result(publication.bundle, references=publication.references)
