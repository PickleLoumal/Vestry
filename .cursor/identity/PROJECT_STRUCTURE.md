# Vestry Project Structure

*Last scanned: 2026-02-13T04:11:29Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: core business models (`Transaction`, `Portfolio`, `Asset`, `CashFlowItem`, `PiggyBank`).
- `interfaces/`: protocol contracts for agents, repositories, and external clients (`IOrchestrator`, `IPipelineService`, `ITransactionRepository`, `IPiggyBankRepository`, `IMarketDataClient`, `ILLMClient`).
- `health.py`: degradation/status models (`DataHealthStatus`, `DataHealthReport`).

### Application Layer
- `services/analysis.py`: API-facing analysis orchestration entry.
- `services/pipeline.py`: multi-agent pipeline (orchestrator -> scout/quant -> guardian -> strategist), streaming path.
- `services/references.py`: reference/provenance collection and normalization.

### Infrastructure Layer
- `clients/`: external adapters (`llm.py`, `langchain_llm.py`, `market.py`, `xai_agent.py`).
- `rag/`: vector memory + knowledge retrieval (`store.py`, `memory.py`, `embeddings.py`, `knowledge_store.py`, loaders).
- `repositories/`: currently legacy placeholder package (runtime ledger repositories are under `vestry/ledger/repositories`).

### Presentation Layer
- `app.py`: FastAPI factory, middleware, CORS, startup/shutdown lifecycle, telemetry setup.
- `routers/`: API endpoints for `agents`, `quant`, `market`, `transactions`, `accounts`, `categories`, `ledgers`, `budgets`, `subscriptions`, `installments`, `piggy_banks`, `health`, `context`.
- `schemas/`: Pydantic DTOs for each router plus shared streaming/contracts/registry schemas.
- `dependencies/`: DI providers and bearer-token auth gate.

### Agents
- `agents/scout/`: web/market intelligence collection and synthesis.
- `agents/quant/`: ledger analytics, simulation, and financial engines.
- `agents/guardian/`: claim extraction and verification pipeline.
- `agents/strategist/`: synthesis and response strategy.
- `orchestrator/`: LangGraph-based routing/planning and tool aggregation.

### Ledger Subsystem (Current Runtime Data Layer)
- `ledger/db.py`: async engine/session lifecycle and DB health checks.
- `ledger/models.py`: SQLAlchemy models (`ledgers`, `accounts`, `categories`, `transactions`, `budgets`, `subscriptions`, `installments`, `piggy_banks`, `piggy_bank_events`).
- `ledger/repositories/`: concrete repository implementations (`ledger`, `account`, `category`, `transaction`, `analytics`, `budget`, `subscription`, `installment`, `piggy_bank`).
- Note: this is infrastructure in nature but currently lives outside `vestry/infrastructure/`.

## Frontend (frontend/src/)

### Pages
- `landing/`: marketing/home route (`/`).
- `quant/`: quantitative dashboard (`/quant`).
- `TransactionsPage/`: transaction journal and quick add (`/transactions`).
- `SavingsPage/`: piggy bank management (`/savings`).
- `ChatPage/`: chat and streamed response UI (`/chat`).
- `ChangelogPage/`: release notes (`/changelog`).
- `LedgerSettingsPage/`: ledger/accounts/categories setup (`/settings/ledger`).

### Features
- Current structure does not have a dedicated top-level `features/` layer.
- Feature logic is primarily colocated in `components/transactions/`, `components/savings/`, and page modules.

### Widgets
- Current structure does not have a top-level `widgets/` directory.
- Widget-like modules exist under `components/widgets/` and `components/contracts/`.

### Shared
- `shared/api/`: Orval-generated endpoints/models/zod + custom fetcher + streaming parser.
- `shared/config.ts`: frontend app and API config.
- Additional non-FSD shared utilities currently also exist in top-level `hooks/` and `lib/`.

### Frontend Structure Note (FSD Divergence)
- `main.tsx` uses root `App.tsx` as active app entry.
- `app/index.tsx` exists but is not the runtime entry path.
- Practical layout is `components/`-first rather than strict Feature-Sliced top-level layering.

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry and lifecycle wiring |
| `frontend/src/main.tsx` | React runtime entry |
| `frontend/src/App.tsx` | Active router + providers setup |
| `frontend/src/app/index.tsx` | Alternate app root (currently not used by `main.tsx`) |
| `vestry/config.py` | Central env/settings model |
| `pyproject.toml` | Python package and dependencies |
| `frontend/package.json` | Frontend dependencies/scripts |
| `justfile` | Local task runner commands |
| `config/.env.local` | Local environment configuration |

## Cross-Layer Dependency Notes

- Primary runtime path:
  - `presentation/routers/*` -> `ledger/repositories/*` -> PostgreSQL
  - `application/services/pipeline.py` -> agents/orchestrator -> shared schemas/contracts
- Notable coupling:
  - `application` and `orchestrator` still reference some `presentation` schema contracts.
  - `frontend/shared` and `components` include page-level coupling in a few modules.

## Recent Changes

- Added/expanded self-hosted ledger management surface:
  - `frontend/src/pages/LedgerSettingsPage/index.tsx`
  - route wiring in `frontend/src/App.tsx` and `frontend/src/pages/index.ts`
  - navigation entry in `frontend/src/components/ui/GlobalNav.tsx`
- Ledger DB configuration moved to local port `5434`:
  - `docker-compose.yml`, `config/.env.local`, `vestry/config.py`, `alembic.ini`
- Backend ledger bootstrap hardened:
  - `vestry/ledger/db.py` initializes engine and ensures tables exist on startup path.
- Schema compatibility fix for ledger responses:
  - `vestry/presentation/schemas/ledgers.py` strictness adjusted for repository payload shape.
- Debug instrumentation for ledger setup flow has been removed from frontend page after verification.
