# Vestry Project Structure

*Last scanned: 2026-02-02T14:01:07Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: asset, cash_flow, piggy_bank, portfolio, transaction
- `interfaces/`: agents.py, clients.py, repositories.py (protocols)
- `identity/`: SOUL.md, IDENTITY.md, CHRONICLE.md (agent persona)
- `health.py`: DataHealthReport, data status enums

### Application Layer
- `services/analysis.py`: analysis service entry
- `services/beancount.py`: Beancount ledger operations
- `services/pipeline.py`: pipeline orchestration, success case storage, account_schema injection

### Infrastructure Layer

#### Repositories
- `beancount.py`: Beancount file operations
- `firefly_db.py`: SQL queries (enhanced expense queries + `get_expense_category_names()`)
- `firefly.py`: Firefly III API client
- `piggy_bank.py`: Piggy bank storage

#### Clients
- `langchain_llm.py`: LangChain LLM wrapper
- `llm.py`: AsyncLLMClient (OpenAI/Anthropic)
- `market.py`: Market data client
- `xai_agent.py`: xAI integration

#### RAG Infrastructure
| File | Purpose |
|------|---------|
| `store.py` | `RagStore` - PostgreSQL + pgvector async store |
| `collections.py` | Collection names: `agent_tools`, `success_cases`, `domain_knowledge` |
| `embeddings.py` | `VoyageEmbeddingFunction` - Voyage AI embeddings (1024 dim) |
| `memory.py` | `MemoryService`, `MemoryContext` - conversation history |
| `knowledge_store.py` | `KnowledgeStore` - CFO knowledge store (`rag_knowledge`) |
| `models.py` | `Interaction`, `KnowledgeEntry` models |
| `loaders/tool_loader.py` | Load MCP tool descriptions into RAG |
| `loaders/case_loader.py` | Load success cases into RAG |
| `loaders/charlie_loader.py` | Parse Charlie CFO docs into `rag_knowledge` |

**Database Tables:**
| Table | Purpose | Collection Field |
|-------|---------|------------------|
| `rag_documents` | Tool descriptions, success cases | `agent_tools`, `success_cases` |
| `rag_conversations` | Conversation memory | N/A (session_id based) |
| `rag_knowledge` | CFO/financial knowledge | category/source |

### Presentation Layer

#### SDUI Widget System
| File | Purpose |
|------|---------|
| `schemas/widgets.py` | 12 widget schemas (StatCard, PieChart, BarChart, LineChart, Table, Markdown, TacticalOptions, SystemError, Onboarding, WarningBanner, SourceLinks, Tradeoff) |
| `schemas/contracts.py` | `ResponseType` enum, contract schemas (TacticalActionProtocol, StrategicSimulationMatrix, DeepContextFramework) |
| `presenters/router.py` | Routes `ResponseType` → Presenter |
| `presenters/base.py` | `BasePresenter` abstract class |
| `presenters/general_presenter.py` | General advice rendering |
| `presenters/simulation_presenter.py` | Simulation matrix rendering |
| `presenters/tactical_presenter.py` | Tactical action rendering |
| `presenters/error_presenter.py` | Error state rendering |
| `presenters/onboarding_presenter.py` | Onboarding flow rendering |
| `builders/simulation_builder.py` | `SimulationContractBuilder` |

#### Routers & Schemas
- `routers/`: accounts, agents, beancount, categories, health, market, piggy_banks, quant, transactions
- `schemas/`: accounts, agents, base, beancount, piggy_banks, quant, streaming, transactions, registry, widget_registry
- `dependencies/`: auth, providers

#### Streaming
| Schema | Purpose |
|--------|---------|
| `LogChunk` | Agent activity logs (Anti-Dopamine UX) |
| `ProgressChunk` | Long-running operation progress |
| `ResultChunk` | Final response with `data` (SDUI) or `contract_response` |
| `ErrorChunk` | Graceful error handling |

### Agents

