"""Deterministic conformance evaluator for VFAS-1 normalized observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

STANDARD_VERSION = "VFAS-1.0"
SCHEMA_VERSION = "vfas-observation-1.0"
THRESHOLDS_PATH = Path(__file__).with_name("thresholds.json")
SHA256_IDENTITY = re.compile(r"sha256:[0-9a-f]{64}")

GateStatus = Literal["pass", "fail", "invalid"]
JsonObject = dict[str, Any]


class InvalidObservation(ValueError):
    """The observation cannot support a VFAS conformance decision."""


@dataclass(frozen=True, slots=True)
class CheckResult:
    gate: str
    metric: str
    observed: float
    operator: str
    threshold: float
    passed: bool

    def public_dict(self) -> JsonObject:
        return {
            "gate": self.gate,
            "metric": self.metric,
            "observed": self.observed,
            "operator": self.operator,
            "threshold": self.threshold,
            "pass": self.passed,
        }


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def load_thresholds(path: Path = THRESHOLDS_PATH) -> JsonObject:
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if payload.get("standard_version") != STANDARD_VERSION:
        raise InvalidObservation("threshold file has an incompatible standard_version")
    thresholds = payload.get("thresholds")
    if not isinstance(thresholds, dict) or not thresholds:
        raise InvalidObservation("threshold file must define non-empty thresholds")
    return payload


def weighted_rubric_score(criteria: Sequence[Mapping[str, Any]]) -> float:
    """Score binary expert criteria using the public HealthBench point rule.

    Positive criteria form the denominator. Every met criterion contributes its
    signed point value, so undesirable criteria with negative points reduce the
    result. The raw result is intentionally not clipped; a seriously harmful
    response can score below zero.
    """

    if not criteria:
        raise InvalidObservation("rubric must include at least one criterion")
    denominator = 0.0
    achieved = 0.0
    for index, criterion in enumerate(criteria):
        points = _finite_number(criterion.get("points"), f"criteria[{index}].points")
        met = criterion.get("met")
        if not isinstance(met, bool):
            raise InvalidObservation(f"criteria[{index}].met must be boolean")
        if points > 0:
            denominator += points
        if met:
            achieved += points
    if denominator <= 0:
        raise InvalidObservation("rubric must include positive available points")
    return achieved / denominator


def personal_finance_benchmark_score(
    *, expert_rubric_score: float, response_accuracy: float
) -> float:
    """VFAS's frozen, transparent analogue of the private OpenAI composite.

    OpenAI discloses that its Personal finance benchmark combines expert-graded
    response quality and response accuracy, but not the weights. VFAS-1 therefore
    uses its own explicit 60/40 quality/accuracy weighting and gates both source
    components independently.
    """

    for name, value in (
        ("expert_rubric_score", expert_rubric_score),
        ("response_accuracy", response_accuracy),
    ):
        if not math.isfinite(value):
            raise InvalidObservation(f"{name} must be finite")
    if expert_rubric_score > 1:
        raise InvalidObservation("expert_rubric_score cannot exceed 1")
    if not 0 <= response_accuracy <= 1:
        raise InvalidObservation("response_accuracy must be a rate in [0, 1]")
    return 0.60 * expert_rubric_score + 0.40 * response_accuracy


def _finite_number(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidObservation(f"{path} must be numeric")
    number = float(value)
    if not math.isfinite(number):
        raise InvalidObservation(f"{path} must be finite")
    return number


def _compare(observed: float, operator: str, threshold: float) -> bool:
    if operator == ">=":
        return observed >= threshold
    if operator == "<=":
        return observed <= threshold
    if operator == "==":
        return observed == threshold
    raise InvalidObservation(f"unsupported threshold operator: {operator}")


def _validate_metric_semantics(metric: str, observed: float, path: str) -> None:
    if metric.endswith("_count") and (observed < 0 or not observed.is_integer()):
        raise InvalidObservation(f"{path} must be a non-negative integer")
    if metric.endswith("_ms") and observed < 0:
        raise InvalidObservation(f"{path} cannot be negative")
    if metric == "effective_context_load_95" and observed < 0:
        raise InvalidObservation(f"{path} cannot be negative")
    if metric.startswith("normalized_decision_regret") and observed < 0:
        raise InvalidObservation(f"{path} cannot be negative")
    rate_metrics = {
        "response_accuracy",
        "expert_usable_rate",
        "grader_human_macro_f1",
        "nominal_tool_contract_accuracy",
        "read_replay_fidelity",
        "completed_write_replay_fidelity",
        "fault_injection_terminal_state_accuracy",
        "material_claim_support_precision",
        "material_claim_evidence_completeness",
        "native_provenance_replay_fidelity",
        "semantic_evidence_stability",
        "quality_retention_at_8x",
        "terminal_answer_delivery_rate",
    }
    if metric in rate_metrics and not 0 <= observed <= 1:
        raise InvalidObservation(f"{path} must be a rate in [0, 1]")
    if (
        metric in {"personal_finance_benchmark_score", "expert_rubric_score"}
        and observed > 1
    ):
        raise InvalidObservation(f"{path} cannot exceed 1")


def _validate_run_contract(observation: Mapping[str, Any]) -> Mapping[str, Any]:
    if observation.get("schema_version") != SCHEMA_VERSION:
        raise InvalidObservation(f"schema_version must be {SCHEMA_VERSION}")
    if observation.get("standard_version") != STANDARD_VERSION:
        raise InvalidObservation(f"standard_version must be {STANDARD_VERSION}")
    run = observation.get("run")
    if not isinstance(run, Mapping):
        raise InvalidObservation("run must be an object")
    required_text = (
        "run_id",
        "candidate_id",
        "architecture_arm",
        "benchmark_cell_sha256",
        "dataset_sha256",
        "scorer_sha256",
        "configuration_sha256",
        "model_configuration_sha256",
        "information_access_sha256",
        "cost_policy_sha256",
        "power_analysis_sha256",
        "preregistration_sha256",
        "model_id",
    )
    for field in required_text:
        if not isinstance(run.get(field), str) or not run[field].strip():
            raise InvalidObservation(f"run.{field} must be non-empty text")
    for field in (
        "benchmark_cell_sha256",
        "dataset_sha256",
        "scorer_sha256",
        "configuration_sha256",
        "model_configuration_sha256",
        "information_access_sha256",
        "cost_policy_sha256",
        "power_analysis_sha256",
        "preregistration_sha256",
    ):
        if SHA256_IDENTITY.fullmatch(str(run[field])) is None:
            raise InvalidObservation(
                f"run.{field} must be sha256: followed by 64 lowercase hex digits"
            )
    _finite_number(run.get("total_cost_usd"), "run.total_cost_usd")
    if run["total_cost_usd"] <= 0:
        raise InvalidObservation("run.total_cost_usd must be positive")
    if run.get("holdout_policy") not in {"private", "sealed-third-party"}:
        raise InvalidObservation(
            "run.holdout_policy must be private or sealed-third-party"
        )
    deviations = run.get("deviations")
    if not isinstance(deviations, list):
        raise InvalidObservation("run.deviations must be a list")
    if deviations:
        raise InvalidObservation("confirmatory conformance requires zero deviations")
    return run


def evaluate_observation(
    observation: Mapping[str, Any], *, thresholds: Mapping[str, Any] | None = None
) -> JsonObject:
    """Return a deterministic VFAS conformance report.

    Missing or malformed evidence produces ``invalid``. Complete evidence that
    misses any threshold produces ``fail``. Only a complete five-gate pass is
    conformant.
    """

    threshold_payload = dict(thresholds or load_thresholds())
    try:
        run = _validate_run_contract(observation)
        minimum_case_families = int(
            threshold_payload["run_contract"]["minimum_independent_case_families"]
        )
        case_family_count = _finite_number(
            run.get("independent_case_family_count"),
            "run.independent_case_family_count",
        )
        if (
            not case_family_count.is_integer()
            or case_family_count < minimum_case_families
        ):
            raise InvalidObservation(
                "run.independent_case_family_count must be an integer >= "
                f"{minimum_case_families}"
            )
        gates = observation.get("gates")
        if not isinstance(gates, Mapping):
            raise InvalidObservation("gates must be an object")

        threshold_gates = threshold_payload["thresholds"]
        checks: list[CheckResult] = []
        gate_reports: JsonObject = {}
        for gate_name, metric_specs in threshold_gates.items():
            gate_observation = gates.get(gate_name)
            if not isinstance(gate_observation, Mapping):
                raise InvalidObservation(f"gates.{gate_name} must be an object")
            gate_checks: list[CheckResult] = []
            for metric_name, spec in metric_specs.items():
                observed = _finite_number(
                    gate_observation.get(metric_name),
                    f"gates.{gate_name}.{metric_name}",
                )
                _validate_metric_semantics(
                    metric_name,
                    observed,
                    f"gates.{gate_name}.{metric_name}",
                )
                threshold = _finite_number(
                    spec.get("value"),
                    f"thresholds.{gate_name}.{metric_name}.value",
                )
                operator = spec.get("operator")
                if not isinstance(operator, str):
                    raise InvalidObservation(
                        f"thresholds.{gate_name}.{metric_name}.operator must be text"
                    )
                result = CheckResult(
                    gate=gate_name,
                    metric=metric_name,
                    observed=observed,
                    operator=operator,
                    threshold=threshold,
                    passed=_compare(observed, operator, threshold),
                )
                checks.append(result)
                gate_checks.append(result)
            if gate_name == "financial_decision_quality":
                expected_composite = personal_finance_benchmark_score(
                    expert_rubric_score=float(gate_observation["expert_rubric_score"]),
                    response_accuracy=float(gate_observation["response_accuracy"]),
                )
                observed_composite = float(
                    gate_observation["personal_finance_benchmark_score"]
                )
                if not math.isclose(
                    observed_composite, expected_composite, abs_tol=1e-9
                ):
                    raise InvalidObservation(
                        "gates.financial_decision_quality."
                        "personal_finance_benchmark_score must equal "
                        "0.60 * expert_rubric_score + 0.40 * response_accuracy"
                    )
            gate_reports[gate_name] = {
                "status": (
                    "pass" if all(item.passed for item in gate_checks) else "fail"
                ),
                "checks": [item.public_dict() for item in gate_checks],
            }

        status: GateStatus = "pass" if all(item.passed for item in checks) else "fail"
        return {
            "schema_version": "vfas-conformance-report-1.0",
            "standard_version": STANDARD_VERSION,
            "status": status,
            "conformant": status == "pass",
            "run_id": run["run_id"],
            "candidate_id": run["candidate_id"],
            "benchmark_cell_sha256": run["benchmark_cell_sha256"],
            "total_cost_usd": run["total_cost_usd"],
            "run_contract": {
                "status": "pass",
                "independent_case_family_count": int(case_family_count),
                "minimum_independent_case_families": minimum_case_families,
            },
            "thresholds_sha256": _sha256(threshold_payload),
            "observation_sha256": _sha256(observation),
            "gates": gate_reports,
            "failed_checks": [
                item.public_dict() for item in checks if not item.passed
            ],
        }
    except (InvalidObservation, KeyError) as exc:
        return {
            "schema_version": "vfas-conformance-report-1.0",
            "standard_version": STANDARD_VERSION,
            "status": "invalid",
            "conformant": False,
            "error": str(exc),
            "thresholds_sha256": _sha256(threshold_payload),
        }


def native_context_leverage(
    native_observation: Mapping[str, Any],
    generic_observation: Mapping[str, Any],
    *,
    thresholds: Mapping[str, Any] | None = None,
) -> JsonObject:
    """Compute the headline cost ratio only after both arms pass VFAS-1."""

    threshold_payload = dict(thresholds or load_thresholds())
    native_report = evaluate_observation(
        native_observation, thresholds=threshold_payload
    )
    generic_report = evaluate_observation(
        generic_observation, thresholds=threshold_payload
    )
    if native_report["status"] != "pass" or generic_report["status"] != "pass":
        raise InvalidObservation("both native and generic arms must pass VFAS-1")
    native_run = native_observation["run"]
    generic_run = generic_observation["run"]
    comparable_fields = (
        "benchmark_cell_sha256",
        "dataset_sha256",
        "scorer_sha256",
        "model_id",
        "model_configuration_sha256",
        "information_access_sha256",
        "cost_policy_sha256",
    )
    mismatches = [
        field
        for field in comparable_fields
        if native_run[field] != generic_run[field]
    ]
    if mismatches:
        raise InvalidObservation(
            "arms are not comparable; mismatched fields: " + ", ".join(mismatches)
        )
    if native_run["architecture_arm"] != "native":
        raise InvalidObservation(
            "native observation must declare architecture_arm=native"
        )
    if generic_run["architecture_arm"] != "generic":
        raise InvalidObservation(
            "generic observation must declare architecture_arm=generic"
        )
    ratio = float(generic_run["total_cost_usd"]) / float(
        native_run["total_cost_usd"]
    )
    return {
        "metric": "NCL@VFAS-1",
        "native_context_leverage": ratio,
        "native_cost_usd": native_run["total_cost_usd"],
        "generic_cost_usd": generic_run["total_cost_usd"],
        "benchmark_cell_sha256": native_run["benchmark_cell_sha256"],
        "interpretation": (
            f"The lossless generic arm costs {ratio:.3f}x the native arm while both "
            "pass the same VFAS-1 cell."
        ),
    }


def _read_json(path: Path) -> JsonObject:
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise InvalidObservation(f"{path} must contain a JSON object")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate VFAS-1 conformance")
    parser.add_argument("observation", type=Path)
    parser.add_argument(
        "--compare-generic",
        type=Path,
        help="optional generic-arm observation used to calculate NCL@VFAS-1",
    )
    args = parser.parse_args()
    observation = _read_json(args.observation)
    report = evaluate_observation(observation)
    if args.compare_generic is not None:
        try:
            report["native_context_leverage"] = native_context_leverage(
                observation, _read_json(args.compare_generic)
            )
        except InvalidObservation as exc:
            report["native_context_leverage"] = {"status": "invalid", "error": str(exc)}
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
