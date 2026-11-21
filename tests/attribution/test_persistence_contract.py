from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from vestry.application.services.session_history import _interaction_to_history_row
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultSnapshot,
    persist_tool_result_snapshot_with_retry,
)
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore


def _attributed_answer():
    run = AttributionRun.open(run_id="run-persist", session_id="session-persist")
    return AnswerAttributor.compile(
        raw_markdown="Cash flow remains stable.",
        evidence=run.freeze(),
    )


def _interaction_kwargs() -> dict[str, object]:
    return {
        "interaction_id": "run-persist",
        "session_id": "session-persist",
        "query": "How is cash flow?",
        "response_summary": "caller supplied text must not become answer truth",
        "created_at": datetime.now(UTC),
    }


def test_interaction_requires_document_and_attribution_as_one_validated_pair() -> None:
    answer = _attributed_answer()

    with pytest.raises(ValidationError, match="must be stored together"):
        Interaction(**_interaction_kwargs(), document=answer.document)

    interaction = Interaction(
        **_interaction_kwargs(),
        document=answer.document,
        attribution=answer.attribution,
    )

    assert interaction.document == answer.document
    assert interaction.attribution == answer.attribution
    assert interaction.response_summary == answer.document.plain_text


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("parts", [{"type": "text", "text": "legacy"}]),
        ("source_urls", ["https://example.com/legacy"]),
        ("stream_version", "ndjson_v1"),
    ],
)
def test_interaction_rejects_removed_answer_mirror_fields(
    field_name: str,
    value: object,
) -> None:
    answer = _attributed_answer()

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Interaction(
            **_interaction_kwargs(),
            document=answer.document,
            attribution=answer.attribution,
            **{field_name: value},
        )


def test_successful_chat_turn_cannot_persist_without_an_attributed_answer() -> None:
    with pytest.raises(ValidationError, match="requires an attributed answer"):
        Interaction(**_interaction_kwargs())


def test_non_chat_interaction_may_omit_an_answer() -> None:
    interaction = Interaction(
        **_interaction_kwargs(),
        interaction_kind="tool_permission_decision",
    )

    assert interaction.document is None
    assert interaction.attribution is None


def test_persisted_json_wire_round_trips_through_strict_attribution_models() -> None:
    answer = _attributed_answer()

    restored = RuntimeStore._attributed_answer_from_jsonb(
        document_value=answer.document.model_dump_json(),
        attribution_value=answer.attribution.model_dump_json(),
    )

    assert restored == answer


def test_history_projection_exposes_only_the_typed_answer_contract() -> None:
    answer = _attributed_answer()
    interaction = Interaction(
        **_interaction_kwargs(),
        document=answer.document,
        attribution=answer.attribution,
    )

    row = _interaction_to_history_row(interaction)

    assert row["document"]["plain_text"] == "Cash flow remains stable."
    assert row["attribution"]["document_id"] == row["document"]["document_id"]
    assert "markdown" not in row
    assert "parts" not in row
    assert "facts" not in row
    assert "verified_claims" not in row
    assert "source_urls" not in row
    assert "stream_version" not in row


def _tool_result_snapshot() -> ToolResultSnapshot:
    return ToolResultSnapshot.capture(
        interaction_id="run-proof",
        user_id="user-proof",
        session_id="session-proof",
        run_id="run-proof",
        call_id="call-proof",
        tool_name="quant_get_balance",
        arguments={"as_of": "2026-07-24"},
        payload={"balance": {"amount": "100.00", "currency": "HKD"}},
        ledger_id="ledger-proof",
    )


def test_tool_result_snapshot_rejects_cross_ledger_query_scope() -> None:
    with pytest.raises(
        ValidationError,
        match="tool result snapshot query_scope ledger_id mismatch",
    ):
        ToolResultSnapshot.capture(
            interaction_id="run-proof",
            user_id="user-proof",
            session_id="session-proof",
            run_id="run-proof",
            call_id="call-proof",
            tool_name="quant_get_balance",
            arguments={"ledger_id": "ledger-proof"},
            payload={
                "balance": {"amount": "100.00", "currency": "HKD"},
                "query_scope": {"ledger_id": "ledger-other"},
            },
            ledger_id="ledger-proof",
        )


