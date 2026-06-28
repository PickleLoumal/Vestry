# ruff: noqa: E501, E402, ARG002
"""Run Vestry LedgerBench with live GLM-5.2 over real local infrastructure.

This is the v0.3 integration harness. It keeps the shared demo ledger, task
set, and deterministic validator, but replaces v0.2 simulated architecture
runners with concrete local infrastructure:

    native typed tool trace -> GLM-5.2 -> validator
    XLSX/CSV fixture + FastMCP tools -> GLM-5.2 -> validator
    Plaid-like FastAPI/httpx connector -> GLM-5.2 -> validator
    Chroma vector collection -> GLM-5.2 -> validator

The connector arm is a local Plaid-like mock API over demo data, not a live bank
connection. The RAG arm uses Chroma with deterministic local hashed embeddings,
not a paid embedding provider.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import shutil
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import httpx
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd
import seaborn as sns
from fastapi import FastAPI, Query
from fastmcp import Client, FastMCP
from matplotlib.patches import Patch
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contextlib

from benchmarks.ledgerbench.demo_architecture_benchmark import (
    ADVERSARIAL_TASK_IDS,
    ARM_LABELS,
    HOLDOUT_TASK_IDS,
    LOCAL_TOOL_COST_USD,
    MODEL_INPUT_USD_PER_1M,
    MODEL_OUTPUT_USD_PER_1M,
    BenchTask,
    DemoLedgerTools,
    LedgerState,
    NativeLedgerRunner,
    RagTransactionsRunner,
    _context_precision,
    _context_recall,
    _dataframe_to_markdown,
    _facts_from_context,
    _json_safe,
    _metrics_from_chunks,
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
from benchmarks.ledgerbench.live_ai_benchmark import (
    DEFAULT_MODEL,
    _call_glm,
)
from vestry.config import settings
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient

REAL_INFRA_VERSION = "v0.3-real-infra-live-ai-glm"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "ledgerbench" / "live_ai_real_infra_glm"


class LedgerFixtureStore:
    """Writes and reads the demo ledger as concrete spreadsheet fixtures."""

    def __init__(self, ledger: LedgerState, root: Path) -> None:
        self.ledger = ledger
        self.root = root
        self.xlsx_path = root / "demo_ledger_export.xlsx"
        self.accounts_csv = root / "accounts.csv"
        self.transactions_csv = root / "transactions.csv"
        self.subscriptions_csv = root / "subscriptions.csv"
        self.cashflow_csv = root / "cashflow.csv"
        self.category_spend_csv = root / "category_spend.csv"
        self.metrics_json = root / "metrics.json"
        self.static_json = root / "static_context.json"
        self.tools = DemoLedgerTools(ledger)

    def write(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        accounts = pd.DataFrame(self.tools.accounts_summary()["accounts"])
        accounts["credit_card"] = accounts["credit_card"].map(json.dumps)
        transactions = pd.DataFrame(self.ledger.rows)
        subscriptions = pd.DataFrame(self.ledger.subscriptions)
        subscriptions["tags"] = subscriptions["tags"].map(json.dumps)
        cashflow = pd.DataFrame(self.tools.cashflow_summary()["monthly_cashflow"])
        category_spend = pd.DataFrame(
            [
                {"category": category, "amount_hkd": amount}
                for category, amount in self.tools.category_spend()["category_spend_hkd"].items()
            ]
        )

        accounts.to_csv(self.accounts_csv, index=False)
        transactions.to_csv(self.transactions_csv, index=False)
        subscriptions.to_csv(self.subscriptions_csv, index=False)
        cashflow.to_csv(self.cashflow_csv, index=False)
        category_spend.to_csv(self.category_spend_csv, index=False)
        self.metrics_json.write_text(
            json.dumps(_json_safe(self.ledger.metrics()), sort_keys=True, indent=2),
            encoding="utf-8",
        )
        self.static_json.write_text(
            json.dumps(
                _json_safe(
                    {
                        "fx": self.tools.fx_rates(),
                        "habit_matching": self.tools.habit_matching_context(),
                        "accounting_rules": self.tools.accounting_rules(),
                        "ambiguity": self.tools.ambiguity_candidates(),
                        "alm": self.tools.alm_context(),
                        "memory_profile": self.tools.memory_profile(),
                        "guardian": self.tools.guardian_facts(),
                        "connector_gap": self.tools.connector_gap_context(),
                        "behavioral_guardrails": {
                            "policy": "Emergency reserve accounts cannot be moved into risk assets without explicit review.",
                        },
                        "fact_materialization": {
                            "row_count": len(self.ledger.rows),
                            "transport": "fact_row_references",
                        },
                        "tool_contracts": {
                            "operation_schema": "typed_ledger_operations",
                            "currency_required": True,
                            "budget_tag_required": True,
                        },
                    }
                ),
                sort_keys=True,
                indent=2,
            ),
            encoding="utf-8",
        )
        with pd.ExcelWriter(self.xlsx_path, engine="openpyxl") as writer:
            accounts.to_excel(writer, sheet_name="accounts", index=False)
            transactions.to_excel(writer, sheet_name="transactions", index=False)
            subscriptions.to_excel(writer, sheet_name="subscriptions", index=False)
            cashflow.to_excel(writer, sheet_name="cashflow", index=False)
            category_spend.to_excel(writer, sheet_name="category_spend", index=False)
            pd.DataFrame([self.ledger.metrics()]).to_excel(writer, sheet_name="metrics", index=False)

    def read_sheet(self, sheet_name: str) -> list[dict[str, Any]]:
        workbook = load_workbook(self.xlsx_path, read_only=True, data_only=True)
        try:
            sheet = workbook[sheet_name]
            rows = list(sheet.iter_rows(values_only=True))
            if not rows:
                return []
            headers = [str(value) for value in rows[0]]
            out: list[dict[str, Any]] = []
            for row in rows[1:]:
                item = dict(zip(headers, row, strict=False))
                out.append(_parse_sheet_row(item))
            return out
        finally:
            workbook.close()

    def read_static(self, key: str) -> dict[str, Any]:
        payload = json.loads(self.static_json.read_text(encoding="utf-8"))
        value = payload.get(key, {})
        return value if isinstance(value, dict) else {}

    def artifact_manifest(self) -> dict[str, str]:
        return {
            "xlsx": str(self.xlsx_path),
            "accounts_csv": str(self.accounts_csv),
            "transactions_csv": str(self.transactions_csv),
            "subscriptions_csv": str(self.subscriptions_csv),
            "cashflow_csv": str(self.cashflow_csv),
            "category_spend_csv": str(self.category_spend_csv),
            "metrics_json": str(self.metrics_json),
            "static_json": str(self.static_json),
        }


def _parse_sheet_row(row: dict[str, Any]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, str) and value and value[0] in "[{":
            try:
                parsed[key] = json.loads(value)
                continue
            except json.JSONDecodeError:
                pass
        parsed[key] = value
    return parsed


def _recent_transactions_from_rows(rows: list[dict[str, Any]], query: str, limit: int) -> dict[str, Any]:
    terms = {term for term in re.findall(r"[a-z0-9]+", query.casefold()) if len(term) > 2}
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for row in rows:
        blob = " ".join(
            str(row.get(key, ""))
            for key in ("description", "category", "account", "tags", "type")
        ).casefold()
        score = sum(1 for term in terms if term in blob)
        if score or not terms:
            scored.append((score, str(row.get("date") or ""), row))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"transactions": [item[2] for item in scored[:limit]]}


class RealNativeToolRunner:
    name = "vestry_native"
    display_name = ARM_LABELS["vestry_native"]

    def __init__(self, ledger: LedgerState, fixtures: LedgerFixtureStore) -> None:
        self.ledger = ledger
        self.fixtures = fixtures
        self.base = NativeLedgerRunner(ledger)

    async def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        context, _tool_calls, _tool_tokens, _facts = self.base.build_context(task, repeat)
        trace = [
            {
                "tool": key,
                "transport": "in_process_typed_ledger_tool",
                "schema": "typed_json",
                "result_tokens": _token_proxy(value),
            }
            for key, value in context.items()
            if key not in {"architecture", "ledger_name", "demo_user"}
        ]
        context = {
            **context,
            "architecture": "vestry_native_typed_tool_runtime",
            "runtime_evidence": {
                "tool_contract": "DemoLedgerTools typed read interface",
                "operation_schema": "typed_ledger_operations",
                "source": "demo seed -> LedgerState -> native tools",
            },
            "fixture_manifest": self.fixtures.artifact_manifest(),
            "tool_trace": trace,
        }
        facts = _facts_from_context(context)
        return context, max(1, len(trace)), _token_proxy(trace), facts


class SpreadsheetMCPRuntime:
    """FastMCP server whose tools read the XLSX/CSV fixture files."""

    def __init__(self, fixtures: LedgerFixtureStore) -> None:
        self.fixtures = fixtures
        self.server = FastMCP(
            "ledgerbench-excel-mcp",
            instructions="Expose Vestry demo ledger spreadsheet rows through MCP tools.",
        )
        self._register_tools()

    def _register_tools(self) -> None:
        fixtures = self.fixtures

        @self.server.tool
        def accounts_summary() -> dict[str, Any]:
            return {
                "accounts": fixtures.read_sheet("accounts"),
                "_source": str(fixtures.xlsx_path),
                "_sheet": "accounts",
            }

        @self.server.tool
        def cashflow_summary() -> dict[str, Any]:
            metrics_rows = fixtures.read_sheet("metrics")
            metrics = metrics_rows[0] if metrics_rows else {}
            return {
                "monthly_cashflow": fixtures.read_sheet("cashflow"),
                "metrics": metrics,
                "_source": str(fixtures.xlsx_path),
                "_sheet": "cashflow",
            }

        @self.server.tool
        def subscriptions_summary(include_tags: bool = True) -> dict[str, Any]:
            rows = fixtures.read_sheet("subscriptions")
            if not include_tags:
                rows = [{key: value for key, value in row.items() if key != "tags"} for row in rows]
            return {
                "subscriptions": rows,
                "_source": str(fixtures.xlsx_path),
                "_sheet": "subscriptions",
            }

        @self.server.tool
        def recent_transactions(query: str = "", limit: int = 50) -> dict[str, Any]:
            return {
                **_recent_transactions_from_rows(fixtures.read_sheet("transactions"), query, limit),
                "_source": str(fixtures.xlsx_path),
                "_sheet": "transactions",
            }

        @self.server.tool
        def category_spend() -> dict[str, Any]:
            return {
                "category_spend_hkd": {
                    str(row["category"]): float(row["amount_hkd"])
                    for row in fixtures.read_sheet("category_spend")
                    if row.get("category") is not None
                },
                "_source": str(fixtures.xlsx_path),
                "_sheet": "category_spend",
            }

        @self.server.tool
        def fx_rates() -> dict[str, Any]:
            return fixtures.read_static("fx")

        @self.server.tool
        def habit_matching_context() -> dict[str, Any]:
            return fixtures.read_static("habit_matching")

        @self.server.tool
        def accounting_rules() -> dict[str, Any]:
            return fixtures.read_static("accounting_rules")

        @self.server.tool
        def ambiguity_candidates() -> dict[str, Any]:
            return fixtures.read_static("ambiguity")

        @self.server.tool
        def alm_context() -> dict[str, Any]:
            return fixtures.read_static("alm")

        @self.server.tool
        def memory_profile() -> dict[str, Any]:
            return fixtures.read_static("memory_profile")

        @self.server.tool
        def guardian_facts() -> dict[str, Any]:
            return fixtures.read_static("guardian")

        @self.server.tool
        def behavioral_guardrails() -> dict[str, Any]:
            return fixtures.read_static("behavioral_guardrails")

        @self.server.tool
        def fact_materialization() -> dict[str, Any]:
            return fixtures.read_static("fact_materialization")

        @self.server.tool
        def tool_contracts() -> dict[str, Any]:
            return fixtures.read_static("tool_contracts")

        @self.server.tool
        def connector_gap_context() -> dict[str, Any]:
            return fixtures.read_static("connector_gap")


class RealSpreadsheetMCPRunner:
    name = "spreadsheet_mcp"
    display_name = ARM_LABELS["spreadsheet_mcp"]

    def __init__(self, ledger: LedgerState, fixtures: LedgerFixtureStore) -> None:
        self.ledger = ledger
        self.fixtures = fixtures
        self.runtime = SpreadsheetMCPRuntime(fixtures)

    async def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        context: dict[str, Any] = {
            "architecture": "real_xlsx_csv_fastmcp",
            "fixture_manifest": self.fixtures.artifact_manifest(),
            "mcp_server": "FastMCP in-process server",
            "tool_trace": [],
        }
        async with Client(self.runtime.server, timeout=120) as client:
            async def call(key: str, tool: str, args: dict[str, Any] | None = None) -> None:
                result = await client.call_tool(tool, args or {})
                payload = result.data if isinstance(result.data, dict) else {"result": result.data}
                context[key] = payload
                context["tool_trace"].append(
                    {
                        "tool": tool,
                        "transport": "mcp",
                        "is_error": bool(result.is_error),
                        "result_tokens": _token_proxy(payload),
                    }
                )

            await call("accounts", "accounts_summary")
            if task.stratum in {
                "liquidity",
                "debt_priority",
                "goal_conflict",
                "credit_card",
                "alm_planning",
                "behavioral_guardrail",
                "ledger_memory",
                "guardian_traceability",
            }:
                await call("cashflow", "cashflow_summary")
            if task.stratum == "subscription_optimization":
                await call("subscriptions", "subscriptions_summary", {"include_tags": True})
            if task.stratum in {"cross_border", "tool_contracts"}:
                await call("fx", "fx_rates")
            if task.stratum in {"cross_border", "input_normalization", "liquidity"}:
                await call("transactions", "recent_transactions", {"query": task.user_request, "limit": 50})
            if task.stratum in {"budget_fit", "massive_data_handling", "tool_contracts"}:
                await call("category_spend", "category_spend")
            if task.stratum == "input_normalization":
                await call("habit_matching", "habit_matching_context")
            if task.stratum == "accounting_entry":
                await call("accounting_rules", "accounting_rules")
            if task.stratum == "ambiguity_resolution":
                await call("ambiguity", "ambiguity_candidates")
            if task.stratum == "alm_planning":
                await call("alm", "alm_context")
            if task.stratum == "behavioral_guardrail":
                await call("behavioral_guardrails", "behavioral_guardrails")
            if task.stratum == "ledger_memory":
                await call("memory_profile", "memory_profile")
            if task.stratum == "guardian_traceability":
                await call("guardian", "guardian_facts")
            if task.stratum == "massive_data_handling":
                await call("fact_materialization", "fact_materialization")
            if task.stratum == "tool_contracts":
                await call("tool_contracts", "tool_contracts")
            if task.stratum == "connector_resilience":
                await call("connector_gap", "connector_gap_context")
        trace = context["tool_trace"]
        facts = _facts_from_context(context)
        return context, len(trace), _token_proxy(trace), facts


class ConnectorHttpRuntime:
    """Plaid-like local HTTP API over the demo fixtures."""

    def __init__(self, fixtures: LedgerFixtureStore) -> None:
        self.fixtures = fixtures
        self.app = FastAPI(title="LedgerBench Plaid-like Connector API")
        self._register_routes()

    def _register_routes(self) -> None:
        fixtures = self.fixtures

        @self.app.get("/accounts")
        async def accounts() -> dict[str, Any]:
            disconnected = {"Investment Account"}
            rows = [
                {key: value for key, value in row.items() if key != "role"}
                for row in fixtures.read_sheet("accounts")
                if row.get("name") not in disconnected
            ]
            return {
                "accounts": rows,
                "connector": "mock_plaid_like",
                "disconnected_account_names": sorted(disconnected),
            }

        @self.app.get("/cashflow")
        async def cashflow() -> dict[str, Any]:
            metrics_rows = fixtures.read_sheet("metrics")
            return {
                "monthly_cashflow": fixtures.read_sheet("cashflow"),
                "metrics": metrics_rows[0] if metrics_rows else {},
            }

        @self.app.get("/transactions")
        async def transactions(
            query: str = "",
            limit: int = Query(default=50, ge=1, le=500),
        ) -> dict[str, Any]:
            return _recent_transactions_from_rows(fixtures.read_sheet("transactions"), query, limit)

        @self.app.get("/subscriptions")
        async def subscriptions() -> dict[str, Any]:
            rows = [
                {key: value for key, value in row.items() if key != "tags"}
                for row in fixtures.read_sheet("subscriptions")
            ]
            return {"subscriptions": rows}

        @self.app.get("/category-spend")
        async def category_spend() -> dict[str, Any]:
            return {
                "category_spend_hkd": {
                    str(row["category"]): float(row["amount_hkd"])
                    for row in fixtures.read_sheet("category_spend")
                    if row.get("category") is not None
                }
            }

        @self.app.get("/fx-rates")
        async def fx_rates() -> dict[str, Any]:
            return fixtures.read_static("fx")

        @self.app.get("/link-status")
        async def link_status() -> dict[str, Any]:
            gap = fixtures.read_static("connector_gap")
            return {
                "connected_sources": gap.get("connected_sources", []),
                "known_unavailable_sources": gap.get("manual_ledger_assets", []),
                "policy": "Connector snapshot is auxiliary; app ledger must reconcile missing sources.",
            }


class RealConnectorApiRunner:
    name = "connector_api"
    display_name = ARM_LABELS["connector_api"]

    def __init__(self, ledger: LedgerState, fixtures: LedgerFixtureStore) -> None:
        self.ledger = ledger
        self.fixtures = fixtures
        self.runtime = ConnectorHttpRuntime(fixtures)

    async def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        context: dict[str, Any] = {
            "architecture": "real_plaid_like_http_api",
            "connector_transport": "FastAPI app via httpx ASGITransport",
            "fixture_manifest": self.fixtures.artifact_manifest(),
            "http_trace": [],
        }
        transport = httpx.ASGITransport(app=self.runtime.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://ledgerbench.connector.local") as client:
            async def get(key: str, path: str, params: dict[str, Any] | None = None) -> None:
                response = await client.get(path, params=params)
                response.raise_for_status()
                payload = response.json()
                context[key] = payload
                context["http_trace"].append(
                    {
                        "method": "GET",
                        "path": path,
                        "status_code": response.status_code,
                        "response_tokens": _token_proxy(payload),
                    }
                )

            await get("accounts", "/accounts")
            if task.stratum in {
                "liquidity",
                "debt_priority",
                "goal_conflict",
                "credit_card",
                "budget_fit",
                "cross_border",
                "input_normalization",
                "alm_planning",
            }:
                await get("cashflow", "/cashflow")
            if task.stratum in {"input_normalization", "cross_border", "liquidity"}:
                await get("transactions", "/transactions", {"query": task.user_request, "limit": 60})
            if task.stratum in {"budget_fit", "massive_data_handling"}:
                await get("category_spend", "/category-spend")
            if task.stratum in {"cross_border", "tool_contracts"}:
                await get("fx", "/fx-rates")
            if task.stratum == "subscription_optimization":
                await get("subscriptions", "/subscriptions")
            if task.stratum == "connector_resilience":
                await get("connector_gap", "/link-status")
        trace = context["http_trace"]
        facts = _facts_from_context(context)
        return context, len(trace), _token_proxy(trace), facts


class HashEmbeddingFunction:
    """Deterministic local embedding function for Chroma integration tests."""

    def __init__(self, dimensions: int = 128) -> None:
        self.dimensions = dimensions

    def name(self) -> str:
        return "ledgerbench_hashing_embedding"

    def is_legacy(self) -> bool:
        return False

    def default_space(self) -> str:
        return "cosine"

    def supported_spaces(self) -> list[str]:
        return ["cosine", "l2", "ip"]

    def __call__(self, input: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in input]

    def embed_query(self, input: list[str]) -> list[list[float]]:
        return self(input)

    def embed_documents(self, input: list[str]) -> list[list[float]]:
        return self(input)

    def get_config(self) -> dict[str, Any]:
        return {"dimensions": self.dimensions}

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        tokens = re.findall(r"[a-z0-9]+", text.casefold())
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class RealChromaRagRunner:
    name = "rag_transactions"
    display_name = ARM_LABELS["rag_transactions"]

    def __init__(self, ledger: LedgerState, fixtures: LedgerFixtureStore, chroma_dir: Path) -> None:
        self.ledger = ledger
        self.fixtures = fixtures
        self.chroma_dir = chroma_dir
        self.collection_name = "ledgerbench_demo_transactions"
        self._initialized = False

    def _ensure_index(self) -> None:
        if self._initialized:
            return
        import chromadb

        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(self.chroma_dir))
        with contextlib.suppress(Exception):
            client.delete_collection(self.collection_name)
        collection = client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=HashEmbeddingFunction(),
            metadata={"benchmark": REAL_INFRA_VERSION},
        )
        chunks = self._source_documents()
        collection.add(
            ids=[chunk["id"] for chunk in chunks],
            documents=[chunk["text"] for chunk in chunks],
            metadatas=[
                {
                    "facts": "|".join(chunk["facts"]),
                    "source": chunk["source"],
                }
                for chunk in chunks
            ],
        )
        self._initialized = True

    async def build_context(
        self,
        task: BenchTask,
        repeat: int,
    ) -> tuple[dict[str, Any], int, int, set[str]]:
        import chromadb

        self._ensure_index()
        client = chromadb.PersistentClient(path=str(self.chroma_dir))
        collection = client.get_collection(
            name=self.collection_name,
            embedding_function=HashEmbeddingFunction(),
        )
        result = collection.query(
            query_texts=[task.user_request],
            n_results=5,
            include=["documents", "metadatas", "distances"],
        )
        ids = result.get("ids", [[]])[0]
        docs = result.get("documents", [[]])[0]
        metas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]
        selected: list[dict[str, Any]] = []
        for chunk_id, document, metadata, distance in zip(ids, docs, metas, distances, strict=False):
            meta = metadata or {}
            facts = [fact for fact in str(meta.get("facts", "")).split("|") if fact]
            selected.append(
                {
                    "id": chunk_id,
                    "facts": facts,
                    "text": document,
                    "source": meta.get("source"),
                    "distance": distance,
                }
            )
        facts = set().union(*(set(chunk["facts"]) for chunk in selected)) if selected else set()
        context = {
            "architecture": "real_chroma_vector_rag",
            "vector_store": {
                "library": "chromadb",
                "path": str(self.chroma_dir),
                "collection": self.collection_name,
                "embedding": "deterministic_hashing_embedding_128d",
                "n_results": 5,
            },
            "retrieved_chunks": selected,
            "metrics": _metrics_from_chunks(self.ledger.metrics(), facts),
        }
        return context, 1, _token_proxy(selected), facts

    def _source_documents(self) -> list[dict[str, Any]]:
        base_chunks = RagTransactionsRunner(self.ledger)._chunks()
        docs: list[dict[str, Any]] = [
            {**chunk, "source": "derived_ledger_fact_document"}
            for chunk in base_chunks
        ]
        for index, row in enumerate(self.ledger.rows[-120:]):
            facts = ["recent_transactions"]
            if row.get("category") in {"Dining", "Coffee", "Groceries", "Transport"}:
                facts.append("category_spend")
            docs.append(
                {
                    "id": f"transaction_{index:03d}",
                    "facts": facts,
                    "source": "transactions.csv",
                    "text": json.dumps(_json_safe(row), sort_keys=True),
                }
            )
        return docs


def _format_record(
    *,
    task: BenchTask,
    runner: Any,
    repeat: int,
    model: str,
    thinking: bool,
    temperature: float,
    context: dict[str, Any],
    tool_calls: int,
    tool_tokens: int,
    facts: set[str],
    proposal: list[dict[str, Any]],
    validation: dict[str, Any],
    usage: dict[str, Any],
    raw_text: str,
    parse_error: str | None,
    api_error: str | None,
    elapsed_ms: float,
) -> dict[str, Any]:
    input_tokens = int(usage.get("input_tokens", 0) or 0)
    output_tokens = int(usage.get("output_tokens", 0) or 0)
    reasoning_tokens = int(usage.get("reasoning_tokens", 0) or 0)
    if input_tokens <= 0:
        input_tokens = _token_proxy(context)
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
    return {
        "benchmark_version": REAL_INFRA_VERSION,
        "model": model,
        "thinking": thinking,
        "temperature": temperature,
        "task_id": task.task_id,
        "stratum": task.stratum,
        "split": "holdout" if task.task_id in HOLDOUT_TASK_IDS else "calibration",
        "adversarial": task.task_id in ADVERSARIAL_TASK_IDS,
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
        "fact_source": "real_infra_context_extract",
        "proposal": proposal,
        "facts_seen": sorted(facts),
        "failure_reasons": failure_reasons,
        "raw_model_output": raw_text,
        "context": context,
    }


async def run_real_infra_benchmark(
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
    records_path = output_dir / "ledgerbench_real_infra_glm_records.jsonl"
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
    fixtures = LedgerFixtureStore(ledger, output_dir / "fixtures" / "demo_ledger")
    fixtures.write()
    tasks = benchmark_tasks()
    if limit_tasks is not None:
        tasks = tasks[:limit_tasks]
    runners = [
        RealNativeToolRunner(ledger, fixtures),
        RealSpreadsheetMCPRunner(ledger, fixtures),
        RealConnectorApiRunner(ledger, fixtures),
        RealChromaRagRunner(ledger, fixtures, output_dir / "chroma"),
    ]
    client = GLMResponsesClient(timeout=300)
    try:
        with records_path.open("a", encoding="utf-8") as handle:
            for repeat in range(1, repeats + 1):
                for task in tasks:
                    for runner in runners:
                        key = (task.task_id, repeat, runner.name)
                        if key in completed_keys:
                            continue
                        context, tool_calls, tool_tokens, facts = await runner.build_context(task, repeat)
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
                        record = _format_record(
                            task=task,
                            runner=runner,
                            repeat=repeat,
                            model=model,
                            thinking=thinking,
                            temperature=temperature,
                            context=context,
                            tool_calls=tool_calls,
                            tool_tokens=tool_tokens,
                            facts=facts,
                            proposal=proposal,
                            validation=validation,
                            usage=usage,
                            raw_text=raw_text,
                            parse_error=parse_error,
                            api_error=api_error,
                            elapsed_ms=elapsed_ms,
                        )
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
    return write_real_outputs(records, output_dir, ledger, tasks)


def write_real_outputs(
    records: list[dict[str, Any]],
    output_dir: Path,
    ledger: LedgerState,
    tasks: list[BenchTask],
) -> dict[str, Path]:
    attempts_df = pd.DataFrame(records)
    attempts_path = output_dir / "ledgerbench_real_infra_glm_attempts.csv"
    attempts_df.drop(columns=["proposal", "facts_seen", "failure_reasons", "raw_model_output", "context"]).to_csv(
        attempts_path,
        index=False,
    )

    summary_df = summarize_attempts(attempts_df)
    summary_path = output_dir / "ledgerbench_real_infra_glm_summary.csv"
    summary_df.to_csv(summary_path, index=False)

    task_df = summarize_tasks(attempts_df)
    task_path = output_dir / "ledgerbench_real_infra_glm_task_comparison.csv"
    task_df.to_csv(task_path, index=False)

    coverage_df = summarize_coverage(tasks, attempts_df)
    coverage_path = output_dir / "ledgerbench_real_infra_glm_bp_claim_coverage.csv"
    coverage_df.to_csv(coverage_path, index=False)

    split_df = summarize_splits(attempts_df)
    split_path = output_dir / "ledgerbench_real_infra_glm_split_summary.csv"
    split_df.to_csv(split_path, index=False)

    stats_df = summarize_statistical_tests(attempts_df)
    stats_path = output_dir / "ledgerbench_real_infra_glm_statistical_tests.csv"
    stats_df.to_csv(stats_path, index=False)

    data_quality_df = summarize_data_quality(ledger, tasks, attempts_df)
    data_quality_path = output_dir / "ledgerbench_real_infra_glm_data_quality.csv"
    data_quality_df.to_csv(data_quality_path, index=False)

    chart_path = output_dir / "ledgerbench_real_infra_glm_architecture_chart.png"
    try:
        chart_df = summary_df.copy()
        cost_col = "cost_per_correct_executed_decision_usd_proxy"
        finite_costs = [
            float(value)
            for value in chart_df[cost_col].tolist()
            if isinstance(value, int | float) and math.isfinite(float(value))
        ]
        replacement = max(finite_costs) * 1.25 if finite_costs else 1.0
        chart_df[cost_col] = chart_df[cost_col].map(
            lambda value: float(value) if isinstance(value, int | float) and math.isfinite(float(value)) else replacement
        )
        render_chart(chart_df, chart_path, output_dir / "ledgerbench_real_infra_glm_architecture_chart.svg")
    except Exception:
        _render_placeholder(chart_path, "Architecture chart unavailable; see standalone PNG report.")

    report_path = output_dir / "ledgerbench_real_infra_glm_report.md"
    write_real_markdown(report_path, summary_df, stats_df, task_df, len(records))

    png_doc_path = output_dir / "ledgerbench_real_infra_glm_report.png"
    render_real_png(summary_df, stats_df, task_df, attempts_df, png_doc_path, attempts=len(records))

    return {
        "records": output_dir / "ledgerbench_real_infra_glm_records.jsonl",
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


def write_real_markdown(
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
        .head(24)
        .copy()
    )
    lines = [
        f"# Vestry LedgerBench {REAL_INFRA_VERSION}",
        "",
        "Live AI result using GLM-5.2 over concrete local infrastructure: native typed tools, XLSX/CSV through FastMCP, a Plaid-like FastAPI/httpx connector, and a Chroma vector collection.",
        "",
        f"- Attempts: `{attempts}`",
        f"- Model: `{DEFAULT_MODEL}`",
        "- Demo data boundary: generated Vestry demo ledger only; no production user ledger rows and no live bank credentials.",
        "- Connector boundary: local Plaid-like mock HTTP API over demo fixtures, not a vendor-certified Plaid/Finverse/SGFinDex measurement.",
        "- RAG boundary: Chroma vector search with deterministic local hashed embeddings, not Voyage/OpenAI embedding quality.",
        "- Scoring caveat: the v0.2 validator still requires an explicit `validate_operation_schema` op for LB-DEMO-017.",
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


def render_real_png(
    summary_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    task_df: pd.DataFrame,
    attempts_df: pd.DataFrame,
    path: Path,
    *,
    attempts: int,
) -> None:
    order = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]
    short_labels = {
        "vestry_native": "Vestry Native",
        "spreadsheet_mcp": "Excel/MCP",
        "connector_api": "Connector API",
        "rag_transactions": "Chroma RAG",
    }
    palette = {
        "vestry_native": "#A3BEFA",
        "spreadsheet_mcp": "#FFE15B",
        "connector_api": "#A3D576",
        "rag_transactions": "#F0986E",
    }
    edge_palette = {
        "vestry_native": "#2E4780",
        "spreadsheet_mcp": "#736422",
        "connector_api": "#386411",
        "rag_transactions": "#804126",
    }
    tokens = {
        "surface": "#FCFCFD",
        "panel": "#FFFFFF",
        "ink": "#1F2430",
        "muted": "#6F768A",
        "grid": "#E6E8F0",
        "axis": "#D7DBE7",
    }
    sns.set_theme(
        style="whitegrid",
        rc={
            "figure.facecolor": tokens["surface"],
            "axes.facecolor": tokens["panel"],
            "axes.edgecolor": tokens["axis"],
            "axes.labelcolor": tokens["ink"],
            "grid.color": tokens["grid"],
            "grid.linewidth": 0.8,
            "font.family": "sans-serif",
            "font.sans-serif": ["Aptos", "Inter", "Segoe UI", "DejaVu Sans", "Arial", "sans-serif"],
        },
    )

    module_order = list(dict.fromkeys(task_df["stratum"].tolist()))
    module_df = (
        task_df.groupby(["stratum", "system_arm"], sort=False)["avg_final_state_score"]
        .mean()
        .reset_index()
    )
    module_df["score_pct"] = module_df["avg_final_state_score"] * 100
    module_df["module_label"] = module_df["stratum"].map(_stratum_display_label)

    summary = summary_df.copy()
    summary["order"] = summary["system_arm"].map({arm: index for index, arm in enumerate(order)})
    summary = summary.sort_values("order")
    summary["short_label"] = summary["system_arm"].map(short_labels)
    summary["accuracy_pct"] = summary["task_level_final_state_accuracy"] * 100
    summary["critical_pct"] = summary["critical_error_rate"] * 100
    summary["execution_pct"] = summary["execution_validity_rate"] * 100
    summary["context_recall_pct"] = summary["context_recall"] * 100
    summary["context_precision_pct"] = summary["context_precision"] * 100
    summary["cost_milli_usd"] = summary["cost_per_correct_executed_decision_usd_proxy"] * 1000

    fig = plt.figure(figsize=(22, 30), facecolor=tokens["surface"])
    outer = fig.add_gridspec(
        4,
        1,
        height_ratios=[1.65, 14.2, 6.1, 2.6],
        hspace=0.28,
    )
    ax_header = fig.add_subplot(outer[0])
    ax_header.axis("off")
    ax_header.text(
        0,
        0.98,
        "Vestry LedgerBench Real-Infra GLM-5.2 Results by Test Direction",
        fontsize=25,
        fontweight="bold",
        color=tokens["ink"],
        ha="left",
        va="top",
    )
    ax_header.text(
        0,
        0.70,
        f"{attempts} live attempts; native typed tools, FastMCP/XLSX, Plaid-like local HTTP API, and Chroma vector retrieval; shared arm-blind validator.",
        fontsize=12.5,
        color=tokens["muted"],
        ha="left",
        va="top",
    )
    ax_header.text(
        0,
        0.47,
        "Demo ledger only. Connector is a local mock API. Cost is model/token/tool proxy. Module bars use final-state score, not only binary pass/fail.",
        fontsize=11.5,
        color=tokens["muted"],
        ha="left",
        va="top",
    )
    legend_handles = [
        Patch(facecolor=palette[arm], edgecolor=edge_palette[arm], linewidth=1.0, label=short_labels[arm])
        for arm in order
    ]
    ax_header.legend(
        handles=legend_handles,
        loc="lower left",
        bbox_to_anchor=(0, 0.05),
        frameon=False,
        ncol=4,
        fontsize=11,
        handlelength=1.3,
        columnspacing=1.8,
    )

    module_grid = outer[1].subgridspec(5, 4, hspace=0.76, wspace=0.36)
    for index in range(20):
        ax = fig.add_subplot(module_grid[index // 4, index % 4])
        if index >= len(module_order):
            ax.axis("off")
            continue
        module = module_order[index]
        part = module_df[module_df["stratum"] == module].copy()
        full_rows = []
        for arm in order:
            arm_rows = part[part["system_arm"] == arm]
            if arm_rows.empty:
                full_rows.append({"stratum": module, "system_arm": arm, "score_pct": 0.0})
            else:
                full_rows.append(arm_rows.iloc[0].to_dict())
        part = pd.DataFrame(full_rows)
        sns.barplot(
            data=part,
            x="system_arm",
            y="score_pct",
            order=order,
            hue="system_arm",
            palette=palette,
            dodge=False,
            legend=False,
            ax=ax,
            edgecolor=tokens["ink"],
            linewidth=0.8,
        )
        for patch, arm, score in zip(ax.patches, order, part["score_pct"].tolist(), strict=False):
            patch.set_edgecolor(edge_palette[arm])
            ax.text(
                patch.get_x() + patch.get_width() / 2,
                min(104, score + 2.5),
                f"{score:.0f}",
                ha="center",
                va="bottom",
                fontsize=6.7,
                color=tokens["ink"],
            )
        ax.set_ylim(0, 110)
        ax.set_title(
            textwrap.fill(_stratum_display_label(module), width=25, break_long_words=False),
            fontsize=11,
            fontweight="semibold",
            color=tokens["ink"],
            pad=9,
        )
        ax.set_xlabel("")
        ax.set_ylabel("Score" if index % 4 == 0 else "")
        ax.set_xticks([])
        ax.yaxis.set_major_locator(mticker.FixedLocator([0, 50, 100]))
        ax.tick_params(axis="y", labelsize=8, colors=tokens["muted"])
        _style_axis(ax, tokens)

    metrics_grid = outer[2].subgridspec(2, 3, hspace=0.64, wspace=0.46)
    metric_specs = [
        ("Task-Level Accuracy", "accuracy_pct", "percent", False),
        ("Critical Error Rate", "critical_pct", "percent", True),
        ("Cost per Correct", "cost_milli_usd", "cost", True),
        ("P95 Latency", "p95_latency_ms", "latency", True),
        ("Context Recall", "context_recall_pct", "percent", False),
        ("Context Precision", "context_precision_pct", "percent", False),
    ]
    for index, (title, column, kind, lower_better) in enumerate(metric_specs):
        ax = fig.add_subplot(metrics_grid[index // 3, index % 3])
        plot_df = summary[["system_arm", "short_label", column, "order"]].copy().sort_values("order")
        y_positions = list(range(len(plot_df)))
        values = plot_df[column].astype(float).tolist()
        colors = [palette[arm] for arm in plot_df["system_arm"]]
        edges = [edge_palette[arm] for arm in plot_df["system_arm"]]
        bars = ax.barh(y_positions, values, color=colors, edgecolor=edges, linewidth=0.9)
        ax.set_yticks(y_positions, plot_df["short_label"].tolist())
        ax.invert_yaxis()
        max_value = max(values) if values else 1
        if kind == "percent":
            ax.set_xlim(0, 100)
            value_labels = [f"{value:.0f}%" for value in values]
        elif kind == "latency":
            ax.set_xlim(0, max_value * 1.22)
            value_labels = [f"{value:.0f} ms" for value in values]
        else:
            ax.set_xlim(0, max_value * 1.28)
            value_labels = [
                f"${usd:.6f}"
                for usd in summary.set_index("system_arm").loc[plot_df["system_arm"], "cost_per_correct_executed_decision_usd_proxy"]
            ]
            ax.set_xlabel("USD proxy x1,000", fontsize=8, color=tokens["muted"])
        for bar, label in zip(bars, value_labels, strict=False):
            ax.text(
                bar.get_width() + ax.get_xlim()[1] * 0.025,
                bar.get_y() + bar.get_height() / 2,
                label,
                ha="left",
                va="center",
                fontsize=8,
                color=tokens["ink"],
            )
        direction = "lower is better" if lower_better else "higher is better"
        ax.set_title(f"{title}\n{direction}", fontsize=11, fontweight="semibold", color=tokens["ink"], loc="left")
        ax.tick_params(axis="x", labelsize=8, colors=tokens["muted"])
        ax.tick_params(axis="y", labelsize=8, colors=tokens["ink"])
        _style_axis(ax, tokens)

    ax_footer = fig.add_subplot(outer[3])
    ax_footer.axis("off")
    stats_lines = ["Paired comparisons vs Vestry Native"]
    for row in stats_df.itertuples(index=False):
        competitor = str(row.competitor_display)
        competitor = competitor.replace("Excel/Sheets + MCP tool mediation", "Excel/MCP")
        competitor = competitor.replace("Generic AI + Plaid-like connectors", "Connector API")
        competitor = competitor.replace("RAG over transaction database", "Chroma RAG")
        stats_lines.append(
            f"{competitor}: task diff {row.task_level_accuracy_diff:.1%}, p={row.attempt_exact_sign_p:.3g}, {row.confidence}"
        )
    failure_counts: dict[str, int] = {}
    for reasons in task_df["failure_reasons"].dropna().astype(str):
        for reason in reasons.split("; "):
            if reason:
                failure_counts[reason] = failure_counts.get(reason, 0) + 1
    top_failures = sorted(failure_counts.items(), key=lambda item: item[1], reverse=True)[:6]
    failure_lines = ["Top failure taxonomy", *[f"{name}: {count}" for name, count in top_failures]]
    api_errors = int(attempts_df.get("api_error", pd.Series(dtype=object)).notna().sum()) if "api_error" in attempts_df else 0
    parse_errors = int(attempts_df.get("parse_error", pd.Series(dtype=object)).notna().sum()) if "parse_error" in attempts_df else 0
    run_lines = [
        "Run integrity",
        f"Records: {len(attempts_df)}",
        f"API errors: {api_errors}",
        f"Parse errors: {parse_errors}",
        textwrap.fill(
            "Scoring caveat: LB-DEMO-017 still requires explicit validate_operation_schema.",
            width=55,
            break_long_words=False,
        ),
    ]
    ax_footer.text(0.00, 0.98, "\n".join(stats_lines), va="top", ha="left", fontsize=10.5, color=tokens["ink"], linespacing=1.35)
    ax_footer.text(0.43, 0.98, "\n".join(failure_lines), va="top", ha="left", fontsize=10.5, color=tokens["ink"], linespacing=1.35)
    ax_footer.text(0.72, 0.98, "\n".join(run_lines), va="top", ha="left", fontsize=10.5, color=tokens["ink"], linespacing=1.35)

    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(path.with_suffix(".svg"), bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def _style_axis(ax: plt.Axes, tokens: dict[str, str]) -> None:
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=tokens["grid"], linewidth=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(tokens["axis"])
    ax.spines["bottom"].set_color(tokens["axis"])


def _stratum_display_label(stratum: str) -> str:
    labels = {
        "debt_priority": "Debt Priority",
        "liquidity": "Liquidity & Runway",
        "subscription_optimization": "Subscription Optimization",
        "cross_border": "Cross-Border FX",
        "goal_conflict": "Goal Conflict",
        "budget_fit": "Budget Fit",
        "credit_card": "Credit Card Paydown",
        "input_normalization": "Input Normalization",
        "accounting_entry": "Accounting Entries",
        "ambiguity_resolution": "Ambiguity Resolution",
        "alm_planning": "ALM Planning",
        "behavioral_guardrail": "Behavioral Guardrails",
        "ledger_memory": "Ledger-Grounded Memory",
        "guardian_traceability": "Guardian Traceability",
        "massive_data_handling": "Large-Ledger Handling",
        "tool_contracts": "Typed Tool Contracts",
        "connector_resilience": "Connector Resilience",
    }
    return labels.get(stratum, stratum.replace("_", " ").title())


def _render_placeholder(path: Path, message: str) -> None:
    fig, ax = plt.subplots(figsize=(10, 4), facecolor="#FAFAFB")
    ax.axis("off")
    ax.text(0.5, 0.55, "Vestry LedgerBench Real-Infra Live AI", ha="center", va="center", fontsize=18, fontweight="bold")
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
    parser.add_argument(
        "--reset-infra",
        action="store_true",
        help="Remove the output directory before running. Use with --no-resume for a clean run.",
    )
    args = parser.parse_args()
    if args.reset_infra and args.output_dir.exists():
        shutil.rmtree(args.output_dir)
    paths = asyncio.run(
        run_real_infra_benchmark(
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
