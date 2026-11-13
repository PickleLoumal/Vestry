from types import SimpleNamespace as Record

from vestry.infrastructure.runtime_store.attribution_records import (
    RECORD_KINDS,
    _indexed_records,
)


def test_new_independent_fact_does_not_inspect_historical_prefix():
    class UnreadablePrefix:
        def __getattr__(self, name):
            raise AssertionError(f"Unnecessary prefix read: {name}")

    snapshot = Record(**dict.fromkeys(RECORD_KINDS, ()))
    snapshot.evidence = (
        UnreadablePrefix(),
        Record(
            evidence_id="new",
            kind="fact",
            source_span_ids=(),
            metadata={},
        ),
    )
    snapshot.handles = (UnreadablePrefix(), Record(evidence_id="new"))
    rows = list(_indexed_records(snapshot, {"evidence": 1, "handles": 1}))
    assert [(r[3], r[4]) for r in rows] == [
        ("evidence:new", ["handles:1"]),
        ("handles:new", []),
    ]


def test_sparse_ordinals_keep_historical_source_and_formula_dependencies():
    snapshot = Record(
        sources=(Record(source_id="source"),),
        evidence_spans=(Record(span_id="span", source_id="source"),),
        evidence=(
            Record(
                evidence_id="old", origin_run_id="r", origin_call_id="c", locator="old"
            ),
            Record(
                evidence_id="new",
                kind="calculation",
                source_span_ids=("span",),
                origin_run_id="r",
                origin_call_id="c",
                locator="new",
                metadata={"state_input_locators": ["old"]},
            ),
        ),
        handles=(Record(evidence_id="old"), Record(evidence_id="new")),
        formulas=(Record(output_evidence_id="new", input_evidence_ids=("old",)),),
    )
    positions = {
        "sources": [2],
        "evidence_spans": [3],
        "evidence": [4, 9],
        "handles": [4, 9],
        "formulas": [7],
    }
    rows = list(
        _indexed_records(
            snapshot, {"sources": 3, "evidence": 8, "handles": 8}, positions
        )
    )
    assert {r[3]: r[4] for r in rows} == {
        "evidence:new": ["handles:9", "evidence_spans:3", "evidence:4", "formulas:7"],
        "evidence_spans:span": ["sources:2"],
        "handles:new": [],
        "formulas:new": ["evidence:4"],
    }