@pytest.mark.parametrize("field", ["arguments", "payload"])
def test_capture_seals_changed_content_once(field):
    proof = _tool_result_snapshot()
    inputs = {
        "arguments": proof.canonical_arguments,
        "payload": proof.canonical_payload,
    }
    inputs[field] = {"different": True}
    changed = ToolResultSnapshot.capture(
        interaction_id=proof.interaction_id,
        user_id=proof.user_id,
        session_id=proof.session_id,
        run_id=proof.run_id,
        call_id=proof.call_id,
        tool_name=proof.tool_name,
        ledger_id=proof.ledger_id,
        **inputs,
    )
    assert changed.snapshot_id != proof.snapshot_id
    assert getattr(changed, field + "_hash") != getattr(proof, field + "_hash")
    assert ToolResultSnapshot.model_validate_json(proof.model_dump_json()) == proof


def test_proof_decoder_retains_seals_and_checks_run_scope():
    proof = _tool_result_snapshot()
    stored = proof.model_dump(mode="json")
    stored["interaction_id"] = "another-run"
    with pytest.raises(ValidationError, match="interaction_id"):
        ToolResultSnapshot.model_validate_json(json.dumps(stored))


@pytest.mark.asyncio
async def test_tool_result_proof_retries_transient_failures_to_available() -> None:
    snapshot = _tool_result_snapshot()
    attempts = 0
    delays: list[float] = []

    async def save(value: ToolResultSnapshot) -> ToolResultSnapshot:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionError("temporary storage outage")
        return value

    async def no_wait(delay: float) -> None:
        delays.append(delay)

    result = await persist_tool_result_snapshot_with_retry(
        snapshot,
        save_snapshot=save,
        retry_delays=(0.01, 0.02),
        sleep=no_wait,
    )

    assert result.status == "available"
    assert result.attempts == attempts == 3
    assert result.last_error_type is None
    assert delays == [0.01, 0.02]


@pytest.mark.asyncio
async def test_tool_result_proof_stops_after_bounded_retry_exhaustion() -> None:
    snapshot = _tool_result_snapshot()
    attempts = 0
    delays: list[float] = []

    async def save(_value: ToolResultSnapshot) -> ToolResultSnapshot:
        nonlocal attempts
        attempts += 1
        raise ConnectionError("storage remains unavailable")

    async def no_wait(delay: float) -> None:
        delays.append(delay)

    result = await persist_tool_result_snapshot_with_retry(
        snapshot,
        save_snapshot=save,
        retry_delays=(0.01, 0.02),
        sleep=no_wait,
    )

    assert result.status == "missing"
    assert result.attempts == attempts == 3
    assert result.last_error_type == "ConnectionError"
    assert delays == [0.01, 0.02]


@pytest.mark.asyncio
async def test_tool_result_proof_times_out_hung_attempts() -> None:
    snapshot = _tool_result_snapshot()
    attempts = 0
    cancellations = 0

    async def save(_value: ToolResultSnapshot) -> ToolResultSnapshot:
        nonlocal attempts, cancellations
        attempts += 1
        try:
            await asyncio.Event().wait()
        finally:
            cancellations += 1
        return snapshot

    async def no_wait(_delay: float) -> None:
        return None

    result = await persist_tool_result_snapshot_with_retry(
        snapshot,
        save_snapshot=save,
        retry_delays=(0.0,),
        attempt_timeout_seconds=0.01,
        sleep=no_wait,
    )

    assert result.status == "missing"
    assert result.attempts == attempts == 2
    assert result.last_error_type == "TimeoutError"
    assert cancellations == 2


@pytest.mark.asyncio
async def test_tool_result_proof_does_not_repeat_a_deterministic_storage_error():
    import asyncpg

    attempts = []

    async def save(snapshot):
        attempts.append(snapshot.call_id)
        raise asyncpg.UntranslatableCharacterError("unsupported Unicode escape")

    result = await persist_tool_result_snapshot_with_retry(
        _tool_result_snapshot(),
        save_snapshot=save,
    )
    assert result.status == "missing"
    assert result.attempts == len(attempts) == 1
    assert result.last_error_type == "UntranslatableCharacterError"
