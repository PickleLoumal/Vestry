from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from vestry.config import Settings
from vestry.domain.entities.transaction import TransactionType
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
            "section_patches": [
                {
                    "key": "cashflow_profile",
                    "action": "replace",
                    "content": body,
                }
            ],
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


def _dream_profiles(*, revision_id=None):
    service = MagicMock()
    service.get_current = AsyncMock(
        return_value=SimpleNamespace(
            rendered_markdown="",
            current_revision_id=revision_id,
        )
    )
    service.apply_patches = AsyncMock(
        return_value=SimpleNamespace(current_revision_id=uuid4())
    )
    return service


def test_profile_dream_prompt_schema_is_auditable() -> None:
    assert PROFILE_DREAM_SCHEMA["name"] == "vestry_memory_profile_dream_v1"
    prompt = build_profile_dream_user_prompt(
        user_id="u-1",
        existing_profile_body=None,
        signal_inventory="- key=meal:breakfast:mcdonalds evidence_count=3",
    )
    assert "evidence_ids" in prompt
    assert "Cashflow Profile" in prompt
    assert "Evidence Boundary" in prompt
    assert "legally sensitive" in prompt
    assert "section_patches" in json.dumps(PROFILE_DREAM_SCHEMA)


@pytest.mark.asyncio
async def test_profile_dream_includes_transaction_and_conversation_evidence() -> None:
    evidence_id = uuid4()
    candidate = ProfileClaimCandidate(
        signal_key="meal:dining:feather-bone",
        signal_type="preference",
        label="Feather & Bone 午餐",
        wording="最近餐饮记录出现 Feather & Bone 午餐。",
        evidence_ids=(str(evidence_id),),
        evidence_count=1,
        source_scope="transaction",
        confidence=0.8,
        metadata={},
    )
    profile_signals = MagicMock()
    profile_signals.list_candidates_for_dream = AsyncMock(return_value=[candidate])

    curated = MagicMock()
    curated.list_for_user = AsyncMock(return_value=[])

    transaction = SimpleNamespace(
        id="tx-1",
        amount=Decimal("438.90"),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=datetime(2026, 5, 1, tzinfo=timezone.utc).date(),
        description="Feather & Bone lunch",
        ledger_id="ledger-1",
        category="Dining",
        category_id="cat-1",
        category_name="Dining",
        category_path="Food > Dining",
        source_account="HSBC",
        destination_account="Feather & Bone",
        tags=["日常开支"],
        journal_entry_id="je-1",
        entry_kind="card_spend",
        original_amount=None,
        original_currency=None,
        settled_amount=None,
        settled_currency=None,
        executed_fx_rate=None,
        fx_fee_amount=None,
        fx_fee_currency=None,
        fx_rate_source=None,
        exclude_from_budget=False,
        exclude_from_ei=False,
        created_at=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
    )
    transaction_repository = MagicMock()
    transaction_repository.get_page = AsyncMock(return_value=([transaction], 1))

    interaction = SimpleNamespace(
        query="早餐麦当劳37.5, 帮我记一下",
        response_summary="Created a concise bookkeeping proposal.",
        markdown="Review the proposal below.",
        tools_used=["bookkeeping_suggest_defaults", "propose_transaction"],
        interaction_metadata={"language": "zh"},
        created_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
    )
    memory = MagicMock()
    memory.get_session_ids = AsyncMock(return_value=["session-1"])
    memory.get_active_session_history = AsyncMock(return_value=[interaction])

    client = MagicMock(enabled=True)
    client.create = AsyncMock(
        return_value=_profile_response(
            title="消费画像",
            body="- 最近餐饮消费中出现 Feather & Bone。",
            evidence_ids=[str(evidence_id)],
        )
    )
    registry = MagicMock()
    registry.resolve.return_value.client = client

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=registry,
        settings=_settings(),
        profile_signals=profile_signals,
        dream_profiles=_dream_profiles(),
        transaction_repository=transaction_repository,
    )

    await runner._prepare_profile_apply_plan(user_id="u-1", candidates=[candidate])

    prompt = client.create.await_args.kwargs["input"][1]["content"]
    assert "Recent transaction evidence" in prompt
    assert "Feather & Bone lunch" in prompt
    assert "438.90" in prompt
    assert "Conversation style evidence" in prompt
    assert "早餐麦当劳37.5" in prompt
    transaction_repository.get_page.assert_awaited_once_with(
        page=1, limit=15, user_id="u-1"
    )
    memory.get_session_ids.assert_awaited_once_with(limit=5, user_id="u-1")
    memory.get_active_session_history.assert_awaited_once_with(
        session_id="session-1", limit=4, user_id="u-1"
    )


