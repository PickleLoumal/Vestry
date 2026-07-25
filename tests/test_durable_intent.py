import json

import pytest
from pydantic import ValidationError

from vestry.runtime.durable_intent import (
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)


def test_intent_contract_preserves_exact_prompt_across_checkpoint_roundtrip() -> None:
    prompt = "financial system contract\n\n"
    contract = IntentContractSnapshot.create(
        system_prompt=prompt,
        tool_schema_sha256="sha256:" + "1" * 64,
        provider="glm",
        provider_model="glm-5.2",
    )
    checkpoint = IntentFrontierCheckpoint(
        run_id="run-1",
        session_id="session-1",
        user_id="user-1",
        actor="user-1",
        query="分析收支",
        provider="glm",
        provider_model="glm-5.2",
        runtime_metadata={},
        frontier_index=1,
        next_input=[{"role": "user", "content": "continue"}],
        contract_snapshot=contract,
    )

    restored = IntentFrontierCheckpoint.model_validate_json(
        checkpoint.model_dump_json()
    )

    assert restored.contract_snapshot is not None
    assert restored.contract_snapshot.system_prompt == prompt
    tampered = json.loads(contract.model_dump_json())
    tampered["system_prompt"] = "different prompt"
    with pytest.raises(ValidationError, match="system prompt hash is invalid"):
        IntentContractSnapshot.model_validate(tampered)
