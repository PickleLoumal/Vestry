"""Cross-turn fact citation continuity (multi-turn sessions).

Covers the three seams that previously let stale fact ids leak into a new
run as unresolvable gray placeholder pills:

1. Replayed assistant history rewrites `{{FACT:id}}` render tokens back to
   `[ref:id]` citation syntax (ContextManager).
2. `_finalize_answer_text` canonicalizes literal fact tokens against
   `known_fact_ids` and strips orphans.
3. Prior-session fact rows are reconstructed from persisted `run_completed`
   evidence records (`_session_fact_rows_from_rollout`).
"""

from __future__ import annotations

from types import SimpleNamespace

from vestry.orchestrator.context_manager import ContextManager, ConversationTurn
from vestry.orchestrator.langgraph.nodes import (
    _evidence_from_fact_rows,
    _fact_row_from_evidence_record,
    _finalize_answer_text,
    _max_fact_sequence,
    _session_fact_rows_from_rollout,
)
from vestry.presentation.schemas.streaming import FactRow
from vestry.runtime.chat_run_events import ITEM_KIND_EMITTED_EVENT


class _FakeStore:
    def __init__(self, turns):
        self._turns = turns

    def history_pairs(self):
        return list(self._turns)


def _fact(fact_id: str, *, label: str = "Net Worth", value: float = 1234.5) -> FactRow:
    return FactRow(
        id=fact_id,
        source="quant",
        kind="metric",
        label=label,
        numeric_value=value,
        display_value=f"HK${value:,.1f}",
        unit=None,
        currency="HKD",
        query_timestamp="2026-07-18T10:00:00+00:00",
        tool_name="quant_deep_scan",
        fact_scope="user_financial",
    )


def _run_completed_record(run_id: str, facts: tuple[FactRow, ...]):
    evidence, provenance = _evidence_from_fact_rows(facts)
    return SimpleNamespace(
        run_id=run_id,
        item_kind=ITEM_KIND_EMITTED_EVENT,
        event={
            "event": "run_completed",
            "output": {
                "evidence": {
                    "records": [
                        record.model_dump(mode="json") for record in evidence
                    ],
                    "provenance": [
                        record.model_dump(mode="json") for record in provenance
                    ],
                },
            },
        },
    )


# ---------------------------------------------------------------------------
# 1. History replay sanitization
# ---------------------------------------------------------------------------


def test_assistant_history_fact_tokens_rewritten_to_ref_syntax():
    cm = ContextManager(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore(
            [
                ConversationTurn(
                    user="net worth?",
                    assistant="Your net worth is {{FACT:q_005}} as of June.",
                )
            ]
        ),
    )
    li = cm.build_loop_input()
    assistant = next(m for m in li if m["role"] == "assistant")
    assert assistant["content"] == "Your net worth is [ref:q_005] as of June."


def test_user_history_content_is_not_rewritten():
    cm = ContextManager(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore(
            [
                ConversationTurn(
                    user="what does {{FACT:q_001}} mean?",
                    assistant="It is a citation token.",
                )
            ]
        ),
    )
    li = cm.build_loop_input()
    user = next(m for m in li if m["role"] == "user" and "mean" in m["content"])
    assert "{{FACT:q_001}}" in user["content"]


# ---------------------------------------------------------------------------
# 2. Finalize: canonicalize known tokens, strip orphans
# ---------------------------------------------------------------------------


def test_finalize_keeps_known_fact_tokens():
    text = "Net worth is {{FACT:q_005}} today."
    assert (
        _finalize_answer_text(text, known_fact_ids={"q_005"})
        == "Net worth is {{FACT:q_005}} today."
    )


def test_finalize_strips_orphan_fact_tokens():
    text = "Net worth is {{FACT:q_099}} today."
    assert (
        _finalize_answer_text(text, known_fact_ids={"q_005"})
        == "Net worth is today."
    )


def test_finalize_canonicalizes_fact_token_variants():
    # Case/punctuation variants still resolve to the canonical known id.
    text = "Runway: {{FACT:Q-005}} months."
    assert (
        _finalize_answer_text(text, known_fact_ids={"q_005"})
        == "Runway: {{FACT:q_005}} months."
    )


def test_finalize_still_strips_unknown_ref_markers():
    text = "Spending was high [ref:q_042] last month."
    assert (
        _finalize_answer_text(text, known_fact_ids=set())
        == "Spending was high last month."
    )


# ---------------------------------------------------------------------------
# 3. Prior-session fact reconstruction from rollout records
# ---------------------------------------------------------------------------


def test_session_fact_rows_round_trip_through_evidence():
    original = _fact("q_005")
    records = [_run_completed_record("run-1", (original,))]

    reconstructed = _session_fact_rows_from_rollout(records)

    assert len(reconstructed) == 1
    fact = reconstructed[0]
    assert fact.id == original.id
    assert fact.source == original.source
    assert fact.kind == original.kind
    assert fact.label == original.label
    assert fact.numeric_value == original.numeric_value
    assert fact.display_value == original.display_value
    assert fact.currency == original.currency
    assert fact.fact_scope == original.fact_scope
    assert fact.tool_name == original.tool_name
    assert fact.query_timestamp == original.query_timestamp


def test_session_fact_rows_later_run_wins_on_id_collision():
    first = _fact("q_001", label="Net Worth", value=100.0)
    second = _fact("q_001", label="Burn Rate", value=42.0)
    records = [
        _run_completed_record("run-1", (first,)),
        _run_completed_record("run-2", (second,)),
    ]

    reconstructed = _session_fact_rows_from_rollout(records)

    assert len(reconstructed) == 1
    assert reconstructed[0].label == "Burn Rate"


def test_session_fact_rows_skip_non_fact_evidence():
    records = [
        SimpleNamespace(
            run_id="run-1",
            item_kind=ITEM_KIND_EMITTED_EVENT,
            event={
                "event": "run_completed",
                "output": {
                    "evidence": {
                        "records": [
                            {
                                "record_id": "tool-1",
                                "kind": "observation",
                                "label": "Raw tool output",
                                "summary": "not a fact",
                                "metadata": {},
                            }
                        ],
                        "provenance": [],
                    },
                },
            },
        )
    ]
    assert _session_fact_rows_from_rollout(records) == ()


def test_session_fact_sequence_feeds_collector_floor():
    facts = (
        _fact("q_003"),
        _fact("q_007", label="Runway", value=9.0),
    )
    records = [_run_completed_record("run-1", facts)]
    reconstructed = _session_fact_rows_from_rollout(records)
    assert _max_fact_sequence(reconstructed) == 7


def test_evidence_record_without_fact_metadata_is_skipped():
    assert (
        _fact_row_from_evidence_record(
            {
                "record_id": "q_001",
                "label": "Something",
                "summary": "value",
                "metadata": {"source": "quant"},
            }
        )
        is None
    )
