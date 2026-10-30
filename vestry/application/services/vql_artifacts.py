"""Native artifact and ledger-history relations share the ordinary VQL result path."""

from decimal import Decimal

from vestry.application.services.ledger_commands.context import current_command_request
from vestry.application.services.transaction_classification import (
    BatchArguments,
    BatchResult,
    build_batch_classifier,
)
from vestry.application.services.vql_history import history_relations
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Relation


def classification_evidence(data):
    for field in ("row_count", "suggested_rows", "reused_judgments"):
        yield EvidenceObservation(
            source="ledger",
            kind="context",
            label=field,
            display_value=str(data[field]),
            numeric_value=Decimal(data[field]),
            unit="count",
            locator=field,
            calculation_method="Artifact classification receipt; "
            "suggestions are not posted transactions",
        )


def artifact_relations(provider, workspace, columns):
    classify = build_batch_classifier(workspace, provider)

    async def classification(args):
        context = current_command_request()
        result = await classify(
            args.model_dump(mode="json"),
            session_id=context.session_id,
            actor=context.actor,
        )
        for row in result["suggestions"]:
            row["row_numbers"] = ", ".join(map(str, row["rows"]))
            row["suggested_tags"] = ", ".join(row["tags"])
        for row in result["unresolved"]:
            row["row_numbers"] = ", ".join(map(str, row["rows"]))
            row["missing_fields"] = ", ".join(row["fields"])
        return {
            **result,
            "query_scope": {
                "actor": context.actor,
                "session_id": context.session_id,
                "artifact": args.items_artifact.model_dump(),
                "input_sha256": result["input_sha256"],
            },
        }

    result = []
    for view, path, selected in (
        (
            "classification",
            "",
            (
                "status",
                "row_count",
                "suggested_rows",
                "classification_ref",
                "judgments_ref",
            ),
        ),
        (
            "classification_suggestions",
            "suggestions",
            ("row_numbers", "category_id", "suggested_tags"),
        ),
        (
            "classification_unresolved",
            "unresolved",
            (
                "row_numbers",
                "missing_fields",
                "context.description",
                "context.type",
                "context.notes",
            ),
        ),
    ):
        shape = columns(BatchResult, path) if path != "unresolved" else {}
        shape.update(
            {field: {"type": "string"} for field in selected if field not in shape}
        )
        result.append(
            Relation(
                domain="transaction",
                view=view,
                producer="transaction.classification",
                parameters=BatchArguments,
                execute=classification,
                effect="external",
                extractors=(classification_evidence,),
                rows=path,
                keys=("row_numbers",) if path else ("classification_ref",),
                meaning="Source-matched artifact classification. "
                "Categories and tags are suggestions, not posted "
                "facts; classification identities retain the input "
                "association. Original row numbers and raw "
                "judgment references are retained.",
                columns=shape,
                default_columns=selected,
            )
        )
    result.extend(history_relations(provider))
    return result