@pytest.mark.asyncio
async def test_profile_dream_runs_from_transaction_evidence_only() -> None:
    curated = MagicMock()
    curated.list_for_user = AsyncMock(return_value=[])
    transaction = SimpleNamespace(
        id="tx-1",
        amount=Decimal("438.90"),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=datetime(2026, 5, 1, tzinfo=timezone.utc).date(),
        description="Feather & Bone lunch",
        ledger_id="ledger-1",
        category="Dining",
        category_id=None,
        category_name="Dining",
        category_path="Food > Dining",
        source_account="HSBC",
        destination_account="Feather & Bone",
        source_account_id=None,
        destination_account_id=None,
        source_type=None,
        destination_type=None,
        tags=["日常开支"],
        external_id=None,
        journal_entry_id=None,
        entry_kind=None,
        original_amount=None,
        original_currency=None,
        settled_amount=None,
        settled_currency=None,
        executed_fx_rate=None,
        fx_fee_amount=None,
        fx_fee_currency=None,
        fx_rate_source=None,
        exclude_from_budget=False,
        exclude_from_ei=False,
        created_at=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
    )
    transaction_repository = MagicMock()
    transaction_repository.get_page = AsyncMock(return_value=([transaction], 1))
    memory = MagicMock()
    memory.get_session_ids = AsyncMock(return_value=[])

    client = MagicMock(enabled=True)
    client.create = AsyncMock(
        return_value=_profile_response(
            title="消费画像",
            body=(
                "## Consumption Level\n- 最近餐饮消费出现中高价位外食。\n\n"
                "## Evidence Boundary\n- Based on recent transaction evidence."
            ),
            evidence_ids=[],
        )
    )
    registry = MagicMock()
    registry.resolve.return_value.client = client

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=registry,
        settings=_settings(),
        profile_signals=MagicMock(),
        dream_profiles=_dream_profiles(),
        transaction_repository=transaction_repository,
    )

    plan = await runner._prepare_profile_apply_plan(user_id="u-1", candidates=[])

    assert plan is not None
    assert plan.evidence_ids == ()
    assert plan.patches[0].key == "cashflow_profile"
    assert "Consumption Level" in (plan.patches[0].content or "")
    assert "中高价位外食" in (plan.patches[0].content or "")
    transaction_repository.get_page.assert_awaited_once_with(
        page=1, limit=15, user_id="u-1"
    )
    memory.get_session_ids.assert_awaited_once_with(limit=5, user_id="u-1")


