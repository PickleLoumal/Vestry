"""Native artifact and ledger-history relations share the ordinary VQL result path."""

from decimal import Decimal

from vestry.analysis_runtime import analysis_session_scope_id
from vestry.application.services.ledger_commands.context import current_command_request
from vestry.application.services.transaction_artifact import transaction_items_hash
from vestry.application.services.transaction_classification import (
    BatchArguments,
    BatchResult,
    build_batch_classifier,
)
from vestry.application.services.transaction_import_candidates import match_import_items
from vestry.application.services.vql_history import history_relations
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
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
            args.model_dump(mode="json", by_alias=True, exclude_unset=True),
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
                **(
                    {"artifact": args.items_artifact.model_dump()}
                    if args.items_artifact
                    else {}
                ),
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
                meaning="Transaction classification from rows or an artifact. "
                "Categories and tags are suggestions, not posted "
                "facts; classification identities retain the input "
                "association. Original row numbers and raw "
                "judgment references are retained.",
                columns=shape,
                default_columns=selected,
            )
        )

    async def matches(args):
        context = current_command_request()
        scope = analysis_session_scope_id(
            owner_id=context.actor, session_id=context.session_id
        )
        items = await args.load_items(workspace, scope)
        repository = LedgerTransactionRepository(
            market_data_provider=provider, owner_user_id=context.actor
        )
        found = await match_import_items(items, repository)
        return {
            "matches": [m.model_dump() for m in found],
            "query_scope": {
                "actor": context.actor,
                "session_id": context.session_id,
                "input_sha256": transaction_items_hash(items),
            },
        }

    result.append(
        Relation(
            domain="transaction",
            view="classification_matches",
            producer="transaction.classification_matches",
            parameters=BatchArguments,
            execute=matches,
            extractors=(),
            rows="matches",
            keys=("row",),
            columns={
                **columns(BatchResult, "matches"),
                "transaction_ids": {"type": "array", "items": {"type": "string"}},
            },
            default_columns=("row", "kind", "transaction_ids", "duplicate_of_row"),
            projection_from=(
                "transaction.classification",
                lambda capture, _: {
                    "matches": capture["matches"],
                    "query_scope": capture["query_scope"],
                },
            ),
            meaning="Match every original payment by source identity or account, "
            "date, direction, currency and amount. Return posted transaction IDs "
            "and repeated input row numbers. Classification limits and category "
            "decisions apply only to suggestions.",
        )
    )
    result.extend(history_relations(provider))
    return result
