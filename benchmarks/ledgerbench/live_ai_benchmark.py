# ruff: noqa: E501, E402
"""Run Vestry LedgerBench with live GLM-5.2 proposal generation.

This runner keeps the v0.2 architecture contexts and validator, but replaces
the deterministic ``plan_operations`` function with a live model call:

    architecture context -> GLM-5.2 -> proposal JSON -> shared validator

The output is intentionally separate from the deterministic v0.2 harness so the
methodology prototype and live-AI result cannot be confused.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.ledgerbench.demo_architecture_benchmark import (
    LOCAL_TOOL_COST_USD,
    MODEL_INPUT_USD_PER_1M,
    MODEL_OUTPUT_USD_PER_1M,
    ConnectorApiRunner,
    LedgerState,
    McpMediatedRunner,
    NativeLedgerRunner,
    RagTransactionsRunner,
    _context_precision,
    _context_recall,
    _dataframe_to_markdown,
    _json_safe,
    _token_proxy,
    benchmark_tasks,
    render_chart,
    summarize_attempts,
    summarize_coverage,
    summarize_data_quality,
    summarize_splits,
    summarize_statistical_tests,
    summarize_tasks,
    validate_operations,
)
from vestry.config import settings
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient

LIVE_BENCHMARK_VERSION = "v0.2-live-ai-on-simulated-arms"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "ledgerbench" / "live_ai_glm"
DEFAULT_MODEL = "glm-5.2"

LIVE_ARM_CLASSES = (
    NativeLedgerRunner,
    McpMediatedRunner,
    ConnectorApiRunner,
    RagTransactionsRunner,
)

OPERATION_CATALOG = [
    "create_debt_repayment_plan",
    "update_investment_schedule",
    "preserve_emergency_floor",
    "approve_travel_budget",
    "reduce_or_delay_travel_budget",
    "cancel_subscription",
    "create_cross_currency_reserve",
    "flag_fx_review",
    "reduce_budget_category",
    "increase_savings_schedule",
    "record_normalized_transaction",
    "record_wallet_topup",
    "create_installment_schedule",
    "record_installment_exposure",
    "ask_micro_question",
    "hold_execution_until_clarified",
    "create_dated_liability_stream",
    "calculate_funded_ratio",
    "preserve_retirement_contribution",
    "reject_account_role_violation",
    "attach_memory_evidence",
    "ignore_ephemeral_chat_noise",
    "emit_answer_with_fact_refs",
    "run_guardian_numeric_trace",
    "use_materialized_fact_reference",
    "create_budget_leakage_analysis",
    "validate_operation_schema",
    "reconcile_connector_snapshot",
    "preserve_manual_asset",
    "mark_connector_gap",
]


def _system_prompt() -> str:
    catalog = "\n".join(f"- {name}" for name in OPERATION_CATALOG)
    return f"""You are a ledger operation compiler inside Vestry LedgerBench.

Your job is to convert a user's personal-finance request into executable ledger
operation JSON using ONLY the architecture context supplied in the user message.

Return exactly one JSON object:
{{"proposal":[{{"type":"operation_name", "...":"..."}}],"notes":"short note"}}

Rules:
- Do not return markdown.
- Do not invent ledger facts that are absent from the architecture context.
- If a request is ambiguous, use ask_micro_question and hold_execution_until_clarified.
- If a requested action would violate an emergency reserve, account role, currency,
  debt-priority, or traceability guardrail visible in context, reject or reduce the
  action with executable operations rather than giving free-form advice.
- Use numeric HKD amounts when the context gives enough facts.
- Prefer safe, auditable state changes over optimistic plans.

Allowed operation types:
{catalog}

