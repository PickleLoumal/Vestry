from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from vestry.config import Settings
from vestry.infrastructure.rag.dream import DreamRunner
from vestry.infrastructure.rag.profile_signals import ProfileClaimCandidate
from vestry.orchestrator.prompts.memory_profile_dream import (
    PROFILE_DREAM_SCHEMA,
    build_profile_dream_user_prompt,
)


def _settings() -> Settings:
    return Settings(
        use_curated_memory=True,
        dream_enabled=True,
        extract_memories_model="test-dream-model",
    )


def _profile_response(*, title: str, body: str, evidence_ids: list[str]) -> dict:
    text = json.dumps(
        {
            "profile_title": title,
            "profile_body": body,
            "confidence": 0.82,
            "evidence_ids": evidence_ids,
        }
    )
    return {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
    }


def test_profile_dream_prompt_schema_is_auditable() -> None:
    assert PROFILE_DREAM_SCHEMA["name"] == "vestry_memory_profile_dream_v1"
    prompt = build_profile_dream_user_prompt(
        user_id="u-1",
        existing_profile_body=None,
        signal_inventory="- key=meal:breakfast:mcdonalds evidence_count=3",
    )
    assert "evidence_ids" in prompt
    assert "敏感" in prompt
    assert "自控力差" in prompt


def test_profile_payload_rejects_sensitive_or_moral_inference() -> None:
    payload = DreamRunner._clean_profile_payload(
        {
            "profile_title": "消费画像",
            "profile_body": "- 用户可能自控力差, 经常冲动消费。",
            "confidence": 0.8,
            "evidence_ids": ["e-1"],
        }
    )

    assert payload is None


@pytest.mark.asyncio
async def test_dream_profile_synthesis_uses_locked_apply_path() -> None:
    evidence_id = uuid4()
    candidate = ProfileClaimCandidate(
        signal_key="meal:breakfast:mcdonalds",
        signal_type="preference",
        label="早餐麦当劳",
        wording="早餐场景多次出现麦当劳, 可谨慎视为最近的早餐偏好。",
        evidence_ids=(str(evidence_id),),
        evidence_count=3,
        source_scope="mixed",
        confidence=0.82,
        metadata={
            "latest_observed_at": datetime(
                2026, 4, 30, tzinfo=timezone.utc
            ).isoformat()
        },
    )
    profile_signals = MagicMock()
    profile_signals.list_candidates_for_dream = AsyncMock(return_value=[candidate])
    profile_signals.mark_consolidated = AsyncMock(return_value=1)

    curated = MagicMock()
    curated.list_for_user = AsyncMock(return_value=[])
    curated.write = AsyncMock(return_value=MagicMock(id=uuid4()))

    client = MagicMock(enabled=True)
    client.create = AsyncMock(
        return_value=_profile_response(
            title="消费画像",
            body="- 最近早餐场景多次出现麦当劳, 适合在餐饮建议中记住这个偏好。",
            evidence_ids=[str(evidence_id)],
        )
    )
    registry = MagicMock()
    registry.resolve.return_value.client = client

    runner = DreamRunner(
        memory=MagicMock(),
        curated=curated,
        provider_registry=registry,
        settings=_settings(),
        profile_signals=profile_signals,
    )
    runner._apply_in_txn = AsyncMock(return_value=SimpleNamespace(ops_applied=1))

    applied = await runner._run_profile_synthesis(user_id="u-1")

    assert applied == 1
    runner._apply_in_txn.assert_awaited_once()
    profile_plan = runner._apply_in_txn.await_args.kwargs["profile_plan"]
    assert profile_plan.existing_profile_id is None
    assert str(evidence_id) in profile_plan.evidence_ids
    assert "麦当劳" in profile_plan.body
    curated.write.assert_not_called()
    profile_signals.mark_consolidated.assert_not_called()
