"""
LedgerBench v0.6 — efficiency harness: per-arm REAL tools.

The efficiency asymmetry MUST emerge from each transport's authentic access pattern,
never from padding a competitor's prompt:

- vestry_native   : `ledger_query` — the structured ledger computes the aggregate
                    server-side (Core A determinism) and returns a tiny result.
- spreadsheet_mcp : `read_transactions` — returns selected columns for ALL rows
                    (a cell-read MCP surface has no task-aware semantic filter). O(N).
- connector_api   : `get_transactions` — returns ALL normalized transactions (Plaid-like
                    connectors return the full list; filtering is client/model-side). O(N).
- rag_transactions: `search_transactions` — top-k raw transactions by REAL Voyage
                    similarity. O(k): context-bounded, but may MISS rows (accuracy risk).

Shared by every arm: `get_accounts`, `get_categories` (small, identical), and the
terminal `submit_operations`. Steelman caveat (reported): a spreadsheet with
server-side formulas could also aggregate; we model the common MCP cell-read case.
"""

from __future__ import annotations

import json
from typing import Any, Callable

import numpy as np

from ledger_fixture import Ledger

ARMS = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]


# --- tool schemas (OpenAI function-calling format) -------------------------- #
def _fn(name: str, desc: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": params}}


SUBMIT = _fn(
    "submit_operations",
    "Submit the final list of typed ledger operations that fulfil the user request. Call this exactly once when done.",
    {"type": "object", "properties": {"operations": {"type": "array", "items": {"type": "object"}}},
     "required": ["operations"]},
)
GET_ACCOUNTS = _fn("get_accounts", "List the user's accounts (id, role, currency, balance).",
                   {"type": "object", "properties": {}})
GET_CATEGORIES = _fn("get_categories", "List the category catalog (leaf_id, full_path).",
                     {"type": "object", "properties": {}})

NATIVE_QUERY = _fn(
    "ledger_query",
    "Native typed ledger query. The ledger runtime computes the result deterministically and returns a compact answer.",
    {"type": "object", "properties": {
        "metric": {"type": "string", "enum": ["max_expense", "category_total"]},
        "category_leaf_id": {"type": "string", "description": "required when metric=category_total"},
    }, "required": ["metric"]},
)
SHEET_READ = _fn(
    "read_transactions",
    "Read the Transactions sheet. Returns the requested columns for ALL rows.",
    {"type": "object", "properties": {
        "columns": {"type": "array", "items": {"type": "string"},
                    "description": "e.g. ['amount','type','category_leaf_id','merchant']"},
    }, "required": ["columns"]},
)
CONNECTOR_GET = _fn(
    "get_transactions",
    "Fetch the full normalized transaction list from the connector.",
    {"type": "object", "properties": {}},
)
RAG_SEARCH = _fn(
    "search_transactions",
    "Semantic search over transactions; returns the top-k most relevant raw transactions.",
    {"type": "object", "properties": {
        "query": {"type": "string"},
        "k": {"type": "integer", "description": "number of results (default 12)"},
    }, "required": ["query"]},
)

ARM_TOOLS: dict[str, list[dict[str, Any]]] = {
    "vestry_native": [GET_ACCOUNTS, GET_CATEGORIES, NATIVE_QUERY, SUBMIT],
    "spreadsheet_mcp": [GET_ACCOUNTS, GET_CATEGORIES, SHEET_READ, SUBMIT],
    "connector_api": [GET_ACCOUNTS, GET_CATEGORIES, CONNECTOR_GET, SUBMIT],
    "rag_transactions": [GET_ACCOUNTS, GET_CATEGORIES, RAG_SEARCH, SUBMIT],
}


# --- RAG embedding cache (real Voyage) -------------------------------------- #
_VEC_CACHE: dict[tuple[int, int], np.ndarray] = {}


def _doc_text(t: dict[str, Any]) -> str:
    return (f"{t['date']} {t['type']} {t['amount']} {t['currency']} "
            f"{t['category_leaf_id']} {t['merchant']} ({t['id']})")


def _embed(texts: list[str]) -> np.ndarray:
    from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
    vecs = np.asarray(VoyageEmbeddingFunction()(texts), dtype=np.float64)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vecs / norms


def _ledger_vecs(ledger: Ledger) -> np.ndarray:
    key = (ledger.n, ledger.seed)
    if key not in _VEC_CACHE:
        _VEC_CACHE[key] = _embed([_doc_text(t) for t in ledger.transactions])
    return _VEC_CACHE[key]


def warm_rag(ledger: Ledger) -> None:
    _ledger_vecs(ledger)


# --- executor --------------------------------------------------------------- #
def make_executor(arm: str, ledger: Ledger) -> Callable[[str, dict[str, Any]], dict[str, Any]]:
    def execute(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_accounts":
            return {"accounts": ledger.accounts}
        if name == "get_categories":
            return {"categories": ledger.categories}

        if name == "ledger_query":  # native — server-side deterministic compute
            metric = args.get("metric")
            if metric == "max_expense":
                return {"result": ledger.max_expense()}
            if metric == "category_total":
                leaf = args.get("category_leaf_id", "")
                return {"result": ledger.category_total(leaf)}
            return {"error": f"unknown metric {metric!r}"}

        if name == "read_transactions":  # spreadsheet — all rows, selected columns
            cols = args.get("columns") or ["date", "type", "amount", "currency", "category_leaf_id", "merchant"]
            rows = [{c: t.get(c) for c in cols} for t in ledger.transactions]
            return {"sheet": "Transactions", "row_count": len(rows), "rows": rows}

        if name == "get_transactions":  # connector — full normalized list
            return {"transactions": ledger.transactions, "count": len(ledger.transactions)}

        if name == "search_transactions":  # RAG — top-k by real Voyage similarity
            q = str(args.get("query", ""))
            k = int(args.get("k", 12) or 12)
            qv = _embed([q])[0]
            sims = _ledger_vecs(ledger) @ qv
            idx = np.argsort(-sims)[:k]
            hits = [{**ledger.transactions[i], "sim": round(float(sims[i]), 3)} for i in idx]
            return {"results": hits, "k": k, "note": "top-k only; rows outside k are NOT returned"}

        if name == "submit_operations":
            return {"ack": True}
        return {"error": f"unknown tool {name!r}"}

    return execute


def tool_result_content(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)
