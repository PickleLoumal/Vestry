from __future__ import annotations

from datetime import date

import pytest

from vestry.application.services.quant_tool_contract import make_quant_query_scope
from vestry.attribution.scope import (
    canonical_scope_payload,
    formula_evidence_scope_payload,
    formula_scope_payload,
    scope_fingerprint,
    scope_payload_with_fingerprint,
)
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow


def test_formula_scope_accepts_valid_legacy_fingerprint_prefix() -> None:
    scope = FinancialAnalysisScope.create(
        ledger_id="ledger-legacy",
        window=CashFlowWindow.resolve(
            mode="complete_months",
            months=3,
            as_of=date(2026, 7, 28),
        ),
        reporting_currency="HKD",
        timezone="Asia/Hong_Kong",
    )
    scope_metadata = scope.metadata()

    derived_scope = formula_scope_payload([scope_metadata], relation="same_scope")

    assert derived_scope is not None
    assert len(scope_metadata["scope_fingerprint"]) == 24
    assert derived_scope["scope_fingerprint"] == scope_fingerprint(derived_scope)


def test_formula_scope_rejects_mismatched_legacy_fingerprint_prefix() -> None:
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-legacy",
            "entity_scope": "ledger:ledger-legacy",
            "range": "2026-07",
        },
        digest_length=24,
    )
    scope["scope_fingerprint"] = "0" * 24

    with pytest.raises(ValueError, match="fingerprint is invalid"):
        formula_scope_payload([scope], relation="same_scope")


def test_formula_scope_rejects_undersized_fingerprint_prefix() -> None:
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-legacy",
            "entity_scope": "ledger:ledger-legacy",
            "range": "2026-07",
        },
        digest_length=12,
    )

    with pytest.raises(ValueError, match="fingerprint is invalid"):
        formula_scope_payload([scope], relation="same_scope")


def test_formula_scope_uses_financial_semantics_not_producer_call_identity() -> None:
    common = {
        "ledger_id": "ledger-semantic",
        "as_of": "2026-07-31",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "start_date": "2026-07-01",
        "end_date": "2026-07-31",
    }
    balance_scope = make_quant_query_scope(
        **common,
        tool_name="quant_get_balance",
        arguments={"as_of": "2026-07-31"},
    )
    snapshot_scope = make_quant_query_scope(
        **common,
        tool_name="quant_account_snapshot",
        arguments={"account_id": "account-1", "as_of": "2026-07-31"},
    )

    derived = formula_scope_payload(
        [balance_scope, snapshot_scope],
        relation="same_scope",
    )

    assert derived is not None
    assert derived["ledger_id"] == "ledger-semantic"
    assert derived["as_of"] == "2026-07-31"
    assert "tool_name" not in derived
    assert "arguments" not in derived


def test_formula_comparison_rejects_untrusted_unscoped_observation() -> None:
    scoped = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
        }
    )

    with pytest.raises(
        ValueError,
        match="current-user or historical-profile authority",
    ):
        formula_evidence_scope_payload(
            [
                {
                    "semantic_role": "observation",
                    "source_authority": "current_run_live",
                    "scope_payload": canonical_scope_payload(scoped),
                    "scope_fingerprint": scoped["scope_fingerprint"],
                },
                {
                    "semantic_role": "observation",
                    "source_authority": "parametric_unattributed",
                    "scope_payload": None,
                    "scope_fingerprint": None,
                },
            ],
            relation="comparison",
        )


@pytest.mark.parametrize("relation", ["same_scope", "comparison"])
def test_formula_comparison_composes_trusted_unscoped_authority(relation: str) -> None:
    scoped = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
        }
    )

    derived = formula_evidence_scope_payload(
        [
            {
                "semantic_role": "observation",
                "source_authority": "current_run_live",
                "scope_payload": canonical_scope_payload(scoped),
                "scope_fingerprint": scoped["scope_fingerprint"],
            },
            {
                "semantic_role": "observation",
                "source_authority": "historical_profile",
                "scope_payload": None,
                "scope_fingerprint": None,
            },
        ],
        relation=relation,
    )

    assert derived is not None
    assert derived["scope_kind"] == "formula_comparison"
    assert derived["ledger_id"] == "ledger-1"
    assert derived["unscoped_authorities"] == ["historical_profile"]