def test_profile_payload_rejects_sensitive_or_moral_inference() -> None:
    payload = DreamRunner._clean_profile_payload(
        {
            "profile_title": "消费画像",
            "section_patches": [
                {
                    "key": "spending_pattern",
                    "action": "replace",
                    "content": "- 用户可能自控力差, 经常冲动消费。",
                }
            ],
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
        dream_profiles=_dream_profiles(),
    )
    runner._apply_in_txn = AsyncMock(return_value=SimpleNamespace(ops_applied=1))

    applied = await runner._run_profile_synthesis(user_id="u-1")

    assert applied == 1
    runner._apply_in_txn.assert_awaited_once()
    profile_plan = runner._apply_in_txn.await_args.kwargs["profile_plan"]
    assert profile_plan.base_revision_id is None
    assert str(evidence_id) in profile_plan.evidence_ids
    assert profile_plan.patches[0].key == "cashflow_profile"
    assert "麦当劳" in (profile_plan.patches[0].content or "")
    curated.write.assert_not_called()
    profile_signals.mark_consolidated.assert_not_called()


def test_profile_payload_rejects_invalid_section_patch() -> None:
    payload = DreamRunner._clean_profile_payload(
        {
            "profile_title": "消费画像",
            "section_patches": [
                {
                    "key": "birthday",
                    "action": "replace",
                    "content": "Born in June.",
                }
            ],
            "confidence": 0.8,
            "evidence_ids": [],
        }
    )

    assert payload is None


@pytest.mark.asyncio
async def test_dream_profile_apply_uses_llm_section_patches() -> None:
    evidence_id = str(uuid4())
    profile_signals = MagicMock()
    profile_signals.mark_consolidated = AsyncMock(return_value=1)

    class _Txn:
        async def start(self):
            return None

        async def commit(self):
            return None

        async def rollback(self):
            return None

    class _Conn:
        def transaction(self):
            return _Txn()

        async def fetchval(self, *_args):
            return True

    class _ConnCtx:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, exc_type, exc, tb):
            return None

    memory = MagicMock()
    memory._connection.return_value = _ConnCtx()
    curated = MagicMock()
    dream_profiles = _dream_profiles()

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=MagicMock(),
        settings=_settings(),
        profile_signals=profile_signals,
        dream_profiles=dream_profiles,
    )

    outcome = await runner._apply_in_txn(
        user_id="u-1",
        ops=[],
        allowed_ids=set(),
        profile_plan=SimpleNamespace(
            title="消费画像",
            patches=[
                SimpleNamespace(
                    key="spending_pattern",
                    action="replace",
                    content="餐饮消费多次出现。",
                    reason=None,
                ),
                SimpleNamespace(
                    key="evidence_boundary",
                    action="replace",
                    content="Based on recent transactions.",
                    reason=None,
                ),
            ],
            confidence=0.8,
            evidence_ids=(evidence_id,),
            base_revision_id=None,
        ),
    )

    assert outcome is not None
    assert outcome.ops_applied == 1
    sent_patches = dream_profiles.apply_patches.await_args.kwargs["patches"]
    assert [patch.key for patch in sent_patches] == [
        "spending_pattern",
        "evidence_boundary",
    ]


@pytest.mark.asyncio
async def test_dream_profile_apply_marks_evidence_with_user_scope() -> None:
    evidence_id = str(uuid4())
    new_profile_id = uuid4()
    profile_signals = MagicMock()
    profile_signals.mark_consolidated = AsyncMock(return_value=1)

    class _Txn:
        async def start(self):
            return None

        async def commit(self):
            return None

        async def rollback(self):
            return None

    class _Conn:
        def transaction(self):
            return _Txn()

        async def fetchval(self, *_args):
            return True

    class _ConnCtx:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, exc_type, exc, tb):
            return None

    memory = MagicMock()
    memory._connection.return_value = _ConnCtx()
    curated = MagicMock()
    curated.write = AsyncMock(return_value=SimpleNamespace(id=new_profile_id))
    dream_profiles = _dream_profiles()

    runner = DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=MagicMock(),
        settings=_settings(),
        profile_signals=profile_signals,
        dream_profiles=dream_profiles,
    )

    outcome = await runner._apply_in_txn(
        user_id="u-1",
        ops=[],
        allowed_ids=set(),
        profile_plan=SimpleNamespace(
            title="消费画像",
            patches=[
                SimpleNamespace(
                    key="evidence_boundary",
                    action="replace",
                    content="- scoped",
                    reason=None,
                )
            ],
            confidence=0.8,
            evidence_ids=(evidence_id,),
            base_revision_id=None,
        ),
    )

    assert outcome is not None
    assert outcome.ops_applied == 1
    dream_profiles.apply_patches.assert_awaited_once()
    curated.write.assert_not_called()
    profile_signals.mark_consolidated.assert_awaited_once_with(
        user_id="u-1",
        evidence_ids=(evidence_id,),
        conn=profile_signals.mark_consolidated.await_args.kwargs["conn"],
    )
