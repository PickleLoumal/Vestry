import hashlib
from datetime import date

import pytest

from vestry.attribution.scope import (
    canonical_scope_payload,
    formula_evidence_scope_payload,
    formula_scope_payload,
    scope_fingerprint,
    scope_payload_with_fingerprint,
)
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow


def scope(**values):
    return scope_payload_with_fingerprint({"ledger_id": "ledger-a", **values})


def test_query_scope_uses_full_canonical_hash():
    query = FinancialAnalysisScope.create(
        ledger_id="ledger-a",
        window=CashFlowWindow.resolve(
            mode="complete_months", months=3, as_of=date(2026, 7, 28)
        ),
        reporting_currency="HKD",
        timezone="Asia/Hong_Kong",
    ).metadata()
    assert len(query["scope_fingerprint"]) == 64
    assert query["respect_ei_exclusion"] is True
    assert "exclude_from_ei" not in query
    assert formula_scope_payload([query]) == query


def test_repeated_operands_hash_only_the_final_scope(monkeypatch):
    import vestry.attribution.scope as module

    expected = scope(period="2026-07")
    original = hashlib.sha256
    calls = []

    def counted(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(module.hashlib, "sha256", counted)
    assert formula_scope_payload([expected] * 2000) == expected
    assert len(calls) == 1


def test_unique_scope_order_matches_persisted_digest_order():
    inputs = [scope(period=period) for period in ("2026-05", "2026-06", "2026-07")]
    result = formula_scope_payload(inputs * 5)
    assert result["input_scopes"] == [
        canonical_scope_payload(value)
        for value in sorted(inputs, key=scope_fingerprint)
    ]


@pytest.mark.parametrize("fingerprint", ["0" * 64, "0" * 24, "0" * 12])
def test_scope_composition_uses_fields_instead_of_digest_gate(fingerprint):
    item = scope(period="2026-07")
    item["scope_fingerprint"] = fingerprint
    assert formula_scope_payload([item]) == scope(period="2026-07")


def test_composition_preserves_distinct_queries_and_flattens_repeated_inputs():
    first, second = (
        scope(period="2026-06", accounts=["a"]),
        scope(period="2026-07", accounts=["b"]),
    )
    composed = formula_scope_payload([first, second])
    assert composed["scope_kind"] == "formula_composition"
    assert composed["ledger_id"] == "ledger-a"
    assert {item["period"] for item in composed["input_scopes"]} == {
        "2026-06",
        "2026-07",
    }
    assert formula_scope_payload([composed, first, second]) == composed
    assert composed["scope_fingerprint"] == scope_fingerprint(composed)


def test_composition_cannot_combine_different_ledgers():
    with pytest.raises(ValueError, match="one ledger"):
        formula_scope_payload([scope(period="2026-06"), scope(ledger_id="ledger-b")])


@pytest.mark.parametrize(
    ("role", "authority"),
    [
        ("policy_threshold", "user_current_turn"),
        ("formula_constant", "parametric_unattributed"),
    ],
)
def test_evidence_composition_retains_parameter_identity(role, authority):
    item = scope(period="2026-07")
    result = formula_evidence_scope_payload(
        [
            {
                "quantity": {"semantic_role": "observation"},
                "scope_payload": canonical_scope_payload(item),
                "scope_fingerprint": item["scope_fingerprint"],
            },
            {"quantity": {"semantic_role": role}, "source_authority": authority},
        ]
    )
    assert result["input_scopes"] == [canonical_scope_payload(item)]
    assert result["unscoped_parameters"] == [role]


def test_unattributed_observation_cannot_gain_scope_by_composition():
    item = scope(period="2026-07")
    with pytest.raises(ValueError, match="scoped and unscoped"):
        formula_evidence_scope_payload(
            [
                {
                    "scope_payload": canonical_scope_payload(item),
                    "scope_fingerprint": item["scope_fingerprint"],
                },
                {
                    "quantity": {"semantic_role": "observation"},
                    "semantic_role": "formula_constant",
                },
            ]
        )


def test_scope_normalization_has_the_same_identity_on_both_sides_of_json():
    source = {
        "ledger_id": "ledger-a",
        "scope_fingerprint": "ignored",
        "selection": ({10: "十", 2: "二"}, -0.0, 1e-6, True, None),
    }
    normalized = {
        "ledger_id": "ledger-a",
        "selection": [{"10": "十", "2": "二"}, -0.0, 1e-6, True, None],
    }
    assert canonical_scope_payload(source) == normalized
    assert scope_fingerprint(source) == scope_fingerprint(normalized)
    assert scope_payload_with_fingerprint(source) == {
        **normalized,
        "scope_fingerprint": scope_fingerprint(normalized),
    }


def test_scope_pool_compares_complete_values_and_preserves_array_json():
    import json

    from vestry.attribution.scope import ScopePool

    pool = ScopePool()
    left = {
        "ledger_id": "L1",
        "as_of": "2026-10-31",
        "scope_fingerprint": "same",
        "ids": ["a"],
    }
    right = {**left, "as_of": "2026-11-01"}
    first = pool.intern(left)
    assert pool.intern(dict(left)) is first
    assert pool.intern(right) is not first
    assert first == left
    assert json.loads(json.dumps(first)) == left
    assert "scope_fingerprint" in first
    assert pool.canonical(left) == canonical_scope_payload(left)


def test_immutable_scope_normalization_runs_once_and_keeps_numeric_semantics():
    from vestry.attribution.scope import ScopePool
    from vestry.attribution.tool_evidence import canonical_tool_value

    pool = ScopePool()
    scope = pool.intern({"ledger_id": "L1", "weight": 1.25, "ids": ["a"]})
    calls = []

    def normalize(value):
        calls.append(value)
        return canonical_tool_value(value)

    first = pool.normalize(scope, normalize)
    assert first["weight"] == "1.25"
    assert first["ids"] == ["a"]
    assert pool.intern(scope) is scope
    assert pool.canonical(scope) is scope
    for _ in range(20):
        assert pool.normalize(scope, normalize) is first
        assert (
            canonical_tool_value({"scope_payload": scope}, scope_pool=pool)[
                "scope_payload"
            ]
            is first
        )
    assert len(calls) == 1
    different = pool.intern({"ledger_id": "L2", "weight": 1.25, "ids": ["a"]})
    assert pool.normalize(different, normalize) is not first
    assert len(calls) == 2