def test_formula_comparison_rejects_each_unscoped_input_without_authority() -> None:
    scoped = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
        }
    )

    with pytest.raises(
        ValueError,
        match="current-user or historical-profile authority",
    ):
        formula_evidence_scope_payload(
            [
                {
                    "semantic_role": "observation",
                    "source_authority": "current_run_live",
                    "scope_payload": canonical_scope_payload(scoped),
                    "scope_fingerprint": scoped["scope_fingerprint"],
                },
                {
                    "semantic_role": "observation",
                    "source_authority": "historical_profile",
                },
                {"semantic_role": "observation"},
            ],
            relation="comparison",
        )


def test_scope_neutral_threshold_inherits_observation_scope_only() -> None:
    observation_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-neutral",
            "entity_scope": "ledger:ledger-neutral",
            "range": "2026-07",
        }
    )
    threshold_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-neutral",
            "entity_scope": "ledger:ledger-neutral",
            "goal_id": "goal-savings",
            "definition_revision_id": "revision-1",
        }
    )

    derived = formula_evidence_scope_payload(
        [
            {
                "semantic_role": "observation",
                "scope_payload": observation_scope,
                "scope_fingerprint": observation_scope["scope_fingerprint"],
            },
            {
                "semantic_role": "goal_threshold",
                "scope_payload": threshold_scope,
                "scope_fingerprint": threshold_scope["scope_fingerprint"],
            },
            {"semantic_role": "formula_constant"},
        ],
        relation="same_scope",
    )

    assert derived is not None
    assert derived["ledger_id"] == "ledger-neutral"
    assert derived["range"] == "2026-07"
    assert "goal_id" not in derived


def test_scope_neutral_threshold_still_requires_ledger_affinity() -> None:
    observation_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-a",
            "entity_scope": "ledger:ledger-a",
            "range": "2026-07",
        }
    )
    threshold_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-b",
            "entity_scope": "ledger:ledger-b",
            "goal_id": "goal-savings",
        }
    )

    with pytest.raises(ValueError, match="observation ledger"):
        formula_evidence_scope_payload(
            [
                {
                    "semantic_role": "observation",
                    "scope_payload": observation_scope,
                    "scope_fingerprint": observation_scope["scope_fingerprint"],
                },
                {
                    "semantic_role": "goal_threshold",
                    "scope_payload": threshold_scope,
                    "scope_fingerprint": threshold_scope["scope_fingerprint"],
                },
            ],
            relation="same_scope",
        )


def test_scoped_neutral_threshold_rejects_unscoped_observation() -> None:
    threshold_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-threshold",
            "entity_scope": "ledger:ledger-threshold",
            "goal_id": "goal-savings",
        }
    )

    with pytest.raises(ValueError, match="cannot verify the observation ledger"):
        formula_evidence_scope_payload(
            [
                {"semantic_role": "observation"},
                {
                    "semantic_role": "goal_threshold",
                    "scope_payload": threshold_scope,
                    "scope_fingerprint": threshold_scope["scope_fingerprint"],
                },
            ],
            relation="same_scope",
        )


def test_ordinary_observations_still_reject_partial_scope() -> None:
    scoped = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-partial",
            "entity_scope": "ledger:ledger-partial",
        }
    )

    with pytest.raises(ValueError, match="scoped and unscoped"):
        formula_evidence_scope_payload(
            [
                {
                    "semantic_role": "observation",
                    "scope_payload": scoped,
                    "scope_fingerprint": scoped["scope_fingerprint"],
                },
                {"semantic_role": "observation"},
            ],
            relation="same_scope",
        )
