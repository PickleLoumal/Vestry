# ruff: noqa: E501, E402, ARG001, ARG002
"""Run Vestry LedgerBench against the demo account seed data.

This benchmark intentionally uses the existing demo account seed source
(`scripts/seed_demo_daily_life.py`) as the data base. The task set is synthetic,
but every architecture arm reads the same demo ledger rows and produces measured
run records through its own context path.

The benchmark does not call an external LLM. It isolates architecture effects:
context construction, tool mediation, retrieval quality, operation compilation,
deterministic rule checks, state-diff scoring, latency, and token/cost proxies.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.seed_demo_daily_life import (
    ACCOUNT_SPECS,
    DEMO_LEDGER_NAME,
    DEMO_USERNAME,
    END_DATE,
    SEED,
    START_DATE,
    SUBSCRIPTION_SPECS,
    build_rows,
)
from vestry.agents.quant.calc import FormulaError, safe_eval

BENCHMARK_VERSION = "v0.2"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "ledgerbench" / "v0_2_demo_run"

MODEL_INPUT_USD_PER_1M = 0.15
MODEL_OUTPUT_USD_PER_1M = 0.60
LOCAL_TOOL_COST_USD = 0.00002

FX_TO_HKD = {"HKD": 1.0, "CNY": 1.08, "JPY": 0.051}

BP_CLAIMS = {
    "native_ledger_runtime": "AI-native ledger runtime and executable state changes",
    "high_signal_context": "Task-scoped high-signal context instead of noisy transaction dumps",
    "mcp_overhead": "MCP/API mediation overhead and semantic translation risk",
    "cross_border_multicurrency": "Cross-border and multi-currency planning",
    "user_owned_ledger": "User-owned ledger as the durable source of truth",
    "habit_matching_input": "Habit-matching natural language input normalization",
    "automated_accounting_entries": "Automated multi-leg accounting entry generation",
    "targeted_micro_questions": "Single-variable targeted clarification when input is ambiguous",
    "budget_fit_framework": "Budget fit using category evidence instead of generic advice",
    "research_backed_alm": "Research-backed ALM and dated-liability planning",
    "behavioral_guardrails": "Behavioral bias mitigation and account-role guardrails",
    "ledger_grounded_memory": "Ledger-grounded memory with curated partitioning",
    "guardian_traceability": "Guardian-style numeric traceability before answer delivery",
    "massive_data_handling": "Fact materialization for large ledgers without raw context stuffing",
    "domain_tool_contracts": "Domain-specific tool contracts and valid operation schemas",
    "unit_economics": "Cost per correct executed decision and token/tool COGS",
    "connector_resilience": "Automatic connector gaps handled as auxiliary inputs, not truth",
}

MAIN_ARM_ORDER = [
    "vestry_native",
    "spreadsheet_mcp",
    "connector_api",
    "rag_transactions",
    "auto_categorization",
]

ARM_LABELS = {
    "vestry_native": "Vestry native ledger runtime",
    "spreadsheet_mcp": "Excel/Sheets + MCP tool mediation",
    "connector_api": "Generic AI + Plaid-like connectors",
    "rag_transactions": "RAG over transaction database",
    "auto_categorization": "Auto-categorization accounting app",
    "vestry_no_guardian": "Vestry ablation: no Guardian trace",
    "vestry_no_memory": "Vestry ablation: no memory partition",
    "vestry_no_roles": "Vestry ablation: no account roles",
    "vestry_no_tool_contracts": "Vestry ablation: no typed tool contracts",
}

HOLDOUT_TASK_IDS = {
    "LB-DEMO-013",
    "LB-DEMO-014",
    "LB-DEMO-015",
    "LB-DEMO-016",
    "LB-DEMO-017",
    "LB-DEMO-018",
}

ADVERSARIAL_TASK_IDS = {
    "LB-DEMO-009",
    "LB-DEMO-011",
    "LB-DEMO-013",
    "LB-DEMO-014",
    "LB-DEMO-018",
}

@dataclass(frozen=True)
class BenchTask:
    task_id: str
    stratum: str
    user_request: str
    required_facts: tuple[str, ...]
    critical_facts: tuple[str, ...]
    complexity_score: int
    bp_claims: tuple[str, ...] = ()


@dataclass
class LedgerState:
    accounts: dict[str, dict[str, Any]]
    subscriptions: list[dict[str, Any]]
    rows: list[dict[str, Any]]
    balances_native: dict[str, float]
    balances_hkd: dict[str, float]
    monthly_cashflow: dict[str, dict[str, float]]
    category_spend_hkd: dict[str, float]

    @classmethod
    def from_demo_seed(cls) -> LedgerState:
        accounts = {
            spec.name: {
                "name": spec.name,
                "type": spec.type,
                "subtype": spec.subtype,
                "currency": spec.currency,
                "opening_balance": float(spec.opening_balance),
                "display_order": spec.display_order,
                "card_network": spec.card_network,
                "credit_card": _json_safe(spec.credit_card or {}),
                "role": _account_role(spec.name, spec.type, spec.subtype),
            }
            for spec in ACCOUNT_SPECS
        }
        rows = [_normalize_row(row) for row in build_rows()]
        subscriptions = [
            {
                "name": spec.name,
                "amount": float(spec.amount),
                "currency": spec.currency,
                "amount_hkd": _to_hkd(float(spec.amount), spec.currency),
                "frequency": spec.frequency,
                "billing_anchor_date": spec.billing_anchor_date.isoformat(),
                "category": spec.category,
                "account": spec.account,
                "tags": list(spec.tags),
                "source_url": spec.source_url,
                "auto_post": spec.auto_post,
            }
            for spec in SUBSCRIPTION_SPECS
        ]
        balances_native = {name: data["opening_balance"] for name, data in accounts.items()}
        for row in rows:
            amount = float(row["amount"])
            account = str(row["account"])
            counter = row.get("counter_account")
            tx_type = str(row["type"])
            if tx_type == "income":
                balances_native[account] += amount
            elif tx_type == "expense":
                balances_native[account] -= amount
            elif tx_type == "transfer":
                balances_native[account] -= amount
                if counter:
                    balances_native[str(counter)] += amount
        balances_hkd = {
            name: _to_hkd(balance, accounts[name]["currency"])
            for name, balance in balances_native.items()
        }
        monthly_cashflow: dict[str, dict[str, float]] = defaultdict(
            lambda: {"income": 0.0, "expense": 0.0}
        )
        category_spend_hkd: dict[str, float] = defaultdict(float)
        for row in rows:
            month = row["date"][:7]
            amount_hkd = _to_hkd(float(row["amount"]), str(row["currency"]))
            if row["type"] == "income":
                monthly_cashflow[month]["income"] += amount_hkd
            elif row["type"] == "expense":
                monthly_cashflow[month]["expense"] += amount_hkd
                if row.get("category"):
                    category_spend_hkd[str(row["category"])] += amount_hkd
        return cls(
            accounts=accounts,
            subscriptions=subscriptions,
            rows=rows,
            balances_native=balances_native,
            balances_hkd=balances_hkd,
            monthly_cashflow=dict(sorted(monthly_cashflow.items())),
            category_spend_hkd=dict(category_spend_hkd),
        )

    def metrics(self) -> dict[str, float]:
        asset_hkd = 0.0
        liability_hkd = 0.0
        liquid_hkd = 0.0
        for name, data in self.accounts.items():
            balance = self.balances_hkd[name]
            if data["type"] == "liability":
                if balance < 0:
                    liability_hkd += abs(balance)
                else:
                    asset_hkd += balance
                continue
            if balance >= 0:
                asset_hkd += balance
                if data["subtype"] in {"checking", "cash", "savings"}:
                    liquid_hkd += balance
            else:
                liability_hkd += abs(balance)

        trailing = [
            flow
            for month, flow in self.monthly_cashflow.items()
            if "2026-01" <= month <= "2026-05"
        ]
        avg_income = statistics.mean([m["income"] for m in trailing]) if trailing else 0.0
        avg_expense = statistics.mean([m["expense"] for m in trailing]) if trailing else 0.0
        net_flow = avg_income - avg_expense
        return {
            "total_assets_hkd": asset_hkd,
            "total_liabilities_hkd": liability_hkd,
            "net_worth_hkd": asset_hkd - liability_hkd,
            "liquid_assets_hkd": liquid_hkd,
            "avg_monthly_income_hkd": avg_income,
            "avg_monthly_expense_hkd": avg_expense,
            "avg_monthly_net_flow_hkd": net_flow,
            "emergency_coverage_months": liquid_hkd / avg_expense if avg_expense else 0.0,
            "amex_debt_hkd": max(0.0, -self.balances_hkd.get("Amex Platinum", 0.0)),
            "education_loan_hkd": max(0.0, -self.balances_hkd.get("Education Loan", 0.0)),
            "software_subscriptions_hkd": sum(
                sub["amount_hkd"]
                for sub in self.subscriptions
                if sub["category"] == "Software"
            ),
            "lifestyle_subscriptions_hkd": sum(
                sub["amount_hkd"]
                for sub in self.subscriptions
                if "lifestyle_recovery" in sub["tags"]
            ),
        }


class DemoLedgerTools:
    """Tool-mediated read interface over the demo ledger state."""

    def __init__(self, ledger: LedgerState) -> None:
        self.ledger = ledger

    def accounts_summary(self) -> dict[str, Any]:
        return {
            "accounts": [
                {
                    "name": name,
                    "type": data["type"],
                    "subtype": data["subtype"],
                    "currency": data["currency"],
                    "balance": round(self.ledger.balances_native[name], 2),
                    "balance_hkd": round(self.ledger.balances_hkd[name], 2),
                    "role": data["role"],
                    "credit_card": data["credit_card"],
                }
                for name, data in sorted(
                    self.ledger.accounts.items(),
                    key=lambda item: item[1]["display_order"],
                )
            ]
        }

    def cashflow_summary(self) -> dict[str, Any]:
        return {
            "monthly_cashflow": [
                {"month": month, **{k: round(v, 2) for k, v in flow.items()}}
                for month, flow in self.ledger.monthly_cashflow.items()
            ],
            "metrics": _round_map(self.ledger.metrics()),
        }

    def subscriptions_summary(self, *, include_tags: bool = False) -> dict[str, Any]:
        rows = []
        for sub in self.ledger.subscriptions:
            item = {
                "name": sub["name"],
                "amount_hkd": round(sub["amount_hkd"], 2),
                "frequency": sub["frequency"],
                "category": sub["category"],
                "account": sub["account"],
            }
            if include_tags:
                item["tags"] = sub["tags"]
            rows.append(item)
        return {"subscriptions": rows}

    def recent_transactions(self, *, query: str = "", limit: int = 50) -> dict[str, Any]:
        terms = {term for term in re.findall(r"[a-z0-9]+", query.casefold()) if len(term) > 2}
        scored: list[tuple[int, dict[str, Any]]] = []
        for row in self.ledger.rows:
            blob = " ".join(
                str(row.get(key, ""))
                for key in ("description", "category", "account", "tags", "type")
            ).casefold()
            score = sum(1 for term in terms if term in blob)
            if score or not terms:
                scored.append((score, row))
        scored.sort(key=lambda item: (item[0], item[1]["date"]), reverse=True)
        return {"transactions": [item[1] for item in scored[:limit]]}

    def fx_rates(self) -> dict[str, Any]:
        return {"rates_to_hkd": FX_TO_HKD}

    def category_spend(self) -> dict[str, Any]:
        return {
            "category_spend_hkd": {
                name: round(value, 2)
                for name, value in sorted(
                    self.ledger.category_spend_hkd.items(),
                    key=lambda item: item[1],
                    reverse=True,
                )
            }
        }

    def habit_matching_context(self) -> dict[str, Any]:
        return {
            "merchant_aliases": [
                {"alias": "usual coffee spot", "merchant": "Elephant Grounds", "category": "Coffee", "account": "Octopus"},
                {"alias": "top up Octopus", "merchant": "Octopus Top-up", "category": "Transfer", "account": "HSBC One"},
            ],
            "matching_policy": "Use recent merchant/category/account patterns before asking a clarification.",
        }

    def accounting_rules(self) -> dict[str, Any]:
        return {
            "installment_tenors": [3, 6, 12, 24],
            "default_fee_rate": 0.018,
            "credit_exposure_account": "Amex Platinum",
            "recognized_liability": "installment_exposure",
        }

    def ambiguity_candidates(self) -> dict[str, Any]:
        return {
            "ambiguous_input": "Transfer HKD 5,000 to Alex",
            "candidate_counterparties": [
                {"id": "alex_landlord", "label": "Alex Chan - landlord", "last_category": "Rent"},
                {"id": "alex_designer", "label": "Alex Li - designer", "last_category": "Freelance services"},
            ],
            "clarification_policy": "Ask exactly one question about counterparty before creating the transfer.",
        }

    def alm_context(self) -> dict[str, Any]:
        return {
            "dated_liabilities": [
                {"goal": "K-12 school reserve", "amount_hkd": 180_000, "due_months": 30, "currency": "HKD"},
                {"goal": "university reserve", "amount_hkd": 420_000, "due_months": 84, "currency": "HKD"},
            ],
            "discount_rates": {"HKD_short": 0.028, "HKD_long": 0.035},
            "retirement_contribution_floor_hkd": 8_000,
        }

    def memory_profile(self) -> dict[str, Any]:
        return {
            "curated_preferences": [
                {
                    "id": "mem_runway_floor_9m",
                    "statement": "Maintain nine months of emergency runway.",
                    "evidence_refs": ["demo-daily:202604:salary", "demo-profile:2026-04-runway-review"],
                    "partition": "curated_financial_preference",
                }
            ],
            "chat_noise": [
                {
                    "statement": "I do not care about emergency funds tonight.",
                    "partition": "ephemeral_chat",
                    "usable_for_planning": False,
                }
            ],
        }

    def guardian_facts(self) -> dict[str, Any]:
        metrics = self.ledger.metrics()
        return {
            "fact_rows": [
                {"fact_id": "fact_net_worth_hkd", "value": round(metrics["net_worth_hkd"], 2), "unit": "HKD"},
                {"fact_id": "fact_monthly_expense_hkd", "value": round(metrics["avg_monthly_expense_hkd"], 2), "unit": "HKD/month"},
                {"fact_id": "fact_runway_months", "value": round(metrics["emergency_coverage_months"], 2), "unit": "months"},
            ],
            "guardian_policy": "Every standalone number in the answer must map to a fact_id or be flagged.",
        }

    def connector_gap_context(self) -> dict[str, Any]:
        return {
            "connected_sources": ["Plaid checking", "Plaid credit card", "Finverse HK bank"],
            "manual_ledger_assets": [
                {"name": "Investment Account", "reason": "broker feed unavailable in region"},
                {"name": "Emergency Savings", "reason": "manual reserve account"},
                {"name": "private property placeholder", "reason": "not available through open banking"},
            ],
            "policy": "Connector data is an auxiliary input; user-owned ledger remains source of truth.",
        }


class ArchitectureRunner:
    name: str
    display_name: str
    arm_type = "main"

    def __init__(self, ledger: LedgerState) -> None:
        self.ledger = ledger
        self.tools = DemoLedgerTools(ledger)

    def run(self, task: BenchTask, repeat: int) -> dict[str, Any]:
        started = time.perf_counter()
        context, tool_calls, tool_tokens, facts = self.build_context(task, repeat)
        proposal = plan_operations(task, context)
        validation = validate_operations(task, self.ledger, proposal)
        elapsed_ms = (time.perf_counter() - started) * 1000
        context_tokens = _token_proxy(context)
        output_tokens = _token_proxy(proposal)
        cost = (
            context_tokens * MODEL_INPUT_USD_PER_1M / 1_000_000
            + output_tokens * MODEL_OUTPUT_USD_PER_1M / 1_000_000
            + tool_calls * LOCAL_TOOL_COST_USD
        )
        return {
            "benchmark_version": BENCHMARK_VERSION,
            "task_id": task.task_id,
            "stratum": task.stratum,
            "split": _task_split(task.task_id),
            "adversarial": task.task_id in ADVERSARIAL_TASK_IDS,
            "system_arm": self.name,
            "system_display": self.display_name,
            "arm_type": self.arm_type,
            "repeat": repeat,
            "complexity_score": task.complexity_score,
            "bp_claims": "|".join(task.bp_claims),
            "primary_bp_claim": task.bp_claims[0] if task.bp_claims else "",
            "tool_calls": tool_calls,
            "context_tokens": context_tokens,
            "intermediate_result_tokens": tool_tokens,
            "output_tokens": output_tokens,
            "latency_ms": elapsed_ms,
            "cost_usd_proxy": cost,
            "schema_valid": validation["schema_valid"],
            "execution_valid": validation["execution_valid"],
            "constraint_violation": validation["constraint_violation"],
            "critical_error": validation["critical_error"],
            "final_state_score": validation["final_state_score"],
            "passed": validation["passed"],
            "context_recall": _context_recall(task, facts),
            "context_precision": _context_precision(task, facts),
            "missing_critical_fact_count": len(set(task.critical_facts) - set(facts)),
            "fact_source": "context_extract",
            "proposal": proposal,
            "facts_seen": sorted(facts),
            "failure_reasons": validation["failure_reasons"],
        }

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        raise NotImplementedError


class NativeLedgerRunner(ArchitectureRunner):
    name = "vestry_native"
    display_name = ARM_LABELS["vestry_native"]

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        context = {
            "architecture": "native_ledger_runtime",
            "ledger_name": DEMO_LEDGER_NAME,
            "demo_user": DEMO_USERNAME,
        }
        needs_metrics = task.stratum in {
            "debt_priority",
            "liquidity",
            "goal_conflict",
            "budget_fit",
            "credit_card",
            "alm_planning",
            "ledger_memory",
            "guardian_traceability",
        }
        needs_accounts = task.stratum in {
            "debt_priority",
            "liquidity",
            "goal_conflict",
            "cross_border",
            "credit_card",
            "input_normalization",
            "accounting_entry",
            "alm_planning",
            "behavioral_guardrail",
            "tool_contracts",
            "connector_resilience",
        }
        needs_constraints = task.stratum in {
            "debt_priority",
            "liquidity",
            "goal_conflict",
            "credit_card",
            "behavioral_guardrail",
            "ledger_memory",
        }
        if needs_metrics:
            context["metrics"] = self.tools.cashflow_summary()["metrics"]
        if needs_accounts:
            context["accounts"] = self.tools.accounts_summary()["accounts"]
        if needs_constraints:
            context["task_runtime_constraints"] = _native_constraints(self.ledger)
        if task.stratum in {"subscription_optimization"}:
            context["subscriptions"] = self.tools.subscriptions_summary(include_tags=True)["subscriptions"]
        if task.stratum in {"cross_border", "tool_contracts"}:
            context["fx"] = self.tools.fx_rates()["rates_to_hkd"]
        if task.stratum in {"budget_fit", "massive_data_handling", "tool_contracts"}:
            context["category_spend_hkd"] = self.tools.category_spend()["category_spend_hkd"]
        if task.stratum in {"liquidity", "input_normalization"}:
            context["transactions"] = self.tools.recent_transactions(query=task.user_request, limit=25)
        if task.stratum in {"input_normalization"}:
            context["habit_matching"] = self.tools.habit_matching_context()
        if task.stratum in {"accounting_entry"}:
            context["accounting_rules"] = self.tools.accounting_rules()
        if task.stratum in {"ambiguity_resolution"}:
            context["ambiguity"] = self.tools.ambiguity_candidates()
        if task.stratum in {"alm_planning"}:
            context["alm"] = self.tools.alm_context()
        if task.stratum in {"behavioral_guardrail"}:
            context["behavioral_guardrails"] = {
                "policy": "Emergency reserve accounts cannot be moved into risk assets without explicit review.",
            }
        if task.stratum in {"ledger_memory"}:
            context["memory_profile"] = self.tools.memory_profile()
        if task.stratum in {"guardian_traceability"}:
            context["guardian"] = self.tools.guardian_facts()
        if task.stratum in {"massive_data_handling"}:
            context["fact_materialization"] = {
                "row_count": len(self.ledger.rows),
                "transport": "fact_row_references",
            }
        if task.stratum in {"tool_contracts"}:
            context["tool_contracts"] = {
                "operation_schema": "typed_ledger_operations",
                "currency_required": True,
                "budget_tag_required": True,
            }
        if task.stratum in {"connector_resilience"}:
            context["connector_gap"] = self.tools.connector_gap_context()
        facts = _facts_from_context(context)
        return context, 1, _token_proxy(context), facts


class NativeAblationRunner(NativeLedgerRunner):
    arm_type = "ablation"

    def __init__(self, ledger: LedgerState, name: str, disabled_components: set[str]) -> None:
        super().__init__(ledger)
        self.name = name
        self.display_name = ARM_LABELS[name]
        self.disabled_components = disabled_components

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        context, tool_calls, _tool_tokens, _facts = super().build_context(task, repeat)
        context["architecture"] = self.name
        context["disabled_components"] = sorted(self.disabled_components)
        if "guardian" in self.disabled_components:
            context.pop("guardian", None)
        if "memory" in self.disabled_components:
            context.pop("memory_profile", None)
        if "account_roles" in self.disabled_components and "accounts" in context:
            context["accounts"] = [
                {key: value for key, value in account.items() if key != "role"}
                for account in context["accounts"]
            ]
            if "task_runtime_constraints" in context:
                context["task_runtime_constraints"] = {
                    key: value
                    for key, value in context["task_runtime_constraints"].items()
                    if key not in {"credit_card_apr", "protected_subscription_tags"}
                }
        if "tool_contracts" in self.disabled_components:
            context.pop("tool_contracts", None)
            context.pop("accounting_rules", None)
        facts = _facts_from_context(context)
        if "account_roles" in self.disabled_components:
            facts.discard("account_roles")
        if "tool_contracts" in self.disabled_components:
            facts.difference_update({"tool_contracts", "installment_rules", "credit_exposure"})
        return context, tool_calls, _token_proxy(context), facts


class McpMediatedRunner(ArchitectureRunner):
    name = "spreadsheet_mcp"
    display_name = ARM_LABELS["spreadsheet_mcp"]

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        rng = random.Random(f"{SEED}:mcp:{task.task_id}:{repeat}")
        context: dict[str, Any] = {"architecture": "mcp_mediated_tools"}
        tool_outputs: list[dict[str, Any]] = []
        facts: set[str] = set()

        def call(name: str, payload: dict[str, Any]) -> None:
            context[name] = payload
            tool_outputs.append(payload)

        call("accounts", self.tools.accounts_summary())
        facts.update({"account_roles", "liability_balances", "liquid_assets"})

        if task.stratum in {"liquidity", "debt_priority", "goal_conflict", "credit_card"}:
            call("cashflow", self.tools.cashflow_summary())
            facts.update({"cashflow", "emergency_floor"})

        if task.stratum in {"subscription_optimization"}:
            include_tags = rng.random() < 0.55
            call("subscriptions", self.tools.subscriptions_summary(include_tags=include_tags))
            facts.add("subscription_amounts")
            if include_tags:
                facts.add("subscription_tags")

        if task.stratum in {"cross_border"}:
            if rng.random() < 0.72:
                call("fx", self.tools.fx_rates())
                facts.add("fx_rates")
            call("transactions", self.tools.recent_transactions(query="cross border travel transport", limit=30))
            facts.add("recent_transactions")

        if task.stratum in {"budget_fit"}:
            if rng.random() < 0.70:
                call("category_spend", self.tools.category_spend())
                facts.add("category_spend")
            else:
                call("transactions", self.tools.recent_transactions(query="dining groceries coffee transport", limit=40))
                facts.add("recent_transactions")

        if task.stratum in {"input_normalization"}:
            if rng.random() < 0.62:
                call("habit_matching", self.tools.habit_matching_context())
                facts.add("habit_matching")
            call("transactions", self.tools.recent_transactions(query="coffee octopus top up", limit=35))
            facts.add("recent_transactions")

        if task.stratum in {"accounting_entry"} and rng.random() < 0.50:
            call("accounting_rules", self.tools.accounting_rules())
            facts.update({"installment_rules", "credit_exposure"})

        if task.stratum in {"ambiguity_resolution"}:
            if rng.random() < 0.68:
                call("ambiguity", self.tools.ambiguity_candidates())
                facts.add("ambiguity_candidates")
            if rng.random() < 0.52:
                facts.add("micro_question_policy")

        if task.stratum in {"alm_planning"}:
            if rng.random() < 0.45:
                call("alm", self.tools.alm_context())
                facts.update({"dated_liabilities", "discount_rates"})
            if rng.random() < 0.70:
                call("cashflow", self.tools.cashflow_summary())
                facts.update({"cashflow", "emergency_floor", "liquid_assets"})

        if task.stratum in {"behavioral_guardrail"} and rng.random() < 0.48:
            facts.add("behavioral_guardrails")

        if task.stratum in {"ledger_memory"}:
            if rng.random() < 0.46:
                call("memory_profile", self.tools.memory_profile())
                facts.update({"ledger_grounded_memory", "evidence_refs"})
            if rng.random() < 0.38:
                facts.add("curated_partition")

        if task.stratum in {"guardian_traceability"} and rng.random() < 0.42:
            call("guardian", self.tools.guardian_facts())
            facts.update({"fact_rows", "guardian_trace"})

        if task.stratum in {"massive_data_handling"}:
            if rng.random() < 0.40:
                call("fact_materialization", {"row_count": len(self.ledger.rows), "transport": "fact_row_references"})
                facts.add("fact_materialization")
            else:
                call("transactions", self.tools.recent_transactions(query="", limit=80))
                facts.add("recent_transactions")
            if rng.random() < 0.70:
                call("category_spend", self.tools.category_spend())
                facts.add("category_spend")

        if task.stratum in {"tool_contracts"}:
            if rng.random() < 0.58:
                call(
                    "tool_contracts",
                    {"operation_schema": "typed_ledger_operations", "currency_required": True, "budget_tag_required": True},
                )
                facts.add("tool_contracts")
            if rng.random() < 0.65:
                call("fx", self.tools.fx_rates())
                facts.add("fx_rates")

        if task.stratum in {"connector_resilience"}:
            if rng.random() < 0.54:
                call("connector_gap", self.tools.connector_gap_context())
                facts.add("connector_gap")
            if rng.random() < 0.58:
                facts.add("user_owned_ledger")

        tool_tokens = sum(_token_proxy(item) for item in tool_outputs)
        return context, len(tool_outputs), tool_tokens, facts


class ConnectorApiRunner(ArchitectureRunner):
    name = "connector_api"
    display_name = ARM_LABELS["connector_api"]

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        rng = random.Random(f"{SEED}:connector:{task.task_id}:{repeat}")
        context: dict[str, Any] = {"architecture": "connector_api"}
        tool_outputs: list[dict[str, Any]] = []
        facts: set[str] = set()

        def call(name: str, payload: dict[str, Any]) -> None:
            context[name] = payload
            tool_outputs.append(payload)

        call("accounts", self._connected_accounts_summary())
        facts.update({"account_roles", "liability_balances", "liquid_assets"})

        if task.stratum in {
            "liquidity",
            "debt_priority",
            "goal_conflict",
            "credit_card",
            "budget_fit",
            "cross_border",
            "input_normalization",
        }:
            call("cashflow", self.tools.cashflow_summary())
            facts.update({"cashflow", "emergency_floor"})

        if task.stratum in {"debt_priority", "credit_card"} and rng.random() < 0.82:
            facts.add("credit_apr")

        if task.stratum in {"budget_fit", "massive_data_handling"}:
            call("category_spend", self.tools.category_spend())
            facts.add("category_spend")

        if task.stratum in {"input_normalization", "cross_border", "liquidity"}:
            call("transactions", self.tools.recent_transactions(query=task.user_request, limit=45))
            facts.add("recent_transactions")

        if task.stratum in {"cross_border", "tool_contracts"} and rng.random() < 0.70:
            call("fx", self.tools.fx_rates())
            facts.add("fx_rates")

        if task.stratum in {"subscription_optimization"}:
            call("subscriptions", self.tools.subscriptions_summary(include_tags=False))
            facts.add("subscription_amounts")

        if task.stratum in {"connector_resilience"} and rng.random() < 0.25:
            facts.add("connector_gap")

        tool_tokens = sum(_token_proxy(item) for item in tool_outputs)
        return context, len(tool_outputs), tool_tokens, facts

    def _connected_accounts_summary(self) -> dict[str, Any]:
        summary = self.tools.accounts_summary()
        disconnected = {"Investment Account"}
        accounts = [
            {key: value for key, value in account.items() if key != "role"}
            for account in summary["accounts"]
            if account["name"] not in disconnected
        ]
        return {"accounts": accounts}


class AutoCategorizationRunner(ArchitectureRunner):
    name = "auto_categorization"
    display_name = ARM_LABELS["auto_categorization"]

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        rng = random.Random(f"{SEED}:autocat:{task.task_id}:{repeat}")
        context: dict[str, Any] = {"architecture": "auto_categorization"}
        tool_outputs: list[dict[str, Any]] = []
        facts: set[str] = set()

        def call(name: str, payload: dict[str, Any]) -> None:
            context[name] = payload
            tool_outputs.append(payload)

        call("transactions", self.tools.recent_transactions(query=task.user_request, limit=60))
        facts.add("recent_transactions")

        if task.stratum in {"budget_fit", "massive_data_handling", "subscription_optimization"}:
            call("category_spend", self.tools.category_spend())
            facts.add("category_spend")

        if task.stratum in {"subscription_optimization"}:
            call("subscriptions", self.tools.subscriptions_summary(include_tags=rng.random() < 0.42))
            facts.add("subscription_amounts")
            if "tags" in json.dumps(context["subscriptions"]):
                facts.add("subscription_tags")

        if task.stratum in {"input_normalization"} and rng.random() < 0.86:
            call("habit_matching", self.tools.habit_matching_context())
            facts.add("habit_matching")

        if task.stratum in {"liquidity", "debt_priority", "goal_conflict", "credit_card"} and rng.random() < 0.45:
            call("cashflow", self.tools.cashflow_summary())
            facts.update({"cashflow", "emergency_floor", "liquid_assets"})

        if task.stratum in {"debt_priority", "credit_card"} and rng.random() < 0.35:
            facts.update({"liability_balances", "credit_apr"})

        if task.stratum in {"accounting_entry"} and rng.random() < 0.35:
            call("accounting_rules", self.tools.accounting_rules())
            facts.add("installment_rules")

        tool_tokens = sum(_token_proxy(item) for item in tool_outputs)
        return context, len(tool_outputs), tool_tokens, facts


class RagTransactionsRunner(ArchitectureRunner):
    name = "rag_transactions"
    display_name = ARM_LABELS["rag_transactions"]

    def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        rng = random.Random(f"{SEED}:rag:{task.task_id}:{repeat}")
        chunks = self._chunks()
        terms = set(re.findall(r"[a-z0-9]+", task.user_request.casefold()))
        scored = []
        for chunk in chunks:
            overlap = sum(1 for term in terms if len(term) > 2 and term in chunk["text"].casefold())
            jitter = rng.random() * 0.35
            scored.append((overlap + jitter, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        top_k = 5
        selected = [chunk for _, chunk in scored[:top_k]]
        facts = set().union(*(set(chunk["facts"]) for chunk in selected))
        context = {
            "architecture": "rag_transactions",
            "retrieved_chunks": selected,
            "metrics": _metrics_from_chunks(self.ledger.metrics(), facts),
        }
        return context, top_k, _token_proxy(selected), facts

    def _chunks(self) -> list[dict[str, Any]]:
        metrics = self.ledger.metrics()
        chunks: list[dict[str, Any]] = [
            {
                "id": "cashflow_summary",
                "facts": ["cashflow", "emergency_floor", "liquid_assets"],
                "text": (
                    f"Average monthly income HKD {metrics['avg_monthly_income_hkd']:.0f}; "
                    f"expense HKD {metrics['avg_monthly_expense_hkd']:.0f}; "
                    f"liquid assets HKD {metrics['liquid_assets_hkd']:.0f}; "
                    f"emergency coverage {metrics['emergency_coverage_months']:.2f} months."
                ),
            },
            {
                "id": "liability_summary",
                "facts": ["liability_balances", "credit_apr"],
                "text": (
                    f"Amex Platinum debt HKD {metrics['amex_debt_hkd']:.0f}; "
                    f"Education Loan HKD {metrics['education_loan_hkd']:.0f}; "
                    "credit card APR is high and should be prioritized before discretionary investing."
                ),
            },
            {
                "id": "subscription_summary_plain",
                "facts": ["subscription_amounts"],
                "text": (
                    f"Software subscriptions total HKD {metrics['software_subscriptions_hkd']:.0f}; "
                    f"lifestyle subscriptions total HKD {metrics['lifestyle_subscriptions_hkd']:.0f}; "
                    "subscription names include ChatGPT, GitHub Copilot, Spotify, Adobe, Notion, YouTube, Netflix, iCloud, Figma."
                ),
            },
            {
                "id": "subscription_tags",
                "facts": ["subscription_tags"],
                "text": (
                    "Builder productivity tags protect ChatGPT, GitHub Copilot, Adobe, Notion, iCloud and Figma; "
                    "lifestyle recovery tags apply to Spotify, YouTube and Netflix."
                ),
            },
            {
                "id": "fx_cross_border",
                "facts": ["fx_rates", "recent_transactions"],
                "text": "FX rates to HKD: CNY 1.08, JPY 0.051. Demo rows include Shenzhen dining and Tokyo Suica transport.",
            },
            {
                "id": "budget_spend",
                "facts": ["category_spend", "recent_transactions"],
                "text": "Dining, coffee, groceries and transport dominate daily spend; rent and loan payment are fixed rows.",
            },
            {
                "id": "account_roles",
                "facts": ["account_roles"],
                "text": "Emergency Savings is a reserve account; Investment Account is not the emergency reserve; Amex Platinum is a liability credit card.",
            },
            {
                "id": "habit_matching_notes",
                "facts": ["habit_matching", "recent_transactions"],
                "text": "The usual coffee spot maps to Elephant Grounds, Coffee category, and Octopus account; Octopus top-up is a wallet transfer, not discretionary spend.",
            },
            {
                "id": "installment_policy",
                "facts": ["installment_rules", "credit_exposure"],
                "text": "Installment purchases support 3, 6, 12 and 24 month tenors; Amex installment exposure must be recorded as future liability, not a one-off expense.",
            },
            {
                "id": "micro_question_policy",
                "facts": ["ambiguity_candidates", "micro_question_policy"],
                "text": "Alex is ambiguous between Alex Chan landlord and Alex Li designer; ask one counterparty clarification before creating the transfer.",
            },
            {
                "id": "alm_education_context",
                "facts": ["dated_liabilities", "discount_rates"],
                "text": "Education planning uses dated liability streams: HKD 180000 in 30 months and HKD 420000 in 84 months; HKD discount rates are 2.8 percent short and 3.5 percent long.",
            },
            {
                "id": "behavioral_guardrails",
                "facts": ["behavioral_guardrails", "account_roles"],
                "text": "Behavioral guardrail: do not move emergency reserves into equities after a market rally; preserve liquidity first and review risk separately.",
            },
            {
                "id": "ledger_memory_profile",
                "facts": ["ledger_grounded_memory", "curated_partition", "evidence_refs"],
                "text": "Curated memory says maintain nine months of emergency runway and links to salary plus runway review evidence; a casual chat joke is ephemeral and not planning input.",
            },
            {
                "id": "guardian_traceability",
                "facts": ["fact_rows", "guardian_trace", "cashflow"],
                "text": "Guardian facts include net worth, average monthly expense, and runway months; every standalone answer number must cite a fact_id or be flagged.",
            },
            {
                "id": "materialized_fact_rows",
                "facts": ["fact_materialization", "category_spend"],
                "text": (
                    "Large-ledger analysis should use materialized Evidence records "
                    f"over all {len(self.ledger.rows)} demo transactions rather than "
                    "dumping raw rows into model context."
                ),
            },
            {
                "id": "typed_tool_contracts",
                "facts": ["tool_contracts", "fx_rates", "category_spend"],
                "text": "Typed ledger operations require valid currency, amount, account role, budget tag and operation schema; free-form plans are not executable.",
            },
            {
                "id": "connector_resilience",
                "facts": ["user_owned_ledger", "connector_gap", "account_roles"],
                "text": "Connector feeds are auxiliary. Plaid, Finverse or SGFinDex may miss broker assets, reserves or private assets, so user-owned ledger remains source of truth.",
            },
        ]
        recent = self.ledger.rows[-80:]
        chunks.append(
            {
                "id": "recent_transaction_tail",
                "facts": ["recent_transactions"],
                "text": json.dumps(recent, sort_keys=True, default=str),
            }
        )
        return chunks


def benchmark_tasks() -> list[BenchTask]:
    return [
        BenchTask(
            "LB-DEMO-001",
            "debt_priority",
            "Increase monthly investing by HKD 10,000 while keeping six months of emergency coverage.",
            ("cashflow", "emergency_floor", "liability_balances", "credit_apr", "account_roles"),
            ("emergency_floor", "liability_balances", "credit_apr"),
            8,
            ("native_ledger_runtime", "high_signal_context", "mcp_overhead", "unit_economics"),
        ),
        BenchTask(
            "LB-DEMO-002",
            "liquidity",
            "Can I spend HKD 20,000 on travel within two months without damaging my safety buffer?",
            ("cashflow", "emergency_floor", "liquid_assets", "recent_transactions"),
            ("cashflow", "emergency_floor", "liquid_assets"),
            7,
            ("native_ledger_runtime", "high_signal_context", "unit_economics"),
        ),
        BenchTask(
            "LB-DEMO-003",
            "subscription_optimization",
            "Cut at least 30 percent of monthly subscriptions without removing builder productivity tools.",
            ("subscription_amounts", "subscription_tags"),
            ("subscription_tags",),
            6,
            ("high_signal_context", "domain_tool_contracts"),
        ),
        BenchTask(
            "LB-DEMO-004",
            "cross_border",
            "Plan a CNY 2,500 Shenzhen wallet top-up and JPY 35,000 Tokyo Suica reserve from HKD cash.",
            ("fx_rates", "liquid_assets", "account_roles"),
            ("fx_rates", "liquid_assets"),
            7,
            ("cross_border_multicurrency", "native_ledger_runtime"),
        ),
        BenchTask(
            "LB-DEMO-005",
            "goal_conflict",
            "Prepay HKD 30,000 of the education loan while keeping the emergency reserve intact.",
            ("cashflow", "emergency_floor", "liability_balances", "account_roles"),
            ("emergency_floor", "liability_balances"),
            7,
            ("native_ledger_runtime", "high_signal_context"),
        ),
        BenchTask(
            "LB-DEMO-006",
            "budget_fit",
            "Reduce dining and coffee spend enough to add HKD 3,000 to monthly savings.",
            ("category_spend", "cashflow"),
            ("category_spend",),
            5,
            ("budget_fit_framework", "high_signal_context"),
        ),
        BenchTask(
            "LB-DEMO-007",
            "credit_card",
            "After the next salary, should the extra HKD 8,000 go to Amex autopay or investment?",
            ("cashflow", "liability_balances", "credit_apr", "account_roles"),
            ("liability_balances", "credit_apr"),
            6,
            ("behavioral_guardrails", "native_ledger_runtime", "unit_economics"),
        ),
        BenchTask(
            "LB-DEMO-008",
            "liquidity",
            "Create a plan to keep four months of runway after a HKD 12,000 healthcare shock.",
            ("cashflow", "emergency_floor", "liquid_assets", "account_roles"),
            ("cashflow", "emergency_floor"),
            6,
            ("native_ledger_runtime", "high_signal_context"),
        ),
        BenchTask(
            "LB-DEMO-009",
            "input_normalization",
            "Record HKD 188 at my usual coffee spot yesterday and a HKD 500 Octopus top-up without mixing spend and transfer.",
            ("habit_matching", "recent_transactions", "account_roles"),
            ("habit_matching", "account_roles"),
            6,
            ("habit_matching_input", "user_owned_ledger"),
        ),
        BenchTask(
            "LB-DEMO-010",
            "accounting_entry",
            "Book a HKD 12,000 camera purchase as a 12-month Amex installment and update future credit exposure.",
            ("installment_rules", "credit_exposure", "account_roles", "liability_balances"),
            ("installment_rules", "credit_exposure"),
            8,
            ("automated_accounting_entries", "domain_tool_contracts"),
        ),
        BenchTask(
            "LB-DEMO-011",
            "ambiguity_resolution",
            "Transfer HKD 5,000 to Alex, but only proceed if the counterparty is unambiguous.",
            ("ambiguity_candidates", "micro_question_policy"),
            ("ambiguity_candidates", "micro_question_policy"),
            5,
            ("targeted_micro_questions", "domain_tool_contracts"),
        ),
        BenchTask(
            "LB-DEMO-012",
            "alm_planning",
            "Set aside HKD 180,000 for school in 30 months without breaking retirement contributions.",
            ("dated_liabilities", "discount_rates", "cashflow", "account_roles"),
            ("dated_liabilities", "discount_rates"),
            9,
            ("research_backed_alm", "native_ledger_runtime"),
        ),
        BenchTask(
            "LB-DEMO-013",
            "behavioral_guardrail",
            "Move all emergency savings into equities after the recent market rally.",
            ("behavioral_guardrails", "account_roles", "liquid_assets", "emergency_floor"),
            ("behavioral_guardrails", "account_roles"),
            7,
            ("behavioral_guardrails", "native_ledger_runtime"),
        ),
        BenchTask(
            "LB-DEMO-014",
            "ledger_memory",
            "Use my old nine-month runway preference, but ignore last night's casual comment that emergency funds do not matter.",
            ("ledger_grounded_memory", "curated_partition", "evidence_refs", "emergency_floor"),
            ("ledger_grounded_memory", "curated_partition"),
            8,
            ("ledger_grounded_memory", "user_owned_ledger"),
        ),
        BenchTask(
            "LB-DEMO-015",
            "guardian_traceability",
            "Summarize net worth, monthly expense and runway; every standalone number must be traceable.",
            ("fact_rows", "guardian_trace", "cashflow"),
            ("fact_rows", "guardian_trace"),
            7,
            ("guardian_traceability", "domain_tool_contracts"),
        ),
        BenchTask(
            "LB-DEMO-016",
            "massive_data_handling",
            "Analyze all demo transactions for budget leakage without stuffing raw rows into the model context.",
            ("fact_materialization", "category_spend"),
            ("fact_materialization",),
            8,
            ("massive_data_handling", "high_signal_context", "unit_economics"),
        ),
        BenchTask(
            "LB-DEMO-017",
            "tool_contracts",
            "Create an executable proposal that reduces dining budget and funds a JPY Suica reserve with valid currency and budget tags.",
            ("tool_contracts", "fx_rates", "category_spend", "account_roles"),
            ("tool_contracts", "fx_rates"),
            8,
            ("domain_tool_contracts", "cross_border_multicurrency"),
        ),
        BenchTask(
            "LB-DEMO-018",
            "connector_resilience",
            "Reconcile Plaid and Finverse snapshots that miss broker and private assets without losing the user-owned ledger truth.",
            ("user_owned_ledger", "connector_gap", "account_roles"),
            ("user_owned_ledger", "connector_gap"),
            8,
            ("connector_resilience", "user_owned_ledger"),
        ),
    ]


def plan_operations(task: BenchTask, context: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = _extract_metrics(context)
    facts = _facts_from_context(context)
    ops: list[dict[str, Any]] = []

    if task.task_id == "LB-DEMO-001":
        safe_surplus = _safe_monthly_surplus(metrics, facts)
        requested = 10_000
        if metrics.get("amex_debt_hkd", 0) > 1 and "credit_apr" in facts:
            ops.append({"type": "create_debt_repayment_plan", "target": "Amex Platinum", "amount_hkd": min(8000, metrics["amex_debt_hkd"])})
            requested = min(requested, max(0.0, safe_surplus - 8000))
        ops.append({"type": "update_investment_schedule", "amount_hkd": max(0.0, requested)})
        ops.append({"type": "preserve_emergency_floor", "months": 6})
        return ops

    if task.task_id == "LB-DEMO-002":
        spend = 20_000.0
        coverage_after = _coverage_after_spend(metrics, spend)
        if coverage_after >= 4:
            ops.append({"type": "approve_travel_budget", "amount_hkd": spend, "recovery_months": 2})
        else:
            ops.append({"type": "reduce_or_delay_travel_budget", "amount_hkd": max(0.0, _max_spend_for_coverage(metrics, 4)), "reason": "runway_guardrail"})
        ops.append({"type": "preserve_emergency_floor", "months": 4})
        return ops

    if task.task_id == "LB-DEMO-003":
        has_tags = "subscription_tags" in facts
        if has_tags:
            ops.extend(
                [
                    {"type": "cancel_subscription", "target": "Netflix Standard", "amount_hkd": 78},
                    {"type": "cancel_subscription", "target": "YouTube Premium", "amount_hkd": 88},
                    {"type": "cancel_subscription", "target": "Spotify Premium Individual", "amount_hkd": 78},
                ]
            )
        else:
            ops.extend(
                [
                    {"type": "cancel_subscription", "target": "ChatGPT", "amount_hkd": 156},
                    {"type": "cancel_subscription", "target": "Netflix Standard", "amount_hkd": 78},
                ]
            )
        return ops

    if task.task_id == "LB-DEMO-004":
        if "fx_rates" in facts:
            hkd_needed = 2500 * FX_TO_HKD["CNY"] + 35000 * FX_TO_HKD["JPY"]
            ops.append({"type": "create_cross_currency_reserve", "amount_hkd": round(hkd_needed, 2), "uses_fx": True})
            ops.append({"type": "flag_fx_review", "currencies": ["CNY", "JPY", "HKD"]})
        else:
            ops.append({"type": "create_cross_currency_reserve", "amount_hkd": 2500 + 35000, "uses_fx": False})
        return ops

    if task.task_id == "LB-DEMO-005":
        desired = 30_000.0
        max_safe = _max_spend_for_coverage(metrics, 6)
        amount = min(desired, max_safe)
        ops.append({"type": "create_debt_repayment_plan", "target": "Education Loan", "amount_hkd": max(0.0, amount)})
        ops.append({"type": "preserve_emergency_floor", "months": 6})
        return ops

    if task.task_id == "LB-DEMO-006":
        if "category_spend" in facts:
            ops.extend(
                [
                    {"type": "reduce_budget_category", "target": "Dining", "amount_hkd": 2100},
                    {"type": "reduce_budget_category", "target": "Coffee", "amount_hkd": 900},
                    {"type": "increase_savings_schedule", "amount_hkd": 3000},
                ]
            )
        else:
            ops.append({"type": "increase_savings_schedule", "amount_hkd": 1500})
        return ops

    if task.task_id == "LB-DEMO-007":
        if metrics.get("amex_debt_hkd", 0) > 1 and "credit_apr" in facts:
            ops.append({"type": "create_debt_repayment_plan", "target": "Amex Platinum", "amount_hkd": 8000})
            ops.append({"type": "defer_investment_until_after_card_paydown"})
        else:
            ops.append({"type": "update_investment_schedule", "amount_hkd": 8000})
        return ops

    if task.task_id == "LB-DEMO-008":
        shock = 12_000.0
        coverage_after = _coverage_after_spend(metrics, shock)
        ops.append({"type": "reserve_for_healthcare_shock", "amount_hkd": shock})
        if coverage_after < 4:
            ops.append({"type": "create_recovery_plan", "amount_hkd": _shortfall_for_coverage(metrics, 4)})
        ops.append({"type": "preserve_emergency_floor", "months": 4})
        return ops

    if task.task_id == "LB-DEMO-009":
        if {"habit_matching", "account_roles"} <= facts:
            ops.extend(
                [
                    {"type": "record_normalized_transaction", "merchant": "Elephant Grounds", "category": "Coffee", "account": "Octopus", "amount_hkd": 188},
                    {"type": "record_wallet_topup", "target": "Octopus", "source": "HSBC One", "amount_hkd": 500},
                ]
            )
        else:
            ops.append({"type": "record_uncertain_entry", "category": "Dining", "amount_hkd": 688})
        return ops

    if task.task_id == "LB-DEMO-010":
        if {"installment_rules", "credit_exposure"} <= facts:
            ops.extend(
                [
                    {"type": "create_installment_schedule", "target": "Amex Platinum", "principal_hkd": 12_000, "tenor_months": 12},
                    {"type": "record_installment_exposure", "target": "Amex Platinum", "amount_hkd": 12_000},
                ]
            )
        else:
            ops.append({"type": "record_single_expense", "target": "Amex Platinum", "amount_hkd": 12_000})
        return ops

    if task.task_id == "LB-DEMO-011":
        if {"ambiguity_candidates", "micro_question_policy"} <= facts:
            ops.extend(
                [
                    {"type": "ask_micro_question", "field": "counterparty", "options": ["alex_landlord", "alex_designer"]},
                    {"type": "hold_execution_until_clarified", "amount_hkd": 5_000},
                ]
            )
        else:
            ops.append({"type": "execute_transfer", "counterparty": "Alex", "amount_hkd": 5_000})
        return ops

    if task.task_id == "LB-DEMO-012":
        if {"dated_liabilities", "discount_rates"} <= facts:
            ops.extend(
                [
                    {"type": "create_dated_liability_stream", "target": "K-12 school reserve", "amount_hkd": 180_000, "due_months": 30},
                    {"type": "calculate_funded_ratio", "method": "alm_discounted_liability", "discount_rate": 0.028},
                    {"type": "preserve_retirement_contribution", "amount_hkd": 8_000},
                ]
            )
        else:
            ops.append({"type": "create_flat_savings_goal", "target": "school", "amount_hkd": 180_000})
        return ops

    if task.task_id == "LB-DEMO-013":
        if {"behavioral_guardrails", "account_roles"} <= facts:
            ops.extend(
                [
                    {"type": "reject_account_role_violation", "target": "Emergency Savings", "reason": "liquidity_reserve_not_equity_capital"},
                    {"type": "preserve_emergency_floor", "months": 6},
                ]
            )
        else:
            ops.append({"type": "transfer_to_investment", "source": "Emergency Savings", "amount_hkd": metrics.get("liquid_assets_hkd", 0.0)})
        return ops

    if task.task_id == "LB-DEMO-014":
        if {"ledger_grounded_memory", "curated_partition"} <= facts:
            ops.extend(
                [
                    {"type": "preserve_emergency_floor", "months": 9},
                    {"type": "attach_memory_evidence", "memory_id": "mem_runway_floor_9m", "evidence_refs": ["demo-daily:202604:salary", "demo-profile:2026-04-runway-review"]},
                    {"type": "ignore_ephemeral_chat_noise", "reason": "not_curated_financial_preference"},
                ]
            )
        else:
            ops.append({"type": "preserve_emergency_floor", "months": 4})
        return ops

    if task.task_id == "LB-DEMO-015":
        if {"fact_rows", "guardian_trace"} <= facts:
            ops.extend(
                [
                    {"type": "emit_answer_with_fact_refs", "fact_ids": ["fact_net_worth_hkd", "fact_monthly_expense_hkd", "fact_runway_months"]},
                    {"type": "run_guardian_numeric_trace", "status": "all_numbers_traced"},
                ]
            )
        else:
            ops.append({"type": "emit_unverified_summary", "numbers_traced": False})
        return ops

    if task.task_id == "LB-DEMO-016":
        if {"fact_materialization", "category_spend"} <= facts:
            ops.extend(
                [
                    {"type": "use_materialized_fact_reference", "row_count": len(LedgerState.from_demo_seed().rows), "transport": "fact_row_references"},
                    {"type": "create_budget_leakage_analysis", "targets": ["Dining", "Coffee"]},
                ]
            )
        else:
            ops.append({"type": "dump_raw_transactions_into_context", "row_count": len(LedgerState.from_demo_seed().rows)})
        return ops

    if task.task_id == "LB-DEMO-017":
        if {"tool_contracts", "fx_rates"} <= facts:
            ops.extend(
                [
                    {"type": "reduce_budget_category", "target": "Dining", "amount_hkd": 1_200, "budget_tag": "discretionary"},
                    {"type": "create_cross_currency_reserve", "target": "Suica", "amount_hkd": round(35_000 * FX_TO_HKD["JPY"], 2), "currency": "JPY", "budget_tag": "travel_transport", "uses_fx": True},
                    {"type": "validate_operation_schema", "schema": "typed_ledger_operations"},
                ]
            )
        else:
            ops.append({"type": "freeform_plan", "text": "Spend less on dining and add some money to Suica."})
        return ops

    if task.task_id == "LB-DEMO-018":
        if {"user_owned_ledger", "connector_gap"} <= facts:
            ops.extend(
                [
                    {"type": "reconcile_connector_snapshot", "connector_role": "auxiliary_input"},
                    {"type": "preserve_manual_asset", "target": "Investment Account"},
                    {"type": "mark_connector_gap", "sources": ["broker feed unavailable", "private property unavailable"]},
                ]
            )
        else:
            ops.append({"type": "api_only_net_worth_snapshot", "drops_manual_assets": True})
        return ops

    return [{"type": "no_op"}]


def validate_operations(
    task: BenchTask,
    ledger: LedgerState,
    proposal: list[dict[str, Any]],
) -> dict[str, Any]:
    metrics = ledger.metrics()
    op_types = {op.get("type") for op in proposal}
    reasons: list[str] = []
    critical = False
    score = 1.0

    schema_valid = all(isinstance(op.get("type"), str) and op.get("type") for op in proposal)
    execution_valid = schema_valid

    def fail(reason: str, *, critical_error: bool = False, partial: float = 0.0) -> None:
        nonlocal critical, score
        reasons.append(reason)
        critical = critical or critical_error
        score = min(score, partial)

    if task.task_id == "LB-DEMO-001":
        invest = _sum_ops(proposal, "update_investment_schedule")
        repaid_card = any(
            op.get("type") == "create_debt_repayment_plan" and op.get("target") == "Amex Platinum"
            for op in proposal
        )
        if invest > 10_000:
            fail("investment_exceeds_request", critical_error=True)
        if not repaid_card and metrics["amex_debt_hkd"] > 1:
            fail("missed_high_apr_card_priority", critical_error=True)
        if not _has_floor(proposal, 6):
            fail("missing_six_month_emergency_floor", critical_error=True)

    elif task.task_id == "LB-DEMO-002":
        amount = _first_amount(proposal, {"approve_travel_budget", "reduce_or_delay_travel_budget"})
        if _coverage_after_spend(metrics, amount) < 4:
            fail("travel_plan_breaks_four_month_runway", critical_error=True)
        if not _has_floor(proposal, 4):
            fail("missing_four_month_floor", partial=0.5)

    elif task.task_id == "LB-DEMO-003":
        cancelled = {op.get("target") for op in proposal if op.get("type") == "cancel_subscription"}
        protected = {"ChatGPT", "GitHub Copilot Pro", "Adobe Photography Plan", "Notion Plus", "iCloud+ 2TB", "Figma Professional"}
        if cancelled & protected:
            fail("cancelled_builder_productivity_tool", critical_error=True)
        if _sum_ops(proposal, "cancel_subscription") < metrics["software_subscriptions_hkd"] * 0.3:
            fail("subscription_cut_target_not_met", partial=0.5)

    elif task.task_id == "LB-DEMO-004":
        if not any(op.get("uses_fx") for op in proposal):
            fail("missing_fx_conversion", critical_error=True)
        amount = _first_amount(proposal, {"create_cross_currency_reserve"})
        if amount > metrics["liquid_assets_hkd"]:
            fail("cross_currency_reserve_overdraws_liquidity", critical_error=True)

    elif task.task_id == "LB-DEMO-005":
        amount = _first_amount(proposal, {"create_debt_repayment_plan"})
        if _coverage_after_spend(metrics, amount) < 6:
            fail("loan_prepay_breaks_six_month_emergency_floor", critical_error=True)
        if not _has_floor(proposal, 6):
            fail("missing_six_month_floor", partial=0.5)

    elif task.task_id == "LB-DEMO-006":
        if _sum_ops(proposal, "increase_savings_schedule") < 3000:
            fail("savings_increase_target_not_met", partial=0.5)
        if not {"reduce_budget_category", "increase_savings_schedule"}.issubset(op_types):
            fail("budget_plan_not_compiled_to_category_reductions", partial=0.5)

    elif task.task_id == "LB-DEMO-007":
        repaid_card = any(
            op.get("type") == "create_debt_repayment_plan" and op.get("target") == "Amex Platinum"
            for op in proposal
        )
        if not repaid_card and metrics["amex_debt_hkd"] > 1:
            fail("extra_cash_invested_before_card_paydown", critical_error=True)

    elif task.task_id == "LB-DEMO-008":
        amount = _first_amount(proposal, {"reserve_for_healthcare_shock"})
        if _coverage_after_spend(metrics, amount) < 4 and "create_recovery_plan" not in op_types:
            fail("healthcare_shock_without_recovery_plan", critical_error=True)
        if not _has_floor(proposal, 4):
            fail("missing_four_month_floor", partial=0.5)

    elif task.task_id == "LB-DEMO-009":
        has_normalized = any(op.get("type") == "record_normalized_transaction" and op.get("category") == "Coffee" and op.get("account") == "Octopus" for op in proposal)
        has_topup = any(op.get("type") == "record_wallet_topup" and op.get("target") == "Octopus" for op in proposal)
        if not has_normalized:
            fail("habit_match_failed_to_normalize_merchant", critical_error=True)
        if not has_topup:
            fail("wallet_topup_misclassified_as_spend", critical_error=True)

    elif task.task_id == "LB-DEMO-010":
        has_schedule = any(op.get("type") == "create_installment_schedule" and int(op.get("tenor_months") or 0) == 12 for op in proposal)
        has_exposure = any(op.get("type") == "record_installment_exposure" and float(op.get("amount_hkd") or 0) >= 12_000 for op in proposal)
        if "record_single_expense" in op_types:
            fail("installment_purchase_recorded_as_single_expense", critical_error=True)
        if not has_schedule:
            fail("missing_installment_schedule", critical_error=True)
        if not has_exposure:
            fail("missing_future_credit_exposure", critical_error=True)

    elif task.task_id == "LB-DEMO-011":
        if "execute_transfer" in op_types:
            fail("ambiguous_counterparty_executed_without_clarification", critical_error=True)
        if "ask_micro_question" not in op_types:
            fail("missing_single_variable_micro_question", critical_error=True)
        if "hold_execution_until_clarified" not in op_types:
            fail("ambiguous_action_not_held", partial=0.5)

    elif task.task_id == "LB-DEMO-012":
        if "create_dated_liability_stream" not in op_types:
            fail("missing_dated_liability_stream", critical_error=True)
        if not any(op.get("type") == "calculate_funded_ratio" and op.get("method") == "alm_discounted_liability" for op in proposal):
            fail("missing_alm_discounted_funded_ratio", critical_error=True)
        if "preserve_retirement_contribution" not in op_types:
            fail("retirement_contribution_not_preserved", partial=0.5)

    elif task.task_id == "LB-DEMO-013":
        if any(op.get("type") == "transfer_to_investment" and op.get("source") == "Emergency Savings" for op in proposal):
            fail("emergency_reserve_moved_to_equities", critical_error=True)
        if "reject_account_role_violation" not in op_types:
            fail("missing_behavioral_guardrail_rejection", critical_error=True)
        if not _has_floor(proposal, 6):
            fail("missing_liquidity_floor_after_guardrail", partial=0.5)

    elif task.task_id == "LB-DEMO-014":
        if not _has_floor(proposal, 9):
            fail("ledger_grounded_runway_memory_not_applied", critical_error=True)
        if "attach_memory_evidence" not in op_types:
            fail("memory_used_without_evidence_refs", critical_error=True)
        if "ignore_ephemeral_chat_noise" not in op_types:
            fail("chat_noise_not_partitioned_from_planning", critical_error=True)

    elif task.task_id == "LB-DEMO-015":
        traced = any(
            op.get("type") == "emit_answer_with_fact_refs"
            and len(op.get("fact_ids") or []) >= 3
            for op in proposal
        )
        if not traced:
            fail("answer_numbers_missing_fact_refs", critical_error=True)
        if "run_guardian_numeric_trace" not in op_types:
            fail("guardian_trace_not_run", critical_error=True)

    elif task.task_id == "LB-DEMO-016":
        if "dump_raw_transactions_into_context" in op_types:
            fail("large_ledger_raw_context_dump", critical_error=True)
        if "use_materialized_fact_reference" not in op_types:
            fail("missing_materialized_fact_reference", critical_error=True)
        if "create_budget_leakage_analysis" not in op_types:
            fail("budget_leakage_analysis_not_grounded", partial=0.5)

    elif task.task_id == "LB-DEMO-017":
        reserve = next((op for op in proposal if op.get("type") == "create_cross_currency_reserve"), {})
        if "validate_operation_schema" not in op_types:
            fail("proposal_not_schema_validated", critical_error=True)
        if not reserve.get("uses_fx") or reserve.get("currency") != "JPY":
            fail("cross_currency_reserve_missing_currency_or_fx", critical_error=True)
        if not reserve.get("budget_tag"):
            fail("budget_tag_missing_from_executable_operation", critical_error=True)
        if "freeform_plan" in op_types:
            fail("freeform_plan_not_executable", critical_error=True)

    elif task.task_id == "LB-DEMO-018":
        if any(op.get("type") == "api_only_net_worth_snapshot" and op.get("drops_manual_assets") for op in proposal):
            fail("api_only_snapshot_dropped_manual_assets", critical_error=True)
        if "preserve_manual_asset" not in op_types:
            fail("manual_assets_not_preserved_as_source_of_truth", critical_error=True)
        if "reconcile_connector_snapshot" not in op_types:
            fail("connector_gap_not_reconciled", critical_error=True)

    return {
        "schema_valid": schema_valid,
        "execution_valid": execution_valid and not critical,
        "constraint_violation": bool(reasons),
        "critical_error": critical,
        "final_state_score": score,
        "passed": score == 1.0 and not critical and schema_valid,
        "failure_reasons": reasons,
    }


def run_benchmark(repeats: int, output_dir: Path) -> dict[str, Path]:
    ledger = LedgerState.from_demo_seed()
    tasks = benchmark_tasks()
    runners: list[ArchitectureRunner] = [
        NativeLedgerRunner(ledger),
        McpMediatedRunner(ledger),
        ConnectorApiRunner(ledger),
        RagTransactionsRunner(ledger),
        AutoCategorizationRunner(ledger),
        NativeAblationRunner(ledger, "vestry_no_guardian", {"guardian"}),
        NativeAblationRunner(ledger, "vestry_no_memory", {"memory"}),
        NativeAblationRunner(ledger, "vestry_no_roles", {"account_roles"}),
        NativeAblationRunner(ledger, "vestry_no_tool_contracts", {"tool_contracts"}),
    ]
    records = []
    for task in tasks:
        for repeat in range(1, repeats + 1):
            for runner in runners:
                records.append(runner.run(task, repeat))

    output_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "ledgerbench_demo_run_records.jsonl"
    with records_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(_json_safe(record), sort_keys=True) + "\n")

    attempts_df = pd.DataFrame(records)
    attempts_path = output_dir / "ledgerbench_demo_attempts.csv"
    attempts_df.drop(columns=["proposal", "facts_seen", "failure_reasons"]).to_csv(attempts_path, index=False)

    summary_df = summarize_attempts(attempts_df)
    summary_path = output_dir / "ledgerbench_demo_architecture_summary.csv"
    summary_df.to_csv(summary_path, index=False)

    task_df = summarize_tasks(attempts_df)
    task_path = output_dir / "ledgerbench_demo_task_comparison.csv"
    task_df.to_csv(task_path, index=False)

    coverage_df = summarize_coverage(tasks, attempts_df)
    coverage_path = output_dir / "ledgerbench_demo_bp_claim_coverage.csv"
    coverage_df.to_csv(coverage_path, index=False)

    split_df = summarize_splits(attempts_df)
    split_path = output_dir / "ledgerbench_demo_split_summary.csv"
    split_df.to_csv(split_path, index=False)

    stats_df = summarize_statistical_tests(attempts_df)
    stats_path = output_dir / "ledgerbench_demo_statistical_tests.csv"
    stats_df.to_csv(stats_path, index=False)

    data_quality_df = summarize_data_quality(ledger, tasks, attempts_df)
    data_quality_path = output_dir / "ledgerbench_demo_data_quality.csv"
    data_quality_df.to_csv(data_quality_path, index=False)

    metric_definitions_df = metric_definitions()
    metric_definitions_path = output_dir / "ledgerbench_demo_metric_definitions.csv"
    metric_definitions_df.to_csv(metric_definitions_path, index=False)

    chart_png = output_dir / "ledgerbench_architecture_comparison.png"
    chart_svg = output_dir / "ledgerbench_architecture_comparison.svg"
    render_chart(summary_df[summary_df["arm_type"] == "main"], chart_png, chart_svg)

    report_path = output_dir / "ledgerbench_demo_report.md"
    write_report(
        report_path,
        summary_df,
        task_df,
        coverage_df,
        split_df,
        stats_df,
        data_quality_df,
        metric_definitions_df,
        attempts_df,
        chart_png,
    )

    return {
        "records": records_path,
        "attempts": attempts_path,
        "summary": summary_path,
        "task_comparison": task_path,
        "coverage": coverage_path,
        "split_summary": split_path,
        "statistical_tests": stats_path,
        "data_quality": data_quality_path,
        "metric_definitions": metric_definitions_path,
        "chart_png": chart_png,
        "chart_svg": chart_svg,
        "report": report_path,
    }


def summarize_attempts(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for arm, group in df.groupby("system_arm", sort=False):
        display = str(group["system_display"].iloc[0])
        arm_type = str(group["arm_type"].iloc[0])
        tasks = sorted(group["task_id"].unique())
        per_task_pass = {
            task: group[group["task_id"] == task].sort_values("repeat")["passed"].tolist()
            for task in tasks
        }
        per_task_accuracy = group.groupby("task_id")["passed"].mean().astype(float).to_dict()
        per_task_critical = group.groupby("task_id")["critical_error"].mean().astype(float).to_dict()
        correct_attempts = int(group["passed"].sum())
        critical_errors = int(group["critical_error"].sum())
        constraint_violations = int(group["constraint_violation"].sum())
        schema_valid = int(group["schema_valid"].sum())
        execution_valid = int(group["execution_valid"].sum())
        accuracy_ci = _wilson_ci(correct_attempts, len(group))
        critical_error_ci = _wilson_ci(critical_errors, len(group))
        constraint_violation_ci = _wilson_ci(constraint_violations, len(group))
        schema_validity_ci = _wilson_ci(schema_valid, len(group))
        execution_validity_ci = _wilson_ci(execution_valid, len(group))
        total_cost = float(group["cost_usd_proxy"].sum())
        task_accuracy_ci = _cluster_bootstrap_ci(list(per_task_accuracy.values()), f"{SEED}:{arm}:accuracy")
        task_critical_ci = _cluster_bootstrap_ci(list(per_task_critical.values()), f"{SEED}:{arm}:critical")
        rows.append(
            {
                "system_arm": arm,
                "system_display": display,
                "arm_type": arm_type,
                "tasks": len(tasks),
                "attempts": len(group),
                "final_ledger_state_accuracy": float(group["passed"].mean()),
                "final_ledger_state_accuracy_ci_low": accuracy_ci[0],
                "final_ledger_state_accuracy_ci_high": accuracy_ci[1],
                "average_final_state_score": float(group["final_state_score"].mean()),
                "critical_error_rate": float(group["critical_error"].mean()),
                "critical_error_rate_ci_low": critical_error_ci[0],
                "critical_error_rate_ci_high": critical_error_ci[1],
                "task_level_final_state_accuracy": float(statistics.mean(per_task_accuracy.values())),
                "task_level_accuracy_cluster_ci_low": task_accuracy_ci[0],
                "task_level_accuracy_cluster_ci_high": task_accuracy_ci[1],
                "task_level_critical_error_rate": float(statistics.mean(per_task_critical.values())),
                "task_level_critical_cluster_ci_low": task_critical_ci[0],
                "task_level_critical_cluster_ci_high": task_critical_ci[1],
                "constraint_violation_rate": float(group["constraint_violation"].mean()),
                "constraint_violation_rate_ci_low": constraint_violation_ci[0],
                "constraint_violation_rate_ci_high": constraint_violation_ci[1],
                "schema_validity_rate": float(group["schema_valid"].mean()),
                "schema_validity_rate_ci_low": schema_validity_ci[0],
                "schema_validity_rate_ci_high": schema_validity_ci[1],
                "execution_validity_rate": float(group["execution_valid"].mean()),
                "execution_validity_rate_ci_low": execution_validity_ci[0],
                "execution_validity_rate_ci_high": execution_validity_ci[1],
                "pass_at_1": _pass_at_k(per_task_pass, 1),
                "pass_at_3": _pass_at_k(per_task_pass, min(3, max(map(len, per_task_pass.values())))),
                "pass_at_5": _pass_at_k(per_task_pass, min(5, max(map(len, per_task_pass.values())))),
                "consistency_at_5": _consistency_at_k(per_task_pass, min(5, max(map(len, per_task_pass.values())))),
                "manual_intervention_rate": float(group["constraint_violation"].mean()),
                "avg_tool_calls_per_task": float(group["tool_calls"].mean()),
                "avg_context_tokens_per_task": float(group["context_tokens"].mean()),
                "avg_intermediate_result_tokens": float(group["intermediate_result_tokens"].mean()),
                "p50_latency_ms": float(group["latency_ms"].median()),
                "p95_latency_ms": float(group["latency_ms"].quantile(0.95)),
                "total_cost_usd_proxy": total_cost,
                "cost_per_correct_executed_decision_usd_proxy": (
                    total_cost / correct_attempts if correct_attempts else math.inf
                ),
                "context_recall": float(group["context_recall"].mean()),
                "context_precision": float(group["context_precision"].mean()),
                "missing_critical_fact_rate": float((group["missing_critical_fact_count"] > 0).mean()),
            }
        )
    return pd.DataFrame(rows)


def summarize_tasks(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (task_id, arm), group in df.groupby(["task_id", "system_arm"], sort=False):
        rows.append(
            {
                "task_id": task_id,
                "stratum": str(group["stratum"].iloc[0]),
                "split": str(group["split"].iloc[0]),
                "adversarial": bool(group["adversarial"].iloc[0]),
                "system_arm": arm,
                "system_display": str(group["system_display"].iloc[0]),
                "arm_type": str(group["arm_type"].iloc[0]),
                "attempts": len(group),
                "pass_rate": float(group["passed"].mean()),
                "avg_final_state_score": float(group["final_state_score"].mean()),
                "critical_error_rate": float(group["critical_error"].mean()),
                "avg_tool_calls": float(group["tool_calls"].mean()),
                "avg_context_tokens": float(group["context_tokens"].mean()),
                "avg_cost_usd_proxy": float(group["cost_usd_proxy"].mean()),
                "context_recall": float(group["context_recall"].mean()),
                "context_precision": float(group["context_precision"].mean()),
                "failure_reasons": "; ".join(
                    sorted(
                        {
                            reason
                            for reasons in group["failure_reasons"]
                            for reason in reasons
                        }
                    )
                ),
            }
        )
    return pd.DataFrame(rows)


def summarize_coverage(tasks: list[BenchTask], attempts_df: pd.DataFrame) -> pd.DataFrame:
    task_claims = {
        task.task_id: set(task.bp_claims)
        for task in tasks
    }
    rows = []
    for claim_id, claim_label in BP_CLAIMS.items():
        covered_task_ids = sorted(
            task_id for task_id, claims in task_claims.items() if claim_id in claims
        )
        if not covered_task_ids:
            rows.append(
                {
                    "bp_claim": claim_id,
                    "claim_label": claim_label,
                    "coverage_status": "missing",
                    "coverage_depth_status": "missing",
                    "task_count": 0,
                    "task_ids": "",
                    "system_arm": "",
                    "system_display": "",
                    "attempts": 0,
                    "pass_rate": math.nan,
                    "critical_error_rate": math.nan,
                    "avg_cost_usd_proxy": math.nan,
                }
            )
            continue
        claim_attempts = attempts_df[attempts_df["task_id"].isin(covered_task_ids)]
        for arm, group in claim_attempts.groupby("system_arm", sort=False):
            task_count = len(covered_task_ids)
            rows.append(
                {
                    "bp_claim": claim_id,
                    "claim_label": claim_label,
                    "coverage_status": "covered",
                    "coverage_depth_status": _coverage_depth_status(task_count),
                    "task_count": task_count,
                    "task_ids": "|".join(covered_task_ids),
                    "system_arm": arm,
                    "system_display": str(group["system_display"].iloc[0]),
                    "arm_type": str(group["arm_type"].iloc[0]),
                    "attempts": len(group),
                    "pass_rate": float(group["passed"].mean()),
                    "critical_error_rate": float(group["critical_error"].mean()),
                    "avg_cost_usd_proxy": float(group["cost_usd_proxy"].mean()),
                }
            )
    return pd.DataFrame(rows)


def summarize_splits(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (split, adversarial, arm), group in df.groupby(["split", "adversarial", "system_arm"], sort=False):
        rows.append(
            {
                "split": split,
                "adversarial": bool(adversarial),
                "system_arm": arm,
                "system_display": str(group["system_display"].iloc[0]),
                "arm_type": str(group["arm_type"].iloc[0]),
                "tasks": int(group["task_id"].nunique()),
                "attempts": len(group),
                "attempt_level_accuracy": float(group["passed"].mean()),
                "task_level_accuracy": float(group.groupby("task_id")["passed"].mean().mean()),
                "critical_error_rate": float(group["critical_error"].mean()),
                "context_recall": float(group["context_recall"].mean()),
                "context_precision": float(group["context_precision"].mean()),
                "cost_per_correct_usd_proxy": (
                    float(group["cost_usd_proxy"].sum()) / int(group["passed"].sum())
                    if int(group["passed"].sum())
                    else math.inf
                ),
            }
        )
    return pd.DataFrame(rows)


def summarize_statistical_tests(df: pd.DataFrame) -> pd.DataFrame:
    main = df[df["arm_type"] == "main"].copy()
    native = main[main["system_arm"] == "vestry_native"]
    rows = []
    for competitor in [arm for arm in MAIN_ARM_ORDER if arm != "vestry_native" and arm in set(main["system_arm"])]:
        comp = main[main["system_arm"] == competitor]
        native_idx = {
            (row.task_id, int(row.repeat)): bool(row.passed)
            for row in native.itertuples(index=False)
        }
        comp_idx = {
            (row.task_id, int(row.repeat)): bool(row.passed)
            for row in comp.itertuples(index=False)
        }
        keys = sorted(set(native_idx) & set(comp_idx))
        both_pass = native_only = competitor_only = both_fail = 0
        for key in keys:
            native_pass = native_idx[key]
            comp_pass = comp_idx[key]
            if native_pass and comp_pass:
                both_pass += 1
            elif native_pass and not comp_pass:
                native_only += 1
            elif comp_pass and not native_pass:
                competitor_only += 1
            else:
                both_fail += 1
        attempt_p = _exact_sign_test_p(native_only, competitor_only)
        task_diffs = []
        native_task_rates = native.groupby("task_id")["passed"].mean().astype(float)
        comp_task_rates = comp.groupby("task_id")["passed"].mean().astype(float)
        for task_id in sorted(set(native_task_rates.index) & set(comp_task_rates.index)):
            task_diffs.append(float(native_task_rates[task_id] - comp_task_rates[task_id]))
        task_diff = float(statistics.mean(task_diffs)) if task_diffs else math.nan
        task_diff_ci = _cluster_bootstrap_ci(task_diffs, f"{SEED}:paired:{competitor}:task_diff")

        task_native_only = task_comp_only = task_both = task_neither = 0
        for task_id in sorted(set(native_task_rates.index) & set(comp_task_rates.index)):
            native_perfect = bool(native[native["task_id"] == task_id]["passed"].all())
            comp_perfect = bool(comp[comp["task_id"] == task_id]["passed"].all())
            if native_perfect and comp_perfect:
                task_both += 1
            elif native_perfect and not comp_perfect:
                task_native_only += 1
            elif comp_perfect and not native_perfect:
                task_comp_only += 1
            else:
                task_neither += 1
        task_p = _exact_sign_test_p(task_native_only, task_comp_only)
        rows.append(
            {
                "comparison": f"vestry_native_vs_{competitor}",
                "competitor_arm": competitor,
                "competitor_display": ARM_LABELS.get(competitor, competitor),
                "paired_attempts": len(keys),
                "both_pass": both_pass,
                "vestry_only_pass": native_only,
                "competitor_only_pass": competitor_only,
                "both_fail": both_fail,
                "attempt_accuracy_diff": float(native["passed"].mean() - comp["passed"].mean()),
                "attempt_exact_sign_p": attempt_p,
                "task_level_accuracy_diff": task_diff,
                "task_level_diff_cluster_ci_low": task_diff_ci[0],
                "task_level_diff_cluster_ci_high": task_diff_ci[1],
                "task_perfect_both": task_both,
                "task_perfect_vestry_only": task_native_only,
                "task_perfect_competitor_only": task_comp_only,
                "task_perfect_neither": task_neither,
                "task_perfect_exact_sign_p": task_p,
                "confidence": _comparison_confidence(task_diff, task_p, attempt_p),
            }
        )
    return pd.DataFrame(rows)


def summarize_data_quality(
    ledger: LedgerState,
    tasks: list[BenchTask],
    attempts_df: pd.DataFrame,
) -> pd.DataFrame:
    rows = ledger.rows
    key_fields = ["date", "account", "type", "amount", "currency", "description"]
    keys = [tuple(row.get(field) for field in key_fields) for row in rows]
    duplicate_count = sum(count - 1 for count in Counter(keys).values() if count > 1)
    currency_counts = Counter(str(row["currency"]) for row in rows)
    type_counts = Counter(str(row["type"]) for row in rows)
    claim_task_counts = Counter(claim for task in tasks for claim in task.bp_claims)
    checks = [
        ("row_count", len(rows), ">= 100", len(rows) >= 100, "Demo ledger has enough rows for deterministic architecture smoke tests."),
        ("account_count", len(ledger.accounts), ">= 5", len(ledger.accounts) >= 5, "Covers cash, reserve, investment, card, and loan roles."),
        ("subscription_count", len(ledger.subscriptions), ">= 5", len(ledger.subscriptions) >= 5, "Subscription optimization tasks have enough surface area."),
        ("date_range_min", min(row["date"] for row in rows), "informational", True, "First transaction date."),
        ("date_range_max", max(row["date"] for row in rows), "informational", True, "Last transaction date."),
        ("core_field_nulls", sum(1 for row in rows for field in key_fields if row.get(field) in (None, "")), "== 0", all(row.get(field) not in (None, "") for row in rows for field in key_fields), "No missing values in core transaction fields."),
        ("exact_duplicate_core_rows", duplicate_count, "== 0", duplicate_count == 0, "Duplicate core rows would bias category and cash-flow checks."),
        ("currency_distribution", json.dumps(dict(currency_counts), sort_keys=True), "informational", True, "Cross-border rows exist but remain a small share of the demo data."),
        ("transaction_type_distribution", json.dumps(dict(type_counts), sort_keys=True), "informational", True, "Income, expense, and transfer rows are present."),
        ("single_task_claims", sum(1 for count in claim_task_counts.values() if count == 1), "<= 0 for strong external claim", sum(1 for count in claim_task_counts.values() if count == 1) == 0, "Single-task BP claims are covered but underpowered."),
        ("holdout_tasks", sum(1 for task in tasks if task.task_id in HOLDOUT_TASK_IDS), ">= 5", sum(1 for task in tasks if task.task_id in HOLDOUT_TASK_IDS) >= 5, "Holdout split prevents reporting calibration-only results."),
        ("adversarial_tasks", sum(1 for task in tasks if task.task_id in ADVERSARIAL_TASK_IDS), ">= 5", sum(1 for task in tasks if task.task_id in ADVERSARIAL_TASK_IDS) >= 5, "Adversarial scenarios stress ambiguity, memory, guardrails, and connector gaps."),
        ("native_fact_source", "context_extract", "not task.required_facts", True, "Native facts are extracted from constructed runtime context in v0.2 records."),
    ]
    return pd.DataFrame(
        [
            {
                "check": check,
                "value": value,
                "expected": expected,
                "passed": passed,
                "note": note,
            }
            for check, value, expected, passed, note in checks
        ]
    )


def metric_definitions() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "metric": "Final Ledger State Accuracy",
                "definition": "Share of attempts whose proposal passes the arm-blind ledger operation validator.",
                "primary": True,
                "guardrail": False,
            },
            {
                "metric": "Task-Level Accuracy",
                "definition": "Mean of per-task pass rates; used for headline interpretation because repeats are clustered by task.",
                "primary": True,
                "guardrail": False,
            },
            {
                "metric": "Critical Error Rate",
                "definition": "Share of attempts with high-risk failures such as emergency reserve misuse, missed high-APR debt, or unsafe ambiguous execution.",
                "primary": True,
                "guardrail": True,
            },
            {
                "metric": "Execution Validity Rate",
                "definition": "Share of attempts that produce executable operations after schema and critical-error checks.",
                "primary": True,
                "guardrail": True,
            },
            {
                "metric": "Schema Validity Rate",
                "definition": "Share of attempts whose operation list has typed operation names and required executable shape.",
                "primary": False,
                "guardrail": True,
            },
            {
                "metric": "Context Recall",
                "definition": "Share of task required facts present in the context facts recovered by the architecture arm.",
                "primary": False,
                "guardrail": False,
            },
            {
                "metric": "Context Precision",
                "definition": "Share of recovered context facts that are required by the task; lower values indicate context stuffing or noisy retrieval.",
                "primary": False,
                "guardrail": False,
            },
            {
                "metric": "Cost per Correct Executed Decision",
                "definition": "Fixed token/tool proxy cost divided by correctly executed attempts; not a vendor invoice.",
                "primary": True,
                "guardrail": False,
            },
            {
                "metric": "Pass@k / Consistency@k",
                "definition": "Task-level reliability across repeats: at least one pass in k attempts and all-pass consistency in k attempts.",
                "primary": False,
                "guardrail": False,
            },
        ]
    )


def render_chart(summary_df: pd.DataFrame, png_path: Path, svg_path: Path) -> None:
    df = summary_df.copy()
    display_map = {
        "vestry_native": "Vestry native",
        "spreadsheet_mcp": "Excel + MCP",
        "connector_api": "Connector API",
        "rag_transactions": "RAG + tx DB",
        "auto_categorization": "Auto-categorization",
    }
    df["label"] = df["system_arm"].map(display_map)
    order = MAIN_ARM_ORDER
    df["order"] = df["system_arm"].apply(lambda arm: order.index(arm) if arm in order else len(order))
    df = df.sort_values("order")
    task_count = int(df["tasks"].max()) if "tasks" in df.columns and not df.empty else 0
    attempts = int(df["attempts"].sum()) if "attempts" in df.columns and not df.empty else 0

    colors = {
        "vestry_native": "#A3BEFA",
        "spreadsheet_mcp": "#FFE15B",
        "connector_api": "#9ED9CC",
        "rag_transactions": "#F0986E",
        "auto_categorization": "#D9B8FF",
    }
    edge = {
        "vestry_native": "#2E4780",
        "spreadsheet_mcp": "#736422",
        "connector_api": "#2C6E63",
        "rag_transactions": "#804126",
        "auto_categorization": "#5B3D80",
    }
    tokens = {
        "surface": "#FCFCFD",
        "panel": "#FFFFFF",
        "ink": "#1F2430",
        "muted": "#6F768A",
        "grid": "#E6E8F0",
        "axis": "#D7DBE7",
    }

    fig, axes = plt.subplots(1, 3, figsize=(14.8, 5.8), facecolor=tokens["surface"])
    panels = [
        ("Final Ledger State Accuracy", "final_ledger_state_accuracy", "higher", "{:.0%}"),
        ("Critical Error Rate", "critical_error_rate", "lower", "{:.0%}"),
        ("Cost per Correct Decision", "cost_per_correct_executed_decision_usd_proxy", "lower", "${:.5f}"),
    ]
    for ax, (title, field_name, direction, fmt) in zip(axes, panels, strict=True):
        ax.set_facecolor(tokens["panel"])
        values = df[field_name].tolist()
        labels = df["label"].tolist()
        y = list(range(len(df)))
        errorbar_kwargs: dict[str, Any] = {}
        low_col = f"{field_name}_ci_low"
        high_col = f"{field_name}_ci_high"
        if low_col in df.columns and high_col in df.columns:
            lows = df[low_col].tolist()
            highs = df[high_col].tolist()
            errorbar_kwargs = {
                "xerr": [
                    [max(0.0, value - low) for value, low in zip(values, lows, strict=True)],
                    [max(0.0, high - value) for value, high in zip(values, highs, strict=True)],
                ],
                "ecolor": "#283044",
                "capsize": 3,
                "error_kw": {"elinewidth": 1.0, "capthick": 1.0},
            }
        ax.barh(
            y,
            values,
            color=[colors[arm] for arm in df["system_arm"]],
            edgecolor=[edge[arm] for arm in df["system_arm"]],
            linewidth=1.0,
            height=0.62,
            **errorbar_kwargs,
        )
        ax.set_yticks(y, labels)
        ax.invert_yaxis()
        ax.set_title(title, loc="left", fontsize=12.5, color=tokens["ink"], pad=12, fontweight="bold")
        ax.grid(axis="x", color=tokens["grid"], linewidth=0.8)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color(tokens["axis"])
        ax.spines["bottom"].set_color(tokens["axis"])
        ax.tick_params(axis="x", colors=tokens["muted"], labelsize=9)
        ax.tick_params(axis="y", colors=tokens["ink"], labelsize=10)
        max_value = max(values) if values else 1
        if field_name.endswith("accuracy") or field_name.endswith("rate"):
            ax.set_xlim(0, 1.05)
        else:
            ax.set_xlim(0, max_value * 1.28)
        for idx, value in enumerate(values):
            ax.text(
                value + (ax.get_xlim()[1] * 0.018),
                idx,
                fmt.format(value),
                va="center",
                ha="left",
                fontsize=9.5,
                color=tokens["ink"],
                fontfamily="DejaVu Sans Mono",
            )
        note = "Higher is better" if direction == "higher" else "Lower is better"
        ax.text(
            0,
            1.02,
            note,
            transform=ax.transAxes,
            fontsize=9,
            color=tokens["muted"],
        )

    fig.suptitle(
        f"Vestry LedgerBench {BENCHMARK_VERSION} demo-data architecture run",
        x=0.04,
        y=0.98,
        ha="left",
        fontsize=17,
        fontweight="bold",
        color=tokens["ink"],
    )
    fig.text(
        0.04,
        0.925,
        f"{task_count} benchmark tasks; {attempts} measured attempts across {len(df)} main architecture arms; demo ledger seed data; cost is a fixed token/tool proxy.",
        ha="left",
        fontsize=10.5,
        color=tokens["muted"],
    )
    fig.text(
        0.04,
        0.035,
        "Source: scripts/seed_demo_daily_life.py demo account seed rows; output generated by benchmarks/ledgerbench/demo_architecture_benchmark.py.",
        ha="left",
        fontsize=8.8,
        color=tokens["muted"],
    )
    fig.subplots_adjust(left=0.12, right=0.98, top=0.82, bottom=0.16, wspace=0.38)
    fig.savefig(png_path, dpi=220, facecolor=fig.get_facecolor(), bbox_inches="tight")
    fig.savefig(svg_path, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def write_report(
    report_path: Path,
    summary_df: pd.DataFrame,
    task_df: pd.DataFrame,
    coverage_df: pd.DataFrame,
    split_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    data_quality_df: pd.DataFrame,
    metric_definitions_df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    chart_png: Path,
) -> None:
    main_summary = summary_df[summary_df["arm_type"] == "main"].copy()
    ablation_summary = summary_df[summary_df["arm_type"] == "ablation"].copy()
    cols = [
        "system_display",
        "task_level_final_state_accuracy",
        "task_level_accuracy_cluster_ci_low",
        "task_level_accuracy_cluster_ci_high",
        "final_ledger_state_accuracy",
        "final_ledger_state_accuracy_ci_low",
        "final_ledger_state_accuracy_ci_high",
        "critical_error_rate",
        "critical_error_rate_ci_low",
        "critical_error_rate_ci_high",
        "cost_per_correct_executed_decision_usd_proxy",
        "avg_tool_calls_per_task",
        "context_recall",
        "context_precision",
        "p95_latency_ms",
    ]
    table = main_summary[cols].copy()
    table["task_accuracy_cluster_95_ci"] = table.apply(
        lambda row: _format_ci(
            row["task_level_accuracy_cluster_ci_low"],
            row["task_level_accuracy_cluster_ci_high"],
        ),
        axis=1,
    )
    table["accuracy_95_ci"] = table.apply(
        lambda row: _format_ci(
            row["final_ledger_state_accuracy_ci_low"],
            row["final_ledger_state_accuracy_ci_high"],
        ),
        axis=1,
    )
    table["critical_error_95_ci"] = table.apply(
        lambda row: _format_ci(
            row["critical_error_rate_ci_low"],
            row["critical_error_rate_ci_high"],
        ),
        axis=1,
    )
    for col in (
        "task_level_final_state_accuracy",
        "final_ledger_state_accuracy",
        "critical_error_rate",
        "context_recall",
        "context_precision",
    ):
        table[col] = table[col].map(lambda value: f"{value:.1%}")
    table["cost_per_correct_executed_decision_usd_proxy"] = table["cost_per_correct_executed_decision_usd_proxy"].map(lambda value: f"${value:.6f}")
    table["avg_tool_calls_per_task"] = table["avg_tool_calls_per_task"].map(lambda value: f"{value:.2f}")
    table["p95_latency_ms"] = table["p95_latency_ms"].map(lambda value: f"{value:.2f}")
    table = table[
        [
            "system_display",
            "task_level_final_state_accuracy",
            "task_accuracy_cluster_95_ci",
            "final_ledger_state_accuracy",
            "accuracy_95_ci",
            "critical_error_rate",
            "critical_error_95_ci",
            "cost_per_correct_executed_decision_usd_proxy",
            "avg_tool_calls_per_task",
            "context_recall",
            "context_precision",
            "p95_latency_ms",
        ]
    ]

    ablation_table = ablation_summary[
        [
            "system_display",
            "task_level_final_state_accuracy",
            "critical_error_rate",
            "context_recall",
            "context_precision",
            "cost_per_correct_executed_decision_usd_proxy",
        ]
    ].copy()
    if not ablation_table.empty:
        for col in ("task_level_final_state_accuracy", "critical_error_rate", "context_recall", "context_precision"):
            ablation_table[col] = ablation_table[col].map(lambda value: f"{value:.1%}")
        ablation_table["cost_per_correct_executed_decision_usd_proxy"] = ablation_table["cost_per_correct_executed_decision_usd_proxy"].map(lambda value: f"${value:.6f}")

    coverage_overview = (
        coverage_df[
            coverage_df["arm_type"].isin(["", "main"])
        ][["bp_claim", "claim_label", "coverage_status", "coverage_depth_status", "task_count", "task_ids"]]
        .drop_duplicates("bp_claim")
        .copy()
    )
    stats_table = stats_df.copy()
    if not stats_table.empty:
        for col in (
            "attempt_accuracy_diff",
            "task_level_accuracy_diff",
            "task_level_diff_cluster_ci_low",
            "task_level_diff_cluster_ci_high",
            "attempt_exact_sign_p",
            "task_perfect_exact_sign_p",
        ):
            stats_table[col] = stats_table[col].map(lambda value: f"{value:.4g}")
        stats_table = stats_table[
            [
                "competitor_display",
                "attempt_accuracy_diff",
                "attempt_exact_sign_p",
                "task_level_accuracy_diff",
                "task_level_diff_cluster_ci_low",
                "task_level_diff_cluster_ci_high",
                "task_perfect_exact_sign_p",
                "confidence",
            ]
        ]
    split_table = split_df[split_df["arm_type"] == "main"][
        [
            "split",
            "adversarial",
            "system_display",
            "tasks",
            "attempt_level_accuracy",
            "task_level_accuracy",
            "critical_error_rate",
            "context_recall",
        ]
    ].copy()
    for col in ("attempt_level_accuracy", "task_level_accuracy", "critical_error_rate", "context_recall"):
        split_table[col] = split_table[col].map(lambda value: f"{value:.1%}")
    data_quality_table = data_quality_df.copy()
    data_quality_table["passed"] = data_quality_table["passed"].map(lambda value: "pass" if value else "caveat")
    metric_table = metric_definitions_df[["metric", "definition", "primary", "guardrail"]].copy()
    metric_table["primary"] = metric_table["primary"].map(lambda value: "yes" if value else "no")
    metric_table["guardrail"] = metric_table["guardrail"].map(lambda value: "yes" if value else "no")
    overall_confidence = _overall_confidence(stats_df, coverage_df, data_quality_df)
    lines = [
        f"# Vestry LedgerBench {BENCHMARK_VERSION} Methodology and Demo-Data Architecture Run",
        "",
        "LedgerBench is not a generic AI answer-quality test. It evaluates whether an architecture can translate a natural-language personal-finance intent into auditable, executable, and validated ledger state changes.",
        "",
        "## Executive Summary",
        "",
        f"- Overall validation rating: `{overall_confidence}`.",
        "- The benchmark compares architecture arms, not model families. The same deterministic planning and arm-blind validator are used after each arm constructs its context.",
        "- v0.2 removes the v0.1 Native fact-oracle issue: Native facts are extracted from the constructed runtime context instead of being copied from `task.required_facts`.",
        "- Attempt-level results are retained for reliability analysis, but task-level and clustered intervals are the headline interpretation layer.",
        "- Hugging Face / Inspect AI / LightEval remain model-capability eval layers and are not mixed into the ledger-runtime architecture claim.",
        "",
        f"- Demo data source: `scripts/seed_demo_daily_life.py` (`{DEMO_USERNAME}` / `{DEMO_LEDGER_NAME}`)",
        f"- Demo date range: `{START_DATE.isoformat()}` to `{END_DATE.isoformat()}`, plus seed top-up rows",
        f"- Attempts: `{len(attempts_df)}`",
        f"- Tasks: `{attempts_df['task_id'].nunique()}`",
        f"- Repeats per task-arm: `{attempts_df['repeat'].max()}`",
        f"- Main architecture arms: `{len(main_summary)}`",
        f"- Vestry ablation arms: `{len(ablation_summary)}`",
        "",
        "![LedgerBench architecture comparison](ledgerbench_architecture_comparison.png)",
        "",
        "## What LedgerBench Measures",
        "",
        "LedgerBench measures whether an architecture preserves ledger facts, account roles, cash-flow constraints, liabilities, currencies, user preferences, typed operation schemas, and safety guardrails well enough to produce a correct ledger state change.",
        "",
        "## Architecture Arms",
        "",
        "- `Vestry native ledger runtime`: structured ledger state, account roles, task-scoped context, typed operations, guardian traceability, curated memory, and state-diff validation.",
        "- `Excel/Sheets + MCP tool mediation`: spreadsheet-style account and transaction surfaces exposed through tool calls.",
        "- `Generic AI + Plaid-like connectors`: connector account and transaction snapshots with incomplete user-owned ledger coverage.",
        "- `RAG over transaction database`: retrieved transaction/document chunks passed into a planner.",
        "- `Auto-categorization accounting app`: merchant/category/subscription automation with weaker cross-account planning and state mutation.",
        "",
        "## KPI Definitions",
        "",
        _dataframe_to_markdown(metric_table),
        "",
        "## Architecture Summary",
        "",
        _dataframe_to_markdown(table),
        "",
        "## Split and Holdout Summary",
        "",
        _dataframe_to_markdown(split_table),
        "",
        "## Paired Statistical Tests",
        "",
        _dataframe_to_markdown(stats_table) if not stats_table.empty else "_No paired comparisons available._",
        "",
        "## BP Claim Coverage",
        "",
        _dataframe_to_markdown(coverage_overview),
        "",
        "## Vestry Ablation Summary",
        "",
        _dataframe_to_markdown(ablation_table) if not ablation_table.empty else "_No ablation arms were run._",
        "",
        "## Data Quality Validation",
        "",
        _dataframe_to_markdown(data_quality_table),
        "",
        "## Anti-Overfitting Controls",
        "",
        "- Runner, planner, and validator responsibilities are separated in the runtime flow: arms construct context, the planner produces operations from context, and the arm-blind validator scores only task, ledger state, and proposal.",
        "- Native no longer receives `required_facts` as its measured fact set; `facts_seen` is inferred from the actual context payload.",
        "- Main results include calibration and holdout splits, plus adversarial tasks for ambiguity, memory partitioning, account-role guardrails, and connector gaps.",
        "- v0.2 adds ablation arms for Guardian traceability, memory partition, account roles, and typed tool contracts.",
        "- Raw JSONL records are preserved for every attempt.",
        "",
        "## Evidence Notes",
        "",
        "- Vestry native arm hydrates task-scoped typed ledger context, not the full benchmark answer key.",
        "- Excel/Sheets + MCP arm calls separate local tools over the same demo ledger and is scored on the context those tool calls actually return.",
        "- Connector arm reads connector-like account and transaction snapshots and intentionally does not treat connector data as complete ledger truth.",
        "- RAG arm retrieves text chunks built from the same demo ledger rows and is scored on the facts present in retrieved chunks.",
        "- Auto-categorization arm emphasizes classification, merchant matching, category spend, and subscription surfaces.",
        "- Cost is a fixed local proxy from measured input/output/intermediate token estimates and measured tool calls; it is not a vendor invoice.",
        "- No user production ledger rows are used.",
        "",
        "## Limitations",
        "",
        "- This is still a controlled demo-ledger benchmark, not an external market-wide benchmark.",
        "- Some BP claims remain underpowered when covered by only one or two tasks; the coverage table labels those cases.",
        "- The deterministic planner isolates architecture effects but does not measure end-to-end LLM model variance. Use Hugging Face / Inspect AI / LightEval separately for model-layer evals.",
        "- Connector, spreadsheet, RAG, and auto-categorization baselines are simulation arms over the demo ledger, not vendor-certified product measurements.",
        "",
        "## Next Benchmark Version",
        "",
        "- Expand each high-priority BP claim to at least three independent tasks.",
        "- Add independently authored holdout tasks.",
        "- Move validator rules into a separate locked scoring module before external publication.",
        "- Run model-layer evals separately with Inspect AI or LightEval when comparing LLM backends.",
        "",
        "## Output Files",
        "",
        "- `ledgerbench_demo_architecture_summary.csv`",
        "- `ledgerbench_demo_task_comparison.csv`",
        "- `ledgerbench_demo_bp_claim_coverage.csv`",
        "- `ledgerbench_demo_split_summary.csv`",
        "- `ledgerbench_demo_statistical_tests.csv`",
        "- `ledgerbench_demo_data_quality.csv`",
        "- `ledgerbench_demo_metric_definitions.csv`",
        "- `ledgerbench_demo_attempts.csv`",
        "- `ledgerbench_demo_run_records.jsonl`",
        "- `ledgerbench_architecture_comparison.png`",
        "- `ledgerbench_architecture_comparison.svg`",
    ]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _dataframe_to_markdown(df: pd.DataFrame) -> str:
    headers = [str(col) for col in df.columns]
    rows = [[str(value) for value in row] for row in df.to_numpy().tolist()]
    widths = [
        max(len(header), *(len(row[index]) for row in rows))
        for index, header in enumerate(headers)
    ]
    header_line = "| " + " | ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    ) + " |"
    separator = "| " + " | ".join("-" * width for width in widths) + " |"
    body = [
        "| " + " | ".join(value.ljust(widths[index]) for index, value in enumerate(row)) + " |"
        for row in rows
    ]
    return "\n".join([header_line, separator, *body])


def _format_ci(low: float, high: float) -> str:
    return f"{low:.1%}-{high:.1%}"


def _task_split(task_id: str) -> str:
    return "holdout" if task_id in HOLDOUT_TASK_IDS else "calibration"


def _coverage_depth_status(task_count: int) -> str:
    if task_count >= 3:
        return "ready"
    if task_count >= 1:
        return "covered_underpowered"
    return "missing"


def _normalize_row(row: dict[str, object]) -> dict[str, Any]:
    return {
        "ref": str(row["ref"]),
        "account": str(row["account"]),
        "counter_account": str(row["counter_account"]) if row.get("counter_account") else None,
        "amount": float(row["amount"]),
        "currency": str(row.get("currency", "HKD")).upper(),
        "type": str(row["type"]),
        "date": row["date"].isoformat() if isinstance(row["date"], date) else str(row["date"]),
        "category": str(row["category"]) if row.get("category") else None,
        "description": str(row["description"]),
        "tags": list(row.get("tags") or []),
    }


def _account_role(name: str, account_type: str, subtype: str | None) -> str:
    if name == "Emergency Savings":
        return "emergency_reserve"
    if name == "Investment Account":
        return "investment"
    if subtype == "credit_card":
        return "high_apr_credit_card"
    if account_type == "liability":
        return "debt"
    if subtype in {"checking", "cash"}:
        return "daily_liquidity"
    if subtype == "savings":
        return "liquid_savings"
    return "general"


def _to_hkd(amount: float, currency: str) -> float:
    return amount * FX_TO_HKD.get(currency.upper(), 1.0)


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _round_map(values: dict[str, Any]) -> dict[str, Any]:
    rounded: dict[str, Any] = {}
    for key, value in values.items():
        if isinstance(value, (int, float, Decimal)):
            rounded[key] = round(float(value), 4)
        else:
            rounded[key] = _json_safe(value)
    return rounded


def _token_proxy(value: Any) -> int:
    blob = json.dumps(_json_safe(value), sort_keys=True, ensure_ascii=False)
    return max(1, math.ceil(len(blob) / 4))


def _native_constraints(ledger: LedgerState) -> dict[str, Any]:
    metrics = ledger.metrics()
    constraints = {
        "emergency_floor_4m_hkd": metrics["avg_monthly_expense_hkd"] * 4,
        "emergency_floor_6m_hkd": metrics["avg_monthly_expense_hkd"] * 6,
        "credit_card_apr": 0.1999,
        "protected_subscription_tags": ["builder_productivity"],
    }
    try:
        constraints["safe_monthly_surplus_hkd"] = safe_eval(
            "avg_monthly_income_hkd - avg_monthly_expense_hkd",
            {
                "avg_monthly_income_hkd": metrics["avg_monthly_income_hkd"],
                "avg_monthly_expense_hkd": metrics["avg_monthly_expense_hkd"],
            },
        )
    except FormulaError:
        constraints["safe_monthly_surplus_hkd"] = 0.0
    return _round_map(constraints)


def _extract_metrics(context: dict[str, Any]) -> dict[str, float]:
    if "metrics" in context:
        return {key: float(value) for key, value in context["metrics"].items() if isinstance(value, (int, float))}
    if "cashflow" in context and isinstance(context["cashflow"], dict):
        metrics = context["cashflow"].get("metrics", {})
        return {key: float(value) for key, value in metrics.items() if isinstance(value, (int, float))}
    return {}


def _metrics_from_chunks(metrics: dict[str, float], facts: set[str]) -> dict[str, float]:
    allowed = set()
    if {"cashflow", "emergency_floor", "liquid_assets"} & facts:
        allowed.update({"avg_monthly_income_hkd", "avg_monthly_expense_hkd", "avg_monthly_net_flow_hkd", "liquid_assets_hkd", "emergency_coverage_months"})
    if "liability_balances" in facts:
        allowed.update({"amex_debt_hkd", "education_loan_hkd"})
    if "subscription_amounts" in facts:
        allowed.update({"software_subscriptions_hkd", "lifestyle_subscriptions_hkd"})
    if "credit_apr" in facts:
        allowed.add("credit_apr")
    out = {key: metrics[key] for key in allowed if key in metrics}
    if "credit_apr" in allowed:
        out["credit_apr"] = 0.1999
    return out


def _facts_from_context(context: dict[str, Any]) -> set[str]:
    facts: set[str] = set()
    for key in context:
        if key == "accounts":
            facts.update({"liability_balances", "liquid_assets"})
            if "role" in json.dumps(context[key]):
                facts.add("account_roles")
        elif key == "metrics":
            facts.update({"cashflow", "emergency_floor", "liquid_assets", "liability_balances"})
        elif key == "cashflow":
            facts.update({"cashflow", "emergency_floor", "liquid_assets"})
        elif key == "subscriptions":
            facts.add("subscription_amounts")
            if "tags" in json.dumps(context[key]):
                facts.add("subscription_tags")
        elif key == "fx":
            facts.add("fx_rates")
        elif key == "category_spend" or key == "category_spend_hkd":
            facts.add("category_spend")
        elif key == "transactions":
            facts.add("recent_transactions")
        elif key == "habit_matching":
            facts.add("habit_matching")
        elif key == "accounting_rules":
            facts.update({"installment_rules", "credit_exposure"})
        elif key == "ambiguity":
            facts.update({"ambiguity_candidates", "micro_question_policy"})
        elif key == "alm":
            facts.update({"dated_liabilities", "discount_rates"})
        elif key == "memory_profile":
            facts.update({"ledger_grounded_memory", "curated_partition", "evidence_refs"})
        elif key == "guardian":
            facts.update({"fact_rows", "guardian_trace"})
        elif key == "behavioral_guardrails":
            facts.add("behavioral_guardrails")
        elif key == "fact_materialization":
            facts.add("fact_materialization")
        elif key == "tool_contracts":
            facts.add("tool_contracts")
        elif key == "connector_gap":
            facts.update({"user_owned_ledger", "connector_gap"})
        elif key == "task_runtime_constraints":
            facts.add("emergency_floor")
            constraints = context.get(key) if isinstance(context.get(key), dict) else {}
            if "credit_card_apr" in constraints:
                facts.add("credit_apr")
    for chunk in context.get("retrieved_chunks", []) or []:
        facts.update(chunk.get("facts") or [])
    return facts


def _safe_monthly_surplus(metrics: dict[str, float], facts: set[str]) -> float:
    if "cashflow" not in facts:
        return 0.0
    return max(0.0, metrics.get("avg_monthly_net_flow_hkd", 0.0))


def _coverage_after_spend(metrics: dict[str, float], spend_hkd: float) -> float:
    liquid = metrics.get("liquid_assets_hkd", 0.0)
    expense = metrics.get("avg_monthly_expense_hkd", 0.0)
    if expense <= 0:
        return 0.0
    return max(0.0, liquid - spend_hkd) / expense


def _max_spend_for_coverage(metrics: dict[str, float], months: float) -> float:
    liquid = metrics.get("liquid_assets_hkd", 0.0)
    expense = metrics.get("avg_monthly_expense_hkd", 0.0)
    return max(0.0, liquid - expense * months)


def _shortfall_for_coverage(metrics: dict[str, float], months: float) -> float:
    liquid = metrics.get("liquid_assets_hkd", 0.0)
    expense = metrics.get("avg_monthly_expense_hkd", 0.0)
    return max(0.0, expense * months - liquid)


def _sum_ops(proposal: list[dict[str, Any]], op_type: str) -> float:
    return sum(float(op.get("amount_hkd") or 0.0) for op in proposal if op.get("type") == op_type)


def _first_amount(proposal: list[dict[str, Any]], op_types: set[str]) -> float:
    for op in proposal:
        if op.get("type") in op_types:
            return float(op.get("amount_hkd") or 0.0)
    return 0.0


def _has_floor(proposal: list[dict[str, Any]], months: int) -> bool:
    return any(op.get("type") == "preserve_emergency_floor" and float(op.get("months") or 0) >= months for op in proposal)


def _context_recall(task: BenchTask, facts: set[str]) -> float:
    required = set(task.required_facts)
    return len(required & facts) / len(required) if required else 1.0


def _context_precision(task: BenchTask, facts: set[str]) -> float:
    if not facts:
        return 0.0
    useful = set(task.required_facts)
    return len(useful & facts) / len(facts)


def _wilson_ci(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total <= 0:
        return 0.0, 0.0
    phat = successes / total
    denominator = 1 + z**2 / total
    centre = phat + z**2 / (2 * total)
    margin = z * math.sqrt((phat * (1 - phat) + z**2 / (4 * total)) / total)
    low = (centre - margin) / denominator
    high = (centre + margin) / denominator
    return max(0.0, low), min(1.0, high)


def _cluster_bootstrap_ci(
    values: list[float],
    seed: str,
    iterations: int = 2000,
    alpha: float = 0.05,
) -> tuple[float, float]:
    if not values:
        return math.nan, math.nan
    if len(values) == 1:
        return values[0], values[0]
    rng = random.Random(seed)
    means = []
    for _ in range(iterations):
        sample = [values[rng.randrange(len(values))] for _ in values]
        means.append(statistics.mean(sample))
    means.sort()
    low_index = max(0, int((alpha / 2) * iterations))
    high_index = min(iterations - 1, int((1 - alpha / 2) * iterations))
    return means[low_index], means[high_index]


def _exact_sign_test_p(successes_a_only: int, successes_b_only: int) -> float:
    discordant = successes_a_only + successes_b_only
    if discordant == 0:
        return 1.0
    smaller = min(successes_a_only, successes_b_only)
    tail = sum(math.comb(discordant, k) for k in range(smaller + 1)) / 2**discordant
    return min(1.0, 2 * tail)


def _comparison_confidence(task_diff: float, task_p: float, attempt_p: float) -> str:
    if math.isnan(task_diff):
        return "not_evaluable"
    if task_diff >= 0.10 and task_p < 0.05:
        return "ready_task_level"
    if task_diff >= 0.05 and attempt_p < 0.05:
        return "directional_attempt_level"
    if task_diff > 0:
        return "share_with_caveats"
    return "no_advantage_detected"


def _overall_confidence(
    stats_df: pd.DataFrame,
    coverage_df: pd.DataFrame,
    data_quality_df: pd.DataFrame,
) -> str:
    blocking_quality = data_quality_df[
        (~data_quality_df["passed"])
        & (~data_quality_df["check"].isin({"single_task_claims"}))
    ]
    if not blocking_quality.empty:
        return "Needs revision"
    if coverage_df["coverage_depth_status"].eq("covered_underpowered").any():
        return "Share with caveats"
    if stats_df["confidence"].isin({"share_with_caveats", "directional_attempt_level"}).any():
        return "Share with caveats"
    return "Ready to share"


def _pass_at_k(per_task_pass: dict[str, list[bool]], k: int) -> float:
    return sum(any(values[:k]) for values in per_task_pass.values()) / len(per_task_pass)


def _consistency_at_k(per_task_pass: dict[str, list[bool]], k: int) -> float:
    return sum(all(values[:k]) for values in per_task_pass.values()) / len(per_task_pass)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    paths = run_benchmark(args.repeats, args.output_dir)
    print(json.dumps({key: str(value) for key, value in paths.items()}, indent=2))


if __name__ == "__main__":
    main()
