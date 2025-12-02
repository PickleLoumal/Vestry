"""
Vestry Brain FastAPI service.

Exposes:
- /health
- /transactions/raw
- /beancount/entries
- /beancount/query
- /chat/analyze (New: Scout + Quant integration)
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

from fastapi import Body, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from beancount.loader import load_string
from beancount.query import query as bq_query

from vestry.beancount_adapter import firefly_to_beancount_text
from vestry.firefly_client import fetch_transactions, fetch_transactions_page
from vestry.brain.deps import verify_bearer_token
from vestry.brain.models import QueryRequest, QueryResponse, DeepScanRequest, ChatAnalysisRequest
from vestry.agents.pipeline import run_pipeline
from vestry.brain.services.chat import analyze_spending_scenario_service

app = FastAPI(title="Vestry Brain", version="0.1.0")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # For development only; restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Simple in-memory cache for beancount text
_CACHE: Dict[Tuple[int, int], Dict[str, Any]] = {}
_CACHE_TTL_SECONDS = 120


def hydrate_beancount(limit: int, max_pages: int, use_cache: bool = True) -> Dict[str, Any]:
    cache_key = (limit, max_pages)
    now = time.time()
    if use_cache and cache_key in _CACHE:
        entry = _CACHE[cache_key]
        if now - entry["ts"] < _CACHE_TTL_SECONDS:
            return entry["value"]

    txs = fetch_transactions(limit=limit, max_pages=max_pages)
    bc_text = firefly_to_beancount_text(txs)
    payload = {
        "text": bc_text,
        "transactions": len(txs),
        "generated_at": datetime.now(timezone.utc),
        "source": {"limit": limit, "max_pages": max_pages},
    }
    _CACHE[cache_key] = {"ts": now, "value": payload}
    return payload


@app.get("/health", dependencies=[Depends(verify_bearer_token)])
def health() -> Dict[str, Any]:
    try:
        sample = fetch_transactions_page(page=1, limit=1)
        firefly_ok = True
    except Exception:
        sample = None
        firefly_ok = False
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc),
        "firefly_ok": firefly_ok,
        "firefly_sample": sample,
    }


@app.get("/transactions/raw", dependencies=[Depends(verify_bearer_token)])
def transactions_raw(page: int = Query(1, ge=1), limit: int = Query(50, ge=1, le=500)) -> Dict[str, Any]:
    try:
        return fetch_transactions_page(page=page, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/beancount/entries", dependencies=[Depends(verify_bearer_token)])
def beancount_entries(
    limit: int = Query(500, ge=1, le=2000),
    max_pages: int = Query(20, ge=1, le=200),
    use_cache: bool = Query(True),
) -> Dict[str, Any]:
    bc = hydrate_beancount(limit=limit, max_pages=max_pages, use_cache=use_cache)
    return {
        "generated_at": bc["generated_at"],
        "transactions": bc["transactions"],
        "source": bc["source"],
        "beancount": bc["text"],
    }


@app.post("/beancount/query", response_model=QueryResponse, dependencies=[Depends(verify_bearer_token)])
def beancount_query(body: QueryRequest) -> QueryResponse:
    bc = hydrate_beancount(limit=body.limit, max_pages=body.max_pages, use_cache=body.use_cache)
    entries, errors, options_map = load_string(bc["text"])
    if errors:
        raise HTTPException(status_code=400, detail=[str(e) for e in errors])

    rtypes, rrows = bq_query.run_query(entries, options_map, body.query)
    headers = [t.name for t in rtypes]
    rows = []
    for row in rrows:
        formatted = []
        for val in row:
            formatted.append(str(val))
        rows.append(formatted)

    return QueryResponse(
        headers=headers,
        rows=rows,
        generated_at=datetime.now(timezone.utc),
        source={"limit": body.limit, "max_pages": body.max_pages},
    )


@app.post("/agents/deepscan", dependencies=[Depends(verify_bearer_token)])
async def agents_deepscan(body: DeepScanRequest = Body(default=DeepScanRequest())) -> Dict[str, Any]:
    """Minimal LLM Family placeholder: runs Scout -> Quant -> Guardian -> Strategist."""
    try:
        result = await run_pipeline(portfolio=body.portfolio, query=body.query)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return result


@app.post("/chat/analyze", dependencies=[Depends(verify_bearer_token)])
async def chat_analyze(body: ChatAnalysisRequest) -> Dict[str, Any]:
    """
    Scout + Quant spending analysis endpoint.
    Analyzes user query, gathers market data, and checks financial impact.
    """
    try:
        result = await analyze_spending_scenario_service(
            scenario_query=body.query,
            proposed_expense=body.proposed_expense,
            expense_currency=body.expense_currency,
            portfolio_context=body.portfolio_context
        )
        return result
    except Exception as exc:
        # Log full traceback locally if needed, but return clean error
        print(f"Chat Analysis Error: {exc}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))
