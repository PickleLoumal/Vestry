import pytest

from scripts.vql_answer_acceptance import check_native_tables


@pytest.mark.parametrize("visible_source_present", [True, False])
@pytest.mark.parametrize("nested", [True, False])
def test_table_audit_resolves_only_displayed_fields_without_ignoring_missing_sources(
    visible_source_present,
    nested,
):
    document = {
        "blocks": [
            {
                "result_evidence_id": "result",
                "result_columns": ["amount"],
                "rows": [
                    [
                        {
                            "cell_id": "cell",
                            "inlines": [{"type": "evidence_value", "edge_id": "edge"}],
                        }
                    ]
                ],
            }
        ]
    }
    if nested:
        document = {
            "blocks": [
                {
                    "type": "blockquote",
                    "blocks": [
                        {"type": "list", "items": [{"blocks": document["blocks"]}]}
                    ],
                }
            ]
        }
    graph = {
        "evidence": [
            {
                "evidence_id": "result",
                "origin_run_id": "run",
                "origin_call_id": "second",
                "locator": "result.rows",
                "metadata": {
                    "vql_result": {
                        "rows": [{"cells": {"amount": "row.amount", "id": "row.id"}}],
                        "evidence_bindings": {
                            "row.amount": "amount",
                            "row.id": "unselected-id",
                        },
                    }
                },
            },
            *(
                [
                    {
                        "evidence_id": "amount",
                        "origin_run_id": "run",
                        "origin_call_id": "first",
                        "locator": "original.amount",
                        "source": "ledger",
                        "quantity": {"numeric_value": "10"},
                        "display_value": "10",
                    }
                ]
                if visible_source_present
                else []
            ),
        ],
        "answer_spans": [],
        "edges": [
            {
                "edge_id": "edge",
                "claim_id": "claim",
                "bindings": [{"evidence_id": "amount"}],
            }
        ],
    }
    if visible_source_present:
        assert check_native_tables(document, graph)["bound_fields"] == 1
    else:
        with pytest.raises(KeyError, match="amount"):
            check_native_tables(document, graph)
