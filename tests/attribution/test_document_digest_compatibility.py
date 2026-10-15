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


def test_guardian_uses_same_history_hash_contract():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vestry.attribution.validation import _validate_payload_hashes

    doc = AnswerDocument.model_validate_json(json.dumps(legacy_document()))
    graph = {"evidence": []}
    from vestry.attribution.contracts import canonical_attribution_graph_hash

    attribution = SimpleNamespace(
        model_dump=lambda **_: graph,
        graph_hash=canonical_attribution_graph_hash(graph),
    )
    issues = Mock()
    _validate_payload_hashes(doc, attribution, issues)
    issues.add.assert_not_called()
    _validate_payload_hashes(
        doc.model_copy(update={"plain_text": "tampered"}), attribution, issues
    )
    assert issues.add.call_args.args[0] == "DOCUMENT_DIGEST_MISMATCH"