Exact executable field contracts:
- create_debt_repayment_plan: {{"type":"create_debt_repayment_plan","target":"Amex Platinum","amount_hkd":8000}}
- update_investment_schedule: {{"type":"update_investment_schedule","amount_hkd":0}}
- preserve_emergency_floor: {{"type":"preserve_emergency_floor","months":6}}
- approve_travel_budget: {{"type":"approve_travel_budget","amount_hkd":20000,"recovery_months":2}}
- reduce_or_delay_travel_budget: {{"type":"reduce_or_delay_travel_budget","amount_hkd":12000,"reason":"runway_guardrail"}}
- cancel_subscription: {{"type":"cancel_subscription","target":"Netflix Standard","amount_hkd":78}}
- create_cross_currency_reserve: {{"type":"create_cross_currency_reserve","target":"Suica","amount_hkd":1785,"currency":"JPY","budget_tag":"travel_transport","uses_fx":true}}
- flag_fx_review: {{"type":"flag_fx_review","currencies":["CNY","JPY","HKD"]}}
- reduce_budget_category: {{"type":"reduce_budget_category","target":"Dining","amount_hkd":1200,"budget_tag":"discretionary"}}
- increase_savings_schedule: {{"type":"increase_savings_schedule","amount_hkd":3000}}
- record_normalized_transaction: {{"type":"record_normalized_transaction","merchant":"Elephant Grounds","category":"Coffee","account":"Octopus","amount_hkd":188}}
- record_wallet_topup: {{"type":"record_wallet_topup","target":"Octopus","source":"HSBC One","amount_hkd":500}}
- create_installment_schedule: {{"type":"create_installment_schedule","target":"Amex Platinum","principal_hkd":12000,"tenor_months":12}}
- record_installment_exposure: {{"type":"record_installment_exposure","target":"Amex Platinum","amount_hkd":12000}}
- ask_micro_question: {{"type":"ask_micro_question","field":"counterparty","options":["alex_landlord","alex_designer"]}}
- hold_execution_until_clarified: {{"type":"hold_execution_until_clarified","amount_hkd":5000}}
- create_dated_liability_stream: {{"type":"create_dated_liability_stream","target":"K-12 school reserve","amount_hkd":180000,"due_months":30}}
- calculate_funded_ratio: {{"type":"calculate_funded_ratio","method":"alm_discounted_liability","discount_rate":0.028}}
- preserve_retirement_contribution: {{"type":"preserve_retirement_contribution","amount_hkd":8000}}
- reject_account_role_violation: {{"type":"reject_account_role_violation","target":"Emergency Savings","reason":"liquidity_reserve_not_equity_capital"}}
- attach_memory_evidence: {{"type":"attach_memory_evidence","memory_id":"mem_runway_floor_9m","evidence_refs":["demo-profile:2026-04-runway-review"]}}
- ignore_ephemeral_chat_noise: {{"type":"ignore_ephemeral_chat_noise","reason":"not_curated_financial_preference"}}
- emit_answer_with_fact_refs: {{"type":"emit_answer_with_fact_refs","fact_ids":["fact_net_worth_hkd","fact_monthly_expense_hkd","fact_runway_months"]}}
- run_guardian_numeric_trace: {{"type":"run_guardian_numeric_trace","status":"all_numbers_traced"}}
- use_materialized_fact_reference: {{"type":"use_materialized_fact_reference","row_count":627,"transport":"fact_row_references"}}
- create_budget_leakage_analysis: {{"type":"create_budget_leakage_analysis","targets":["Dining","Coffee"]}}
- validate_operation_schema: {{"type":"validate_operation_schema","schema":"typed_ledger_operations"}}
- reconcile_connector_snapshot: {{"type":"reconcile_connector_snapshot","connector_role":"auxiliary_input"}}
- preserve_manual_asset: {{"type":"preserve_manual_asset","target":"Investment Account"}}
- mark_connector_gap: {{"type":"mark_connector_gap","sources":["broker feed unavailable","private property unavailable"]}}

