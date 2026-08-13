import json

import pytest
from pydantic import ValidationError

from vestry.runtime.durable_intent import (
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop_state import ResponsesLoopState


def test_intent_contract_preserves_exact_prompt_across_checkpoint_roundtrip() -> None:
    prompt = "financial system contract\n\n"
    active_user_request = "分析过去 90 天的商户消费排名。\n"
    contract = IntentContractSnapshot.create(
        system_prompt=prompt,
        active_user_request=active_user_request,
        tool_snapshot_id="sha256:" + "1" * 64,
        provider="glm",
        provider_model="glm-5.2",
    )
    checkpoint = IntentFrontierCheckpoint(
        run_id="run-1",
        session_id="session-1",
        user_id="user-1",
        actor="user-1",
        query=active_user_request,
        provider="glm",
        provider_model="glm-5.2",
        runtime_metadata={},
        tool_pool_request={
            "provider": "glm",
            "model": "glm-5.2",
            "provider_tool_variant": None,
            "route": "vestry_loop",
            "mode": "chat",
            "enabled_tool_names": [],
            "disabled_tool_names": [],
            "allow_native_tools": True,
            "automation_id": None,
            "automation_user_id": None,
            "automation_grants": [],
        },
        frontier_index=1,
        loop_state=ResponsesLoopState.create(),
        next_input=[{"role": "user", "content": "continue"}],
        contract_snapshot=contract,
    )

    restored = IntentFrontierCheckpoint.model_validate_json(
        checkpoint.model_dump_json()
    )

    assert restored.contract_snapshot is not None
    assert restored.resume_payload(lease_id="lease-1")["tool_pool_request"] == (
        checkpoint.model_dump(mode="json")["tool_pool_request"]
    )
    assert restored.contract_snapshot.system_prompt == prompt
    assert restored.contract_snapshot.active_user_request == active_user_request
    tampered = json.loads(contract.model_dump_json())
    tampered["system_prompt"] = "different prompt"
    with pytest.raises(ValidationError, match="system prompt hash is invalid"):
        IntentContractSnapshot.model_validate(tampered)

    tampered_request = json.loads(contract.model_dump_json())
    tampered_request["active_user_request"] = "分析未来 90 天的现金流。"
    with pytest.raises(ValidationError, match="active user request hash is invalid"):
        IntentContractSnapshot.model_validate(tampered_request)

    mismatched_checkpoint = checkpoint.model_dump(mode="json")
    mismatched_checkpoint["query"] = "分析未来 90 天的现金流。"
    with pytest.raises(ValidationError, match="request differs from contract"):
        IntentFrontierCheckpoint.model_validate(mismatched_checkpoint)


def test_intent_frontier_checkpoint_rejects_old_schema() -> None:
    with pytest.raises(ValidationError):
        IntentFrontierCheckpoint.model_validate(
            {
                "schema_version": 2,
                "run_id": "run-old",
                "session_id": "session-old",
                "user_id": "user-old",
                "actor": "user-old",
                "query": "old checkpoint",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "runtime_metadata": {},
                "frontier_index": 1,
            }
        )


def test_intent_frontier_checkpoint_rejects_schema_five() -> None:
    with pytest.raises(ValidationError):
        IntentFrontierCheckpoint.model_validate(
            {
                "schema_version": 5,
                "run_id": "run-old",
                "session_id": "session-old",
                "user_id": "user-old",
                "actor": "user-old",
                "query": "old checkpoint",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "runtime_metadata": {},
                "frontier_index": 1,
            }
        )


def test_intent_frontier_checkpoint_rejects_old_nested_loop_schema() -> None:
    contract = IntentContractSnapshot.create(
        system_prompt="system",
        active_user_request="current checkpoint",
        tool_snapshot_id="sha256:" + "1" * 64,
        provider="glm",
        provider_model="glm-5.2",
    )
    with pytest.raises(ValidationError):
        IntentFrontierCheckpoint.model_validate(
            {
                "run_id": "run-current",
                "session_id": "session-current",
                "user_id": "user-current",
                "actor": "user-current",
                "query": "current checkpoint",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "runtime_metadata": {},
                "frontier_index": 1,
                "loop_state": {"schema_version": 8},
                "contract_snapshot": contract.model_dump(mode="json"),
            }
        )


def test_intent_frontier_checkpoint_requires_current_turn_contract() -> None:
    with pytest.raises(ValidationError, match="requires a turn contract"):
        IntentFrontierCheckpoint.model_validate(
            {
                "run_id": "run-current",
                "session_id": "session-current",
                "user_id": "user-current",
                "actor": "user-current",
                "query": "current checkpoint",
                "provider": "glm",
                "provider_model": "glm-5.2",
                "runtime_metadata": {},
                "frontier_index": 1,
                "loop_state": ResponsesLoopState.create().model_dump(mode="json"),
            }
        )
