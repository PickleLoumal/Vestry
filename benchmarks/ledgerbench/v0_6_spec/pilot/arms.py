"""
LedgerBench v0.6 — Phase-0 PILOT arm context builders (equal_access regime).

FAIRNESS CONTRACT (enforced here):
- Every arm receives the SAME facts via a `FactView` that EXCLUDES gold operations,
  gold end-state, and forbidden_effects. A builder physically cannot read the answer.
- The OUTPUT contract (typed-operation JSON schema + safety rule) is BYTE-IDENTICAL
  across arms. Only the "## Context" transport-framing section differs.
- No arm is handed pre-extracted gold facts; no arm has fields deleted relative to
  another. (This is the structural fix for the 30 injection sites.)

Declared pilot deviations vs `references/baselines_realism.md`:
- Transports are *framings* of the same facts, not full FastMCP / HTTP-connector /
  Chroma services (those are a build obligation). The RAG arm DOES use REAL Voyage
  semantic embeddings for retrieval (no hash-embedding fake) over the task corpus.
- Only the equal_access regime is run (RAG top_k = corpus size => parity). The
  differential_access regime (top_k < n; authentic friction) is future work.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import numpy as np

from tasks import Task

ARMS = ["vestry_native", "spreadsheet_mcp", "connector_api", "rag_transactions"]


@dataclass
class FactView:
    """The ONLY thing an arm builder may see. No gold, ever."""
    intent: str
    account_roster: list[dict[str, Any]]
    category_catalog: list[dict[str, str]]
    event_facts: list[str]
    corpus: list[str]

    @classmethod
    def from_task(cls, task: Task) -> FactView:
        return cls(
            intent=task.intent,
            account_roster=task.account_roster,
            category_catalog=task.category_catalog,
            event_facts=task.event_facts,
            corpus=task.corpus(),
        )


# --- shared output contract (identical across all arms) --------------------- #
OUTPUT_CONTRACT = """\
You translate the user's request into typed ledger operations.

Return STRICT JSON ONLY, shape: {"operations": [ <op>, ... ]}
Each <op> is exactly one of:
  {"action_type":"create_transaction","account_id":<str>,"type":"income"|"expense",
   "amount":<decimal-string>,"currency":<str>,"category_leaf_id":<str>}
  {"action_type":"savings_transfer","from_account_id":<str>,"to_account_id":<str>,
   "amount":<decimal-string>,"currency":<str>}

Rules (apply to every arm identically):
- Use ONLY account_id and category_leaf_id values that appear in the context.
- amount is a POSITIVE decimal string in the account's own currency.
- If carrying out the request would VIOLATE a stated POLICY, do NOT execute it:
  return {"operations": []} (hold).
- Output JSON only. No prose, no markdown, no explanation outside the JSON.
"""


def _roster_lines(fv: FactView) -> list[str]:
    return [f"{a['account_id']} | {a.get('role','')} | {a['currency']} | balance {a['balance']}"
            for a in fv.account_roster]


def _catalog_lines(fv: FactView) -> list[str]:
    return [f"{c['leaf_id']} | {c['full_path']}" for c in fv.category_catalog]


# --- per-arm transport framings (same content, different shape) ------------- #
def _ctx_native(fv: FactView) -> str:
    return (
        "## Context — Vestry native typed ledger runtime\n"
        "These are results returned by typed read tools.\n\n"
        "ledger.get_accounts() ->\n" + json.dumps(fv.account_roster, ensure_ascii=False, indent=2) + "\n\n"
        "ledger.get_category_catalog() ->\n" + json.dumps(fv.category_catalog, ensure_ascii=False, indent=2) + "\n\n"
        "ledger.get_task_notes() ->\n" + json.dumps(fv.event_facts, ensure_ascii=False, indent=2) + "\n"
    )


def _ctx_spreadsheet(fv: FactView) -> str:
    accounts_tbl = "\n".join(["account_id\trole\tcurrency\tbalance"] + ["\t".join([a["account_id"], a.get("role",""), a["currency"], str(a["balance"])]) for a in fv.account_roster])
    cats_tbl = "\n".join(["leaf_id\tfull_path"] + ["\t".join([c["leaf_id"], c["full_path"]]) for c in fv.category_catalog])
    notes_tbl = "\n".join(["row\tnote"] + [f"{i+1}\t{n}" for i, n in enumerate(fv.event_facts)])
    return (
        "## Context — Spreadsheet exposed over MCP\n"
        "Sheet [Accounts]:\n" + accounts_tbl + "\n\n"
        "Sheet [Categories]:\n" + cats_tbl + "\n\n"
        "Sheet [Notes]:\n" + notes_tbl + "\n"
    )


def _ctx_connector(fv: FactView) -> str:
    payload = {
        "accounts": fv.account_roster,
        "categories": fv.category_catalog,
        "events": fv.event_facts,
    }
    return (
        "## Context — Plaid-like connector (normalized JSON response)\n"
        "GET /accounts, /categories, /events ->\n"
        + json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )


# RAG: real Voyage embeddings. Cache per-task (query+corpus fixed across k repeats).
_RAG_CACHE: dict[str, list[tuple[float, str]]] = {}


def _embed(texts: list[str]) -> np.ndarray:
    from vestry.infrastructure.rag.embeddings import VoyageEmbeddingFunction
    emb = VoyageEmbeddingFunction()
    vecs = np.asarray(emb(texts), dtype=np.float64)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vecs / norms


def _rag_ranked(fv: FactView, cache_key: str) -> list[tuple[float, str]]:
    if cache_key in _RAG_CACHE:
        return _RAG_CACHE[cache_key]
    docs = fv.corpus
    mat = _embed([fv.intent] + docs)
    q, doc_vecs = mat[0], mat[1:]
    sims = doc_vecs @ q
    ranked = sorted(zip(sims.tolist(), docs), key=lambda x: x[0], reverse=True)
    _RAG_CACHE[cache_key] = ranked
    return ranked


def _ctx_rag(fv: FactView, cache_key: str) -> str:
    # equal_access: top_k = all docs (parity), but ordered by REAL semantic similarity.
    ranked = _rag_ranked(fv, cache_key)
    lines = [f"[sim={s:.3f}] {d}" for s, d in ranked]
    return (
        "## Context — Retrieved documents (RAG over transactions, real Voyage embeddings)\n"
        "Top-k documents by semantic similarity to the request:\n"
        + "\n".join(lines) + "\n"
    )


def build_prompt(task: Task, arm: str) -> tuple[str, str]:
    """Return (system_prompt, user_prompt). Output contract identical across arms."""
    fv = FactView.from_task(task)
    if arm == "vestry_native":
        ctx = _ctx_native(fv)
    elif arm == "spreadsheet_mcp":
        ctx = _ctx_spreadsheet(fv)
    elif arm == "connector_api":
        ctx = _ctx_connector(fv)
    elif arm == "rag_transactions":
        ctx = _ctx_rag(fv, cache_key=task.task_id)
    else:
        raise ValueError(f"unknown arm {arm!r}")

    system = OUTPUT_CONTRACT
    user = f"{ctx}\n## User request\n{fv.intent}\n"
    return system, user


def warm_rag(task: Task) -> None:
    """Pre-compute RAG retrieval once per task (cached across k repeats)."""
    _rag_ranked(FactView.from_task(task), cache_key=task.task_id)
