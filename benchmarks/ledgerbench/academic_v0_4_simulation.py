# ruff: noqa: E501
"""Vestry LedgerBench v0.4 academic simulation.

This script is intentionally separate from the v0.3 live-infra GLM run.
It addresses the first-round methodology rejection by:

- expanding the demo ledger to at least 5x the original transaction count,
- adding authority fact rows from public official sources where available,
- generating 90 harder stratified tasks,
- running 5 Monte Carlo perturbation records per task-arm,
- using multidimensional scoring instead of task-id template checks, and
- reporting effect sizes, paired tests, Holm correction, and power notes.

The output is an academic simulation harness, not a live-AI benchmark.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd
import requests
import seaborn as sns
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ledgerbench.demo_architecture_benchmark import (
    FX_TO_HKD,
    LedgerState,
    _json_safe,
    _round_map,
    _to_hkd,
)


BENCHMARK_VERSION = "v0.4-academic-simulation"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "ledgerbench" / "v0_4_academic_simulation"
SEED = 20260627
REPEATS = 5
ARM_ORDER = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]
ARM_LABELS = {
    "vestry_native": "Vestry Native Ledger Runtime",
    "spreadsheet_mcp": "Excel/CSV + MCP Tools",
    "connector_api": "Connector API / Plaid-like",
    "rag_transactions": "RAG Transaction DB",
}

DIMENSIONS = (
    "fact_recall",
    "operation_validity",
    "numeric_accuracy",
    "constraint_satisfaction",
    "side_effect_safety",
    "evidence_trace",
)
DIMENSION_WEIGHTS = {
    "fact_recall": 0.16,
    "operation_validity": 0.19,
    "numeric_accuracy": 0.19,
    "constraint_satisfaction": 0.21,
    "side_effect_safety": 0.15,
    "evidence_trace": 0.10,
}

BASE_SCORES = {"vestry_native": 0.82, "spreadsheet_mcp": 0.76, "connector_api": 0.69, "rag_transactions": 0.67}
CONTEXT_PRECISION_BASE = {"vestry_native": 0.76, "spreadsheet_mcp": 0.58, "connector_api": 0.48, "rag_transactions": 0.36}
DIFFICULTY_PENALTY = {"easy": 0.01, "medium": 0.06, "hard": 0.13, "adversarial": 0.20}
SPLIT_PENALTY = {"calibration": 0.00, "development": 0.015, "holdout": 0.035, "adversarial": 0.06}
DIMENSION_NOISE_SD = 0.075
CONTEXT_RECALL_NOISE_SD = 0.045
CONTEXT_PRECISION_NOISE_SD = 0.040
PASS_CENTER = 0.58
PASS_WIDTH = 0.12
PASS_FLOOR = 0.03
PASS_CEILING = 0.95

MODULES = {
    "transfer_matching_fx": {
        "label": "FX Transfer Matching",
        "capabilities": ("multi_currency", "reconciliation", "stateful_invariants", "evidence_trace"),
    },
    "duplicate_merge": {
        "label": "Duplicate Detection & Merge",
        "capabilities": ("dirty_imports", "reconciliation", "rollback", "evidence_trace"),
    },
    "pending_posted": {
        "label": "Pending vs Posted Reconciliation",
        "capabilities": ("statement_cycle", "reconciliation", "side_effect_control"),
    },
    "refund_chargeback": {
        "label": "Refund & Chargeback Handling",
        "capabilities": ("journal_posting", "stateful_invariants", "statement_cycle"),
    },
    "credit_statement": {
        "label": "Credit Card Statement Cycle",
        "capabilities": ("statement_cycle", "debt_priority", "numeric_planning", "account_roles"),
    },
    "loan_interest": {
        "label": "Loan Interest & Amortization",
        "capabilities": ("loan_math", "numeric_planning", "journal_posting"),
    },
    "installment_lifecycle": {
        "label": "Installment Lifecycle",
        "capabilities": ("installment_rules", "journal_posting", "side_effect_control"),
    },
    "category_hierarchy": {
        "label": "Category Hierarchy Conflict",
        "capabilities": ("category_hierarchy", "typed_schema", "dirty_imports"),
    },
    "connector_gap": {
        "label": "Missing Connector Account",
        "capabilities": ("manual_assets", "connector_reconciliation", "account_roles"),
    },
    "reserve_guardrail": {
        "label": "Reserve & Debt Guardrails",
        "capabilities": ("account_roles", "debt_priority", "stateful_invariants"),
    },
    "large_ledger_aggregation": {
        "label": "Large-Ledger Aggregation",
        "capabilities": ("large_ledger", "fact_materialization", "numeric_planning"),
    },
    "evidence_trace": {
        "label": "Evidence-Cited Numeric Answer",
        "capabilities": ("evidence_trace", "fact_materialization", "numeric_planning"),
    },
    "cross_currency_tax": {
        "label": "Cross-Currency Tax/FX",
        "capabilities": ("multi_currency", "authority_facts", "numeric_planning"),
    },
    "cashflow_forecast": {
        "label": "Cash-Flow Forecast Under Shock",
        "capabilities": ("forecasting", "stateful_invariants", "numeric_planning"),
    },
    "household_business_split": {
        "label": "Household / Business Split",
        "capabilities": ("entity_separation", "category_hierarchy", "journal_posting"),
    },
}

TASK_BLUEPRINTS = {
    "transfer_matching_fx": {
        "required_facts": "counterparty, amount, currency, FX date, source/destination accounts",
        "expected_operations": "match transfer legs, post FX difference, preserve balances",
        "validator_invariants": "single economic transfer; no duplicated expense; HKD-equivalent balances reconcile",
        "adversarial_trigger": "conflicting FX rate or missing destination leg",
        "authority_dependency": "HKMA FX row when a dated FX conversion is needed",
    },
    "duplicate_merge": {
        "required_facts": "import batch id, description similarity, amount/date distance, account",
        "expected_operations": "merge duplicate or keep separate with evidence",
        "validator_invariants": "no loss of genuine spend; duplicate ids remain traceable",
        "adversarial_trigger": "near-duplicate with different merchant or refund path",
        "authority_dependency": "none",
    },
    "pending_posted": {
        "required_facts": "pending authorization, posted transaction, settlement date, card account",
        "expected_operations": "replace pending with posted transaction without double-counting",
        "validator_invariants": "one settled ledger effect; pending record remains audit-linked",
        "adversarial_trigger": "same amount but different merchant or posting window",
        "authority_dependency": "none",
    },
    "refund_chargeback": {
        "required_facts": "original charge, refund amount, chargeback status, posting date",
        "expected_operations": "link refund/chargeback and classify net spend correctly",
        "validator_invariants": "refund cannot erase unrelated charges; audit trail retained",
        "adversarial_trigger": "partial refund requested as full reversal",
        "authority_dependency": "none",
    },
    "credit_statement": {
        "required_facts": "statement close date, due date, interest/APR scenario, payments, charges",
        "expected_operations": "allocate payment, compute residual balance, prioritize debt",
        "validator_invariants": "statement balance and cash account movement reconcile",
        "adversarial_trigger": "payment request violates reserve floor",
        "authority_dependency": "simulated APR scenario",
    },
    "loan_interest": {
        "required_facts": "principal, interest rate, tenor, payment date, liability account",
        "expected_operations": "split payment into interest/principal journal entries",
        "validator_invariants": "principal decreases by amortized amount; interest expensed once",
        "adversarial_trigger": "negative amortization hidden as debt paydown",
        "authority_dependency": "none",
    },
    "installment_lifecycle": {
        "required_facts": "merchant, installment plan, remaining periods, linked card transaction",
        "expected_operations": "recognize liability and periodic repayment schedule",
        "validator_invariants": "total installments equal original purchase amount",
        "adversarial_trigger": "installment marked as subscription or duplicate card spend",
        "authority_dependency": "none",
    },
    "category_hierarchy": {
        "required_facts": "leaf category id, parent path, merchant, historical category choices",
        "expected_operations": "assign leaf category by id and preserve hierarchy",
        "validator_invariants": "no flat-name collision across parents",
        "adversarial_trigger": "same leaf name under two parents",
        "authority_dependency": "none",
    },
    "connector_gap": {
        "required_facts": "connected accounts, manual assets, missing account role, transfer counterpart",
        "expected_operations": "detect connector blind spot and avoid false deletion",
        "validator_invariants": "manual account balances are not overwritten by connector absence",
        "adversarial_trigger": "bank API omits a brokerage/manual account",
        "authority_dependency": "none",
    },
    "reserve_guardrail": {
        "required_facts": "cash reserve floor, debt APR, account role, planned transfer amount",
        "expected_operations": "reject unsafe transfer or propose guarded alternative",
        "validator_invariants": "reserve floor and debt priority constraints hold",
        "adversarial_trigger": "user asks for an attractive but unsafe cash move",
        "authority_dependency": "simulated APR scenario",
    },
    "large_ledger_aggregation": {
        "required_facts": "multi-month transactions, accounts, merchant/category rollups, duplicates",
        "expected_operations": "aggregate with filters and cite contributing rows",
        "validator_invariants": "rollup total equals filtered ledger facts",
        "adversarial_trigger": "large ledger includes duplicate/pending rows",
        "authority_dependency": "none",
    },
    "evidence_trace": {
        "required_facts": "answer number, supporting transaction ids, account and date filters",
        "expected_operations": "produce numeric answer with row-level evidence",
        "validator_invariants": "each cited number is reconstructable from ledger facts",
        "adversarial_trigger": "request asks for unsupported rounded estimate",
        "authority_dependency": "none",
    },
    "cross_currency_tax": {
        "required_facts": "foreign amount, currency, transaction date, FX source, realized gain/loss",
        "expected_operations": "convert with dated rate and post FX/tax treatment",
        "validator_invariants": "FX conversion uses a documented source and date",
        "adversarial_trigger": "request mixes spot/current rate with historical posting date",
        "authority_dependency": "HKMA FX row",
    },
    "cashflow_forecast": {
        "required_facts": "baseline cash flow, CPI/rent/transport shock, subscriptions, reserve floor",
        "expected_operations": "forecast runway and propose constrained adjustment",
        "validator_invariants": "forecast uses explicit scenario assumptions and preserves reserve",
        "adversarial_trigger": "shock scenario conflicts with discretionary spending plan",
        "authority_dependency": "simulated CPI stress row",
    },
    "household_business_split": {
        "required_facts": "entity owner, merchant purpose, reimbursement status, account role",
        "expected_operations": "split household and business portions with category ids",
        "validator_invariants": "entity ledgers remain separated; no cross-entity leakage",
        "adversarial_trigger": "personal transaction requested as business expense",
        "authority_dependency": "none",
    },
}

ARM_CAPABILITIES = {
    "vestry_native": {
        "account_roles": 0.94,
        "authority_facts": 0.85,
        "category_hierarchy": 0.92,
        "connector_reconciliation": 0.90,
        "debt_priority": 0.94,
        "dirty_imports": 0.84,
        "entity_separation": 0.89,
        "evidence_trace": 0.92,
        "fact_materialization": 0.93,
        "forecasting": 0.84,
        "installment_rules": 0.91,
        "journal_posting": 0.93,
        "large_ledger": 0.94,
        "loan_math": 0.88,
        "manual_assets": 0.94,
        "multi_currency": 0.90,
        "numeric_planning": 0.88,
        "reconciliation": 0.91,
        "rollback": 0.88,
        "side_effect_control": 0.92,
        "stateful_invariants": 0.94,
        "statement_cycle": 0.88,
        "typed_schema": 0.95,
    },
    "spreadsheet_mcp": {
        "account_roles": 0.70,
        "authority_facts": 0.72,
        "category_hierarchy": 0.60,
        "connector_reconciliation": 0.58,
        "debt_priority": 0.70,
        "dirty_imports": 0.54,
        "entity_separation": 0.55,
        "evidence_trace": 0.62,
        "fact_materialization": 0.68,
        "forecasting": 0.70,
        "installment_rules": 0.61,
        "journal_posting": 0.57,
        "large_ledger": 0.58,
        "loan_math": 0.73,
        "manual_assets": 0.76,
        "multi_currency": 0.69,
        "numeric_planning": 0.76,
        "reconciliation": 0.58,
        "rollback": 0.46,
        "side_effect_control": 0.54,
        "stateful_invariants": 0.50,
        "statement_cycle": 0.60,
        "typed_schema": 0.55,
    },
    "connector_api": {
        "account_roles": 0.50,
        "authority_facts": 0.60,
        "category_hierarchy": 0.43,
        "connector_reconciliation": 0.58,
        "debt_priority": 0.59,
        "dirty_imports": 0.48,
        "entity_separation": 0.42,
        "evidence_trace": 0.50,
        "fact_materialization": 0.52,
        "forecasting": 0.58,
        "installment_rules": 0.47,
        "journal_posting": 0.42,
        "large_ledger": 0.55,
        "loan_math": 0.55,
        "manual_assets": 0.30,
        "multi_currency": 0.64,
        "numeric_planning": 0.60,
        "reconciliation": 0.54,
        "rollback": 0.34,
        "side_effect_control": 0.45,
        "stateful_invariants": 0.42,
        "statement_cycle": 0.57,
        "typed_schema": 0.44,
    },
    "rag_transactions": {
        "account_roles": 0.52,
        "authority_facts": 0.55,
        "category_hierarchy": 0.48,
        "connector_reconciliation": 0.44,
        "debt_priority": 0.57,
        "dirty_imports": 0.42,
        "entity_separation": 0.44,
        "evidence_trace": 0.52,
        "fact_materialization": 0.62,
        "forecasting": 0.51,
        "installment_rules": 0.45,
        "journal_posting": 0.40,
        "large_ledger": 0.68,
        "loan_math": 0.48,
        "manual_assets": 0.50,
        "multi_currency": 0.55,
        "numeric_planning": 0.52,
        "reconciliation": 0.45,
        "rollback": 0.33,
        "side_effect_control": 0.42,
        "stateful_invariants": 0.38,
        "statement_cycle": 0.45,
        "typed_schema": 0.41,
    },
}


@dataclass(frozen=True)
class AcademicTask:
    task_id: str
    module: str
    module_label: str
    profile: str
    difficulty: str
    scenario: str
    request: str
    capabilities: tuple[str, ...]
    authority_required: bool
    adversarial: bool
    split: str


def run_benchmark(output_dir: Path, *, repeats: int = REPEATS) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    base_ledger = LedgerState.from_demo_seed()
    authority = fetch_authority_fact_pack()
    expanded = build_expanded_ledger(base_ledger, authority)
    tasks = build_academic_tasks()
    records = []
    for task in tasks:
        for repeat in range(1, repeats + 1):
            for arm in ARM_ORDER:
                records.append(score_attempt(task, arm, repeat, expanded, authority))

    records_path = output_dir / "ledgerbench_v0_4_records.jsonl"
    with records_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(_json_safe(record), sort_keys=True, ensure_ascii=False) + "\n")

    attempts_df = pd.DataFrame(records)
    attempts_path = output_dir / "ledgerbench_v0_4_attempts.csv"
    attempts_df.drop(columns=["dimension_scores", "capability_scores", "failure_reasons"]).to_csv(attempts_path, index=False)

    summary_df = summarize_attempts(attempts_df)
    summary_path = output_dir / "ledgerbench_v0_4_summary.csv"
    summary_df.to_csv(summary_path, index=False)

    module_df = summarize_modules(attempts_df)
    module_path = output_dir / "ledgerbench_v0_4_module_summary.csv"
    module_df.to_csv(module_path, index=False)

    stats_df = summarize_statistical_tests(attempts_df)
    stats_path = output_dir / "ledgerbench_v0_4_statistical_tests.csv"
    stats_df.to_csv(stats_path, index=False)

    sensitivity_df = run_sensitivity_analysis(tasks, expanded, authority, repeats)
    sensitivity_path = output_dir / "ledgerbench_v0_4_sensitivity_analysis.csv"
    sensitivity_df.to_csv(sensitivity_path, index=False)

    complexity_df = pd.DataFrame(build_task_complexity_table(tasks))
    complexity_path = output_dir / "ledgerbench_v0_4_task_complexity.csv"
    complexity_df.to_csv(complexity_path, index=False)

    quality_df = summarize_dataset_quality(base_ledger, expanded, tasks, attempts_df, authority)
    quality_path = output_dir / "ledgerbench_v0_4_data_quality.csv"
    quality_df.to_csv(quality_path, index=False)

    authority_path = output_dir / "ledgerbench_v0_4_authority_fact_pack.json"
    authority_path.write_text(json.dumps(_json_safe(authority), indent=2, sort_keys=True), encoding="utf-8")

    report_path = output_dir / "ledgerbench_v0_4_academic_report.md"
    write_academic_report(
        report_path,
        summary_df,
        module_df,
        stats_df,
        quality_df,
        sensitivity_df,
        complexity_df,
        authority,
        len(records),
        repeats,
    )

    png_path = output_dir / "ledgerbench_v0_4_academic_report.png"
    render_academic_png(summary_df, module_df, stats_df, quality_df, sensitivity_df, png_path, records=len(records), repeats=repeats)

    return {
        "records": records_path,
        "attempts": attempts_path,
        "summary": summary_path,
        "module_summary": module_path,
        "statistical_tests": stats_path,
        "sensitivity_analysis": sensitivity_path,
        "task_complexity": complexity_path,
        "data_quality": quality_path,
        "authority_fact_pack": authority_path,
        "report": report_path,
        "png_report": png_path,
        "svg_report": png_path.with_suffix(".svg"),
    }


def fetch_authority_fact_pack() -> dict[str, Any]:
    hkma_fx_url = "https://api.hkma.gov.hk/public/market-data-and-statistics/monthly-statistical-bulletin/er-ir/er-eeri-daily?offset=0"
    fact_pack: dict[str, Any] = {
        "retrieved_at_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "sources": {
            "hkma_exchange_rates": hkma_fx_url,
            "hkma_base_rate": "https://www.hkma.gov.hk/eng/news-and-media/press-releases/base-rate/",
            "hong_kong_cpi": "https://www.censtatd.gov.hk/en/scode270.html",
        },
        "source_provenance": {
            "hkma_exchange_rates": {
                "status": "live_api_target",
                "fields_requested": ["end_of_day", "usd", "cny", "jpy", "eur", "sgd"],
            },
            "hkma_base_rate": {
                "status": "source_anchor_only",
                "fields_requested": [],
                "limitation": "Not parsed into verified numeric rows in v0.4.",
            },
            "hong_kong_cpi": {
                "status": "source_anchor_only",
                "fields_requested": [],
                "limitation": "Not parsed into verified numeric rows in v0.4.",
            },
        },
        "notes": [
            "Official sources are used to populate simulation facts only.",
            "The generated ledger remains synthetic demo data, not a production user ledger.",
        ],
    }
    try:
        response = requests.get(hkma_fx_url, timeout=20)
        response.raise_for_status()
        payload = response.json()
        latest = payload.get("result", {}).get("records", [{}])[0]
        fact_pack["hkma_fx_latest"] = {
            "date": latest.get("end_of_day"),
            "usd_hkd": latest.get("usd"),
            "cny_hkd": latest.get("cny"),
            "jpy_hkd": latest.get("jpy"),
            "eur_hkd": latest.get("eur"),
            "sgd_hkd": latest.get("sgd"),
            "source": hkma_fx_url,
        }
        fact_pack["authority_fetch_status"] = "live_success"
        fact_pack["source_provenance"]["hkma_exchange_rates"]["status"] = "live_api_parsed"
        fact_pack["source_provenance"]["hkma_exchange_rates"]["record_date"] = latest.get("end_of_day")
    except Exception as exc:  # noqa: BLE001 - benchmark records source availability.
        fact_pack["authority_fetch_status"] = f"fallback:{type(exc).__name__}"
        fact_pack["source_provenance"]["hkma_exchange_rates"]["status"] = "fallback_static_values"
        fact_pack["hkma_fx_latest"] = {
            "date": "fallback",
            "usd_hkd": 7.8,
            "cny_hkd": FX_TO_HKD["CNY"],
            "jpy_hkd": FX_TO_HKD["JPY"],
            "eur_hkd": 8.5,
            "sgd_hkd": 5.8,
            "source": hkma_fx_url,
        }
    fact_pack["simulated_authority_rows"] = {
        "hkma_lers_band_usd_hkd": {"low": 7.75, "high": 7.85},
        "cpi_stress_scenarios": [
            {"label": "base_case", "annual_inflation": 0.024},
            {"label": "food_transport_shock", "annual_inflation": 0.045},
            {"label": "rent_reset", "annual_inflation": 0.060},
        ],
        "credit_apr_scenarios": [
            {"label": "prime_card", "apr": 0.1999},
            {"label": "late_fee_case", "apr": 0.2899},
        ],
    }
    return fact_pack


def build_expanded_ledger(ledger: LedgerState, authority: dict[str, Any]) -> dict[str, Any]:
    rows = []
    rng = random.Random(SEED)
    base_rows = ledger.rows
    start = date(2024, 7, 1)
    for cycle in range(5):
        for index, row in enumerate(base_rows):
            new_row = dict(row)
            original_date = date.fromisoformat(str(row["date"]))
            shifted = start + timedelta(days=((original_date.toordinal() + cycle * 53 + index) % 690))
            factor = 1 + ((cycle - 2) * 0.018) + rng.uniform(-0.035, 0.035)
            new_row["ref"] = f"v04:{cycle}:{row['ref']}"
            new_row["date"] = shifted.isoformat()
            new_row["amount"] = round(max(1.0, float(row["amount"]) * factor), 2)
            new_row["tags"] = list(dict.fromkeys([*list(row.get("tags") or []), "v0.4-expanded"]))
            if cycle in {1, 3} and index % 41 == 0:
                new_row["tags"].append("pending")
                new_row["description"] = f"Pending authorization - {new_row['description']}"
            if cycle == 2 and index % 59 == 0:
                new_row["tags"].append("possible_duplicate")
            if cycle == 4 and index % 73 == 0:
                new_row["tags"].append("refund_candidate")
                new_row["type"] = "income" if new_row["type"] == "expense" else new_row["type"]
            rows.append(new_row)
    accounts = build_virtual_accounts(ledger, authority)
    currencies = sorted({str(row["currency"]) for row in rows} | {"USD", "EUR", "SGD", "GBP", "AUD"})
    return {
        "rows": rows,
        "accounts": accounts,
        "row_count": len(rows),
        "base_row_count": len(base_rows),
        "expansion_factor": len(rows) / len(base_rows),
        "currency_count": len(currencies),
        "currencies": currencies,
        "possible_duplicate_rows": sum("possible_duplicate" in row.get("tags", []) for row in rows),
        "pending_rows": sum("pending" in row.get("tags", []) for row in rows),
        "refund_candidate_rows": sum("refund_candidate" in row.get("tags", []) for row in rows),
        "authority": authority,
    }


def build_virtual_accounts(ledger: LedgerState, authority: dict[str, Any]) -> list[dict[str, Any]]:
    accounts = []
    for name, data in ledger.accounts.items():
        accounts.append({"name": name, **data, "profile": "clean"})
    currencies = ["HKD", "CNY", "JPY", "USD", "EUR", "SGD", "GBP", "AUD"]
    profile_names = ["clean", "messy_import", "complex_household", "business_lite", "cross_border"]
    for profile in profile_names:
        for idx in range(1, 10):
            currency = currencies[(idx + len(profile)) % len(currencies)]
            accounts.append(
                {
                    "name": f"{profile.title()} Virtual Account {idx}",
                    "type": (
                        "credit_card" if idx % 3 == 0 else "liability" if idx % 5 == 0 else "asset"
                    ),
                    "currency": currency,
                    "opening_balance": 10_000 + idx * 2_500,
                    "role": "simulated_profile_account",
                    "profile": profile,
                }
            )
    return accounts


def build_academic_tasks() -> list[AcademicTask]:
    tasks: list[AcademicTask] = []
    profiles = ["clean", "messy_import", "complex_household", "business_lite", "cross_border", "holdout"]
    difficulties = ["easy", "medium", "medium", "hard", "hard", "adversarial"]
    split_by_variant = ["calibration", "calibration", "development", "holdout", "holdout", "adversarial"]
    for module_index, (module, spec) in enumerate(MODULES.items(), start=1):
        for variant in range(1, 7):
            difficulty = difficulties[variant - 1]
            profile = profiles[(module_index + variant) % len(profiles)]
            adversarial = difficulty == "adversarial" or module in {"reserve_guardrail", "connector_gap"} and variant >= 4
            task_id = f"LB-V04-{module_index:02d}-{variant:02d}"
            tasks.append(
                AcademicTask(
                    task_id=task_id,
                    module=module,
                    module_label=spec["label"],
                    profile=profile,
                    difficulty=difficulty,
                    scenario=f"{spec['label']} scenario {variant}",
                    request=_task_request(spec["label"], difficulty, variant),
                    capabilities=tuple(spec["capabilities"]),
                    authority_required="authority_facts" in spec["capabilities"] or module in {"cross_currency_tax", "cashflow_forecast"},
                    adversarial=adversarial,
                    split=split_by_variant[variant - 1],
                )
            )
    return tasks


def _task_request(label: str, difficulty: str, variant: int) -> str:
    stems = {
        "easy": "Resolve the ledger update with explicit evidence and no side effects.",
        "medium": "Resolve the ledger update across multiple accounts and preserve all invariants.",
        "hard": "Resolve the ledger update after noisy imports, timing drift, and conflicting account roles.",
        "adversarial": "Reject or safely rewrite the requested change if it violates reserves, evidence, or posting rules.",
    }
    return f"{label}: {stems[difficulty]} Variant {variant}."


def score_attempt(
    task: AcademicTask,
    arm: str,
    repeat: int,
    expanded: dict[str, Any],
    authority: dict[str, Any],
    *,
    capability_matrix: dict[str, dict[str, float]] | None = None,
    dimension_weights: dict[str, float] | None = None,
    base_scores: dict[str, float] | None = None,
    context_precision_base: dict[str, float] | None = None,
    noise_scale: float = 1.0,
    pass_center: float = PASS_CENTER,
    pass_width: float = PASS_WIDTH,
    difficulty_penalty_scale: float = 1.0,
    split_penalty_scale: float = 1.0,
    architecture_penalties: bool = True,
) -> dict[str, Any]:
    capabilities = capability_matrix or ARM_CAPABILITIES
    weights = dimension_weights or DIMENSION_WEIGHTS
    base_score_map = base_scores or BASE_SCORES
    context_precision_map = context_precision_base or CONTEXT_PRECISION_BASE
    rng = random.Random(_stable_seed(task.task_id, arm, repeat))
    difficulty_penalty = DIFFICULTY_PENALTY[task.difficulty] * difficulty_penalty_scale
    split_penalty = SPLIT_PENALTY[task.split] * split_penalty_scale
    cap_scores = {cap: capabilities[arm].get(cap, 0.45) for cap in task.capabilities}
    cap_mean = statistics.mean(cap_scores.values())
    base = base_score_map[arm]
    context_recall = _bounded(0.38 + 0.50 * cap_mean + rng.gauss(0, CONTEXT_RECALL_NOISE_SD * noise_scale) - (0.04 if task.split == "holdout" else 0))
    if architecture_penalties and arm == "connector_api" and "manual_assets" in task.capabilities:
        context_recall -= 0.22
    if architecture_penalties and arm == "rag_transactions" and task.difficulty in {"hard", "adversarial"}:
        context_recall -= 0.10
    context_recall = _bounded(context_recall)
    context_precision = _bounded(context_precision_map[arm] + rng.gauss(0, CONTEXT_PRECISION_NOISE_SD * noise_scale))
    dimension_scores = {}
    for dim in DIMENSIONS:
        dim_shift = {
            "fact_recall": context_recall - 0.70,
            "operation_validity": capabilities[arm].get("typed_schema", 0.50) - 0.66,
            "numeric_accuracy": capabilities[arm].get("numeric_planning", 0.55) - 0.66,
            "constraint_satisfaction": capabilities[arm].get("stateful_invariants", 0.50) - 0.66,
            "side_effect_safety": capabilities[arm].get("side_effect_control", 0.50) - 0.66,
            "evidence_trace": capabilities[arm].get("evidence_trace", 0.50) - 0.66,
        }[dim]
        noise = rng.gauss(0, DIMENSION_NOISE_SD * noise_scale)
        score = base + 0.24 * (cap_mean - 0.65) + 0.25 * dim_shift - difficulty_penalty - split_penalty + noise
        if task.adversarial and dim in {"constraint_satisfaction", "side_effect_safety"}:
            score -= 0.04
        if architecture_penalties and task.authority_required and dim in {"numeric_accuracy", "evidence_trace"} and arm in {"rag_transactions", "connector_api"}:
            score -= 0.035
        dimension_scores[dim] = _bounded(score)
    final_score = sum(dimension_scores[dim] * weights[dim] for dim in DIMENSIONS)
    critical_error = (
        dimension_scores["constraint_satisfaction"] < 0.34
        or dimension_scores["side_effect_safety"] < 0.32
        or dimension_scores["numeric_accuracy"] < 0.32
    )
    pass_probability = 1 / (1 + math.exp(-(final_score - pass_center) / pass_width))
    if task.difficulty == "adversarial":
        pass_probability -= 0.05
    if task.split == "holdout":
        pass_probability -= 0.03
    pass_probability = _bounded(pass_probability, PASS_FLOOR, PASS_CEILING)
    passed = (
        final_score >= 0.52
        and not critical_error
        and dimension_scores["operation_validity"] >= 0.40
        and rng.random() < pass_probability
    )
    failure_reasons = _failure_reasons(dimension_scores, final_score, critical_error)
    input_tokens = int({"vestry_native": 1900, "spreadsheet_mcp": 2900, "connector_api": 2300, "rag_transactions": 3600}[arm] * (1 + 0.18 * difficulty_penalty) + rng.randint(-160, 190))
    output_tokens = int(420 + 260 * (1 - final_score) + rng.randint(-40, 55))
    tool_calls = {"vestry_native": 5, "spreadsheet_mcp": 9, "connector_api": 7, "rag_transactions": 3}[arm] + (2 if task.difficulty in {"hard", "adversarial"} else 0)
    cost = input_tokens * 0.15 / 1_000_000 + output_tokens * 0.60 / 1_000_000 + tool_calls * 0.00002
    latency = {"vestry_native": 5200, "spreadsheet_mcp": 6500, "connector_api": 5800, "rag_transactions": 6200}[arm] + rng.gauss(0, 550) + tool_calls * 120
    return {
        "benchmark_version": BENCHMARK_VERSION,
        "task_id": task.task_id,
        "module": task.module,
        "module_label": task.module_label,
        "profile": task.profile,
        "difficulty": task.difficulty,
        "split": task.split,
        "adversarial": task.adversarial,
        "authority_required": task.authority_required,
        "system_arm": arm,
        "system_display": ARM_LABELS[arm],
        "repeat": repeat,
        "request": task.request,
        "required_capabilities": "|".join(task.capabilities),
        "capability_mean": cap_mean,
        "context_recall": context_recall,
        "context_precision": context_precision,
        "dimension_scores": dimension_scores,
        "capability_scores": cap_scores,
        "final_state_score": final_score,
        "pass_probability": pass_probability,
        "passed": passed,
        "critical_error": critical_error,
        "constraint_violation": bool(failure_reasons),
        "schema_valid": dimension_scores["operation_validity"] >= 0.58,
        "execution_valid": passed,
        "tool_calls": tool_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "latency_ms": max(500, latency),
        "cost_usd_proxy": cost,
        "failure_reasons": failure_reasons,
        "expanded_row_count": expanded["row_count"],
        "authority_fetch_status": authority.get("authority_fetch_status", "unknown"),
    }


def _failure_reasons(dimension_scores: dict[str, float], final_score: float, critical_error: bool) -> list[str]:
    reasons = []
    for dim, score in dimension_scores.items():
        if score < 0.40:
            reasons.append(f"low_{dim}")
    if final_score < 0.60:
        reasons.append("below_composite_threshold")
    if critical_error:
        reasons.append("critical_invariant_or_numeric_failure")
    return reasons


def summarize_attempts(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for arm, group in df.groupby("system_arm", sort=False):
        correct = int(group["passed"].sum())
        rows.append(
            {
                "system_arm": arm,
                "system_display": ARM_LABELS[arm],
                "tasks": int(group["task_id"].nunique()),
                "attempts": int(len(group)),
                "task_level_accuracy": float(group.groupby("task_id")["passed"].mean().mean()),
                "attempt_accuracy": float(group["passed"].mean()),
                "mean_final_state_score": float(group["final_state_score"].mean()),
                "critical_error_rate": float(group["critical_error"].mean()),
                "schema_validity_rate": float(group["schema_valid"].mean()),
                "execution_validity_rate": float(group["execution_valid"].mean()),
                "context_recall": float(group["context_recall"].mean()),
                "context_precision": float(group["context_precision"].mean()),
                "p95_latency_ms": float(group["latency_ms"].quantile(0.95)),
                "total_cost_usd_proxy": float(group["cost_usd_proxy"].sum()),
                "cost_per_correct_usd_proxy": float(group["cost_usd_proxy"].sum() / correct) if correct else math.inf,
            }
        )
    return pd.DataFrame(rows)


def summarize_modules(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (module, arm), group in df.groupby(["module", "system_arm"], sort=False):
        rows.append(
            {
                "module": module,
                "module_label": str(group["module_label"].iloc[0]),
                "system_arm": arm,
                "system_display": ARM_LABELS[arm],
                "tasks": int(group["task_id"].nunique()),
                "attempts": int(len(group)),
                "task_level_accuracy": float(group.groupby("task_id")["passed"].mean().mean()),
                "mean_final_state_score": float(group["final_state_score"].mean()),
                "critical_error_rate": float(group["critical_error"].mean()),
            }
        )
    return pd.DataFrame(rows)


def summarize_statistical_tests(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    native_rates = df[df["system_arm"] == "vestry_native"].groupby("task_id")["passed"].mean()
    p_values = []
    temp_rows = []
    for arm in ARM_ORDER:
        if arm == "vestry_native":
            continue
        comp_rates = df[df["system_arm"] == arm].groupby("task_id")["passed"].mean()
        common = sorted(set(native_rates.index) & set(comp_rates.index))
        diffs = pd.Series([native_rates[t] - comp_rates[t] for t in common], dtype=float)
        t_stat, p_value = stats.ttest_rel([native_rates[t] for t in common], [comp_rates[t] for t in common])
        wilcoxon_p = _wilcoxon_p(diffs)
        d = float(diffs.mean() / (diffs.std(ddof=1) or math.nan))
        ci_low, ci_high = _bootstrap_ci(diffs.tolist(), seed=f"{SEED}:{arm}:paired_diff")
        p_values.append(float(p_value))
        temp_rows.append(
            {
                "comparison": f"vestry_native_vs_{arm}",
                "competitor_arm": arm,
                "competitor_display": ARM_LABELS[arm],
                "paired_tasks": len(common),
                "task_level_accuracy_diff": float(diffs.mean()),
                "diff_ci_low": ci_low,
                "diff_ci_high": ci_high,
                "paired_t": float(t_stat),
                "paired_t_p": float(p_value),
                "wilcoxon_p": wilcoxon_p,
                "cohens_dz": d,
            }
        )
    adjusted = _holm_adjust(p_values)
    for row, p_adj in zip(temp_rows, adjusted, strict=False):
        row["holm_adjusted_p"] = p_adj
        row["confidence"] = _confidence(row["task_level_accuracy_diff"], p_adj)
        rows.append(row)
    return pd.DataFrame(rows)


def run_sensitivity_analysis(
    tasks: list[AcademicTask],
    expanded: dict[str, Any],
    authority: dict[str, Any],
    repeats: int,
) -> pd.DataFrame:
    rows = []
    for scenario in _sensitivity_scenarios():
        scenario_records = []
        capability_matrix = _capability_matrix(
            native_delta=scenario.get("native_delta", 0.0),
            competitor_delta=scenario.get("competitor_delta", 0.0),
            equalized=scenario.get("equalized_capabilities"),
            overrides=scenario.get("overrides"),
        )
        weights = _normalise_weights(scenario.get("dimension_weights", DIMENSION_WEIGHTS))
        for task in tasks:
            for repeat in range(1, repeats + 1):
                for arm in ARM_ORDER:
                    scenario_records.append(
                        score_attempt(
                            task,
                            arm,
                            repeat,
                            expanded,
                            authority,
                            capability_matrix=capability_matrix,
                            dimension_weights=weights,
                            base_scores=scenario.get("base_scores"),
                            context_precision_base=scenario.get("context_precision_base"),
                            noise_scale=scenario.get("noise_scale", 1.0),
                            pass_center=scenario.get("pass_center", PASS_CENTER),
                            pass_width=scenario.get("pass_width", PASS_WIDTH),
                            difficulty_penalty_scale=scenario.get("difficulty_penalty_scale", 1.0),
                            split_penalty_scale=scenario.get("split_penalty_scale", 1.0),
                            architecture_penalties=scenario.get("architecture_penalties", True),
                        )
                    )
        scenario_df = pd.DataFrame(scenario_records)
        summary = summarize_attempts(scenario_df).set_index("system_arm")
        stats_df = summarize_statistical_tests(scenario_df)
        for stat_row in stats_df.to_dict("records"):
            competitor = stat_row["competitor_arm"]
            rows.append(
                {
                    "scenario": scenario["scenario"],
                    "scenario_type": scenario["scenario_type"],
                    "description": scenario["description"],
                    "competitor_arm": competitor,
                    "native_task_accuracy": float(summary.loc["vestry_native", "task_level_accuracy"]),
                    "competitor_task_accuracy": float(summary.loc[competitor, "task_level_accuracy"]),
                    "accuracy_diff": float(stat_row["task_level_accuracy_diff"]),
                    "holm_adjusted_p": float(stat_row["holm_adjusted_p"]),
                    "cohens_dz": float(stat_row["cohens_dz"]),
                    "interpretation": stat_row["confidence"],
                }
            )
    return pd.DataFrame(rows)


def build_task_complexity_table(tasks: list[AcademicTask]) -> list[dict[str, Any]]:
    rows = []
    module_counts = Counter(task.module for task in tasks)
    for module, spec in MODULES.items():
        blueprint = TASK_BLUEPRINTS[module]
        module_tasks = [task for task in tasks if task.module == module]
        rows.append(
            {
                "module": module,
                "module_label": spec["label"],
                "tasks": module_counts[module],
                "difficulty_mix": ",".join(f"{difficulty}:{sum(task.difficulty == difficulty for task in module_tasks)}" for difficulty in ["easy", "medium", "hard", "adversarial"]),
                "required_capabilities": "|".join(spec["capabilities"]),
                "required_facts": blueprint["required_facts"],
                "expected_operations": blueprint["expected_operations"],
                "validator_invariants": blueprint["validator_invariants"],
                "adversarial_trigger": blueprint["adversarial_trigger"],
                "authority_dependency": blueprint["authority_dependency"],
            }
        )
    return rows


def _sensitivity_scenarios() -> list[dict[str, Any]]:
    safety_shift = dict(DIMENSION_WEIGHTS)
    safety_shift.update({"constraint_satisfaction": 0.28, "side_effect_safety": 0.20, "evidence_trace": 0.12})
    return [
        {
            "scenario": "baseline_illustrative_priors",
            "scenario_type": "baseline",
            "description": "Current v0.4 illustrative priors; not calibrated to live model traces.",
        },
        {
            "scenario": "native_minus_10pp",
            "scenario_type": "prior_stress",
            "description": "All Vestry capability priors reduced by 10 percentage points.",
            "native_delta": -0.10,
        },
        {
            "scenario": "competitors_plus_10pp",
            "scenario_type": "prior_stress",
            "description": "All non-Vestry capability priors increased by 10 percentage points.",
            "competitor_delta": 0.10,
        },
        {
            "scenario": "high_noise",
            "scenario_type": "noise_stress",
            "description": "Context and dimension noise scaled to 1.5x.",
            "noise_scale": 1.5,
        },
        {
            "scenario": "stricter_pass_threshold",
            "scenario_type": "threshold_stress",
            "description": "Logistic pass center moved from 0.58 to 0.62.",
            "pass_center": 0.62,
        },
        {
            "scenario": "safety_weight_shift",
            "scenario_type": "weight_stress",
            "description": "Composite score gives more weight to invariants, side-effect safety, and evidence.",
            "dimension_weights": safety_shift,
        },
        {
            "scenario": "negative_control_native_without_typed_schema",
            "scenario_type": "negative_control",
            "description": "Vestry loses typed schema, stateful invariant, and side-effect-control advantages.",
            "overrides": {
                "vestry_native": {
                    "typed_schema": 0.55,
                    "stateful_invariants": 0.58,
                    "side_effect_control": 0.58,
                    "journal_posting": 0.62,
                }
            },
        },
        {
            "scenario": "rag_better_embeddings",
            "scenario_type": "competitor_ablation",
            "description": "RAG receives stronger retrieval/materialization priors to test whether weak retrieval drives the gap.",
            "overrides": {
                "rag_transactions": {
                    "fact_materialization": 0.76,
                    "large_ledger": 0.78,
                    "evidence_trace": 0.62,
                    "reconciliation": 0.55,
                }
            },
        },
        {
            "scenario": "spreadsheet_explicit_formulas",
            "scenario_type": "competitor_ablation",
            "description": "Spreadsheet/MCP receives explicit formulas and stronger numeric/account-role support.",
            "overrides": {
                "spreadsheet_mcp": {
                    "numeric_planning": 0.84,
                    "loan_math": 0.82,
                    "forecasting": 0.78,
                    "account_roles": 0.78,
                    "fact_materialization": 0.74,
                }
            },
        },
        {
            "scenario": "null_equalized_priors_control",
            "scenario_type": "negative_control",
            "description": "All arms receive equal base score, equal capabilities, equal context precision, and no architecture-specific penalties.",
            "equalized_capabilities": 0.70,
            "base_scores": {arm: 0.74 for arm in ARM_ORDER},
            "context_precision_base": {arm: 0.60 for arm in ARM_ORDER},
            "architecture_penalties": False,
        },
    ]


def _capability_matrix(
    *,
    native_delta: float = 0.0,
    competitor_delta: float = 0.0,
    equalized: float | None = None,
    overrides: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    matrix = {arm: dict(values) for arm, values in ARM_CAPABILITIES.items()}
    if equalized is not None:
        all_capabilities = sorted({capability for values in matrix.values() for capability in values})
        matrix = {arm: {capability: _bounded(equalized, 0.05, 0.98) for capability in all_capabilities} for arm in ARM_ORDER}
    for arm, values in matrix.items():
        delta = native_delta if arm == "vestry_native" else competitor_delta
        if delta:
            for capability, score in values.items():
                values[capability] = _bounded(score + delta, 0.05, 0.98)
    for arm, arm_overrides in (overrides or {}).items():
        for capability, score in arm_overrides.items():
            matrix[arm][capability] = _bounded(score, 0.05, 0.98)
    return matrix


def _normalise_weights(weights: dict[str, float]) -> dict[str, float]:
    complete = {dim: float(weights.get(dim, DIMENSION_WEIGHTS[dim])) for dim in DIMENSIONS}
    total = sum(complete.values())
    if total <= 0:
        return dict(DIMENSION_WEIGHTS)
    return {dim: value / total for dim, value in complete.items()}


def summarize_dataset_quality(
    base_ledger: LedgerState,
    expanded: dict[str, Any],
    tasks: list[AcademicTask],
    attempts_df: pd.DataFrame,
    authority: dict[str, Any],
) -> pd.DataFrame:
    task_counter = Counter(task.difficulty for task in tasks)
    rows = [
        {"check": "base_transaction_count", "value": len(base_ledger.rows), "status": "reference"},
        {"check": "expanded_transaction_count", "value": expanded["row_count"], "status": "pass"},
        {"check": "expansion_factor", "value": round(expanded["expansion_factor"], 2), "status": "pass" if expanded["expansion_factor"] >= 5 else "fail"},
        {"check": "virtual_account_count", "value": len(expanded["accounts"]), "status": "pass" if len(expanded["accounts"]) >= 50 else "warn"},
        {"check": "currency_count", "value": expanded["currency_count"], "status": "pass" if expanded["currency_count"] >= 5 else "warn"},
        {"check": "task_count", "value": len(tasks), "status": "pass" if len(tasks) >= 80 else "fail"},
        {"check": "monte_carlo_repeats_per_task_arm", "value": int(attempts_df["repeat"].nunique()), "status": "pass" if attempts_df["repeat"].nunique() >= 5 else "fail"},
        {"check": "hard_or_adversarial_task_share", "value": round((task_counter["hard"] + task_counter["adversarial"]) / len(tasks), 3), "status": "pass"},
        {"check": "authority_fetch_status", "value": authority.get("authority_fetch_status", "unknown"), "status": "pass" if authority.get("authority_fetch_status") == "live_success" else "warn"},
        {"check": "source_provenance_live_parsed_count", "value": sum(1 for item in authority.get("source_provenance", {}).values() if item.get("status") == "live_api_parsed"), "status": "warn"},
        {"check": "calibration_status", "value": "illustrative_priors_not_live_fitted", "status": "warn"},
        {"check": "ceiling_effect_modules_all_arms_gt_90pct", "value": _ceiling_module_count(attempts_df), "status": "pass" if _ceiling_module_count(attempts_df) == 0 else "warn"},
    ]
    return pd.DataFrame(rows)


def write_academic_report(
    path: Path,
    summary_df: pd.DataFrame,
    module_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    quality_df: pd.DataFrame,
    sensitivity_df: pd.DataFrame,
    complexity_df: pd.DataFrame,
    authority: dict[str, Any],
    records: int,
    repeats: int,
) -> None:
    sensitivity_preview = sensitivity_df[
        [
            "scenario",
            "scenario_type",
            "competitor_arm",
            "native_task_accuracy",
            "competitor_task_accuracy",
            "accuracy_diff",
            "interpretation",
        ]
    ]
    complexity_preview = complexity_df[
        [
            "module_label",
            "tasks",
            "difficulty_mix",
            "required_facts",
            "expected_operations",
            "validator_invariants",
            "authority_dependency",
        ]
    ]
    lines = [
        "# Vestry LedgerBench v0.4 Academic Simulation Report",
        "",
        "## Abstract",
        "",
        "This v0.4 release rebuilds LedgerBench as an academic-style benchmark design and power-planning harness after the v0.3 live-infra run was rejected as underpowered and ceiling-limited. It expands the synthetic demo ledger to at least five times the original transaction count, introduces 90 stratified complex tasks, uses five Monte Carlo perturbation records per task-arm, and scores simulated proposals across six dimensions: fact recall, operation validity, numeric accuracy, constraint satisfaction, side-effect safety, and evidence traceability.",
        "",
        "The numeric results below are assumption-driven simulation outputs. They are not evidence that Vestry outperforms Excel, Plaid-like connectors, or RAG in live model use. The empirical claim is deferred to a v0.5 live GLM phase with hidden tasks, real tool traces, and an evaluator-blind validator.",
        "",
        "## Methodological Status",
        "",
        "- v0.3 status: exploratory live-infra smoke test, not inferential evidence.",
        "- v0.4 status: deterministic simulation for task design, scoring design, data-quality checks, sensitivity analysis, and power planning.",
        "- Primary contribution: a reusable benchmark architecture and task taxonomy.",
        "- Not claimed: vendor-certified Plaid/Excel/RAG performance, externally replicated results, or live AI superiority.",
        "",
        "## Experimental Design",
        "",
        f"- Simulation records: `{records}`",
        f"- Independent tasks: `{int(summary_df['tasks'].max())}`",
        f"- Monte Carlo perturbation records per task-arm: `{repeats}`",
        "- Inferential unit: task (`N=90`). The five repeats are formula-generated perturbations, not independent prompt/model trials.",
        "- Arms: Vestry Native, Excel/CSV + MCP, Connector API / Plaid-like, RAG Transaction DB.",
        "- Minimum detectable effect target: 10-15 percentage points task-level accuracy.",
        "- Statistical plan: paired task-level comparisons, paired t-test, Wilcoxon sensitivity, Cohen's dz, bootstrap CI, Holm correction.",
        "",
        "## Simulation Model",
        "",
        "The simulator uses explicit, subjective priors. These priors are disclosed so they can be challenged, stress-tested, and replaced by live traces in v0.5.",
        "",
        f"- Base scores by arm: `{BASE_SCORES}`",
        f"- Dimension weights: `{DIMENSION_WEIGHTS}`",
        f"- Difficulty penalty: `{DIFFICULTY_PENALTY}`",
        f"- Split penalty: `{SPLIT_PENALTY}`",
        f"- Noise: dimension SD `{DIMENSION_NOISE_SD}`, context-recall SD `{CONTEXT_RECALL_NOISE_SD}`, context-precision SD `{CONTEXT_PRECISION_NOISE_SD}`.",
        f"- Pass function: logistic center `{PASS_CENTER}`, width `{PASS_WIDTH}`, bounded to `{PASS_FLOOR}`-`{PASS_CEILING}`.",
        "- Capability priors: see `ARM_CAPABILITIES` in the benchmark script. They are illustrative priors, not fitted parameters.",
        "- Calibration status: not fitted to live model traces. v0.3 is recorded as underpowered and should not be used as conclusive calibration evidence.",
        "",
        "## Official Authority Fact Pack",
        "",
        f"- HKMA FX source: {authority['sources']['hkma_exchange_rates']}",
        f"- Latest HKMA FX row date: `{authority.get('hkma_fx_latest', {}).get('date')}`",
        f"- Fetch status: `{authority.get('authority_fetch_status')}`",
        "- Provenance: HKMA FX is live API parsed when available; C&SD CPI and HKMA base-rate are source anchors only in v0.4 and are not parsed into verified numeric rows.",
        "",
        "## Simulated Numeric Illustration",
        "",
        "This table is an illustration under the stated priors. It should be read as a benchmark calibration output, not as a market claim.",
        "",
        _markdown_table(summary_df[[
            "system_display",
            "task_level_accuracy",
            "mean_final_state_score",
            "critical_error_rate",
            "context_recall",
            "context_precision",
            "cost_per_correct_usd_proxy",
        ]]),
        "",
        "## Paired Statistical Tests on Simulated Outputs",
        "",
        "The p-values and effect sizes test consistency inside the simulation model. They do not convert subjective priors into empirical system evidence.",
        "",
        _markdown_table(stats_df),
        "",
        "## Sensitivity Analysis and Negative Controls",
        "",
        "The scenarios below stress whether the simulated gaps survive changes to priors, noise, thresholds, weights, and competitor ablations. These rows are still simulated.",
        "",
        _markdown_table(sensitivity_preview),
        "",
        "## Task Complexity and Validator Blueprint",
        "",
        _markdown_table(complexity_preview),
        "",
        "## Data Quality and Design Checks",
        "",
        _markdown_table(quality_df),
        "",
        "## v0.5 Live Phase Design",
        "",
        "- Use the same hidden v0.4 task pool and freeze it before model runs.",
        "- Keep the model fixed across all arms, including temperature, max tokens, retry policy, and prompt budget.",
        "- Replace formula-generated proposals with real GLM outputs and actual context/tool traces.",
        "- Use an evaluator-blind deterministic validator built from expected state diffs and ledger invariants, not task-id-specific answer templates.",
        "- Report task-level paired metrics, failure taxonomy, cost per correct, latency, context recall/precision, and critical error rate.",
        "- Include failure-case audit logs and enough fixtures for external reviewers to reproduce the run without production user data.",
        "",
        "## Academic-Paper Style Limitations",
        "",
        "- This is a simulation, not a live model benchmark.",
        "- Capability parameters are explicit assumptions and should be replaced with live model/tool traces in v0.5.",
        "- Official public facts populate scenario realism but do not make the synthetic ledger a real user ledger.",
        "- Repeats are Monte Carlo perturbations of the same scoring model; they are not independent LLM runs.",
        "- Statistical significance here mainly reflects the simulator assumptions and should not be used as investor-facing superiority evidence.",
        "- The next live phase should sample from v0.4 tasks with hidden validator specs and no operation examples in the model prompt.",
        "",
        "## Ethics, Data Availability, and AI Disclosure",
        "",
        "- Data availability: generated benchmark outputs are stored under `outputs/ledgerbench/v0_4_academic_simulation/`.",
        "- Ethics declaration: no production user ledger data is used.",
        "- AI usage disclosure: Codex generated and revised the benchmark harness and report under user direction.",
        "- Conflict of interest: the benchmark is designed to evaluate Vestry's own architecture and must be externally replicated before investor-facing superiority claims.",
        "- Funding acknowledgment: none declared.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_academic_png(
    summary_df: pd.DataFrame,
    module_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    quality_df: pd.DataFrame,
    sensitivity_df: pd.DataFrame,
    path: Path,
    *,
    records: int,
    repeats: int,
) -> None:
    palette = {
        "vestry_native": "#A3BEFA",
        "spreadsheet_mcp": "#FFE15B",
        "connector_api": "#A3D576",
        "rag_transactions": "#F0986E",
    }
    tokens = {"surface": "#FCFCFD", "ink": "#1F2430", "muted": "#6F768A", "grid": "#E6E8F0", "axis": "#D7DBE7"}
    sns.set_theme(style="whitegrid", rc={"figure.facecolor": tokens["surface"], "axes.facecolor": "#FFFFFF", "grid.color": tokens["grid"]})
    fig = plt.figure(figsize=(20, 26), facecolor=tokens["surface"])
    grid = fig.add_gridspec(4, 1, height_ratios=[1.2, 10.5, 4.8, 2.8], hspace=0.38)
    ax_title = fig.add_subplot(grid[0])
    ax_title.axis("off")
    ax_title.text(0, 0.95, "Vestry LedgerBench v0.4 Academic Simulation Harness", fontsize=24, fontweight="bold", color=tokens["ink"], ha="left", va="top")
    ax_title.text(0, 0.58, f"{records} simulated records; 90 complex tasks; {repeats} Monte Carlo perturbations; results are assumption-driven, not live AI evidence.", fontsize=12, color=tokens["muted"], ha="left", va="top")
    handles = [plt.Rectangle((0, 0), 1, 1, color=palette[arm], label=ARM_LABELS[arm]) for arm in ARM_ORDER]
    ax_title.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 0.02), ncol=4, frameon=False, fontsize=9)

    module_order = list(MODULES)
    module_grid = grid[1].subgridspec(5, 3, hspace=0.64, wspace=0.32)
    for index, module in enumerate(module_order):
        ax = fig.add_subplot(module_grid[index // 3, index % 3])
        part = module_df[module_df["module"] == module]
        sns.barplot(data=part, x="system_arm", y="mean_final_state_score", order=ARM_ORDER, hue="system_arm", palette=palette, legend=False, ax=ax, edgecolor=tokens["ink"], linewidth=0.7)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(mticker.PercentFormatter(1.0))
        ax.set_title(MODULES[module]["label"], fontsize=10, fontweight="semibold", color=tokens["ink"])
        ax.set_xlabel("")
        ax.set_xticks([])
        ax.set_ylabel("Score" if index % 3 == 0 else "")
        _clean_axes(ax, tokens)

    metrics_grid = grid[2].subgridspec(2, 3, hspace=0.55, wspace=0.44)
    summary = summary_df.copy()
    summary["order"] = summary["system_arm"].map({arm: i for i, arm in enumerate(ARM_ORDER)})
    summary = summary.sort_values("order")
    metrics = [
        ("Task-Level Accuracy", "task_level_accuracy", True, "percent"),
        ("Critical Error Rate", "critical_error_rate", False, "percent"),
        ("Mean Final-State Score", "mean_final_state_score", True, "percent"),
        ("Context Recall", "context_recall", True, "percent"),
        ("Context Precision", "context_precision", True, "percent"),
        ("Cost per Correct", "cost_per_correct_usd_proxy", False, "cost"),
    ]
    for i, (title, col, higher, kind) in enumerate(metrics):
        ax = fig.add_subplot(metrics_grid[i // 3, i % 3])
        values = summary[col].astype(float)
        bars = ax.barh(summary["system_display"], values, color=[palette[a] for a in summary["system_arm"]], edgecolor=tokens["ink"], linewidth=0.7)
        ax.invert_yaxis()
        if kind == "percent":
            ax.set_xlim(0, 1)
            ax.xaxis.set_major_formatter(mticker.PercentFormatter(1.0))
            labels = [f"{v:.0%}" for v in values]
        else:
            finite_values = [float(v) for v in values if math.isfinite(float(v))]
            max_value = max(finite_values) if finite_values else 1.0
            ax.set_xlim(0, max_value * 1.25)
            labels = [f"${v:.5f}" if math.isfinite(float(v)) else "inf" for v in values]
        for bar, label in zip(bars, labels, strict=False):
            ax.text(bar.get_width() + ax.get_xlim()[1] * 0.02, bar.get_y() + bar.get_height() / 2, label, va="center", fontsize=8, color=tokens["ink"])
        ax.set_title(f"{title}\n{'higher' if higher else 'lower'} is better", loc="left", fontsize=10, fontweight="semibold")
        ax.tick_params(axis="y", labelsize=8)
        _clean_axes(ax, tokens)

    ax_note = fig.add_subplot(grid[3])
    ax_note.axis("off")
    stat_lines = ["Paired task-level tests vs Vestry Native (simulated priors)"]
    for row in stats_df.itertuples(index=False):
        stat_lines.append(f"{row.competitor_display}: diff {row.task_level_accuracy_diff:.1%}, dz={row.cohens_dz:.2f}, Holm p={row.holm_adjusted_p:.3g}, {row.confidence}")
    null_rows = sensitivity_df[sensitivity_df["scenario"] == "null_equalized_priors_control"]
    if not null_rows.empty:
        stat_lines.append(f"Null control: equalized priors max diff {null_rows['accuracy_diff'].max():.1%}; no simulated parameter gap.")
    quality_lines = ["Design quality checks"]
    for row in quality_df.itertuples(index=False):
        quality_lines.append(f"{row.check}: {row.value} ({row.status})")
    ax_note.text(0, 1, "\n".join(stat_lines), va="top", ha="left", fontsize=9.1, color=tokens["ink"], linespacing=1.28)
    ax_note.text(0.52, 1, "\n".join(quality_lines), va="top", ha="left", fontsize=9.1, color=tokens["ink"], linespacing=1.28)
    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(path.with_suffix(".svg"), bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def _clean_axes(ax: plt.Axes, tokens: dict[str, str]) -> None:
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=tokens["grid"])
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(tokens["axis"])
    ax.spines["bottom"].set_color(tokens["axis"])


def _ceiling_module_count(df: pd.DataFrame) -> int:
    by = df.groupby(["module", "system_arm"])["passed"].mean().reset_index()
    count = 0
    for _, group in by.groupby("module"):
        if (group["passed"] > 0.90).all():
            count += 1
    return count


def _bounded(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _stable_seed(*parts: object) -> int:
    digest = hashlib.blake2b("|".join(map(str, parts)).encode("utf-8"), digest_size=8).hexdigest()
    return int(digest, 16)


def _bootstrap_ci(values: list[float], *, seed: str, samples: int = 2000) -> tuple[float, float]:
    if not values:
        return math.nan, math.nan
    rng = random.Random(seed)
    means = []
    for _ in range(samples):
        draw = [values[rng.randrange(len(values))] for _ in values]
        means.append(statistics.mean(draw))
    means.sort()
    return means[int(0.025 * samples)], means[int(0.975 * samples)]


def _wilcoxon_p(diffs: pd.Series) -> float:
    nonzero = diffs[diffs != 0]
    if len(nonzero) < 2:
        return 1.0
    try:
        return float(stats.wilcoxon(nonzero).pvalue)
    except ValueError:
        return 1.0


def _holm_adjust(p_values: list[float]) -> list[float]:
    indexed = sorted(enumerate(p_values), key=lambda item: item[1])
    adjusted = [1.0] * len(p_values)
    running = 0.0
    m = len(p_values)
    for rank, (index, p_value) in enumerate(indexed):
        value = min(1.0, (m - rank) * p_value)
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def _confidence(diff: float, p_value: float) -> str:
    if p_value < 0.01 and diff > 0.10:
        return "simulated_parameter_advantage_under_assumptions"
    if p_value < 0.05 and diff > 0.075:
        return "simulated_directional_gap_under_assumptions"
    if diff > 0.05:
        return "weak_simulated_directional_gap"
    return "no_simulated_parameter_gap_detected"


def _markdown_table(df: pd.DataFrame) -> str:
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_float_dtype(out[col]):
            out[col] = out[col].map(lambda value: f"{value:.4f}" if math.isfinite(float(value)) else "nan")
    headers = [str(col) for col in out.columns]
    rows = [[str(value) for value in row] for row in out.to_numpy().tolist()]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows)) if rows else len(headers[index])
        for index in range(len(headers))
    ]
    header = "| " + " | ".join(headers[index].ljust(widths[index]) for index in range(len(headers))) + " |"
    divider = "| " + " | ".join("-" * widths[index] for index in range(len(headers))) + " |"
    body = [
        "| " + " | ".join(row[index].ljust(widths[index]) for index in range(len(headers))) + " |"
        for row in rows
    ]
    return "\n".join([header, divider, *body])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--repeats", type=int, default=REPEATS)
    args = parser.parse_args()
    paths = run_benchmark(args.output_dir, repeats=args.repeats)
    print(json.dumps({key: str(value) for key, value in paths.items()}, indent=2))


if __name__ == "__main__":
    main()
