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


@pytest.mark.parametrize(
    "reference",
    ["vNNN", "v..", "v0", "v-1", "example", "v" + "9" * 5000, f"v{1 << 80}"],
)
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
                references=frozenset({"vNNN", "v..", "v" + "9" * 5000, f"v{1 << 80}"}),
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


def test_oversized_json_number_stays_source_text_without_parsing_quoted_citations():
    raw = '{"number":' + "9" * 5000 + ',"text":"[cite:v99]"}'
    output = {"type": "function_call_output", "output": raw}
    assert model_references_in(output) == set()
    assert rebind_model_references(output, {}) == output


def test_projected_authoring_markers_rebind_with_cells_not_quoted_source_text():
    payload = {
        "evidence": [
            {"ref": "v1", "value_marker": "[100 HKD](value:v1)"},
            {
                "ref": "v2",
                "value": "The source includes [cite:v99].",
                "citation_marker": "[cite:v2]",
            },
        ],
    }
    output = {"type": "function_call_output", "output": json.dumps(payload)}
    assert model_references_in(output) == {"v1", "v2"}
    rebound = rebind_model_references(output, {"v1": "v3", "v2": "v4"})
    cells = json.loads(rebound["output"])["evidence"]
    assert cells[0] == {"ref": "v3", "value_marker": "[100 HKD](value:v3)"}
    assert cells[1] == {
        "ref": "v4",
        "value": "The source includes [cite:v99].",
        "citation_marker": "[cite:v4]",
    }
    assert model_references_in(rebound) == {"v3", "v4"}


def test_model_ordinals_cover_exact_handle_range_without_integer_overflow():
    from vestry.attribution.contracts import MAX_EVIDENCE_ORDINAL, EvidenceHandle
    from vestry.attribution.references import model_reference_ordinal

    for ordinal in (1, MAX_EVIDENCE_ORDINAL):
        reference = f"v{ordinal}"
        assert model_reference_ordinal(reference) == ordinal
        handle = EvidenceHandle.create(
            ordinal=ordinal, evidence_id="evidence", display_value="value"
        )
        assert handle.model_reference == reference
        with pytest.raises(KeyError):
            rebind_model_references(f"[value:{reference}]", {})
    for reference in (
        "v0",
        "v-1",
        "v01",
        "v１２",  # noqa: RUF001 — non-ASCII digits must not select evidence
        f"v{MAX_EVIDENCE_ORDINAL + 1}",
        "v" + "9" * 5000,
    ):
        assert model_reference_ordinal(reference) is None
