# Vestry

AI-powered personal finance intelligence platform built around a FastAPI “brain”, Firefly III ledger infrastructure, and a React frontend.

Vestry combines:
- **Ledger-grade transaction data** (Firefly III + MariaDB)
- **Agentic analysis pipeline** (Orchestrator + Scout/Quant/Guardian/Strategist)
- **RAG + session memory** for continuity
- **Operational observability** (Langfuse + OpenTelemetry/Jaeger)

---

## Table of Contents

- [What Vestry Does](#what-vestry-does)
- [High-Level Architecture](#high-level-architecture)
- [Repository Structure](#repository-structure)
- [Core Runtime Flow](#core-runtime-flow)
- [Backend Design](#backend-design)
- [Frontend Design](#frontend-design)
- [Local Development](#local-development)
- [Configuration](#configuration)
- [API Surface](#api-surface)
- [Testing and Quality](#testing-and-quality)
- [Docker Deployment](#docker-deployment)
- [Documentation Toolchain](#documentation-toolchain)
- [Troubleshooting](#troubleshooting)

---

## What Vestry Does

Vestry answers personal-finance questions (cashflow, drawdown risk, spending plans, macro-sensitive scenarios) by orchestrating specialized agents:

- **Orchestrator** decides tool routing and output schema.
- **Scout Agent** gathers market/external intelligence (x.ai search primary, DuckDuckGo fallback).
- **Quant Agent** computes deterministic financial metrics and simulations.
- **Guardian Agent** validates data health/risk constraints.
- **Strategist Agent** synthesizes final user-facing markdown with references.

Main user interaction modes:
1. **Synchronous analysis** (`/agents/analyze`)
2. **Streaming analysis** (`/agents/analyze/stream`, NDJSON log/result chunks)
3. **Ledger CRUD APIs** (`/transactions`, `/accounts`, `/categories`, `/piggy-banks`)

---

## High-Level Architecture

```text
Frontend (React/Vite)
        |
        v
FastAPI Presentation Layer (routers, schemas, DI providers)
        |
        v
Application Services (AnalysisService -> PipelineService)
        |
        v
Orchestrator + Agents (Scout / Quant / Guardian / Strategist)
        |
        +--> Firefly API + MariaDB (ledger data)
        +--> RAG store + memory service
        +--> x.ai / LLM / market data providers
```

Containerized topology (docker-compose):
- `ledger_db` (MariaDB)
- `ledger_core` (Firefly III)
- `vestry_brain` (FastAPI backend)
- `jaeger` (OpenTelemetry trace backend)
- optional PostgreSQL/pgvector service for RAG persistence

---

## Repository Structure

```text
vestry/
  agents/                 # Scout, Quant, Guardian, Strategist implementations
  application/services/   # Analysis + pipeline orchestration services
  domain/                 # Entities, interfaces, health contracts
  infrastructure/         # Repositories, LLM/market clients, RAG/memory adapters
  mcp_servers/            # MCP tool servers (scout/quant/strategist)
  orchestrator/           # Tool routing, planning, RAG retrieval, orchestration models
  presentation/           # FastAPI app factory, routers, schemas, DI providers
  prompts/                # Prompt templates and persona/rules assets
  utils/                  # Tracing, citation helpers

frontend/                 # React + Vite + generated OpenAPI clients
config/                   # Local env templates and Firefly config
scripts/                  # Ops scripts, import tools, docs/codegen helpers
tests/                    # Unit/integration coverage for agents + pipeline + routers
```

---

## Core Runtime Flow

### 1) API entry
`vestry.presentation.app:create_app()` wires CORS, telemetry, structured logging middleware, startup/shutdown DB prewarm, and all routers.

### 2) Dependency injection
`vestry.presentation.dependencies.providers` builds singleton factories for orchestrator/agents and constructs `PipelineService` + `AnalysisService` through FastAPI DI.

### 3) Analysis endpoint
`/agents/analyze` and `/agents/analyze/stream` call `AnalysisService`, which delegates to `PipelineService`.

### 4) Pipeline execution (`PipelineService`)
The pipeline performs:
1. session ID resolution
2. optional memory context retrieval
3. account-schema fetch from SQL repo
4. orchestrator run (tool-driven)
5. health routing (critical/onboarding/normal)
6. strategist synthesis into markdown + source URLs
7. reference/formula enrichment
8. memory persistence + success-case learning

### 5) Frontend rendering
The React app consumes REST and streaming endpoints, rendering chat transcripts, thinking logs, quant outputs, and ledger UIs.

---

## Backend Design

### Presentation layer
- App factory: `vestry/presentation/app.py`
- Routers in `vestry/presentation/routers/`:
  - `health.py`
  - `agents.py`
  - `quant.py`
  - `transactions.py`
  - `accounts.py`
  - `categories.py`
  - `piggy_banks.py`
  - `beancount.py`
  - `market.py`

### Application layer
- `AnalysisService`: high-level use-case entrypoint for analysis
- `PipelineService`: main orchestration lifecycle and streaming event emission
- `ReferenceCollector`: provenance/reference assembly for final outputs

### Domain layer
- Entities: transactions, portfolios, assets, cashflow, piggy-bank models
- Interfaces (protocol-first): agent contracts, repository contracts, client contracts
- `DataHealthReport`: centralized health routing semantics

### Infrastructure layer
- Firefly repositories:
  - HTTP/API repository for CRUD workflows
  - SQL repository for efficient category/data queries and analytics helpers
- LLM clients and market clients
- RAG stack (embeddings, knowledge store, memory service, collections)

### Agent layer
- `ScoutAgent`: intelligence gathering + search abstraction + cache
- `QuantAgent`: deterministic finance engines (valuation/risk/cashflow/scoring)
- `GuardianAgent`: compliance/risk validation
- `StrategistAgent`: final narrative synthesis with citations

---

## Frontend Design

Frontend is a Vite + React 19 app (`frontend/`) with:
- page modules for chat, transactions, savings, quant, changelog, landing
- shared API client generated from backend OpenAPI (`openapi-typescript` + `orval`)
- utility hooks (`useApi`, `useConsole`, `useMarketData`)

Useful npm scripts:
- `npm run dev`
- `npm run build`
- `npm run codegen`
- `npm run lint` / `npm run check`

---

## Local Development

## Prerequisites

- Python **3.11+ recommended** (codebase uses `typing.Self`)
- Node.js 20+
- Docker + Docker Compose
- `just` (optional, but strongly recommended)

## Quick start (recommended)

```bash
just setup
source venv/bin/activate
just install-frontend
just dev
```

In a second terminal:

```bash
cd frontend
npm run dev
```

## One-command helper

```bash
./start.sh all
```

`start.sh` can bootstrap backend + frontend, and attempts OpenAPI type sync once backend is available.

---

## Configuration

Main runtime settings are defined in `vestry/config.py` using Pydantic settings.

Key groups:
- LLM providers (`GROK_*`, local LLM settings)
- x.ai agent tools (`XAI_*`)
- Firefly API + DB (`FIREFLY_*`)
- RAG PostgreSQL (`RAG_POSTGRES_*`)
- Langfuse (`LANGFUSE_*`)
- OpenTelemetry (`OTEL_*`)

Local environment files:
- `config/.env.local` (backend dev env)
- `config/firefly-headless.env` (Firefly service env)

> Security note: treat all tokens and API keys as secrets; rotate and avoid committing production credentials.

---

## API Surface

Base backend URL (default local): `http://localhost:8000`

Core endpoint groups:
- `GET /health`
- `POST /agents/analyze`
- `POST /agents/analyze/stream`
- `GET /agents/sessions`
- `GET /agents/sessions/{session_id}/history`
- `GET|POST|PUT|DELETE /transactions...`
- `GET /accounts`, `GET /categories`, etc.
- `POST /quant/*` analysis/simulation routes

Interactive docs:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

---

## Testing and Quality

Python quality workflow:

```bash
just check      # ruff lint + format check
just test       # pytest -v
just coverage   # pytest with coverage report
```

Frontend quality workflow:

```bash
cd frontend
npm run check
npm run build
```

There are focused tests for:
- routing and API contracts
- quant correctness + security constraints
- drawdown/historical integration
- prompt assembly and pipeline resilience
- engine-level logic (market/risk/valuation/cashflow/scoring)

---

## Docker Deployment

### Build and run all services

```bash
just docker-up
```

### Common operations

```bash
just docker-logs
just docker-stop
just docker-rebuild
```

Service endpoints (default local bindings):
- Vestry Brain API: `http://localhost:8000`
- Firefly III: `http://localhost:8080`
- Jaeger UI: `http://localhost:16686`
- MariaDB: `127.0.0.1:3306`

---

## Documentation Toolchain

Vestry includes a “second brain” docs pipeline via MkDocs + generated references.

```bash
just doc-backend
just doc-frontend
just doc-all
just doc-serve
```

Key config:
- `mkdocs.yml`
- generated site output: `second_brain_site/`

---

## Troubleshooting

### ImportError: `typing.Self`
If you see `ImportError: cannot import name 'Self' from 'typing'`, you are running Python 3.10. Switch to Python 3.11+.

### No streaming updates in UI
- ensure client consumes `application/x-ndjson`
- verify reverse proxy buffering is disabled for stream path

### Firefly connectivity issues
- verify `ledger_db` is healthy before `ledger_core`
- check `FIREFLY_API_URL`, DB host/port/user/pass alignment with compose env

### Empty or weak agent responses
- verify LLM and `XAI_API_KEY`/`GROK_*` values
- verify category/account data exists in Firefly
- inspect logs (`just docker-logs-formatted`) and traces (Jaeger)

---

## Notes for Contributors

- Prefer DI interfaces in `vestry/domain/interfaces` over concrete coupling.
- Keep business logic in application/agent layers, not routers.
- Run ruff + pytest before pushing.
- If API contracts change, regenerate frontend OpenAPI clients (`just codegen`).
