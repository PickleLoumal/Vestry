"""Reproduce scope design tradeoffs against an immutable pre-change revision.

Run from the repository root with the activated venv. Variants alter the old
module only in memory; production has no experiment switches. Amounts, ledgers,
and account identifiers are synthetic. This tests contract behavior, not the
financial appropriateness of combining particular observations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from vestry.attribution import scope as current

BASELINE_REF = "d971497d223c25ea333a18562262ebd4af3eef1b"


def scoped(payload: dict, role: str = "observation") -> dict:
    return {
        "semantic_role": role,
        "source_authority": "live_system_of_record",
        "scope_payload": payload,
        "scope_fingerprint": current.scope_fingerprint(payload),
    }


def cases() -> list[tuple[str, list[dict], bool, str | None]]:
    goal = scoped(
        {
            "scope_kind": "goal_factor_observation",
            "ledger_id": "ledger-a",
            "metric_key": "liquid_assets",
            "scope": {"type": "ledger"},
            "window": {"kind": "current_position", "months": None},
            "window_start": "2026-09-11",
            "window_end": "2026-09-11",
        }
    )
    income = scoped(
        {
            "ledger_id": "ledger-a",
            "entity_scope": "ledger:ledger-a",
            "tool_name": "quant_get_cashflow",
            "arguments": {"months": 3},
            "start_date": "2026-06-01",
            "end_date": "2026-08-31",
        }
    )
    threshold = scoped(
        {
            "ledger_id": "ledger-a",
            "entity_scope": "ledger:ledger-a",
            "goal_id": "house",
            "definition_revision_id": "revision-a",
        },
        "goal_threshold",
    )
    other = scoped({"ledger_id": "ledger-b", "entity_scope": "ledger:ledger-b"})
    prior = scoped(
        {
            **income["scope_payload"],
            "start_date": "2026-03-01",
            "end_date": "2026-05-31",
        }
    )
    account_a = scoped(
        {
            **income["scope_payload"],
            "arguments": {"account_id": "account-a"},
        }
    )
    account_b = scoped(
        {
            **income["scope_payload"],
            "arguments": {"account_id": "account-b"},
        }
    )
    bad_hash = {**goal, "scope_fingerprint": "0" * 64}
    user = {"semantic_role": "observation", "source_authority": "user_current_turn"}
    unknown = {
        "semantic_role": "observation",
        "source_authority": "parametric_unattributed",
    }
    return [
        ("target_minus_goal_position", [threshold, goal], True, None),
        (
            "typed_unscoped_constant",
            [goal, {"semantic_role": "formula_constant"}],
            True,
            None,
        ),
        (
            "typed_unscoped_fx",
            [income, {"semantic_role": "conversion_factor"}],
            True,
            None,
        ),
        ("income_same_query", [income, income], True, None),
        ("target_source_scope_preserved", [threshold, income], True, "house"),
        ("goal_position_and_income", [goal, income], True, None),
        ("different_windows_without_flag", [income, prior], True, None),
        ("trusted_user_and_goal", [user, goal], True, None),
        ("account_filters_preserved", [account_a, account_b], True, "account-b"),
        ("parameter_only_retains_ledger", [threshold], True, "ledger-a"),
        ("trusted_user_preprocessing", [user, user], True, "user_current_turn"),
        (
            "unscoped_parameter_preprocessing",
            [{"semantic_role": "policy_threshold"}],
            True,
            "policy_threshold",
        ),
        ("reject_cross_ledger", [income, other], False, None),
        ("reject_foreign_goal_target", [threshold, other], False, None),
        ("reject_tampered_scope", [bad_hash, income], False, None),
        ("reject_unknown_unscoped", [unknown, income], False, None),
        ("reject_partial_scope", [{**income, "scope_fingerprint": None}], False, None),
        ("reject_missing_ledger", [scoped({"window": "a"}), income], False, None),
    ]


def baseline_variant(
    source: str,
    *,
    automatic=False,
    entity_gate=True,
    ledger_gate=True,
    fingerprint=True,
    neutral=True,
    scoped_parameter_filter=True,
    authority=True,
):
    if not scoped_parameter_filter:
        source = source.replace(
            "if role in _SCOPE_NEUTRAL_FORMULA_ROLES:",
            "if role in _SCOPE_NEUTRAL_FORMULA_ROLES and scoped_payload is None:",
        )
    if not entity_gate:
        source = source.replace(
            'if len(entity_scopes) != 1 or "" in entity_scopes:', "if False:"
        )
        source = source.replace(
            '"entity_scope": next(iter(entity_scopes)),',
            '"entity_scope": f"ledger:{next(iter(ledger_ids))}",',
        )
        source = source.replace(
            "if not ledger_id or not entity_scope:", "if not ledger_id:"
        )
    if not ledger_gate:
        source = source.replace(
            'if len(ledger_ids) != 1 or "" in ledger_ids:', "if False:"
        )
    if not fingerprint:
        source = source.replace("if fingerprint != expected:", "if False:")
    if not authority:
        source = source.replace(
            "(untrusted_unscoped_input or not unscoped_authorities)", "False"
        )
    namespace: dict[str, Any] = {"__name__": "scope_ablation_baseline"}
    exec(compile(source, "<immutable baseline scope.py>", "exec"), namespace)
    if not neutral:
        namespace["_SCOPE_NEUTRAL_FORMULA_ROLES"] = frozenset()
    fn = namespace["formula_evidence_scope_payload"]
    return lambda inputs: fn(
        inputs, relation="comparison" if automatic else "same_scope"
    )


def run(output: Path) -> None:
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE_REF}:vestry/attribution/scope.py"],
        text=True,
    )
    variants = {
        "baseline": baseline_variant(source),
        "remove_model_flag_only": baseline_variant(source, automatic=True),
        "remove_entity_gate_only": baseline_variant(source, entity_gate=False),
        "remove_both": baseline_variant(source, automatic=True, entity_gate=False),
        "also_remove_ledger_guard": baseline_variant(
            source, automatic=True, entity_gate=False, ledger_gate=False
        ),
        "also_remove_fingerprint_guard": baseline_variant(
            source, automatic=True, entity_gate=False, fingerprint=False
        ),
        "also_remove_parameter_semantics": baseline_variant(
            source, automatic=True, entity_gate=False, neutral=False
        ),
        "also_remove_source_authority": baseline_variant(
            source, automatic=True, entity_gate=False, authority=False
        ),
        "also_remove_scoped_parameter_filter": baseline_variant(
            source, automatic=True, entity_gate=False, scoped_parameter_filter=False
        ),
        "implemented": current.formula_evidence_scope_payload,
    }
    report: dict[str, Any] = {
        "baseline_commit": BASELINE_REF,
        "implemented_scope_sha256": hashlib.sha256(
            Path(current.__file__).read_bytes()
        ).hexdigest(),
        "cases": len(cases()),
        "variants": {},
    }
    for name, fn in variants.items():
        rows = []
        for label, inputs, expected, required_text in cases():
            try:
                result = fn(inputs)
                accepted, error = True, None
                preserved = required_text is None or required_text in json.dumps(result)
            except (ValueError, TypeError) as exc:
                accepted, error, preserved = False, str(exc), True
            rows.append(
                {
                    "case": label,
                    "expected_accept": expected,
                    "accepted": accepted,
                    "passed": accepted == expected and preserved,
                    "error": error,
                    "provenance_preserved": preserved,
                }
            )
        report["variants"][name] = {
            "passed": sum(row["passed"] for row in rows),
            "false_rejections": sum(
                row["expected_accept"] and not row["accepted"] for row in rows
            ),
            "unsafe_acceptances": sum(
                not row["expected_accept"] and row["accepted"] for row in rows
            ),
            "provenance_losses": sum(not row["provenance_preserved"] for row in rows),
            "results": rows,
        }
    # Repeated diamond-shaped formula dependencies share just two source queries.
    # Measure scope size separately from the FormulaRecord dependency graph.
    base_a = {"ledger_id": "ledger-a", "entity_scope": "ledger:ledger-a", "period": "a"}
    base_b = {**base_a, "period": "b"}
    report["composition_growth_bytes"] = {}
    for name, fn in {
        "baseline_with_explicit_comparison": baseline_variant(source, automatic=True),
        "implemented": current.formula_evidence_scope_payload,
    }.items():
        left, right = base_a, base_b
        growth = []
        for _ in range(12):
            left, right = (
                fn([scoped(left), scoped(right), scoped(base_a)]),
                fn([scoped(left), scoped(right), scoped(base_b)]),
            )
            growth.append(len(json.dumps(left, separators=(",", ":"))))
        report["composition_growth_bytes"][name] = growth
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    for name, result in report["variants"].items():
        print(
            f"{name}: {result['passed']}/{report['cases']} pass; "
            f"false rejects={result['false_rejections']}, "
            f"unsafe accepts={result['unsafe_acceptances']}, "
            f"provenance losses={result['provenance_losses']}"
        )
    if report["variants"]["implemented"]["passed"] != report["cases"]:
        raise SystemExit("Implemented scope composition failed its contract matrix")
    growth = report["composition_growth_bytes"]
    print(
        "Scope bytes after 12 rounds: "
        f"baseline={growth['baseline_with_explicit_comparison'][-1]}, "
        f"implemented={growth['implemented'][-1]}"
    )
    if len(set(growth["implemented"])) != 1:
        raise SystemExit("Repeated composition duplicated source scope payloads")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/formula-scope-ablation/results.json"),
    )
    run(parser.parse_args().output)
