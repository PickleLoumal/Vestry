"""
FastAPI Routers - HTTP Endpoint Handlers.

Route handlers organized by domain concern. Each router module
defines endpoints for a specific feature area.

The agents router owns the WebSocket session-actor transport, session resources,
tool catalog, analysis artifacts, and proposal decisions. Domain routers expose
their canonical HTTP read/write resources; temporary calculations belong to the
shared analysis workspace rather than scenario-specific endpoints.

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
    "financial",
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
