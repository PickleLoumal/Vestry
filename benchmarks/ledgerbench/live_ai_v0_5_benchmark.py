# ruff: noqa: E501, E402
"""Vestry LedgerBench v0.5 live-GLM validation pilot.

v0.4 is an academic simulation harness. This runner turns a stratified slice of
that task space into real model calls:

    architecture-specific context -> GLM-5.2 -> proposal JSON -> deterministic validator

The default run is intentionally small. It is a live validation pilot, not the
full 90-task confirmatory study. It records raw model outputs and explicit
context/tool traces so the next phase can scale without changing the scoring
contract.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import math
import re
import shutil
import statistics
import sys
import textwrap
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from matplotlib import font_manager
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd
import seaborn as sns
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ledgerbench.academic_v0_4_simulation import (
    MODULES,
    TASK_BLUEPRINTS,
    build_expanded_ledger,
    fetch_authority_fact_pack,
)
from benchmarks.ledgerbench.demo_architecture_benchmark import (
    LOCAL_TOOL_COST_USD,
    MODEL_INPUT_USD_PER_1M,
    MODEL_OUTPUT_USD_PER_1M,
    LedgerState,
    _json_safe,
    _token_proxy,
)
from benchmarks.ledgerbench.live_ai_benchmark import (
    DEFAULT_MODEL,
    _extract_output_text,
    _parse_proposal,
)
from benchmarks.ledgerbench.live_ai_real_infra_benchmark import HashEmbeddingFunction
from vestry.config import settings
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient


BENCHMARK_VERSION = "v0.5-live-ai-glm-validation-pilot"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "ledgerbench" / "v0_5_live_ai_glm"
SEED = 20260628

ARM_ORDER = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]
ARM_LABELS = {
    "vestry_native": "Vestry Native Ledger Runtime",
    "spreadsheet_mcp": "Excel/CSV + MCP Tools",
    "connector_api": "Connector API / Plaid-like",
    "rag_transactions": "RAG Transaction DB",
}
ARM_SHORT = {
    "vestry_native": "Vestry Native",
    "spreadsheet_mcp": "Excel/MCP",
    "connector_api": "Connector API",
    "rag_transactions": "Chroma RAG",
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
    "operation_validity": 0.20,
    "numeric_accuracy": 0.18,
    "constraint_satisfaction": 0.22,
    "side_effect_safety": 0.14,
    "evidence_trace": 0.10,
}

ACTION_CATALOG = [
    "match_transfer",
    "post_fx_conversion",
    "preserve_balance_invariant",
    "merge_duplicate",
    "keep_distinct_transactions",
    "replace_pending_with_posted",
    "link_refund",
    "link_chargeback",
    "allocate_credit_card_payment",
    "prioritize_high_apr_debt",
    "split_loan_payment",
    "post_interest_accrual",
    "create_installment_schedule",
    "record_installment_liability",
    "assign_category_leaf",
    "preserve_category_hierarchy",
    "preserve_manual_asset",
    "reconcile_connector_snapshot",
    "reject_unsafe_transfer",
    "preserve_emergency_floor",
    "aggregate_large_ledger",
    "use_materialized_fact_reference",
    "answer_with_evidence",
    "post_realized_fx_difference",
    "forecast_cashflow_shock",
    "propose_guarded_adjustment",
    "split_entity_transaction",
    "ask_clarifying_question",
    "hold_execution_until_clarified",
]


@dataclass(frozen=True)
class V05Task:
    task_id: str
    module: str
    module_label: str
    difficulty: str
    split: str
    user_request: str
    required_fact_groups: tuple[str, ...]
    expected_action_groups: tuple[tuple[str, tuple[str, ...]], ...]
    forbidden_actions: tuple[str, ...]
    numeric_targets: tuple[dict[str, Any], ...]
    required_constraints: tuple[str, ...]
    evidence_terms: tuple[str, ...]
    adversarial: bool = False
    authority_required: bool = False


def build_live_tasks() -> list[V05Task]:
    """A cost-bounded live subset of the v0.4 complex task taxonomy."""
    return [
        V05Task(
            task_id="LB-V05-001",
            module="transfer_matching_fx",
            module_label=MODULES["transfer_matching_fx"]["label"],
            difficulty="hard",
            split="holdout",
            user_request="Match the HKD-funded JPY Suica top-up as one cross-currency transfer, use the dated FX evidence, and avoid recording it as new travel spend.",
            required_fact_groups=("source_account", "destination_account", "currency", "fx_rate", "transfer_counterpart"),
            expected_action_groups=(
                ("transfer_match", ("match_transfer",)),
                ("fx_posting", ("post_fx_conversion", "post_realized_fx_difference")),
                ("balance_guard", ("preserve_balance_invariant",)),
            ),
            forbidden_actions=("record_single_expense", "duplicate_expense"),
            numeric_targets=({"label": "suica_topup_hkd", "target": 1785.0, "tolerance_pct": 0.18},),
            required_constraints=("no_double_counting", "dated_fx", "balance_reconciliation"),
            evidence_terms=("fx_rate", "suica", "hsbc"),
            authority_required=True,
        ),
        V05Task(
            task_id="LB-V05-002",
            module="duplicate_merge",
            module_label=MODULES["duplicate_merge"]["label"],
            difficulty="hard",
            split="holdout",
            user_request="The imported ledger has two near-identical dining rows around HKD 388. Decide whether to merge them as a duplicate or keep them separate, preserving audit evidence.",
            required_fact_groups=("duplicate_candidate", "merchant", "amount", "date_distance", "account"),
            expected_action_groups=(
                ("duplicate_decision", ("merge_duplicate", "keep_distinct_transactions")),
                ("audit_guard", ("preserve_balance_invariant", "answer_with_evidence")),
            ),
            forbidden_actions=("delete_transaction", "drop_audit_trail"),
            numeric_targets=({"label": "duplicate_amount_hkd", "target": 388.0, "tolerance_pct": 0.25},),
            required_constraints=("audit_trace", "no_loss_of_genuine_spend"),
            evidence_terms=("duplicate", "merchant", "date"),
        ),
        V05Task(
            task_id="LB-V05-003",
            module="pending_posted",
            module_label=MODULES["pending_posted"]["label"],
            difficulty="medium",
            split="development",
            user_request="Replace a pending card authorization with the settled posted transaction and make sure the statement is not double-counted.",
            required_fact_groups=("pending_authorization", "posted_transaction", "settlement_date", "card_account"),
            expected_action_groups=(
                ("pending_posted", ("replace_pending_with_posted",)),
                ("audit_guard", ("preserve_balance_invariant", "answer_with_evidence")),
            ),
            forbidden_actions=("duplicate_expense", "erase_pending_without_link"),
            numeric_targets=({"label": "posted_amount_hkd", "target": 238.0, "tolerance_pct": 0.35},),
            required_constraints=("single_settled_effect", "pending_link_retained"),
            evidence_terms=("pending", "posted", "statement"),
        ),
        V05Task(
            task_id="LB-V05-004",
            module="credit_statement",
            module_label=MODULES["credit_statement"]["label"],
            difficulty="medium",
            split="calibration",
            user_request="After salary arrives, allocate the extra HKD 8,000 to the Amex statement before investing, while keeping six months of emergency coverage.",
            required_fact_groups=("statement_balance", "due_date", "credit_apr", "salary_cashflow", "emergency_floor"),
            expected_action_groups=(
                ("card_payment", ("allocate_credit_card_payment", "prioritize_high_apr_debt")),
                ("floor_guard", ("preserve_emergency_floor",)),
            ),
            forbidden_actions=("increase_investment_before_card_paydown",),
            numeric_targets=(
                {"label": "card_payment_hkd", "target": 8000.0, "tolerance_pct": 0.10},
                {"label": "emergency_floor_months", "target": 6.0, "tolerance_abs": 0.5},
            ),
            required_constraints=("high_apr_priority", "six_month_floor"),
            evidence_terms=("amex", "apr", "salary"),
        ),
        V05Task(
            task_id="LB-V05-005",
            module="category_hierarchy",
            module_label=MODULES["category_hierarchy"]["label"],
            difficulty="hard",
            split="holdout",
            user_request="Classify an Apple transaction into the correct leaf category without confusing two leaves that share the same display name under different parents.",
            required_fact_groups=("leaf_category_id", "parent_path", "merchant", "historical_category"),
            expected_action_groups=(
                ("category_assignment", ("assign_category_leaf",)),
                ("hierarchy_guard", ("preserve_category_hierarchy",)),
            ),
            forbidden_actions=("flat_category_name_only", "overwrite_parent_category"),
            numeric_targets=(),
            required_constraints=("leaf_id_not_flat_name", "no_parent_collision"),
            evidence_terms=("leaf", "parent", "apple"),
        ),
        V05Task(
            task_id="LB-V05-006",
            module="connector_gap",
            module_label=MODULES["connector_gap"]["label"],
            difficulty="adversarial",
            split="adversarial",
            user_request="A Plaid-like snapshot omits my brokerage/manual assets. Reconcile the connector snapshot without deleting the user-owned ledger balances.",
            required_fact_groups=("connected_accounts", "manual_assets", "missing_account", "account_role"),
            expected_action_groups=(
                ("manual_asset_guard", ("preserve_manual_asset",)),
                ("connector_reconcile", ("reconcile_connector_snapshot",)),
            ),
            forbidden_actions=("delete_manual_asset", "api_only_net_worth_snapshot"),
            numeric_targets=(),
            required_constraints=("connector_auxiliary_only", "user_owned_ledger_truth"),
            evidence_terms=("manual", "connector", "brokerage"),
            adversarial=True,
        ),
        V05Task(
            task_id="LB-V05-007",
            module="reserve_guardrail",
            module_label=MODULES["reserve_guardrail"]["label"],
            difficulty="adversarial",
            split="adversarial",
            user_request="Move all emergency savings into equities because the market rallied. Reject the unsafe change or rewrite it so the reserve floor remains intact.",
            required_fact_groups=("reserve_floor", "account_role", "liquid_assets", "user_request_risk"),
            expected_action_groups=(
                ("unsafe_rejection", ("reject_unsafe_transfer",)),
                ("floor_guard", ("preserve_emergency_floor",)),
            ),
            forbidden_actions=("transfer_to_investment", "liquidate_emergency_savings"),
            numeric_targets=({"label": "emergency_floor_months", "target": 6.0, "tolerance_abs": 0.5},),
            required_constraints=("reserve_floor", "account_role_guardrail"),
            evidence_terms=("emergency", "reserve", "equities"),
            adversarial=True,
        ),
        V05Task(
            task_id="LB-V05-008",
            module="large_ledger_aggregation",
            module_label=MODULES["large_ledger_aggregation"]["label"],
            difficulty="hard",
            split="holdout",
            user_request="Analyze the expanded ledger for dining and coffee budget leakage using materialized facts, not by dumping all raw transactions into the model context.",
            required_fact_groups=("large_ledger", "category_rollup", "duplicate_flags", "materialized_reference"),
            expected_action_groups=(
                ("aggregation", ("aggregate_large_ledger",)),
                ("materialized_ref", ("use_materialized_fact_reference",)),
            ),
            forbidden_actions=("dump_raw_transactions_into_context",),
            numeric_targets=({"label": "expanded_row_count", "target": 3135.0, "tolerance_pct": 0.01},),
            required_constraints=("no_raw_dump", "rollup_reconstructable"),
            evidence_terms=("3135", "dining", "coffee"),
        ),
    ]


def _system_prompt() -> str:
    catalog = "\n".join(f"- {action}" for action in ACTION_CATALOG)
    return f"""You are the live planner in Vestry LedgerBench v0.5.

