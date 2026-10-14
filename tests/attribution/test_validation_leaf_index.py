"""Container range indexing preserves full validation, including corrupt graphs."""

from dataclasses import replace

import pytest

from tests.attribution.test_validation import _compile, _draft
from vestry.attribution import validation


def _scan_all_leaves(containers, start, end):
    # Previous algorithm: each span scanned every document leaf, then sorted.
    return sorted(
        (
            leaf
            for container in containers.values()
            for leaf in container
            if leaf.container_id == start.container_id
            and start.ordinal <= leaf.ordinal <= end.ordinal
        ),
        key=lambda leaf: leaf.ordinal,
    )


@pytest.mark.parametrize(
    "markdown",
    [
        "余额是 [HKD 10.00](value:v1)。Bare HKD 9.00. Second HKD 11.00.",
        "# Header 2026\n\n- Balance [HKD 10.00](value:v1).\n"
        "- Bare HKD 9.00.\n\n> 余额 [HKD 10.00](value:v1)。",
        "| Name | Balance |\n|---|---|\n| Savings | [HKD 10.00](value:v1) |\n"
        "| Other | HKD 9.00 |",
        "\n\n".join("Balance [HKD 10.00](value:v1). Bare HKD 9.00." for _ in range(40)),
    ],
)
@pytest.mark.parametrize(
    "corruption",
    [None, "duplicate_leaf", "offset", "anchor", "quote", "span_container"],
)
def test_indexed_validator_is_identical_to_full_leaf_scan(
    monkeypatch, markdown, corruption
):
    answer, _ = _compile(_draft(), markdown=markdown)
    document = answer.document
    graph = answer.attribution
    if corruption == "duplicate_leaf":
        block = (
            next(block for block in document.blocks if hasattr(block, "inlines"))
            if any(hasattr(block, "inlines") for block in document.blocks)
            else None
        )
        if block is not None:
            changed = block.model_copy(
                update={"inlines": (*block.inlines, block.inlines[0])}
            )
            document = document.model_copy(
                update={
                    "blocks": tuple(
                        changed if item is block else item for item in document.blocks
                    )
                }
            )
        else:
            document = document.model_copy(
                update={"blocks": (*document.blocks, document.blocks[0])}
            )
    elif corruption:
        span = graph.answer_spans[0]
        if corruption == "offset":
            span = span.model_copy(
                update={"start": span.start.model_copy(update={"utf8_offset": 1})}
            )
        elif corruption == "anchor":
            span = span.model_copy(
                update={"start": span.start.model_copy(update={"leaf_id": "missing"})}
            )
        elif corruption == "quote":
            span = span.model_copy(update={"quote": "different"})
        elif corruption == "span_container":
            span = span.model_copy(
                update={
                    "start": span.start.model_copy(update={"container_id": "missing"})
                }
            )
        graph = graph.model_copy(
            update={"answer_spans": (span, *graph.answer_spans[1:])}
        )

    actual = validation.validate_attribution(document=document, attribution=graph)
    assert validation.binding_target_issues(
        document=document, attribution=graph
    ) == tuple(
        issue
        for issue in actual.issues
        if issue.code in {"BARE_QUANTITY", "UNCITED_VERIFIABLE_CLAIM"}
    )
    monkeypatch.setattr(validation, "_leaves_in_range", _scan_all_leaves)
    previous = validation.validate_attribution(document=document, attribution=graph)
    assert actual.model_dump() == previous.model_dump()


def test_sparse_and_reversed_ordinal_ranges_match_previous_scan():
    answer, _ = _compile(
        _draft(), markdown="First [HKD 10.00](value:v1). Second HKD 9.00."
    )
    leaves, _, _ = validation._document_index(
        answer.document,
        {item.evidence_id: item for item in answer.attribution.evidence},
        validation._IssueCollector(),
    )
    leaf = next(iter(leaves.values()))
    container = [replace(leaf, ordinal=ordinal) for ordinal in (0, 4, 7, 9)]
    containers = {leaf.container_id: container}
    for start in container:
        for end in container:
            assert validation._leaves_in_range(
                containers, start, end
            ) == _scan_all_leaves(containers, start, end)