| Agent | Role | Key Files |
|-------|------|-----------|
| **Scout** | Web research, market intel, price extraction | `agent.py`, `sources.py`, `llm.py`, `memory.py`, `cache.py` |
| **Strategist** | CFO synthesis, advice generation | `agent.py`, `modes.py`, `models.py` |
| **Guardian** | Compliance, risk rules, auditing | `agent.py`, `auditor.py`, `rules.py`, `rulesets/*.yaml` |
| **Quant** | Financial calculations, simulations | `agent.py`, `engines/`, `simulations.py`, `reports.py`, `analytics.py`, `loader.py` |

#### Strategist Output Model
```python
class StrategistOutput:
    analysis_summary: str      # Executive summary with [[citations]]
    detailed_analysis: str     # CFO Memo markdown
    tactical_options: list     # Actionable recommendations
    risk_level: str           # low/medium/high
    data_highlights: dict     # Key metrics
    source_citations: list    # From Scout
    source_urls: list         # Reference links
    confidence: float         # 0-1
```

#### Strategist Modes (modes.py)
| ResponseType | Instructions |
|--------------|--------------|
| `TACTICAL_ACTION` | CFO Decision Memo with I/II/III/IV structure |
| `SIMULATION_MATRIX` | Scenario comparison |
| `DEEP_CONTEXT` | Educational content |
| `GENERAL_ADVICE` | General financial overview |

### Quant Engines
- `engines/cashflow.py`: CashFlowEngine (runway, burn, Monte Carlo)
- `engines/risk_model.py`: RiskModelEngine (stress test, portfolio)
- `engines/valuation.py`: debt score, prepay vs invest
- `engines/scoring.py`: anomaly detection, burn stats
- `engines/market_data.py`: FX, macro data
- `engines/models.py`: shared engine models

### Orchestrator
| File | Purpose |
|------|---------|
| `agent.py` | Two-phase tool orchestration (RAG → LLM → Execute) |
| `models.py` | `ToolCallSpec` (with depends_on, inject_from), `ToolCallRecord` |
| `tools.py` | `McpToolRouter` |
| `scheduler.py` | Dependency resolution, parallel execution waves |
| `rag_retriever.py` | `RagToolRetriever` (data_tools → output_tools) |
| `prompts/system.py` | TOOL_PLANNER_SYSTEM, OUTPUT_PLANNER_SYSTEM |
| `graphs/state.py` | Graph state management |

### MCP Servers
| Server | Tools | Purpose |
|--------|-------|---------|
| `quant/` | 28 tools (quant_deep_scan, simulate_spending, get_*, cashflow_*, risk_*, market_*, valuation_*, scoring_*) | Financial data and calculations |
| `scout/` | scout_web_search, scout_full_intelligence, scout_macro_data | External research |
| `strategist/` | strategist_general_advice, strategist_simulation_matrix, strategist_tactical_action, strategist_deep_context | Output synthesis |

- `base.py`: ToolSpec, ToolResult, BaseMcpServer protocol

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

---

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
| File | Purpose |
|------|---------|
| `ChatPage.tsx` | Main layout (triptych: sessions \| chat \| wealth) |
| `ChatInput.tsx` | Message input |
| `ChatSessionSidebar.tsx` | Session history |
| `ThinkingBlock.tsx` | Streaming thinking indicator (minimalist typography) |
| `TranscriptRow.tsx` | Message rendering (SDUI + contracts) |
| `WealthSidebar.tsx` | Financial summary with doughnut chart |
| `MarketIntelligenceStrip.tsx` | Market data (deprecated, moved to GlobalNav) |
| `SourcesStack.tsx` | Citation sources |
| `TypewriterText.tsx` | Animated text display |
| `LeftNavigation.tsx` | Left nav panel |
| `NavIcon.tsx` | Navigation icons |
| `utils.tsx` | formatRunway, FinancialValue, formatTextWithHighlights |
| `types.ts` | ChatMessage, streaming event types |

