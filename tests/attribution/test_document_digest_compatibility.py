import copy
import json

import pytest
from pydantic import ValidationError

from vestry.attribution.contracts import AnswerDocument
from vestry.canonical_json import canonical_json_hash


def legacy_document():
    payload = {
        "schema_version": 2,
        "document_id": "old-answer",
        "revision": 1,
        "visibility": "user",
        "plain_text": "A plan",
        "blocks": [
            {
                "type": "list",
                "block_id": "list",
                "ordered": False,
                "start": None,
                "items": [
                    {
                        "item_id": "item",
                        "blocks": [
                            {
                                "type": "table",
                                "block_id": "table",
                                "header": [{"cell_id": "cell", "inlines": []}],
                                "rows": [],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    return {**payload, "digest": canonical_json_hash(payload)}


def test_history_survives_added_null_fields_and_current_release_hash():
    payload = legacy_document()
    doc = AnswerDocument.model_validate_json(json.dumps(payload))
    assert doc.blocks[0].items[0].checked is None
    current = doc.model_dump(mode="json", exclude={"digest"})
    current["digest"] = canonical_json_hash(current)
    assert (
        AnswerDocument.model_validate_json(json.dumps(current)).plain_text == "A plan"
    )
    assert AnswerDocument.model_validate_json(doc.model_dump_json()) == doc


@pytest.mark.parametrize("change", ["text", "checked", "alignment"])
def test_compatibility_does_not_accept_tampered_content(change):
    payload = copy.deepcopy(legacy_document())
    item = payload["blocks"][0]["items"][0]
    if change == "text":
        payload["plain_text"] = "Different advice"
    elif change == "checked":
        item["checked"] = False
    else:
        item["blocks"][0]["header"][0]["alignment"] = "right"
    with pytest.raises(ValidationError, match="digest"):
        AnswerDocument.model_validate_json(json.dumps(payload))


def test_history_decode_authenticates_content_before_semantic_validation():
    doc = AnswerDocument.model_validate_json(json.dumps(legacy_document()))
    assert AnswerDocument.model_validate_json(doc.model_dump_json()) == doc
    tampered = doc.model_copy(update={"plain_text": "tampered"})
    with pytest.raises(ValidationError, match="digest"):
        AnswerDocument.model_validate_json(tampered.model_dump_json())


def test_guardian_does_not_rehash_already_validated_answer(monkeypatch):
    from tests.attribution.test_validation import _compile, _draft
    from vestry.agents.guardian.agent import GuardianAgent

    answer, _ = _compile(_draft(), markdown="Balance [HKD 10.00](value:v1).")

    def duplicate_hash_check(*_args, **_kwargs):
        pytest.fail("Guardian repeated the typed contract's content hash check")

    monkeypatch.setattr(AnswerDocument, "validate_digest", duplicate_hash_check)
    monkeypatch.setattr(
        "vestry.attribution.contracts.canonical_attribution_graph_hash",
        duplicate_hash_check,
    )
    assert GuardianAgent().validate(answer).is_valid


def test_saved_value_without_override_cannot_gain_a_different_display():
    from pathlib import Path

    path = Path(__file__).parents[1] / "fixtures/typed_table_claim_context.json"
    document = json.loads(path.read_text())["answer"]["document"]
    decoded = AnswerDocument.model_validate_json(json.dumps(document))
    current = decoded.model_dump(mode="json")
    cell = next(
        inline
        for block in current["blocks"] if block["type"] == "table"
        for row in block["rows"] for field in row for inline in field["inlines"]
        if inline["type"] == "evidence_value"
    )
    cell["display_value"] = "modified"
    with pytest.raises(ValidationError, match="digest"):
        AnswerDocument.model_validate_json(json.dumps(current))
