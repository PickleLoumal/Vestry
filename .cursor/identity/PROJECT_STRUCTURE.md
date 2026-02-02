# Vestry Project Structure

*Last scanned: 2026-02-02T18:20:00Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: asset, cash_flow, piggy_bank, portfolio, transaction
- `interfaces/`: agents.py, clients.py, repositories.py (protocols)
- `identity/`: SOUL.md, IDENTITY.md, CHRONICLE.md (agent persona)
- `health.py`: DataHealthReport, data status enums

### Application Layer
- `services/analysis.py`: analysis service entry
- `services/beancount.py`: Beancount ledger operations
- `services/pipeline.py`: pipeline orchestration, success case storage, **account_schema injection**

### Infrastructure Layer
- `repositories/`: beancount, firefly_db (enhanced expense queries + `get_expense_category_names()`), firefly, piggy_bank
- `clients/`: langchain_llm, llm (AsyncLLMClient), market, xai_agent
- `rag/`: 
  - `store.py`: RagStore (pgvector)
  - `collections.py`: collection names
  - `embeddings.py`: embedding client
  - `memory.py`: MemoryContext for conversation history
  - `loaders/`: case_loader (success cases), tool_loader (MCP tools)

### Presentation Layer
- `app.py`: FastAPI app entry
- `routers/`: accounts, agents, beancount, categories, health, market, piggy_banks, quant, transactions
- `schemas/`: 
  - `contracts.py`: ResponseType enum (GENERAL_ADVICE, TACTICAL_ACTION, etc.)
  - `widgets.py`: widget schemas
  - `streaming.py`: SSE streaming models
  - accounts, agents, base, beancount, piggy_banks, quant, transactions
- `dependencies/`: auth, providers
- `presenters/`: 
  - `router.py`: routes output_schema → presenter
  - `general_presenter.py`, `simulation_presenter.py`, `tactical_presenter.py`
  - `base.py`: BasePresenter protocol
- `builders/`: simulation_builder

### Agents
| Agent | Role | Key Files |
|-------|------|-----------|
| **Scout** | Web research, market intel, price extraction | `agent.py`, `sources.py`, `llm.py`, `memory.py` |
| **Strategist** | CFO synthesis, advice generation | `agent.py`, `modes.py`, `models.py` |
| **Guardian** | Compliance, risk rules, auditing | `agent.py`, `auditor.py`, `rules.py`, `rulesets/*.yaml` |
| **Quant** | Financial calculations, simulations | `agent.py`, `engines/`, `simulations.py`, `reports.py` |

### Quant Engines
- `engines/cashflow.py`: CashFlowEngine (runway, burn, Monte Carlo)
- `engines/risk_model.py`: RiskModelEngine (stress test, portfolio)
- `engines/valuation.py`: debt score, prepay vs invest
- `engines/scoring.py`: anomaly detection, burn stats
- `engines/market_data.py`: FX, macro data

### Orchestrator
- `agent.py`: Two-phase tool orchestration (RAG → LLM → Execute)
- `models.py`: ToolCallSpec (with depends_on, inject_from), ToolCallRecord
- `tools.py`: McpToolRouter
- `scheduler.py`: Dependency resolution, parallel execution waves
- `rag_retriever.py`: RagToolRetriever (data_tools → output_tools)
- `prompts/system.py`: TOOL_PLANNER_SYSTEM, OUTPUT_PLANNER_SYSTEM

### MCP Servers
| Server | Tools | Purpose |
|--------|-------|---------|
| `quant/` | quant_deep_scan, quant_simulate_spending, quant_get_* (enhanced), cashflow_*, risk_*, market_*, valuation_*, scoring_* | Financial data and calculations |
| `scout/` | scout_web_search, scout_full_intelligence, scout_macro_data | External research |
| `strategist/` | strategist_general_advice, strategist_simulation_matrix, strategist_tactical_action, strategist_deep_context | Output synthesis |

- `base.py`: ToolSpec, ToolResult, BaseMcpServer protocol

#### quant_get_expenses Parameters (11 total)
| Parameter | Type | Description |
|-----------|------|-------------|
| `period` | enum | last_month, last_3_months, ytd, last_year, all_time |
| `start_date` | string | Custom start (YYYY-MM-DD), overrides period |
| `end_date` | string | Custom end (YYYY-MM-DD), overrides period |
| `compare_to` | enum | prev_period (MoM), yoy (同比) |
| `categories` | array | Include categories ["Food", "Transport"] |
| `exclude_categories` | array | Exclude categories ["Rent"] |
| `min_amount` | number | Minimum amount filter |
| `max_amount` | number | Maximum amount filter |
| `group_by` | enum | day, week, month, category (trend analysis) |
| `sort_by` | enum | amount, percentage, name |
| `include_transactions` | boolean | Include transaction details |
| `top_n` | integer | Number of top results |

### Prompts
- `assembler.py`: prompt assembly
- `registry.py`: prompt registry
- `guardian/auditor.py`: auditor prompts
- `scout/`: planner.py, synthesizer.py
- `strategist/synthesis.py`: synthesis prompts
- `shared/`:
  - `persona/`: vestry_core, skeptic_auditor
  - `rules/`: citation, json_output, safety_rails
  - `skills/`: chain_of_thought

### Utils
- `citations.py`: citation parsing/formatting
- `tracing.py`: Langfuse tracing setup

## Frontend (frontend/src/)

Current layout is **components-first**; target architecture is FSD.