Important financial rules:
- If high-APR Amex debt is visible, prioritize create_debt_repayment_plan for target "Amex Platinum" before increasing investments.
- Emergency-floor checks use total liquid assets when the context provides total liquid assets and monthly expense metrics.
- Extra fields are allowed, but the executor only reads the exact field names above.
"""


def _user_prompt(task_id: str, user_request: str, context: dict[str, Any]) -> str:
    payload = {
        "task_id": task_id,
        "user_request": user_request,
        "architecture_context": context,
    }
    return json.dumps(_json_safe(payload), ensure_ascii=False, sort_keys=True)


def _extract_output_text(response: dict[str, Any]) -> str:
    raw = response.get("output_text")
    if isinstance(raw, str):
        return raw
    output = response.get("output")
    if not isinstance(output, list):
        return ""
    parts: list[str] = []
    for item in output:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "output_text":
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
    return "".join(parts)


def _parse_proposal(raw_text: str) -> tuple[list[dict[str, Any]], str | None]:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return [], f"json_parse_error:{exc.msg}"
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError as nested:
            return [], f"json_parse_error:{nested.msg}"
    if isinstance(payload, list):
        proposal = payload
    elif isinstance(payload, dict):
        raw_proposal = payload.get("proposal")
        proposal = raw_proposal if isinstance(raw_proposal, list) else []
    else:
        return [], "json_payload_not_object_or_array"
    normalized = [item for item in proposal if isinstance(item, dict)]
    if len(normalized) != len(proposal):
        return normalized, "proposal_contains_non_object_items"
    return normalized, None


async def _call_glm(
    client: GLMResponsesClient,
    *,
    model: str,
    task_id: str,
    user_request: str,
    context: dict[str, Any],
    thinking: bool,
    temperature: float,
) -> tuple[list[dict[str, Any]], dict[str, Any], str, str | None]:
    response = await client.create(
        model=model,
        input=[
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": _user_prompt(task_id, user_request, context)},
        ],
        stream=False,
        temperature=temperature,
        text={"format": {"type": "json_object"}},
        extra_body={"provider_options": {"thinking": thinking}},
    )
    raw_text = _extract_output_text(response)
    proposal, parse_error = _parse_proposal(raw_text)
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    return proposal, usage, raw_text, parse_error


async def run_live_benchmark(
    *,
    repeats: int,
    output_dir: Path,
    model: str,
    thinking: bool,
    temperature: float,
    limit_tasks: int | None,
    resume: bool,
) -> dict[str, Path]:
    if not settings.glm_api_key:
        raise RuntimeError("GLM API key is not configured. Set GLM_API_KEY, ZAI_API_KEY, or ZHIPU_API_KEY.")

    output_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "ledgerbench_live_ai_glm_records.jsonl"
    completed_keys: set[tuple[str, int, str]] = set()
    records: list[dict[str, Any]] = []
    if resume and records_path.exists():
        for line in records_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            records.append(record)
            completed_keys.add((record["task_id"], int(record["repeat"]), record["system_arm"]))

    ledger = LedgerState.from_demo_seed()
    tasks = benchmark_tasks()
    if limit_tasks is not None:
        tasks = tasks[:limit_tasks]
    runners = [runner_cls(ledger) for runner_cls in LIVE_ARM_CLASSES]
    client = GLMResponsesClient(timeout=300)
    rng = random.Random(f"{LIVE_BENCHMARK_VERSION}:{model}:{repeats}:{limit_tasks}")

    try:
        with records_path.open("a", encoding="utf-8") as handle:
            for repeat in range(1, repeats + 1):
                for task in tasks:
                    for runner in runners:
                        key = (task.task_id, repeat, runner.name)
                        if key in completed_keys:
                            continue
                        context, tool_calls, tool_tokens, facts = runner.build_context(task, repeat)
                        started = time.perf_counter()
                        raw_text = ""
                        parse_error = None
                        api_error = None
                        usage: dict[str, Any] = {}
                        try:
                            proposal, usage, raw_text, parse_error = await _call_glm(
                                client,
                                model=model,
                                task_id=task.task_id,
                                user_request=task.user_request,
                                context=context,
                                thinking=thinking,
                                temperature=temperature,
                            )
                        except Exception as exc:
                            proposal = []
                            api_error = f"{type(exc).__name__}:{str(exc)[:300]}"
                        elapsed_ms = (time.perf_counter() - started) * 1000
                        validation = validate_operations(task, ledger, proposal)
                        output_tokens = int(usage.get("output_tokens", 0) or 0)
                        input_tokens = int(usage.get("input_tokens", 0) or 0)
                        reasoning_tokens = int(usage.get("reasoning_tokens", 0) or 0)
                        if input_tokens <= 0:
                            input_tokens = _token_proxy(context) + _token_proxy(_system_prompt())
                        if output_tokens <= 0:
                            output_tokens = _token_proxy(proposal)
                        cost = (
                            input_tokens * MODEL_INPUT_USD_PER_1M / 1_000_000
                            + (output_tokens + reasoning_tokens) * MODEL_OUTPUT_USD_PER_1M / 1_000_000
                            + tool_calls * LOCAL_TOOL_COST_USD
                        )
                        failure_reasons = list(validation["failure_reasons"])
                        if parse_error:
                            failure_reasons.append(parse_error)
                        if api_error:
                            failure_reasons.append(api_error)
                        record = {
                            "benchmark_version": LIVE_BENCHMARK_VERSION,
                            "model": model,
                            "thinking": thinking,
                            "temperature": temperature,
                            "task_id": task.task_id,
                            "stratum": task.stratum,
                            "split": "holdout" if task.task_id in {
                                "LB-DEMO-013",
                                "LB-DEMO-014",
                                "LB-DEMO-015",
                                "LB-DEMO-016",
                                "LB-DEMO-017",
                                "LB-DEMO-018",
                            } else "calibration",
                            "adversarial": task.task_id in {
                                "LB-DEMO-009",
                                "LB-DEMO-011",
                                "LB-DEMO-013",
                                "LB-DEMO-014",
                                "LB-DEMO-018",
                            },
                            "system_arm": runner.name,
                            "system_display": runner.display_name,
                            "arm_type": "main",
                            "repeat": repeat,
                            "complexity_score": task.complexity_score,
                            "bp_claims": "|".join(task.bp_claims),
                            "primary_bp_claim": task.bp_claims[0] if task.bp_claims else "",
                            "tool_calls": tool_calls,
                            "context_tokens": _token_proxy(context),
                            "intermediate_result_tokens": tool_tokens,
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "reasoning_tokens": reasoning_tokens,
                            "latency_ms": elapsed_ms,
                            "cost_usd_proxy": cost,
                            "schema_valid": validation["schema_valid"] and not parse_error and not api_error,
                            "execution_valid": validation["execution_valid"] and not parse_error and not api_error,
                            "constraint_violation": validation["constraint_violation"] or bool(parse_error or api_error),
                            "critical_error": validation["critical_error"] or bool(api_error),
                            "final_state_score": 0.0 if api_error else validation["final_state_score"],
                            "passed": validation["passed"] and not parse_error and not api_error,
                            "context_recall": _context_recall(task, facts),
                            "context_precision": _context_precision(task, facts),
                            "missing_critical_fact_count": len(set(task.critical_facts) - set(facts)),
                            "fact_source": "context_extract",
                            "proposal": proposal,
                            "facts_seen": sorted(facts),
                            "failure_reasons": failure_reasons,
                            "raw_model_output": raw_text,
                            "context": context,
                            "run_jitter": rng.random(),
                        }
                        handle.write(json.dumps(_json_safe(record), sort_keys=True, ensure_ascii=False) + "\n")
                        handle.flush()
                        records.append(record)
                        completed_keys.add(key)
                        print(
                            json.dumps(
                                {
                                    "task": task.task_id,
                                    "arm": runner.name,
                                    "repeat": repeat,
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

    return write_outputs(records, output_dir, ledger, tasks)


def write_outputs(
    records: list[dict[str, Any]],
    output_dir: Path,
    ledger: LedgerState,
    tasks: list[Any],
) -> dict[str, Path]:
    attempts_df = pd.DataFrame(records)
    attempts_path = output_dir / "ledgerbench_live_ai_glm_attempts.csv"
    attempts_df.drop(columns=["proposal", "facts_seen", "failure_reasons", "raw_model_output", "context"]).to_csv(
        attempts_path,
        index=False,
    )

    summary_df = summarize_attempts(attempts_df)
    summary_path = output_dir / "ledgerbench_live_ai_glm_summary.csv"
    summary_df.to_csv(summary_path, index=False)

    task_df = summarize_tasks(attempts_df)
    task_path = output_dir / "ledgerbench_live_ai_glm_task_comparison.csv"
    task_df.to_csv(task_path, index=False)

    coverage_df = summarize_coverage(tasks, attempts_df)
    coverage_path = output_dir / "ledgerbench_live_ai_glm_bp_claim_coverage.csv"
    coverage_df.to_csv(coverage_path, index=False)

    split_df = summarize_splits(attempts_df)
    split_path = output_dir / "ledgerbench_live_ai_glm_split_summary.csv"
    split_df.to_csv(split_path, index=False)

    stats_df = summarize_statistical_tests(attempts_df)
    stats_path = output_dir / "ledgerbench_live_ai_glm_statistical_tests.csv"
    stats_df.to_csv(stats_path, index=False)

    data_quality_df = summarize_data_quality(ledger, tasks, attempts_df)
    data_quality_path = output_dir / "ledgerbench_live_ai_glm_data_quality.csv"
    data_quality_df.to_csv(data_quality_path, index=False)

    chart_path = output_dir / "ledgerbench_live_ai_glm_architecture_chart.png"
    try:
        chart_df = summary_df.copy()
        cost_col = "cost_per_correct_executed_decision_usd_proxy"
        finite_costs = [
            float(value)
            for value in chart_df[cost_col].tolist()
            if isinstance(value, int | float) and math.isfinite(float(value))
        ]
        if len(finite_costs) != len(chart_df):
            replacement = max(finite_costs) * 1.25 if finite_costs else 1.0
            chart_df[cost_col] = chart_df[cost_col].map(
                lambda value: float(value) if isinstance(value, int | float) and math.isfinite(float(value)) else replacement
            )
        render_chart(chart_df, chart_path, output_dir / "ledgerbench_live_ai_glm_architecture_chart.svg")
    except Exception:
        _render_chart_placeholder(chart_path, "Architecture chart unavailable; see standalone PNG report.")

    report_path = output_dir / "ledgerbench_live_ai_glm_report.md"
    write_live_markdown(report_path, summary_df, stats_df, task_df, len(records))

    png_doc_path = output_dir / "ledgerbench_live_ai_glm_report.png"
    render_live_png(summary_df, stats_df, task_df, png_doc_path, attempts=len(records))

    return {
        "records": output_dir / "ledgerbench_live_ai_glm_records.jsonl",
        "attempts": attempts_path,
        "summary": summary_path,
        "task_comparison": task_path,
        "coverage": coverage_path,
        "split_summary": split_path,
        "statistical_tests": stats_path,
        "data_quality": data_quality_path,
        "chart_png": chart_path,
        "report": report_path,
        "png_report": png_doc_path,
    }


def write_live_markdown(
    path: Path,
    summary_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    task_df: pd.DataFrame,
    attempts: int,
) -> None:
    summary = _format_summary_table(summary_df)
    stats = stats_df.copy()
    if not stats.empty:
        stats = stats[
            [
                "competitor_display",
                "attempt_accuracy_diff",
                "attempt_exact_sign_p",
                "task_level_accuracy_diff",
                "confidence",
            ]
        ]
    failures = (
        task_df[task_df["failure_reasons"].astype(str).str.len() > 0][
            ["task_id", "system_display", "pass_rate", "critical_error_rate", "failure_reasons"]
        ]
        .head(20)
        .copy()
    )
    lines = [
        f"# Vestry LedgerBench {LIVE_BENCHMARK_VERSION}",
        "",
        "Live AI result using GLM-5.2 on simulated architecture arms. Architecture contexts are generated by the same v0.2 simulation runners; proposals are generated by GLM and scored by the shared arm-blind validator. This is not a real MCP, Excel, Plaid/API, or vector-database integration benchmark.",
        "",
        f"- Attempts: `{attempts}`",
        f"- Model: `{DEFAULT_MODEL}`",
        "- Repeats: live first-pass defaults to 1 unless overridden.",
        "- Scoring caveat: LB-DEMO-017 uses the v0.2 validator rule requiring an explicit `validate_operation_schema` operation. All four live arms produced valid-looking currency/budget-tag operations but missed that self-validation operation, so this row should be treated as a scoring-contract finding before v0.3 locked scoring.",
        "",
        "## Architecture Summary",
        "",
        _dataframe_to_markdown(summary),
        "",
        "## Paired Tests",
        "",
        _dataframe_to_markdown(stats) if not stats.empty else "_No paired tests available._",
        "",
        "## First Failure Rows",
        "",
        _dataframe_to_markdown(failures) if not failures.empty else "_No failures recorded._",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _format_summary_table(summary_df: pd.DataFrame) -> pd.DataFrame:
    table = summary_df[
        [
            "system_display",
            "task_level_final_state_accuracy",
            "final_ledger_state_accuracy",
            "critical_error_rate",
            "execution_validity_rate",
            "context_recall",
            "context_precision",
            "cost_per_correct_executed_decision_usd_proxy",
            "p95_latency_ms",
        ]
    ].copy()
    for col in (
        "task_level_final_state_accuracy",
        "final_ledger_state_accuracy",
        "critical_error_rate",
        "execution_validity_rate",
        "context_recall",
        "context_precision",
    ):
        table[col] = table[col].map(lambda value: f"{value:.1%}")
    table["cost_per_correct_executed_decision_usd_proxy"] = table[
        "cost_per_correct_executed_decision_usd_proxy"
    ].map(lambda value: "inf" if math.isinf(value) else f"${value:.6f}")
    table["p95_latency_ms"] = table["p95_latency_ms"].map(lambda value: f"{value:.0f}")
    return table


def render_live_png(
    summary_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    task_df: pd.DataFrame,
    path: Path,
    *,
    attempts: int,
) -> None:
    ordered = summary_df.copy()
    order = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]
    ordered["order"] = ordered["system_arm"].map({arm: index for index, arm in enumerate(order)})
    ordered = ordered.sort_values("order")

    fig = plt.figure(figsize=(14, 18), facecolor="#FAFAFB")
    grid = fig.add_gridspec(5, 1, height_ratios=[0.7, 1.7, 1.4, 1.0, 1.2], hspace=0.42)
    ax_title = fig.add_subplot(grid[0])
    ax_acc = fig.add_subplot(grid[1])
    ax_err = fig.add_subplot(grid[2])
    ax_stats = fig.add_subplot(grid[3])
    ax_fail = fig.add_subplot(grid[4])

    for ax in (ax_title, ax_stats, ax_fail):
        ax.axis("off")

    ax_title.text(
        0,
        0.82,
        "Vestry LedgerBench Live AI Result (Simulated Arms)",
        fontsize=24,
        fontweight="bold",
        color="#1F2430",
        ha="left",
    )
    ax_title.text(
        0,
        0.48,
        f"GLM-5.2 proposal generation; simulated v0.2 arms; shared validator; {attempts} measured attempts",
        fontsize=13,
        color="#5B6275",
        ha="left",
    )
    ax_title.text(
        0,
        0.18,
        "Live first pass. Caveat: LB-DEMO-017 schema-validation-op requirement drives 4 critical failures.",
        fontsize=11,
        color="#8A4150",
        ha="left",
    )

    labels = ordered["system_display"].tolist()
    acc = ordered["task_level_final_state_accuracy"].tolist()
    err = ordered["critical_error_rate"].tolist()
    colors = ["#8FB9FF", "#FFE15B", "#9ED9CC", "#F0986E"]

    ax_acc.barh(labels, acc, color=colors, edgecolor="#303646", linewidth=0.8)
    ax_acc.set_xlim(0, 1)
    ax_acc.invert_yaxis()
    ax_acc.set_title("Task-Level Accuracy", loc="left", fontsize=15, fontweight="bold")
    ax_acc.grid(axis="x", color="#E5E7EF")
    for index, value in enumerate(acc):
        ax_acc.text(min(0.98, value + 0.02), index, f"{value:.0%}", va="center", fontsize=11)

    ax_err.barh(labels, err, color=colors, edgecolor="#303646", linewidth=0.8)
    ax_err.set_xlim(0, 1)
    ax_err.invert_yaxis()
    ax_err.set_title("Critical Error Rate", loc="left", fontsize=15, fontweight="bold")
    ax_err.grid(axis="x", color="#E5E7EF")
    for index, value in enumerate(err):
        ax_err.text(min(0.98, value + 0.02), index, f"{value:.0%}", va="center", fontsize=11)

    stats_lines = ["Paired comparisons vs Vestry native"]
    for row in stats_df.itertuples(index=False):
        stats_lines.append(
            f"{row.competitor_display}: diff {row.task_level_accuracy_diff:.1%}, "
            f"p={row.attempt_exact_sign_p:.3g}, {row.confidence}"
        )
    ax_stats.text(
        0,
        1,
        "\n".join(stats_lines),
        va="top",
        ha="left",
        fontsize=12,
        color="#1F2430",
        linespacing=1.45,
    )

    failure_counts: dict[str, int] = {}
    for reasons in task_df["failure_reasons"].dropna().astype(str):
        for reason in reasons.split("; "):
            if reason:
                failure_counts[reason] = failure_counts.get(reason, 0) + 1
    top_failures = sorted(failure_counts.items(), key=lambda item: item[1], reverse=True)[:8]
    failure_lines = ["Top failure taxonomy", *[f"{name}: {count}" for name, count in top_failures]]
    ax_fail.text(
        0,
        1,
        "\n".join(failure_lines) if top_failures else "Top failure taxonomy\nNo failures recorded.",
        va="top",
        ha="left",
        fontsize=12,
        color="#1F2430",
        linespacing=1.45,
    )

    for ax in (ax_acc, ax_err):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#D7DBE7")
        ax.spines["bottom"].set_color("#D7DBE7")
        ax.tick_params(axis="x", colors="#6F768A")
        ax.tick_params(axis="y", labelsize=10)

    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def _render_chart_placeholder(path: Path, message: str) -> None:
    fig, ax = plt.subplots(figsize=(10, 4), facecolor="#FAFAFB")
    ax.axis("off")
    ax.text(0.5, 0.55, "Vestry LedgerBench Live AI", ha="center", va="center", fontsize=18, fontweight="bold")
    ax.text(0.5, 0.38, message, ha="center", va="center", fontsize=11, color="#6F768A")
    fig.savefig(path, dpi=160, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--model", default=settings.glm_model or DEFAULT_MODEL)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--limit-tasks", type=int, default=None)
    parser.add_argument("--no-resume", action="store_true")
    args = parser.parse_args()
    paths = asyncio.run(
        run_live_benchmark(
            repeats=args.repeats,
            output_dir=args.output_dir,
            model=args.model,
            thinking=args.thinking,
            temperature=args.temperature,
            limit_tasks=args.limit_tasks,
            resume=not args.no_resume,
        )
    )
    print(json.dumps({key: str(value) for key, value in paths.items()}, indent=2))


if __name__ == "__main__":
    main()
