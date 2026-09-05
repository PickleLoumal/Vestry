"""
FastAPI Routers - HTTP Endpoint Handlers.

Route handlers organized by domain concern. Each router module
defines endpoints for a specific feature area.

Routers:
    agents:
        AI chat and analysis endpoints.
        - POST `/agents/chat/v3/stream`: Streaming chat with SDUI response
        - POST `/agents/deepscan`: Full portfolio analysis

    quant:
        Financial metrics and simulations.
        - GET `/quant/metrics`: Current financial snapshot
        - POST `/quant/simulate/runway`: Emergency fund projections
        - POST `/quant/simulate/shock`: Expense shock analysis

    market:
        Market data endpoints.
        - GET `/market/quote/{symbol}`: Current stock price
        - GET `/market/history/{symbol}`: Historical prices

    transactions:
        Transaction management.
        - GET `/transactions`: List with filters
        - POST `/transactions`: Create new transaction

    health:
        Operational endpoints.
        - GET `/health`: Liveness check
        - GET `/ready`: Readiness probe with dependency checks

Design Pattern:
    Routers are thin - they validate input via Pydantic schemas,
    call application services, and return responses. No business
    logic belongs in routers.
"""

from importlib import import_module

__all__ = [
    "accounts",
    "admin",
    "admin_credit_billing",
    "agents",
    "attribution_evaluations",
    "automations",
    "budgets",
    "categories",
    "goals",
    "health",
    "installments",
    "landing",
    "ledgers",
    "market",
    "onboarding",
    "quant",
    "subscriptions",
    "transactions",
]


def __getattr__(name: str):
    # Hosts load only the routers they mount; preserve package-level imports.
    if name not in __all__:
        raise AttributeError(name)
    module = import_module(f"{__name__}.{name}")
    globals()[name] = module
    return module
