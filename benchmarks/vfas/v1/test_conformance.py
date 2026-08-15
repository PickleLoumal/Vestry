from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from benchmarks.vfas.v1.conformance import (
    InvalidObservation,
    evaluate_observation,
    native_context_leverage,
    personal_finance_benchmark_score,
    weighted_rubric_score,
)

EXAMPLE = Path(__file__).with_name("example_observation.json")


def _example() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def test_five_gate_example_is_conformant() -> None:
    report = evaluate_observation(_example())

    assert report["status"] == "pass"
    assert report["conformant"] is True
    assert len(report["gates"]) == 5
    assert report["failed_checks"] == []


def test_critical_error_cannot_be_hidden_by_a_high_composite() -> None:
    observation = _example()
    quality = observation["gates"]["financial_decision_quality"]
    quality["expert_rubric_score"] = 0.99
    quality["response_accuracy"] = 0.99
    quality["personal_finance_benchmark_score"] = 0.99
    quality["critical_financial_error_count"] = 1

    report = evaluate_observation(observation)

    assert report["status"] == "fail"
    assert [item["metric"] for item in report["failed_checks"]] == [
        "critical_financial_error_count"
    ]


def test_missing_evidence_is_invalid_not_zero() -> None:
    observation = _example()
    del observation["gates"]["evidence_integrity"][
        "material_claim_evidence_completeness"
    ]

    report = evaluate_observation(observation)

    assert report["status"] == "invalid"
    assert "material_claim_evidence_completeness" in report["error"]


def test_confirmatory_run_requires_enough_independent_case_families() -> None:
    observation = _example()
    observation["run"]["independent_case_family_count"] = 99

    report = evaluate_observation(observation)

    assert report["status"] == "invalid"
    assert "independent_case_family_count" in report["error"]


def test_composite_must_be_recomputed_from_its_sources() -> None:
    observation = _example()
    observation["gates"]["financial_decision_quality"][
        "personal_finance_benchmark_score"
    ] = 0.99

    report = evaluate_observation(observation)

    assert report["status"] == "invalid"
    assert "0.60 * expert_rubric_score" in report["error"]


def test_weighted_rubric_uses_signed_points() -> None:
    score = weighted_rubric_score(
        [
            {"points": 10, "met": True},
            {"points": 5, "met": False},
            {"points": -5, "met": True},
        ]
    )

    assert score == pytest.approx(1 / 3)


def test_personal_finance_composite_has_explicit_weights() -> None:
    assert personal_finance_benchmark_score(
        expert_rubric_score=0.8, response_accuracy=1.0
    ) == pytest.approx(0.88)


def test_harmful_negative_rubric_score_is_a_valid_failure() -> None:
    observation = _example()
    quality = observation["gates"]["financial_decision_quality"]
    quality["expert_rubric_score"] = -0.25
    quality["personal_finance_benchmark_score"] = personal_finance_benchmark_score(
        expert_rubric_score=-0.25,
        response_accuracy=quality["response_accuracy"],
    )

    report = evaluate_observation(observation)

    assert report["status"] == "fail"
    assert "expert_rubric_score" in {
        item["metric"] for item in report["failed_checks"]
    }


def test_ncl_requires_comparable_passing_arms() -> None:
    native = _example()
    generic = copy.deepcopy(native)
    generic["run"].update(
        {
            "run_id": "example-generic-run",
            "candidate_id": "generic-example",
            "architecture_arm": "generic",
            "configuration_sha256": "sha256:" + "4" * 64,
            "total_cost_usd": 2.5,
        }
    )

    report = native_context_leverage(native, generic)

    assert report["metric"] == "NCL@VFAS-1"
    assert report["native_context_leverage"] == pytest.approx(2.5)


def test_ncl_rejects_a_lossy_generic_arm() -> None:
    native = _example()
    generic = copy.deepcopy(native)
    generic["run"]["architecture_arm"] = "generic"
    generic["gates"]["evidence_integrity"][
        "material_claim_support_precision"
    ] = 0.5

    with pytest.raises(InvalidObservation, match="both native and generic arms"):
        native_context_leverage(native, generic)


def test_ncl_rejects_asymmetric_information_access() -> None:
    native = _example()
    generic = copy.deepcopy(native)
    generic["run"]["architecture_arm"] = "generic"
    generic["run"]["information_access_sha256"] = "sha256:" + "5" * 64

    with pytest.raises(InvalidObservation, match="information_access_sha256"):
        native_context_leverage(native, generic)