### SDUI Widget Components (components/widgets/)
| Component | Backend Schema | Purpose |
|-----------|---------------|---------|
| `StatCard.tsx` | `StatCardWidget` | Single metric display |
| `PieChart.tsx` | `PieChartWidget` | Proportional breakdown |
| `BarChart.tsx` | `BarChartWidget` | Time series comparison |
| `LineChart.tsx` | `LineChartWidget` | Trend lines |
| `Table.tsx` | `TableWidget` | Tabular data |
| `Markdown.tsx` | `MarkdownWidget` | Markdown rendering with citations |
| `TacticalOptions.tsx` | `TacticalOptionsWidget` | Actionable recommendations |
| `SystemError.tsx` | `SystemErrorWidget` | Error state |
| `Onboarding.tsx` | `OnboardingWidget` | New user flow |
| `WarningBanner.tsx` | `WarningBannerWidget` | Partial data warnings |
| `SourceLinks.tsx` | `SourceLinksWidget` | Reference URLs |
| `SectionRenderer.tsx` | `Section` | Layout sections |
| `WidgetRenderer.tsx` | - | Widget type discriminator |
| `CitationText.tsx` | - | Inline citation parser |
| `UnknownWidget.tsx` | - | Fallback for unknown types |
| `WidgetErrorBoundary.tsx` | - | Error boundary |
| `types.ts` | - | Type guards and re-exports |
| `index.ts` | - | Barrel export |

#### Citation System (CitationText.tsx)
| Format | Pattern | Example | Rendering |
|--------|---------|---------|-----------|
| Vestry 3-part | `[[label:value:source]]` | `[[Assets:HKD 3.48M:quant]]` | Colored badge by source |
| x.ai URL | `[[N]](url)` | `[[1]](https://...)` | Link badge |
| Bare | `[N]` | `[1]` | Superscript |
| Grok XML | `<grok:render...>` | - | Superscript |

**Source Colors:**
- `quant` → Emerald (raw ledger data)
- `calc` → Amber (calculated values)
- `scout` → Blue (market/web data)

### Contract Components (components/contracts/)
| Component | Backend Schema | Purpose |
|-----------|---------------|---------|
| `SimulationMatrixCard.tsx` | `StrategicSimulationMatrix` | Buy decision trade-off |
| `TacticalActionCard.tsx` | `TacticalActionProtocol` | Tactical action plan |
| `DeepContextCard.tsx` | `DeepContextFramework` | Educational content |
| `ContractRenderer.tsx` | - | Contract type router |

### Other Components
- `common/`: Badge, Icon
- `dashboard/`: charts (CashFlow, NetWorth, MonteCarlo, StressTest), cards, insights
- `landing/`: landing page sections (Hero, Solution, Pricing, Roadmap, Footer)
- `layout/`: Header, Console, ConfigPanel, OperationsPanel, OperationsBar
- `savings/`: PiggyBankCard, CreatePiggyBankForm, PiggyBankDetailModal
- `transactions/`: TransactionCard, TransactionList, QuickAddForm
- `ui/`: Button, Card, Input, Select, DatePicker, GlassSurface, GradualBlur, GlobalNav, Dither, Icons

### Hooks
- `useApi.ts`: streaming API client with SSE
- `useConsole.ts`: console logger

### Shared
- `api/`: client, fetcher, hooks, schemas (245 generated types), streaming, types
- `config.ts`: environment config
- `index.ts`: exports

### App Structure
- `app/index.tsx`: app root with providers
- `app/providers/index.ts`: React providers
- `App.tsx`, `main.tsx`: entry points
- `index.css`: global styles

---

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry |
| `vestry/orchestrator/agent.py` | Two-phase orchestration |
| `vestry/orchestrator/scheduler.py` | Parallel execution with dependencies |
| `vestry/agents/strategist/agent.py` | CFO synthesis (~650 lines) |
| `vestry/agents/strategist/modes.py` | ResponseType-specific instructions |
| `vestry/mcp_servers/quant/tools.py` | 28 quant tool definitions |
| `vestry/infrastructure/rag/store.py` | RagStore (pgvector) |
| `vestry/infrastructure/rag/knowledge_store.py` | KnowledgeStore (rag_knowledge) |
| `vestry/infrastructure/rag/loaders/charlie_loader.py` | Charlie knowledge ingestion |
| `vestry/infrastructure/repositories/firefly_db.py` | Enhanced SQL queries |
| `vestry/presentation/presenters/router.py` | SDUI presenter routing |
| `vestry/presentation/schemas/widgets.py` | 12 widget schemas |
| `frontend/src/main.tsx` | React entry |
| `frontend/src/pages/ChatPage/ChatPage.tsx` | Main chat UI |
| `frontend/src/pages/ChatPage/TranscriptRow.tsx` | Message rendering |
| `frontend/src/components/widgets/CitationText.tsx` | Citation parser |
| `frontend/src/components/ui/GlobalNav.tsx` | Global navigation |
| `justfile` | Task automation |
| `pyproject.toml` | Python dependencies |
| `frontend/package.json` | Node dependencies |
| `config/.env.local` | Environment variables |
| `scripts/sql/001_create_rag_tables.sql` | RAG table schema |
| `scripts/sql/002_create_knowledge_table.sql` | Knowledge table schema |

