# Vestry Architecture Reference

*Source: legacy `.cursor/rules/vestry-architecture.mdc` (deprecated)*

This document is the canonical architecture reference for Vestry. Use it for any structural decisions, refactors, or new features.

## 1. Core Philosophy: LLM-Friendly Architecture

- **Explicit Over Implicit**: Use explicit typing (Pydantic V2, TypeScript interfaces), explicit imports, and clear function signatures.
- **Strict Boundaries**: Respect architectural layers. Never bypass layers for convenience.
- **Self-Contained Context**: Functions and classes should be small, focused, and document their dependencies clearly via type hints.

---

## 2. Backend: Clean Architecture (`vestry/`)

The backend uses a 4-layer Clean Architecture. Dependencies point **INWARDS**.

### Layer Structure & Rules

#### 1. Domain Layer (`vestry/domain/`)
- **Purpose**: Core business logic and enterprise rules.
- **Dependencies**: **NONE**. Pure Python standard library only.
- **Components**:
  - `entities/`: Data structures (Dataclasses) representing core concepts (e.g., `Transaction`, `Portfolio`).
  - `interfaces/`: Abstract definitions (Protocols) for repositories and external services.
- **Rule**: DO NOT import from Application, Infrastructure, or Presentation.

#### 2. Application Layer (`vestry/application/`)
- **Purpose**: Application-specific business rules and orchestration.
- **Dependencies**: `domain` only.
- **Components**:
  - `services/`: Implementation of business use cases (e.g., `AnalysisService`, `BeancountService`).
- **Rule**: Orchestrates Domain objects and calls Interfaces. Does not know about HTTP or Database details.

#### 3. Infrastructure Layer (`vestry/infrastructure/`)
- **Purpose**: Adapters for external technologies (DB, APIs, Filesystem).
- **Dependencies**: `domain` (to implement interfaces).
- **Components**:
  - `repositories/`: Implementations of Domain Interfaces (e.g., `FireflyRepository`, `BeancountRepository`).
  - `clients/`: External API clients (LLM, Market Data).
- **Rule**: Must implement interfaces defined in Domain.

#### 4. Presentation Layer (`vestry/presentation/`)
- **Purpose**: Entry points for the outside world (HTTP/REST).
- **Dependencies**: `application` (to execute logic), `domain` (for types).
- **Components**:
  - `routers/`: FastAPI route handlers.
  - `schemas/`: Pydantic V2 models (DTOs) for Request/Response (`ConfigDict(strict=True)`).
  - `dependencies/`: DI setup (injecting Infra repositories into App services).
- **Rule**: Only layer that knows about FastAPI. Logic should be delegated to Application services.

### Python Coding Standards

- **Async**: Use `async/await` for all I/O bound operations.
- **Typing**: Strict type hints everywhere. Use `str | None` instead of `Optional[str]`.
- **Validation**: Use Pydantic V2 for all data validation at the Presentation layer.

---

## 3. Frontend: Feature-Sliced Design (`frontend/src/`)

The frontend uses Feature-Sliced Design (FSD). Dependencies point **DOWNWARDS**.

### Slice Structure & Rules (Top to Bottom)

1. **`app/`** (Top Layer)
   - Global configuration, Providers, Routing, Styles.
   - Can import from all layers below.

2. **`pages/`**
   - Composition roots for routes (e.g., `LandingPage`, `QuantPage`).
   - Assembles Widgets and Features.
   - Can import from widgets, features, entities, shared.

3. **`widgets/`**
   - Complex, self-contained UI blocks (e.g., `Header`, `DashboardLayout`).
   - Combines Features and Entities.
   - Can import from features, entities, shared.

4. **`features/`**
   - User interactions with business value (e.g., `DeepScanButton`, `ChatInput`).
   - Can import from entities, shared.

5. **`entities/`**
   - Business domain models and UI logic (e.g., `TransactionRow`, `PortfolioCard`).
   - Can import from shared.

6. **`shared/`** (Bottom Layer)
   - Reusable infrastructure code (e.g., `api/`, `ui/`, `lib/`, `hooks/`).
   - **Rule**: Must NOT import from upper layers.

### React & TypeScript Standards

- **Public API**: Only import from the `index.ts` of a slice/segment. Avoid deep imports like `features/auth/ui/Login.tsx`.
- **Path Aliases**: Use `@/` for absolute imports (e.g., `import { Button } from '@/shared/ui'`).
- **Data Fetching**: Use **TanStack Query** for server state. Avoid `useEffect` for data fetching.
- **Validation**: Use **Zod** schemas for runtime validation of API responses.

---

## 4. Workflow for Adding Features

When adding a new feature (e.g., "Add Stock Price Check"), follow this flow:

1. **Domain**: Define `Stock` entity and `IMarketDataClient` interface in `vestry/domain`.
2. **Infrastructure**: Implement `AlphaVantageClient` in `vestry/infrastructure` implementing `IMarketDataClient`.
3. **Application**: Create `MarketService` in `vestry/application` that uses the interface to fetch data.
4. **Presentation**: Create `StockResponse` schema and `/market/price` endpoint in `vestry/presentation`.
5. **Shared (FE)**: Add API call in `frontend/src/shared/api` with Zod validation.
6. **Entity (FE)**: Create `StockCard` in `frontend/src/entities`.
7. **Feature (FE)**: Create `StockSearch` in `frontend/src/features`.
8. **Page (FE)**: Assemble into `MarketPage`.

---

## 5. Critical File Paths

- **Environment**: `config/.env.local`
- **Backend Entry**: `vestry/presentation/app.py`
- **Backend Dep Injection**: `vestry/presentation/dependencies/`
- **Frontend App Root**: `frontend/src/app/index.tsx`
- **Frontend Entry**: `frontend/src/main.tsx`
- **Frontend API**: `frontend/src/hooks/useApi.ts` (Migrating to TanStack Query)

---

## 6. Common Pitfalls to Avoid

- **Circular Dependencies**: Check imports carefully. Domain never imports Infra.
- **Logic in Routers**: Keep routers thin. Move logic to Services.
- **Direct API Calls in Components**: Always use the API hook/layer.
- **Blocking I/O**: Never use synchronous `requests` or `time.sleep` in Backend; use `httpx` and `asyncio.sleep`.

---

## 7. Logging & Observability

Vestry uses **Structured Logging** (via `structlog`) to ensure logs are machine-readable and queryable.

### Logging Rules

1. **ALWAYS** use `vestry.logging.get_logger` instead of Python's standard `logging`.
2. **ALWAYS** use key-value pairs for context, **NEVER** format strings in the message.
3. **NEVER** log sensitive data (PII, API keys, passwords).

### DO: Structured Logging

```python
from vestry.logging import get_logger

logger = get_logger(__name__)

logger.info(
    "payment_processed",
    user_id=user.id,
    amount=100.50,
    currency="USD",
    duration_ms=150
)

try:
    process_payment()
except Exception as e:
    logger.exception("payment_failed", error=str(e), user_id=user.id)
```

### DON'T: String Interpolation

```python
logger.info(f"User {user.id} processed payment of {amount} {currency}")
logger.error("Something went wrong")
```

### Required Context Keys

- `event`: The machine-readable event name (snake_case), e.g., `agent_start`, `db_query`.
- `user_id`: If applicable.
- `duration_ms`: For performance-critical operations.
- `error`: String representation of exceptions.
