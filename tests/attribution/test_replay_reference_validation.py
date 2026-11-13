import json

import pytest

from vestry.attribution.references import (
    ReplayEvidenceRequest,
    ReplayEvidenceSelection,
    model_references_in,
    rebind_model_references,
)
from vestry.infrastructure.runtime_store.attribution_records import (
    RECORD_KINDS,
    load_snapshots,
)


@pytest.mark.parametrize("reference", ["vNNN", "v..", "v0", "v-1", "example"])
def test_stdout_examples_remain_text_while_owned_references_rebind(reference):
    example = f"[example](value:{reference})"
    output = {
        "type": "function_call_output",
        "output": json.dumps(
            {
                "stdout": {"text": f"{example} [amount](value:v1)"},
                "content": "[unrelated source](value:v99)",
            }
        ),
    }
    assert model_references_in(output) == {"v1"}
    projected = rebind_model_references(output, {"v1": "v2"})
    assert example in json.loads(projected["output"])["stdout"]["text"]
    assert model_references_in(projected) == {"v2"}


@pytest.mark.asyncio
async def test_replay_does_not_integer_parse_unvalidated_legacy_selection():
    class EmptyDatabase:
        async def fetch(self, *_args):
            return []

    selection = ReplayEvidenceSelection(
        requests={
            "run": ReplayEvidenceRequest(
                references=frozenset({"vNNN", "v.."}),
                aliases=frozenset(),
                evidence_ids=frozenset(),
            )
        },
        select=lambda _: (),
    )
    snapshots = await load_snapshots(
        EmptyDatabase(),
        (
            {
                "storage_version": 1,
                "schema_version": "1",
                "run_id": "run",
                "session_id": "session",
                "counts": dict.fromkeys(RECORD_KINDS, 0),
            },
        ),
        user_id="owner",
        select_evidence=selection,
    )
    assert not snapshots[0].evidence


def test_valid_but_unowned_reference_still_cannot_rebind():
    with pytest.raises(KeyError):
        rebind_model_references("[amount](value:v1)", {})