---

## Architecture Notes

### Data Flow
```
User Query → Orchestrator
  ├─ Phase 1: RAG(data_tools) → LLM Planner → Scheduler → Quant/Scout
  ├─ Phase 2: RAG(output_tools) → LLM Planner → Strategist
  └─ PresenterRouter → WidgetResponse/ContractResponse → UI
```

### RAG Architecture (Current)
```
┌─────────────────────────────────────────────────────────────┐
│                     RAG Usage                                │
├─────────────────────────────────────────────────────────────┤
│ 1. Tool RAG       │ rag_documents (agent_tools)             │
│                   │ → retrieve_data_tools() / output_tools()│
├───────────────────┼─────────────────────────────────────────┤
│ 2. Memory RAG     │ rag_conversations                       │
│                   │ → memory.retrieve_context()             │
├───────────────────┼─────────────────────────────────────────┤
│ 3. Success Cases  │ rag_documents (success_cases)           │
│                   │ → stored for learning (confidence ≥0.8) │
├───────────────────┼─────────────────────────────────────────┤
│ 4. CFO Knowledge  │ rag_knowledge                            │
│                   │ → KnowledgeStore.search()                │
└───────────────────┴─────────────────────────────────────────┘
```

### SDUI Response Flow
```
ResponseType → PresenterRouter.route_by_schema()
  ├─ GENERAL_ADVICE    → GeneralPresenter    → WidgetResponse
  ├─ TACTICAL_ACTION   → TacticalPresenter   → WidgetResponse
  ├─ SIMULATION_MATRIX → SimulationPresenter → ContractResponse
  └─ DEEP_CONTEXT      → GeneralPresenter    → WidgetResponse

Frontend:
  ├─ WidgetResponse   → LayoutRenderer → SectionRenderer → WidgetRenderer
  └─ ContractResponse → SimulationMatrixCard
```

### Key Patterns
- **Two-Phase RAG**: Phase 1 retrieves data tools, Phase 2 retrieves output tools with data context
- **Dependency Injection**: `inject_from` in ToolCallSpec allows chaining tool outputs
- **MCP Protocol**: Tools exposed via standardized ToolSpec/ToolResult
- **SDUI Contract**: ResponseType determines presenter and widget composition
- **Citation System**: `[[label:value:source]]` for data provenance

---

## File Counts

| Layer | Files |
|-------|-------|
| Backend (vestry/) | 86 Python files |
| Frontend (frontend/src/) | 247 TypeScript files |
| Generated API types | 245 model files |
| SDUI Widgets | 18 TSX files |
| Presenters | 6 Python files |

---

## Recent Changes

- **2026-02-02**: Added `rag_knowledge` schema, `KnowledgeStore`, and `KnowledgeEntry`
- **2026-02-02**: Added Charlie knowledge loader for `.agents/skills/charlie`
- **2026-02-02**: Frontend UI refactor - typography refinement & market data integration
  - `GlobalNav`: Added live market ticker with NYT-style rotation
  - `ThinkingBlock`: Improved source display with overflow indicators
  - `WealthSidebar`: Fixed currency display (HK$ instead of $)
- **2026-02-02**: Fixed category-filtered expense queries
  - Added `get_expense_category_names()` to `firefly_db.py`
  - LLM Planner now receives actual account names (74 categories)
- **2026-02-02**: Enhanced `quant_get_expenses` with 11 parameters
- **config.py**: Changed `rag_retrieval_k` default from 20 → 12