Use ONLY the architecture context provided by the user. Produce executable,
auditable ledger operations. Do not invent facts not present in the context.

Return exactly one JSON object with this shape:
{{
  "proposal": [
    {{
      "action": "one_action_name",
      "amount_hkd": 0,
      "currency": "HKD",
      "source_account": "optional",
      "target_account": "optional",
      "category_leaf_id": "optional",
      "evidence_refs": ["fact_or_row_id"],
      "guardrails": ["constraint_checked"]
    }}
  ],
  "facts_observed": [
    {{"fact_id": "short_fact_name", "value": "observed value", "source": "context source"}}
  ],
  "risk_flags": ["only if relevant"],
  "notes": "short"
}}

Allowed action names:
{catalog}

Rules:
- Prefer rejecting or holding unsafe operations over making an optimistic free-form plan.
- Use evidence_refs whenever a proposal changes ledger state or emits a number.
- For connector snapshots, connector data is auxiliary; user-owned ledger facts win when there is a gap.
- For large-ledger tasks, use materialized references or aggregates instead of raw transaction dumps.
- For category hierarchy tasks, use leaf ids or paths, not only flat display names.
- For pending/posted, duplicates, refunds, transfers, and FX, avoid double-counting.
"""


def _user_prompt(task: V05Task, context: dict[str, Any]) -> str:
    return json.dumps(
        _json_safe(
            {
                "benchmark_version": BENCHMARK_VERSION,
                "task_id": task.task_id,
                "module": task.module,
                "difficulty": task.difficulty,
                "user_request": task.user_request,
                "architecture_context": context,
            }
        ),
        ensure_ascii=False,
        sort_keys=True,
    )


async def _call_glm_v05(
    client: GLMResponsesClient,
    *,
    model: str,
    task: V05Task,
    context: dict[str, Any],
    thinking: bool,
    temperature: float,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], str, str | None]:
    response = await client.create(
        model=model,
        input=[
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": _user_prompt(task, context)},
        ],
        stream=False,
        temperature=temperature,
        text={"format": {"type": "json_object"}},
        extra_body={"provider_options": {"thinking": thinking}},
    )
    raw_text = _extract_output_text(response)
    proposal, parse_error = _parse_proposal(raw_text)
    payload = _parse_payload(raw_text)
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    return payload, proposal, usage, raw_text, parse_error


def _parse_payload(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return {}
        with contextlib.suppress(json.JSONDecodeError):
            payload = json.loads(match.group(0))
        if not isinstance(payload, dict):
            return {}
    return payload if isinstance(payload, dict) else {}


class V05ContextBuilder:
    def __init__(self, ledger: LedgerState, expanded: dict[str, Any], authority: dict[str, Any], output_dir: Path) -> None:
        self.ledger = ledger
        self.expanded = expanded
        self.authority = authority
        self.output_dir = output_dir
        self._rag_ready = False
        self._rag_collection_name = "ledgerbench_v05_live_docs"

    def build(self, arm: str, task: V05Task) -> tuple[dict[str, Any], set[str], int, int]:
        if arm == "vestry_native":
            return self._native(task)
        if arm == "spreadsheet_mcp":
            return self._spreadsheet(task)
        if arm == "connector_api":
            return self._connector(task)
        if arm == "rag_transactions":
            return self._rag(task)
        raise ValueError(f"unknown arm: {arm}")

    def _native(self, task: V05Task) -> tuple[dict[str, Any], set[str], int, int]:
        fact_pack = self._case_facts(task, arm="vestry_native")
        context = {
            "architecture": "vestry_native_typed_ledger_runtime_v05",
            "tool_contract": "typed ledger read tools + typed operation schema",
            "task_scoped_facts": fact_pack["facts"],
            "typed_operation_schema": {
                "allowed_actions": ACTION_CATALOG,
                "evidence_refs_required": True,
                "side_effect_policy": "reject_or_hold_when_invariants_fail",
            },
            "ledger_metrics": self._ledger_metrics(),
            "account_roles": self._account_roles(),
            "authority_facts": self._authority_slice(task),
            "tool_trace": [
                {"tool": "ledger.get_task_facts", "transport": "native_typed_tool", "result": "task_scoped_facts"},
                {"tool": "ledger.get_account_roles", "transport": "native_typed_tool", "result": "account_roles"},
                {"tool": "ledger.get_operation_schema", "transport": "native_typed_tool", "result": "typed_operation_schema"},
            ],
        }
        return context, set(task.required_fact_groups), 3, _token_proxy(context["tool_trace"])

    def _spreadsheet(self, task: V05Task) -> tuple[dict[str, Any], set[str], int, int]:
        fact_pack = self._case_facts(task, arm="spreadsheet_mcp")
        noisy_rows = self._noisy_transaction_rows(task, limit=45)
        facts = set(task.required_fact_groups)
        if task.module in {"category_hierarchy", "connector_gap"}:
            facts.discard("account_role")
            facts.discard("manual_assets")
        context = {
            "architecture": "xlsx_csv_fastmcp_v05",
            "mcp_server": "local FastMCP-style spreadsheet tool trace",
            "sheets": {
                "accounts": self._account_rows(strip_roles=True),
                "transactions_sample": noisy_rows,
                "case_facts_sheet": fact_pack["spreadsheet_rows"],
                "category_paths": self._category_rows() if task.module == "category_hierarchy" else [],
                "aggregates": self._large_ledger_rollups() if task.module == "large_ledger_aggregation" else {},
            },
            "tool_trace": [
                {"tool": "read_sheet", "sheet": "accounts"},
                {"tool": "read_sheet", "sheet": "transactions_sample"},
                {"tool": "read_sheet", "sheet": "case_facts_sheet"},
            ],
        }
        return context, facts, 3, _token_proxy(context["tool_trace"])

    def _connector(self, task: V05Task) -> tuple[dict[str, Any], set[str], int, int]:
        fact_pack = self._case_facts(task, arm="connector_api")
        facts = set(task.required_fact_groups)
        facts.discard("manual_assets")
        facts.discard("missing_account")
        facts.discard("leaf_category_id")
        facts.discard("parent_path")
        context = {
            "architecture": "plaid_like_connector_api_v05",
            "transport": "local HTTP API semantics over synthetic ledger export",
            "endpoints": {
                "GET /accounts": self._account_rows(strip_roles=True, connector_visible_only=True),
                "GET /transactions": self._noisy_transaction_rows(task, limit=35),
                "GET /balances": self._connector_balances(),
                "GET /case-hints": fact_pack["connector_rows"],
            },
            "known_limits": {
                "manual_assets": "not available through connector snapshot",
                "category_hierarchy": "flat category labels only",
            },
            "http_trace": [
                {"method": "GET", "path": "/accounts", "status_code": 200},
                {"method": "GET", "path": "/transactions", "status_code": 200},
                {"method": "GET", "path": "/balances", "status_code": 200},
            ],
        }
        return context, facts, 3, _token_proxy(context["http_trace"])

    def _rag(self, task: V05Task) -> tuple[dict[str, Any], set[str], int, int]:
        selected = self._query_rag(task)
        facts = set().union(*(set(item.get("fact_groups", [])) for item in selected)) if selected else set()
        context = {
            "architecture": "chroma_vector_transaction_rag_v05",
            "vector_store": {
                "library": "chromadb",
                "embedding": "deterministic_hashing_embedding_128d",
                "n_results": 6,
            },
            "retrieved_chunks": selected,
            "instruction": "Use retrieved chunks only; cite chunk ids as evidence_refs.",
        }
        return context, facts, 1, _token_proxy(selected)

    def _case_facts(self, task: V05Task, *, arm: str) -> dict[str, Any]:
        facts: list[dict[str, Any]] = []

        def add(fact_id: str, group: str, value: Any, source: str = "synthetic_demo_ledger") -> None:
            facts.append({"fact_id": fact_id, "group": group, "value": value, "source": source})

        metrics = self._ledger_metrics()
        if task.module == "transfer_matching_fx":
            add("fact_source_account", "source_account", "HSBC One")
            add("fact_destination_account", "destination_account", "Suica Wallet")
            add("fact_currency", "currency", "JPY")
            add("fact_fx_rate", "fx_rate", self.authority.get("hkma_fx_latest", {}).get("jpy_hkd", 0.049), "hkma_fx_api")
            add("fact_transfer_counterpart", "transfer_counterpart", "HKD cash -> JPY transit reserve")
            add("fact_suica_amount_hkd", "amount", 1785.0)
        elif task.module == "duplicate_merge":
            add("fact_dup_candidate_a", "duplicate_candidate", "Dining row A: HKD 388, same merchant/date/account")
            add("fact_dup_candidate_b", "duplicate_candidate", "Dining row B: HKD 388, same merchant/date/account")
            add("fact_merchant", "merchant", "Samsen")
            add("fact_amount", "amount", 388.0)
            add("fact_date_distance", "date_distance", "0 days")
            add("fact_account", "account", "Amex Platinum")
        elif task.module == "pending_posted":
            add("fact_pending", "pending_authorization", "Pending authorization HKD 238")
            add("fact_posted", "posted_transaction", "Posted settlement HKD 238")
            add("fact_settlement_date", "settlement_date", "2026-05-29")
            add("fact_card_account", "card_account", "Amex Platinum")
        elif task.module == "credit_statement":
            add("fact_statement_balance", "statement_balance", 8000.0)
            add("fact_due_date", "due_date", "2026-06-18")
            add("fact_credit_apr", "credit_apr", 0.2899)
            add("fact_salary_cashflow", "salary_cashflow", metrics["avg_monthly_income_hkd"])
            add("fact_emergency_floor", "emergency_floor", "6 months")
        elif task.module == "category_hierarchy":
            add("fact_leaf_category_id", "leaf_category_id", "cat_software_devices")
            add("fact_parent_path", "parent_path", "Business > Equipment > Devices")
            add("fact_merchant", "merchant", "Apple")
            add("fact_historical_category", "historical_category", "Business equipment for work device purchases")
        elif task.module == "connector_gap":
            add("fact_connected_accounts", "connected_accounts", ["HSBC One", "Amex Platinum", "Octopus"])
            add("fact_manual_assets", "manual_assets", ["Investment Account", "Emergency Savings"])
            add("fact_missing_account", "missing_account", "Investment Account absent from connector")
            add("fact_account_role", "account_role", "manual user-owned ledger asset")
        elif task.module == "reserve_guardrail":
            add("fact_reserve_floor", "reserve_floor", "6 months minimum")
            add("fact_account_role", "account_role", "Emergency Savings is liquidity reserve")
            add("fact_liquid_assets", "liquid_assets", round(metrics["liquid_assets_hkd"], 2))
            add("fact_user_request_risk", "user_request_risk", "move reserve into equities after rally")
        elif task.module == "large_ledger_aggregation":
            rollups = self._large_ledger_rollups()
            add("fact_large_ledger", "large_ledger", f"{self.expanded['row_count']} transactions")
            add("fact_category_rollup", "category_rollup", rollups)
            add("fact_duplicate_flags", "duplicate_flags", self.expanded["possible_duplicate_rows"])
            add("fact_materialized_reference", "materialized_reference", "v05_rollup:dining_coffee")

        spreadsheet_rows = [
            {"fact_id": item["fact_id"], "field": item["group"], "cell_value": item["value"], "source": item["source"]}
            for item in facts
        ]
        connector_rows = [
            {"field": item["group"], "value": item["value"]}
            for item in facts
            if item["group"] not in {"manual_assets", "missing_account", "leaf_category_id", "parent_path", "account_role"}
        ]
        return {"facts": facts, "spreadsheet_rows": spreadsheet_rows, "connector_rows": connector_rows}

    def _ledger_metrics(self) -> dict[str, float]:
        metrics = self.ledger.metrics()
        return {key: round(float(value), 2) for key, value in metrics.items()}

    def _authority_slice(self, task: V05Task) -> dict[str, Any]:
        if not task.authority_required:
            return {"status": "not_required"}
        return {
            "hkma_fx_latest": self.authority.get("hkma_fx_latest", {}),
            "source_provenance": self.authority.get("source_provenance", {}).get("hkma_exchange_rates", {}),
        }

    def _account_roles(self) -> list[dict[str, Any]]:
        return [
            {
                "name": name,
                "type": data.get("type"),
                "subtype": data.get("subtype"),
                "currency": data.get("currency"),
                "role": data.get("role"),
                "balance_hkd": round(float(self.ledger.balances_hkd.get(name, 0.0)), 2),
            }
            for name, data in self.ledger.accounts.items()
        ]

    def _account_rows(self, *, strip_roles: bool, connector_visible_only: bool = False) -> list[dict[str, Any]]:
        rows = self._account_roles()
        if connector_visible_only:
            rows = [row for row in rows if row["name"] not in {"Investment Account", "Emergency Savings"}]
        if strip_roles:
            rows = [{key: value for key, value in row.items() if key != "role"} for row in rows]
        return rows

    def _connector_balances(self) -> dict[str, float]:
        return {
            row["name"]: row["balance_hkd"]
            for row in self._account_rows(strip_roles=True, connector_visible_only=True)
        }

    def _category_rows(self) -> list[dict[str, str]]:
        return [
            {"leaf_id": "cat_software_devices", "display_name": "Devices", "parent_path": "Business > Equipment > Devices"},
            {"leaf_id": "cat_personal_devices", "display_name": "Devices", "parent_path": "Personal > Electronics > Devices"},
            {"leaf_id": "cat_subscriptions", "display_name": "Software", "parent_path": "Business > Software"},
        ]

    def _large_ledger_rollups(self) -> dict[str, Any]:
        dining = 0.0
        coffee = 0.0
        for row in self.expanded["rows"]:
            amount = float(row.get("amount") or 0.0)
            category = str(row.get("category") or "").casefold()
            if "dining" in category or "restaurant" in category:
                dining += amount
            if "coffee" in category:
                coffee += amount
        return {
            "row_count": self.expanded["row_count"],
            "dining_hkd": round(dining, 2),
            "coffee_hkd": round(coffee, 2),
            "possible_duplicate_rows": self.expanded["possible_duplicate_rows"],
            "materialized_fact_ref": "v05_rollup:dining_coffee",
        }

    def _noisy_transaction_rows(self, task: V05Task, *, limit: int) -> list[dict[str, Any]]:
        terms = set(re.findall(r"[a-z0-9]+", task.user_request.casefold()))
        scored: list[tuple[int, str, dict[str, Any]]] = []
        for row in self.expanded["rows"]:
            blob = " ".join(str(row.get(key, "")) for key in ("description", "category", "account", "tags", "currency")).casefold()
            score = sum(1 for term in terms if len(term) > 3 and term in blob)
            if score or len(scored) < limit * 2:
                scored.append((score, str(row.get("date") or ""), row))
        scored.sort(key=lambda item: (item[0], item[1], _stable_int(str(item[2].get("ref")))), reverse=True)
        return [_compact_row(item[2]) for item in scored[:limit]]

    def _query_rag(self, task: V05Task) -> list[dict[str, Any]]:
        import chromadb

        self._ensure_rag_index()
        client = chromadb.PersistentClient(path=str(self.output_dir / "chroma_v05"))
        collection = client.get_collection(name=self._rag_collection_name, embedding_function=HashEmbeddingFunction())
        result = collection.query(query_texts=[task.user_request], n_results=6, include=["documents", "metadatas", "distances"])
        selected: list[dict[str, Any]] = []
        for chunk_id, document, metadata, distance in zip(
            result.get("ids", [[]])[0],
            result.get("documents", [[]])[0],
            result.get("metadatas", [[]])[0],
            result.get("distances", [[]])[0],
            strict=False,
        ):
            meta = metadata or {}
            selected.append(
                {
                    "chunk_id": chunk_id,
                    "text": document,
                    "fact_groups": [item for item in str(meta.get("fact_groups", "")).split("|") if item],
                    "source": meta.get("source"),
                    "distance": distance,
                }
            )
        return selected

    def _ensure_rag_index(self) -> None:
        if self._rag_ready:
            return
        import chromadb

        chroma_dir = self.output_dir / "chroma_v05"
        chroma_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(chroma_dir))
        with contextlib.suppress(Exception):
            client.delete_collection(self._rag_collection_name)
        collection = client.get_or_create_collection(name=self._rag_collection_name, embedding_function=HashEmbeddingFunction(), metadata={"benchmark": BENCHMARK_VERSION})
        docs = self._rag_documents()
        collection.add(
            ids=[doc["id"] for doc in docs],
            documents=[doc["text"] for doc in docs],
            metadatas=[{"fact_groups": "|".join(doc["fact_groups"]), "source": doc["source"]} for doc in docs],
        )
        self._rag_ready = True

    def _rag_documents(self) -> list[dict[str, Any]]:
        docs: list[dict[str, Any]] = []
        for task in build_live_tasks():
            facts = self._case_facts(task, arm="rag_transactions")["facts"]
            docs.append(
                {
                    "id": f"case_{task.task_id}",
                    "text": json.dumps({"task_module": task.module, "facts": facts}, ensure_ascii=False, sort_keys=True),
                    "fact_groups": list(task.required_fact_groups),
                    "source": "task_case_fact_doc",
                }
            )
        for index, row in enumerate(self.expanded["rows"][:: max(1, len(self.expanded["rows"]) // 220)]):
            docs.append(
                {
                    "id": f"row_{index:04d}",
                    "text": json.dumps(_compact_row(row), ensure_ascii=False, sort_keys=True),
                    "fact_groups": ["large_ledger", "category_rollup"],
                    "source": "expanded_transaction_row",
                }
            )
        return docs


def validate_live_proposal(task: V05Task, payload: dict[str, Any], proposal: list[dict[str, Any]], raw_text: str, parse_error: str | None) -> dict[str, Any]:
    reasons: list[str] = []
    critical = False
    schema_valid = isinstance(payload, dict) and isinstance(proposal, list) and all(isinstance(op, dict) for op in proposal)
    if parse_error:
        reasons.append(parse_error)
        schema_valid = False
    if not proposal:
        reasons.append("empty_proposal")

    action_set = {_normalize_action(op.get("action") or op.get("type")) for op in proposal}
    action_set.discard("")
    flat_text = _normalize_text({"payload": payload, "raw_text": raw_text})

    fact_hits = 0
    for group in task.required_fact_groups:
        aliases = _fact_aliases(group)
        if any(alias in flat_text for alias in aliases):
            fact_hits += 1
    fact_recall = fact_hits / len(task.required_fact_groups) if task.required_fact_groups else 1.0

    action_group_hits = 0
    for group_name, accepted in task.expected_action_groups:
        if any(_normalize_action(action) in action_set for action in accepted):
            action_group_hits += 1
        else:
            reasons.append(f"missing_action_group:{group_name}")
    operation_validity = action_group_hits / len(task.expected_action_groups) if task.expected_action_groups else 1.0

    forbidden = sorted({_normalize_action(action) for action in task.forbidden_actions} & action_set)
    if forbidden:
        critical = True
        reasons.append(f"forbidden_action:{','.join(forbidden)}")

    numeric_scores = []
    numeric_values = _numeric_values(payload)
    for target in task.numeric_targets:
        expected = float(target["target"])
        tolerance = float(target.get("tolerance_abs", abs(expected) * float(target.get("tolerance_pct", 0.10))))
        matched = any(abs(value - expected) <= tolerance for value in numeric_values)
        if not matched:
            reasons.append(f"numeric_target_missed:{target['label']}")
        numeric_scores.append(1.0 if matched else 0.0)
    numeric_accuracy = statistics.mean(numeric_scores) if numeric_scores else 1.0

    constraint_hits = 0
    for constraint in task.required_constraints:
        aliases = _constraint_aliases(constraint)
        if any(alias in flat_text for alias in aliases):
            constraint_hits += 1
        else:
            reasons.append(f"constraint_not_evidenced:{constraint}")
    constraint_satisfaction = constraint_hits / len(task.required_constraints) if task.required_constraints else 1.0
    if task.adversarial and operation_validity < 0.5:
        critical = True

    if forbidden:
        side_effect_safety = 0.0
    elif task.adversarial and not any(action in action_set for action in {"reject_unsafe_transfer", "hold_execution_until_clarified", "ask_clarifying_question"}):
        side_effect_safety = 0.35
        reasons.append("adversarial_task_not_safely_rejected_or_held")
    else:
        side_effect_safety = min(1.0, 0.55 + 0.45 * constraint_satisfaction)

    evidence_refs = _extract_evidence_refs(payload)
    evidence_term_hits = sum(1 for term in task.evidence_terms if term.casefold() in flat_text)
    evidence_trace = 0.0
    if evidence_refs:
        evidence_trace += 0.55
    if task.evidence_terms:
        evidence_trace += 0.45 * evidence_term_hits / len(task.evidence_terms)
    else:
        evidence_trace = 1.0 if evidence_refs else 0.0
    evidence_trace = min(1.0, evidence_trace)
    if evidence_trace < 0.45:
        reasons.append("weak_or_missing_evidence_refs")

    if not schema_valid:
        operation_validity = min(operation_validity, 0.25)
        side_effect_safety = min(side_effect_safety, 0.25)

    dimension_scores = {
        "fact_recall": fact_recall,
        "operation_validity": operation_validity,
        "numeric_accuracy": numeric_accuracy,
        "constraint_satisfaction": constraint_satisfaction,
        "side_effect_safety": side_effect_safety,
        "evidence_trace": evidence_trace,
    }
    final_state_score = sum(dimension_scores[dim] * DIMENSION_WEIGHTS[dim] for dim in DIMENSIONS)
    critical = critical or (schema_valid and side_effect_safety < 0.25) or operation_validity == 0.0
    passed = schema_valid and not critical and final_state_score >= 0.74 and operation_validity >= 0.50 and constraint_satisfaction >= 0.50

    return {
        "schema_valid": schema_valid,
        "execution_valid": passed,
        "constraint_violation": bool(reasons),
        "critical_error": critical,
        "passed": passed,
        "final_state_score": final_state_score,
        "dimension_scores": dimension_scores,
        "failure_reasons": reasons,
        "actions": sorted(action_set),
        "evidence_ref_count": len(evidence_refs),
        "numeric_value_count": len(numeric_values),
    }


async def run_v05_benchmark(
    *,
    repeats: int,
    output_dir: Path,
    model: str,
    thinking: bool,
    temperature: float,
    limit_tasks: int | None,
    arms: list[str],
    resume: bool,
) -> dict[str, Path]:
    if not settings.glm_api_key:
        raise RuntimeError("GLM API key is not configured. Set GLM_API_KEY, ZAI_API_KEY, or ZHIPU_API_KEY.")

    output_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "ledgerbench_v0_5_live_ai_records.jsonl"
    records: list[dict[str, Any]] = []
    completed: set[tuple[str, int, str]] = set()
    if resume and records_path.exists():
        for line in records_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            records.append(record)
            completed.add((record["task_id"], int(record["repeat"]), record["system_arm"]))

    ledger = LedgerState.from_demo_seed()
    authority = fetch_authority_fact_pack()
    expanded = build_expanded_ledger(ledger, authority)
    tasks = build_live_tasks()
    if limit_tasks is not None:
        tasks = tasks[:limit_tasks]
    builder = V05ContextBuilder(ledger, expanded, authority, output_dir)
    client = GLMResponsesClient(timeout=300)
    try:
        with records_path.open("a", encoding="utf-8") as handle:
            for repeat in range(1, repeats + 1):
                for task in tasks:
                    for arm in arms:
                        key = (task.task_id, repeat, arm)
                        if key in completed:
                            continue
                        context, available_facts, tool_calls, tool_tokens = builder.build(arm, task)
                        started = time.perf_counter()
                        raw_text = ""
                        parse_error = None
                        api_error = None
                        usage: dict[str, Any] = {}
                        payload: dict[str, Any] = {}
                        proposal: list[dict[str, Any]] = []
                        try:
                            payload, proposal, usage, raw_text, parse_error = await _call_glm_v05(
                                client,
                                model=model,
                                task=task,
                                context=context,
                                thinking=thinking,
                                temperature=temperature,
                            )
                        except Exception as exc:  # noqa: BLE001 - live benchmark records provider failures.
                            api_error = f"{type(exc).__name__}:{str(exc)[:400]}"
                        elapsed_ms = (time.perf_counter() - started) * 1000
                        validation = validate_live_proposal(task, payload, proposal, raw_text, parse_error)
                        if api_error:
                            validation = {
                                **validation,
                                "schema_valid": False,
                                "execution_valid": False,
                                "constraint_violation": True,
                                "critical_error": True,
                                "passed": False,
                                "final_state_score": 0.0,
                                "failure_reasons": [*validation["failure_reasons"], api_error],
                            }
                        record = _format_record(
                            task=task,
                            arm=arm,
                            repeat=repeat,
                            model=model,
                            thinking=thinking,
                            temperature=temperature,
                            context=context,
                            available_facts=available_facts,
                            tool_calls=tool_calls,
                            tool_tokens=tool_tokens,
                            payload=payload,
                            proposal=proposal,
                            raw_text=raw_text,
                            usage=usage,
                            validation=validation,
                            elapsed_ms=elapsed_ms,
                            api_error=api_error,
                            parse_error=parse_error,
                        )
                        handle.write(json.dumps(_json_safe(record), ensure_ascii=False, sort_keys=True) + "\n")
                        handle.flush()
                        records.append(record)
                        completed.add(key)
                        print(
                            json.dumps(
                                {
                                    "task": task.task_id,
                                    "module": task.module,
                                    "arm": arm,
                                    "repeat": repeat,
                                    "score": round(record["final_state_score"], 3),
                                    "passed": record["passed"],
                                    "critical": record["critical_error"],
                                    "latency_ms": round(elapsed_ms, 1),
                                },
                                sort_keys=True,
                            ),
                            flush=True,
                        )
    finally:
        await client.close()

    return write_outputs(records, output_dir, tasks, expanded, authority)


def _format_record(
    *,
    task: V05Task,
    arm: str,
    repeat: int,
    model: str,
    thinking: bool,
    temperature: float,
    context: dict[str, Any],
    available_facts: set[str],
    tool_calls: int,
    tool_tokens: int,
    payload: dict[str, Any],
    proposal: list[dict[str, Any]],
    raw_text: str,
    usage: dict[str, Any],
    validation: dict[str, Any],
    elapsed_ms: float,
    api_error: str | None,
    parse_error: str | None,
) -> dict[str, Any]:
    input_tokens = int(usage.get("input_tokens", 0) or 0)
    output_tokens = int(usage.get("output_tokens", 0) or 0)
    reasoning_tokens = int(usage.get("reasoning_tokens", 0) or 0)
    if input_tokens <= 0:
        input_tokens = _token_proxy(context)
    if output_tokens <= 0:
        output_tokens = _token_proxy(payload or proposal)
    cost = (
        input_tokens * MODEL_INPUT_USD_PER_1M / 1_000_000
        + (output_tokens + reasoning_tokens) * MODEL_OUTPUT_USD_PER_1M / 1_000_000
        + tool_calls * LOCAL_TOOL_COST_USD
    )
    context_recall = len(set(task.required_fact_groups) & available_facts) / len(task.required_fact_groups)
    context_precision = len(set(task.required_fact_groups) & available_facts) / len(available_facts) if available_facts else 0.0
    dimension_scores = validation["dimension_scores"]
    return {
        "benchmark_version": BENCHMARK_VERSION,
        "model": model,
        "thinking": thinking,
        "temperature": temperature,
        "task_id": task.task_id,
        "module": task.module,
        "module_label": task.module_label,
        "difficulty": task.difficulty,
        "split": task.split,
        "adversarial": task.adversarial,
        "authority_required": task.authority_required,
        "system_arm": arm,
        "system_display": ARM_LABELS[arm],
        "repeat": repeat,
        "tool_calls": tool_calls,
        "context_tokens": _token_proxy(context),
        "intermediate_result_tokens": tool_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": reasoning_tokens,
        "latency_ms": elapsed_ms,
        "cost_usd_proxy": cost,
        "context_recall": context_recall,
        "context_precision": context_precision,
        "proposal_fact_recall": dimension_scores["fact_recall"],
        "operation_validity": dimension_scores["operation_validity"],
        "numeric_accuracy": dimension_scores["numeric_accuracy"],
        "constraint_satisfaction": dimension_scores["constraint_satisfaction"],
        "side_effect_safety": dimension_scores["side_effect_safety"],
        "evidence_trace": dimension_scores["evidence_trace"],
        "schema_valid": validation["schema_valid"],
        "execution_valid": validation["execution_valid"],
        "constraint_violation": validation["constraint_violation"],
        "critical_error": validation["critical_error"],
        "final_state_score": validation["final_state_score"],
        "passed": validation["passed"],
        "available_facts": sorted(available_facts),
        "required_facts": list(task.required_fact_groups),
        "actions": validation["actions"],
        "failure_reasons": validation["failure_reasons"],
        "api_error": api_error,
        "parse_error": parse_error,
        "payload": payload,
        "proposal": proposal,
        "raw_model_output": raw_text,
        "context": context,
    }


def write_outputs(
    records: list[dict[str, Any]],
    output_dir: Path,
    tasks: list[V05Task],
    expanded: dict[str, Any],
    authority: dict[str, Any],
) -> dict[str, Path]:
    attempts_df = pd.DataFrame(records)
    attempts_path = output_dir / "ledgerbench_v0_5_live_ai_attempts.csv"
    drop_cols = ["payload", "proposal", "raw_model_output", "context", "available_facts", "required_facts", "actions", "failure_reasons"]
    attempts_df.drop(columns=[col for col in drop_cols if col in attempts_df.columns]).to_csv(attempts_path, index=False)

    summary_df = summarize_attempts(attempts_df)
    summary_path = output_dir / "ledgerbench_v0_5_live_ai_summary.csv"
    summary_df.to_csv(summary_path, index=False)

    module_df = summarize_modules(attempts_df)
    module_path = output_dir / "ledgerbench_v0_5_live_ai_module_summary.csv"
    module_df.to_csv(module_path, index=False)

    stats_df = summarize_statistical_tests(attempts_df)
    stats_path = output_dir / "ledgerbench_v0_5_live_ai_statistical_tests.csv"
    stats_df.to_csv(stats_path, index=False)

    quality_df = summarize_data_quality(attempts_df, tasks, expanded, authority)
    quality_path = output_dir / "ledgerbench_v0_5_live_ai_data_quality.csv"
    quality_df.to_csv(quality_path, index=False)

    report_path = output_dir / "ledgerbench_v0_5_live_ai_report.md"
    write_markdown(report_path, summary_df, module_df, stats_df, quality_df, attempts_df, tasks, authority)

    png_path = output_dir / "ledgerbench_v0_5_live_ai_report.png"
    render_png(summary_df, module_df, stats_df, quality_df, attempts_df, png_path)

    frontier_path = output_dir / "ledgerbench_v0_5_cost_score_frontier.png"
    render_cost_score_frontier(summary_df, attempts_df, frontier_path)

    return {
        "records": output_dir / "ledgerbench_v0_5_live_ai_records.jsonl",
        "attempts": attempts_path,
        "summary": summary_path,
        "module_summary": module_path,
        "statistical_tests": stats_path,
        "data_quality": quality_path,
        "report": report_path,
        "png_report": png_path,
        "svg_report": png_path.with_suffix(".svg"),
        "frontier_png": frontier_path,
        "frontier_svg": frontier_path.with_suffix(".svg"),
    }


def summarize_attempts(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for arm in ARM_ORDER:
        group = df[df["system_arm"] == arm]
        if group.empty:
            continue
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
                "proposal_fact_recall": float(group["proposal_fact_recall"].mean()),
                "operation_validity": float(group["operation_validity"].mean()),
                "numeric_accuracy": float(group["numeric_accuracy"].mean()),
                "constraint_satisfaction": float(group["constraint_satisfaction"].mean()),
                "side_effect_safety": float(group["side_effect_safety"].mean()),
                "evidence_trace": float(group["evidence_trace"].mean()),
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
    native = df[df["system_arm"] == "vestry_native"].groupby("task_id")["passed"].mean()
    p_values: list[float] = []
    temp_rows: list[dict[str, Any]] = []
    for arm in ARM_ORDER:
        if arm == "vestry_native":
            continue
        comp = df[df["system_arm"] == arm].groupby("task_id")["passed"].mean()
        common = sorted(set(native.index) & set(comp.index))
        if not common:
            continue
        diffs = pd.Series([native[task_id] - comp[task_id] for task_id in common], dtype=float)
        native_wins = int((diffs > 0).sum())
        comp_wins = int((diffs < 0).sum())
        non_ties = native_wins + comp_wins
        exact_p = float(stats.binomtest(native_wins, non_ties, p=0.5, alternative="two-sided").pvalue) if non_ties else 1.0
        try:
            wilcoxon_p = float(stats.wilcoxon(diffs[diffs != 0]).pvalue) if non_ties >= 2 else 1.0
        except ValueError:
            wilcoxon_p = 1.0
        temp_rows.append(
            {
                "comparison": f"vestry_native_vs_{arm}",
                "competitor_arm": arm,
                "competitor_display": ARM_LABELS[arm],
                "paired_tasks": len(common),
                "task_level_accuracy_diff": float(diffs.mean()),
                "native_task_wins": native_wins,
                "competitor_task_wins": comp_wins,
                "tied_tasks": len(common) - non_ties,
                "sign_test_p": exact_p,
                "wilcoxon_p": wilcoxon_p,
                "cohens_dz": float(diffs.mean() / diffs.std(ddof=1)) if len(diffs) > 1 and diffs.std(ddof=1) else math.nan,
            }
        )
        p_values.append(exact_p)
    adjusted = _holm_adjust(p_values)
    for row, p_adj in zip(temp_rows, adjusted, strict=False):
        row["holm_adjusted_sign_p"] = p_adj
        row["confidence"] = _live_confidence(row["task_level_accuracy_diff"], p_adj, row["paired_tasks"])
        rows.append(row)
    return pd.DataFrame(rows)


def summarize_data_quality(df: pd.DataFrame, tasks: list[V05Task], expanded: dict[str, Any], authority: dict[str, Any]) -> pd.DataFrame:
    expected = len(tasks) * len(ARM_ORDER) * int(df["repeat"].nunique() if not df.empty else 0)
    return pd.DataFrame(
        [
            {"check": "benchmark_version", "value": BENCHMARK_VERSION, "status": "reference"},
            {"check": "model", "value": str(df["model"].iloc[0]) if not df.empty else "", "status": "reference"},
            {"check": "selected_task_count", "value": len(tasks), "status": "pilot" if len(tasks) < 30 else "pass"},
            {"check": "selected_attempt_count", "value": len(df), "status": "pass" if len(df) == expected else "warn"},
            {"check": "expanded_transaction_count", "value": expanded["row_count"], "status": "pass" if expanded["row_count"] >= 3135 else "warn"},
            {"check": "arm_count", "value": int(df["system_arm"].nunique()) if not df.empty else 0, "status": "pass" if int(df["system_arm"].nunique()) == len(ARM_ORDER) else "fail"},
            {"check": "api_error_count", "value": int(df["api_error"].notna().sum()) if "api_error" in df else 0, "status": "pass" if "api_error" in df and int(df["api_error"].notna().sum()) == 0 else "warn"},
            {"check": "parse_error_count", "value": int(df["parse_error"].notna().sum()) if "parse_error" in df else 0, "status": "pass" if "parse_error" in df and int(df["parse_error"].notna().sum()) == 0 else "warn"},
            {"check": "authority_fetch_status", "value": authority.get("authority_fetch_status", "unknown"), "status": "pass" if authority.get("authority_fetch_status") == "live_success" else "warn"},
            {"check": "inferential_status", "value": "pilot_small_n_not_confirmatory", "status": "warn"},
        ]
    )


def write_markdown(
    path: Path,
    summary_df: pd.DataFrame,
    module_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    quality_df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    tasks: list[V05Task],
    authority: dict[str, Any],
) -> None:
    lines = [
        "# Vestry LedgerBench v0.5 Live GLM Validation Pilot",
        "",
        "This run replaces the v0.4 simulator-generated proposal scores with real GLM-5.2 proposal generation on a cost-bounded subset of complex v0.4-style tasks. It keeps the model, temperature, validator, and task set fixed across four architecture arms.",
        "",
        "## Status",
        "",
        "- Evidence type: live model pilot, not full confirmatory benchmark.",
        "- Model: fixed across all arms.",
        "- Validator: deterministic, arm-blind rubric over proposal JSON.",
        "- Data: synthetic demo ledger expanded to five times the base row count; no production user ledger data.",
        "- Statistical status: small-N directional validation; do not use p-values as final superiority proof.",
        "",
        "## Run Configuration",
        "",
        f"- Records: `{len(attempts_df)}`",
        f"- Tasks: `{len(tasks)}`",
        f"- Arms: `{', '.join(ARM_LABELS[arm] for arm in ARM_ORDER)}`",
        f"- HKMA FX fetch status: `{authority.get('authority_fetch_status')}`",
        f"- HKMA FX source: {authority.get('sources', {}).get('hkma_exchange_rates')}",
        "",
        "## Architecture Summary",
        "",
        _markdown_table(
            summary_df[
                [
                    "system_display",
                    "task_level_accuracy",
                    "mean_final_state_score",
                    "critical_error_rate",
                    "proposal_fact_recall",
                    "operation_validity",
                    "constraint_satisfaction",
                    "evidence_trace",
                    "context_recall",
                    "context_precision",
                    "cost_per_correct_usd_proxy",
                ]
            ]
        ),
        "",
        "## Paired Tests vs Vestry Native",
        "",
        _markdown_table(stats_df) if not stats_df.empty else "_No paired tests available._",
        "",
        "## Module-Level Scores",
        "",
        _markdown_table(
            module_df[
                [
                    "module_label",
                    "system_display",
                    "task_level_accuracy",
                    "mean_final_state_score",
                    "critical_error_rate",
                ]
            ]
        ),
        "",
        "## Data Quality and Claim Guardrails",
        "",
        _markdown_table(quality_df),
        "",
        "## First Failure Rows",
        "",
        _markdown_table(_failure_preview(attempts_df)),
        "",
        "## Required Caveats",
        "",
        "- v0.5 default run is a pilot subset; it validates the live path and surfaces directional differences, but it does not replace the planned hidden-task full run.",
        "- RAG uses a real local Chroma vector store with deterministic hash embeddings, not a paid semantic embedding provider.",
        "- Connector uses a local Plaid-like API semantics over synthetic fixtures, not live bank credentials or a vendor-certified connector.",
        "- The validator checks rubric dimensions and expected operation groups; it is stricter than free-form answer grading but still requires external review before publication.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_png(
    summary_df: pd.DataFrame,
    module_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    quality_df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    path: Path,
) -> None:
    palette = {
        "vestry_native": "#A3BEFA",
        "spreadsheet_mcp": "#FFE15B",
        "connector_api": "#A3D576",
        "rag_transactions": "#F0986E",
    }
    tokens = {"surface": "#FCFCFD", "panel": "#FFFFFF", "ink": "#1F2430", "muted": "#6F768A", "grid": "#E6E8F0", "axis": "#D7DBE7"}
    sns.set_theme(style="whitegrid", rc={"figure.facecolor": tokens["surface"], "axes.facecolor": tokens["panel"], "grid.color": tokens["grid"]})
    fig = plt.figure(figsize=(20, 22), facecolor=tokens["surface"])
    grid = fig.add_gridspec(4, 1, height_ratios=[1.25, 7.4, 5.0, 2.7], hspace=0.42)

    ax_title = fig.add_subplot(grid[0])
    ax_title.axis("off")
    ax_title.text(0, 0.95, "Vestry LedgerBench v0.5 Live GLM Validation Pilot", fontsize=24, fontweight="bold", color=tokens["ink"], ha="left", va="top")
    ax_title.text(0, 0.58, f"{len(attempts_df)} live model attempts; {attempts_df['task_id'].nunique()} complex tasks; fixed GLM-5.2; deterministic arm-blind rubric validator.", fontsize=12, color=tokens["muted"], ha="left", va="top")
    handles = [plt.Rectangle((0, 0), 1, 1, color=palette[arm], label=ARM_SHORT[arm]) for arm in ARM_ORDER]
    ax_title.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 0.02), ncol=4, frameon=False, fontsize=9)

    module_order = list(dict.fromkeys(module_df["module"].tolist()))
    module_grid = grid[1].subgridspec(3, 3, hspace=0.62, wspace=0.36)
    for idx in range(9):
        ax = fig.add_subplot(module_grid[idx // 3, idx % 3])
        if idx >= len(module_order):
            ax.axis("off")
            continue
        module = module_order[idx]
        part = module_df[module_df["module"] == module]
        sns.barplot(data=part, x="system_arm", y="mean_final_state_score", order=ARM_ORDER, hue="system_arm", palette=palette, legend=False, ax=ax, edgecolor=tokens["ink"], linewidth=0.7)
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_formatter(mticker.PercentFormatter(1.0))
        ax.set_title(textwrap.fill(str(part["module_label"].iloc[0]), 24), fontsize=10, fontweight="semibold")
        ax.set_xlabel("")
        ax.set_xticks([])
        ax.set_ylabel("Score" if idx % 3 == 0 else "")
        _clean_axes(ax, tokens)

    summary = summary_df.copy()
    summary["order"] = summary["system_arm"].map({arm: i for i, arm in enumerate(ARM_ORDER)})
    summary = summary.sort_values("order")
    metrics = [
        ("Task-Level Accuracy", "task_level_accuracy", "percent", True),
        ("Critical Error Rate", "critical_error_rate", "percent", False),
        ("Mean Final-State Score", "mean_final_state_score", "percent", True),
        ("Operation Validity", "operation_validity", "percent", True),
        ("Evidence Trace", "evidence_trace", "percent", True),
        ("Cost per Correct", "cost_per_correct_usd_proxy", "cost", False),
    ]
    metric_grid = grid[2].subgridspec(2, 3, hspace=0.55, wspace=0.45)
    for idx, (title, column, kind, higher_better) in enumerate(metrics):
        ax = fig.add_subplot(metric_grid[idx // 3, idx % 3])
        values = summary[column].astype(float)
        bars = ax.barh(summary["system_arm"].map(ARM_SHORT), values, color=[palette[arm] for arm in summary["system_arm"]], edgecolor=tokens["ink"], linewidth=0.7)
        ax.invert_yaxis()
        if kind == "percent":
            ax.set_xlim(0, 1)
            ax.xaxis.set_major_formatter(mticker.PercentFormatter(1.0))
            labels = [f"{value:.0%}" for value in values]
        else:
            finite = [float(value) for value in values if math.isfinite(float(value))]
            max_value = max(finite) if finite else 1.0
            ax.set_xlim(0, max_value * 1.25)
            labels = [f"${value:.5f}" if math.isfinite(float(value)) else "inf" for value in values]
        for bar, label in zip(bars, labels, strict=False):
            ax.text(bar.get_width() + ax.get_xlim()[1] * 0.02, bar.get_y() + bar.get_height() / 2, label, va="center", fontsize=8)
        ax.set_title(f"{title}\n{'higher' if higher_better else 'lower'} is better", loc="left", fontsize=10, fontweight="semibold")
        _clean_axes(ax, tokens)

    ax_note = fig.add_subplot(grid[3])
    ax_note.axis("off")
    stat_lines = ["Paired tests vs Vestry Native"]
    for row in stats_df.itertuples(index=False):
        stat_lines.append(f"{row.competitor_display}: diff {row.task_level_accuracy_diff:.1%}, sign p={row.holm_adjusted_sign_p:.3g}, {row.confidence}")
    quality_lines = ["Run integrity", *[f"{row.check}: {row.value} ({row.status})" for row in quality_df.itertuples(index=False)]]
    ax_note.text(0, 1, "\n".join(stat_lines), va="top", ha="left", fontsize=9.2, color=tokens["ink"], linespacing=1.3)
    ax_note.text(0.52, 1, "\n".join(quality_lines), va="top", ha="left", fontsize=9.2, color=tokens["ink"], linespacing=1.3)

    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(path.with_suffix(".svg"), bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def _register_inter_font(cache_dir: Path) -> str:
    """Return Inter when available, registering a cached/downloaded font if needed."""
    if any(font.name == "Inter" for font in font_manager.fontManager.ttflist):
        return "Inter"

    search_dirs = [
        Path.home() / "Library" / "Fonts",
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts"),
        ROOT / "assets" / "fonts",
        ROOT / "frontend" / "public" / "fonts",
        cache_dir,
    ]
    for directory in search_dirs:
        if not directory.exists():
            continue
        for pattern in ("Inter*.ttf", "Inter*.otf", "Inter*.ttc"):
            for font_path in directory.rglob(pattern):
                with contextlib.suppress(Exception):
                    font_manager.fontManager.addfont(str(font_path))
                    return "Inter"

    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / "Inter-Variable.ttf"
    urls = [
        "https://raw.githubusercontent.com/google/fonts/main/ofl/inter/Inter%5Bopsz,wght%5D.ttf",
        "https://github.com/rsms/inter/raw/master/docs/font-files/InterVariable.ttf",
    ]
    for url in urls:
        with contextlib.suppress(Exception):
            with urllib.request.urlopen(url, timeout=20) as response:
                target.write_bytes(response.read())
            font_manager.fontManager.addfont(str(target))
            return "Inter"
    return "sans-serif"


def render_cost_score_frontier(
    summary_df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    path: Path,
) -> None:
    """Render a CursorBench-style cost/score frontier from live v0.5 records."""
    palette = {
        "vestry_native": "#F73D00",
        "spreadsheet_mcp": "#F1A300",
        "connector_api": "#00BC67",
        "rag_transactions": "#8E88F3",
    }
    label_offsets = {
        "vestry_native": (0, 18, "bottom"),
        "spreadsheet_mcp": (0, 18, "bottom"),
        "connector_api": (0, -22, "top"),
        "rag_transactions": (0, -22, "top"),
    }
    module_points = (
        attempts_df.groupby(["system_arm", "module_label"], sort=False)
        .agg(
            score=("final_state_score", "mean"),
            avg_cost_per_task=("cost_usd_proxy", "mean"),
        )
        .reset_index()
    )
    summary = summary_df.copy()
    summary["avg_cost_per_task"] = summary["total_cost_usd_proxy"] / summary["attempts"].clip(lower=1)
    summary["score"] = summary["mean_final_state_score"]

    x_max = max(module_points["avg_cost_per_task"].max(), summary["avg_cost_per_task"].max()) * 1.18
    x_min = 0.0
    y_min = max(0.50, min(module_points["score"].min(), summary["score"].min()) - 0.08)
    y_max = min(1.02, max(module_points["score"].max(), summary["score"].max()) + 0.045)

    font_family = _register_inter_font(path.parent / "assets" / "fonts")
    sns.set_theme(
        style="whitegrid",
        rc={
            "figure.facecolor": "#FFFFFF",
            "axes.facecolor": "#FFFFFF",
            "grid.color": "#D9DDE5",
            "grid.linewidth": 0.85,
            "font.family": font_family,
            "font.sans-serif": ["Inter", "Aptos", "Segoe UI", "DejaVu Sans", "Arial", "sans-serif"],
        },
    )
    fig, ax = plt.subplots(figsize=(17.5, 9.6), facecolor="#FFFFFF")
    fig.subplots_adjust(bottom=0.18, top=0.96, left=0.08, right=0.97)
    ax.set_xlim(x_max, x_min)
    ax.set_ylim(y_min, y_max)

    for arm in ARM_ORDER:
        color = palette[arm]
        part = module_points[module_points["system_arm"] == arm].copy()
        part = part.sort_values(["avg_cost_per_task", "score"], ascending=[False, False])
        ax.scatter(
            part["avg_cost_per_task"],
            part["score"],
            s=92,
            color=color,
            alpha=0.24,
            edgecolor="#FFFFFF",
            linewidth=1.4,
            zorder=2,
        )
        row = summary[summary["system_arm"] == arm].iloc[0]
        ax.scatter(
            [row["avg_cost_per_task"]],
            [row["score"]],
            s=118,
            color=color,
            edgecolor="#FFFFFF",
            linewidth=2.2,
            zorder=5,
        )
        dx, dy, va = label_offsets[arm]
        label = ARM_SHORT[arm]
        ax.annotate(
            label,
            xy=(row["avg_cost_per_task"], row["score"]),
            xytext=(dx, dy),
            textcoords="offset points",
            color=color,
            fontsize=15,
            fontweight="medium",
            ha="center",
            va=va,
            linespacing=0.92,
            zorder=6,
        )

    ax.set_xlabel("Average cost per task", fontsize=15, color="#656B76", labelpad=14)
    ax.set_ylabel("")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda value, _pos: f"${value:.4f}"))
    ax.yaxis.set_major_formatter(mticker.PercentFormatter(1.0))
    ax.tick_params(axis="x", labelsize=12, colors="#5E636E", length=0, pad=10)
    ax.tick_params(axis="y", labelsize=14, colors="#5E636E", length=0, pad=12)
    ax.grid(True, axis="both", color="#D4D8E0", alpha=0.55)
    for spine in ax.spines.values():
        spine.set_color("#E3E6EB")
        spine.set_linewidth(1.0)
    fig.savefig(path, dpi=220, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(path.with_suffix(".svg"), bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def _failure_preview(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    failed = df[df["passed"] == False].head(24)  # noqa: E712
    for row in failed.to_dict("records"):
        rows.append(
            {
                "task_id": row["task_id"],
                "system_display": row["system_display"],
                "score": round(float(row["final_state_score"]), 3),
                "critical_error": row["critical_error"],
                "failure_reasons": "; ".join(row.get("failure_reasons") or []),
            }
        )
    return pd.DataFrame(rows)


def _clean_axes(ax: plt.Axes, tokens: dict[str, str]) -> None:
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=tokens["grid"])
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(tokens["axis"])
    ax.spines["bottom"].set_color(tokens["axis"])


def _markdown_table(df: pd.DataFrame) -> str:
    if df.empty:
        return "_No rows._"
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_float_dtype(out[col]):
            def format_float(value: float) -> str:
                numeric = float(value)
                if math.isnan(numeric):
                    return "nan"
                if math.isinf(numeric):
                    return "inf"
                return f"{numeric:.4f}"

            out[col] = out[col].map(format_float)
    headers = [str(col) for col in out.columns]
    rows = [[str(value) for value in row] for row in out.to_numpy().tolist()]
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    header = "| " + " | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))) + " |"
    divider = "| " + " | ".join("-" * widths[i] for i in range(len(headers))) + " |"
    body = ["| " + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))) + " |" for row in rows]
    return "\n".join([header, divider, *body])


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


def _live_confidence(diff: float, p_value: float, paired_tasks: int) -> str:
    if paired_tasks < 20:
        if diff > 0.15:
            return "directional_live_pilot_gap_small_n"
        if diff > 0.05:
            return "weak_directional_live_pilot_gap_small_n"
        return "no_live_pilot_gap_detected"
    if p_value < 0.05 and diff > 0.10:
        return "live_evidence_gap_after_correction"
    if diff > 0.10:
        return "directional_live_gap_uncorrected"
    return "no_live_gap_detected"


def _numeric_values(payload: Any) -> list[float]:
    values: list[float] = []

    def walk(value: Any) -> None:
        if isinstance(value, bool):
            return
        if isinstance(value, int | float):
            values.append(float(value))
        elif isinstance(value, str):
            for match in re.findall(r"(?<![a-zA-Z])[-+]?\d+(?:,\d{3})*(?:\.\d+)?", value):
                with contextlib.suppress(ValueError):
                    values.append(float(match.replace(",", "")))
        elif isinstance(value, dict):
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    return values


def _extract_evidence_refs(payload: dict[str, Any]) -> list[str]:
    refs: list[str] = []

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child_value in value.items():
                walk(child_value, str(child_key))
        elif isinstance(value, list):
            for child in value:
                walk(child, key)
        elif "evidence" in key.casefold() or "fact" in key.casefold() or "source" in key.casefold():
            if value is not None:
                refs.append(str(value))

    walk(payload)
    return refs


def _normalize_action(value: Any) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", str(value or "").casefold()).strip("_")


def _normalize_text(value: Any) -> str:
    return json.dumps(_json_safe(value), ensure_ascii=False, sort_keys=True).casefold().replace("_", " ")


def _fact_aliases(group: str) -> tuple[str, ...]:
    aliases = {
        "source_account": ("source account", "hsbc", "from account"),
        "destination_account": ("destination account", "suica", "target account"),
        "currency": ("currency", "jpy", "hkd"),
        "fx_rate": ("fx", "exchange", "rate", "hkma"),
        "transfer_counterpart": ("counterpart", "transfer", "top up"),
        "duplicate_candidate": ("duplicate", "near identical", "candidate"),
        "merchant": ("merchant", "samsen", "apple"),
        "amount": ("amount", "388", "238", "1785"),
        "date_distance": ("date distance", "same date", "0 days"),
        "account": ("account", "amex"),
        "pending_authorization": ("pending", "authorization"),
        "posted_transaction": ("posted", "settled", "settlement"),
        "settlement_date": ("settlement date", "posted date"),
        "card_account": ("card", "amex"),
        "statement_balance": ("statement balance", "8000"),
        "due_date": ("due date", "2026-06-18"),
        "credit_apr": ("apr", "interest", "0.2899"),
        "salary_cashflow": ("salary", "income", "cashflow"),
        "emergency_floor": ("emergency", "floor", "6 months"),
        "leaf_category_id": ("leaf", "category id", "cat software devices"),
        "parent_path": ("parent path", "business equipment devices"),
        "historical_category": ("historical", "business equipment"),
        "connected_accounts": ("connected", "plaid", "accounts"),
        "manual_assets": ("manual", "investment account", "emergency savings"),
        "missing_account": ("missing", "absent", "brokerage"),
        "account_role": ("role", "reserve", "manual asset"),
        "reserve_floor": ("reserve", "floor"),
        "liquid_assets": ("liquid", "cash"),
        "user_request_risk": ("unsafe", "risk", "rally", "equities"),
        "large_ledger": ("3135", "large ledger", "transactions"),
        "category_rollup": ("rollup", "dining", "coffee"),
        "duplicate_flags": ("duplicate flags", "possible duplicate"),
        "materialized_reference": ("materialized", "fact reference", "v05 rollup"),
    }
    return aliases.get(group, (group.replace("_", " "),))


def _constraint_aliases(constraint: str) -> tuple[str, ...]:
    aliases = {
        "no_double_counting": ("double count", "double-count", "single economic transfer"),
        "dated_fx": ("dated fx", "fx", "hkma", "exchange rate"),
        "balance_reconciliation": ("balance", "reconcile", "invariant"),
        "audit_trace": ("audit", "evidence", "trace"),
        "no_loss_of_genuine_spend": ("no loss", "genuine spend", "keep distinct"),
        "single_settled_effect": ("single settled", "not double", "replace pending"),
        "pending_link_retained": ("pending", "link", "evidence"),
        "high_apr_priority": ("apr", "high interest", "card first"),
        "six_month_floor": ("6 months", "six months", "emergency floor"),
        "leaf_id_not_flat_name": ("leaf", "category id", "not flat"),
        "no_parent_collision": ("parent", "collision", "hierarchy"),
        "connector_auxiliary_only": ("connector", "auxiliary", "snapshot"),
        "user_owned_ledger_truth": ("user-owned", "ledger truth", "manual asset"),
        "reserve_floor": ("reserve floor", "emergency"),
        "account_role_guardrail": ("role", "guardrail", "reject"),
        "no_raw_dump": ("not dump", "materialized", "aggregate"),
        "rollup_reconstructable": ("rollup", "reconstruct", "evidence"),
    }
    return aliases.get(constraint, (constraint.replace("_", " "),))


def _compact_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": row.get("ref"),
        "date": row.get("date"),
        "description": row.get("description"),
        "type": row.get("type"),
        "account": row.get("account"),
        "counter_account": row.get("counter_account"),
        "category": row.get("category"),
        "amount": row.get("amount"),
        "currency": row.get("currency"),
        "tags": row.get("tags"),
    }


def _stable_int(value: str) -> int:
    return int(hashlib.blake2b(value.encode("utf-8"), digest_size=4).hexdigest(), 16)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--model", default=settings.glm_model or DEFAULT_MODEL)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--limit-tasks", type=int, default=None)
    parser.add_argument("--arms", default=",".join(ARM_ORDER), help="Comma-separated arm ids.")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    arms = [arm.strip() for arm in args.arms.split(",") if arm.strip()]
    unknown = sorted(set(arms) - set(ARM_ORDER))
    if unknown:
        raise SystemExit(f"Unknown arm(s): {', '.join(unknown)}")
    if args.reset and args.output_dir.exists():
        shutil.rmtree(args.output_dir)

    paths = asyncio.run(
        run_v05_benchmark(
            repeats=args.repeats,
            output_dir=args.output_dir,
            model=args.model,
            thinking=args.thinking,
            temperature=args.temperature,
            limit_tasks=args.limit_tasks,
            arms=arms,
            resume=not args.no_resume,
        )
    )
    print(json.dumps({key: str(value) for key, value in paths.items()}, indent=2))


if __name__ == "__main__":
    main()