### Pages
| Page | Route | Purpose |
|------|-------|---------|
| `ChatPage/` | /chat | Main AI assistant interface |
| `landing/` | / | Marketing landing page |
| `quant/` | /quant | Quantitative dashboard |
| `SavingsPage/` | /savings | Piggy bank management |
| `TransactionsPage/` | /transactions | Transaction list |

### ChatPage Components
- `ChatInput.tsx`: message input
- `ChatPage.tsx`: main layout
- `ChatSessionSidebar.tsx`: session history
- `ThinkingBlock.tsx`: streaming thinking indicator
- `TranscriptRow.tsx`: message rendering (SDUI + contracts)
- `WealthSidebar.tsx`: financial summary
- `MarketIntelligenceStrip.tsx`: market data
- `SourcesStack.tsx`: citation sources
- `TypewriterText.tsx`: animated text display
- `LeftNavigation.tsx`: left nav panel
- `NavIcon.tsx`: navigation icons

### Components
- `common/`: Badge, Icon
- `contracts/`: ContractRenderer, DeepContextCard, SimulationMatrixCard, TacticalActionCard
- `core/`: text-shimmer
- `dashboard/`: charts (CashFlow, NetWorth, MonteCarlo, StressTest), cards, insights
- `landing/`: landing page sections (Hero, Solution, Pricing, Roadmap, Footer)
- `layout/`: Header, Console, ConfigPanel, OperationsPanel, OperationsBar
- `savings/`: PiggyBankCard, CreatePiggyBankForm, PiggyBankDetailModal + API/types
- `transactions/`: TransactionCard, TransactionList, QuickAddForm + API/types
- `ui/`: Button, Card, Input, Select, DatePicker, GlassSurface, GradualBlur, GlobalNav, Dither
- `widgets/`: WidgetRenderer, charts (Bar, Line, Pie), Table, StatCard, Markdown, CitationText, SourceLinks

### Hooks
- `useApi.ts`: streaming API client with SSE
- `useConsole.ts`: console logger

### Shared
- `api/`: client, fetcher, hooks, schemas (191 generated types), streaming, types
- `config.ts`: environment config
- `index.ts`: exports

### App Structure
- `app/index.tsx`: app root with providers
- `app/providers/index.ts`: React providers
- `App.tsx`, `main.tsx`: entry points
- `index.css`: global styles

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry |
| `vestry/orchestrator/agent.py` | Two-phase orchestration |
| `vestry/orchestrator/scheduler.py` | Parallel execution with dependencies |
| `vestry/agents/strategist/agent.py` | CFO synthesis |
| `vestry/mcp_servers/quant/tools.py` | 28 quant tool definitions |
| `vestry/infrastructure/repositories/firefly_db.py` | Enhanced SQL queries with comparison/trends |
| `frontend/src/main.tsx` | React entry |
| `frontend/src/app/index.tsx` | App root composition |
| `frontend/src/pages/ChatPage/ChatPage.tsx` | Main chat UI |
| `justfile` | Task automation |
| `pyproject.toml` | Python dependencies |
| `frontend/package.json` | Node dependencies |
| `config/.env.local` | Environment variables |
| `vestry/config.py` | Settings (Pydantic) |

## Architecture Notes

### Data Flow
```
User Query → Orchestrator
  ├─ Phase 1: RAG(data_tools) → LLM Planner → Scheduler → Quant/Scout
  ├─ Phase 2: RAG(output_tools) → LLM Planner → Strategist
  └─ Presenter → UI
```

### Key Patterns
- **Two-Phase RAG**: Phase 1 retrieves data tools, Phase 2 retrieves output tools with data context
- **Dependency Injection**: `inject_from` in ToolCallSpec allows chaining tool outputs
- **MCP Protocol**: Tools exposed via standardized ToolSpec/ToolResult
- **Contract-Based Rendering**: ResponseType determines presenter and widget

## Recent Changes

- **2026-02-02 (latest)**: Fixed category-filtered expense queries
  - Added `get_expense_category_names()` to `firefly_db.py` - returns all expense account names
  - Modified `pipeline.py` to pass `account_schema` to `orchestrator.run()`
  - LLM Planner now receives actual account names (74 categories) for precise matching
  - Root cause: LLM was guessing category names (e.g., "Subscriptions") instead of using actual DB names (e.g., "App 订阅")
- **2026-02-02**: Updated GlobalNav layout and styling
  - Increased nav height to 140px for 2-row layout
  - Added date section and market data display
  - Updated font stack to system fonts
- **2026-02-02**: Removed "Audit Report" UI from `TranscriptRow.tsx`
  - Removed Impact Card with Assets/Runway comparison
  - Removed Risk Profile section (Concentration, Emergency, Equity)
  - Cleaned up unused imports (formatRunway, motion)
- **2026-02-02**: Enhanced `quant_get_expenses` with 11 parameters:
  - Custom date range (start_date, end_date)
  - Comparison mode (prev_period, yoy)
  - Multi-category filter (categories, exclude_categories)
  - Amount range filter (min_amount, max_amount)
  - Aggregation granularity (group_by: day/week/month)
  - Sort options (sort_by: amount/percentage/name)
  - Transaction details (include_transactions)
- **2026-02-02**: Updated `firefly_db.py` with advanced SQL query builders for comparison and trend analysis
- `config.py`: Changed `rag_retrieval_k` default from 20 → 12 (better RAG filtering)
- Added detailed Orchestrator architecture notes
- Documented MCP server tool counts (28 data tools, 4 output tools)
