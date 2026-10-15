from __future__ import annotations

import json
from pathlib import Path

import pytest

from vestry.canonical_json import (
    canonical_json_bytes,
    canonical_json_hash,
    canonical_json_string,
)

_VECTORS = json.loads(
    (Path(__file__).parent / "golden" / "canonical_json_vectors.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize("vector", _VECTORS, ids=lambda vector: vector["name"])
def test_canonical_json_matches_shared_cross_language_vectors(
    vector: dict[str, object],
) -> None:
    assert canonical_json_string(vector["value"]) == vector["canonical"]
    assert canonical_json_bytes(vector["value"]) == str(vector["canonical"]).encode()
    assert canonical_json_hash(vector["value"]) == vector["sha256"]


def test_canonical_json_rejects_values_that_cannot_cross_binary64_json() -> None:
    with pytest.raises(ValueError, match="exactly representable as binary64"):
        canonical_json_string(9_007_199_254_740_993)

    with pytest.raises(ValueError, match="Unicode scalar values"):
        canonical_json_string("\ud800")


def test_key_encoding_reuse_never_reuses_payload_hashes():
    value = {"中文": {"amount": "100"}, "quote": '"\\\n'}
    before = canonical_json_hash(value)
    value["中文"]["amount"] = "200"
    assert canonical_json_hash(value) != before
    assert json.loads(canonical_json_string(value)) == value
    with pytest.raises(ValueError, match="Unicode scalar values"):
        canonical_json_string({"\ud800": 1})
