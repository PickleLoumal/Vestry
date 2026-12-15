"""Columnar proofs preserve exact values, identities and selective reads."""

import json

import pytest

from vestry.vql.observation_storage import observation_records, pack_observations


@pytest.mark.parametrize(
    "records",
    [
        [],
        [{"locator": "a", "metadata": {}}],
        [
            {"locator": "a", "value": None, "metadata": {"x": None}},
            {"locator": "b", "metadata": {"x": [1, "1", False, None]}},
            {"locator": "c", "value": "9007199254740993.00000001"},
            {"locator": "字段.☕", "metadata": {"x.y": "literal\u0000"}},
        ],
    ],
)
def test_columnar_snapshot_is_lossless_and_deterministic(records):
    stored = pack_observations(records)
    assert stored == pack_observations(records)
    assert (
        observation_records({"observations": json.loads(json.dumps(stored))}) == records
    )


def test_dictionary_batches_keep_shared_metadata_and_occurrences():
    scope = {"ledger_id": "ledger", "where": [{"op": "in", "value": [1, 2]}]}
    records = [
        {
            "locator": f"sources.0.data.items.{i}.amount",
            "numeric_value": "1.20",
            "metadata": {"scope_payload": scope, "source_identity": f"source:{i}"},
        }
        for i in range(9000)
    ]
    stored = pack_observations(records)
    restored = observation_records({"observations": stored})
    assert restored == records
    assert len(json.dumps(stored)) < len(json.dumps(records)) / 4
    # Duplicate values retain all separate occurrence/source identities.
    assert len({r["metadata"]["source_identity"] for r in restored}) == 9000
    selected = [records[i] for i in (0, 4097, 8999)]
    assert observation_records(
        {"observations": stored}, locators={r["locator"] for r in selected}
    ) == selected
    assert observation_records({"observations": stored}, locators=set()) == []


def test_unknown_encoding_is_not_interpreted_as_an_empty_result():
    with pytest.raises(ValueError, match="storage format"):
        observation_records({"observations": {"format": "unknown", "data": ""}})


def test_query_reader_rejects_unmigrated_observations():
    with pytest.raises(ValueError, match="storage format"):
        observation_records({"observations": []})


def test_logical_proof_distinguishes_plain_sources_from_invalid_bundles():
    from vestry.vql.observation_storage import logical_proof_payload

    source = {"amount": "0"}
    assert logical_proof_payload(source) == source
    with pytest.raises(KeyError, match="observations"):
        logical_proof_payload({"protocol": "vql/1", **source})
    with pytest.raises(ValueError, match="storage format"):
        logical_proof_payload({"observations": [], **source})
    records = [{"locator": "a", "value": "0"}]
    assert logical_proof_payload({"observations": pack_observations(records)}) == {
        "observations": records
    }
