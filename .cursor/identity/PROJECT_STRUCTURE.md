# Vestry Project Structure

*Last scanned: 2026-02-05T16:15:19Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: asset, cash_flow, piggy_bank, portfolio, transaction
- `interfaces/`: agents, clients, repositories (abstract protocols)
- `health.py`: DataHealthReport, DataHealthStatus
- `identity/`: CHRONICLE, IDENTITY, SOUL (domain identity docs)

### Application Layer
- `services/analysis.py`: AnalysisService entry point
- `services/beancount.py`: Beancount ledger operations
- `services/pipeline.py`: PipelineService - orchestration, markdown response assembly
- `services/references.py`: ReferenceCollector for citation provenance tracking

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
| Table | Purpose | Key Fields |
|-------|---------|------------|
| `rag_documents` | Tool descriptions, success cases | collection, content, embedding |
| `rag_conversations` | Conversation memory | session_id, messages |
| `rag_knowledge` | CFO/financial knowledge | category, source, title, content, tags |

### Presentation Layer

#### Routers
- `accounts.py`, `agents.py`, `beancount.py`, `categories.py`
- `health.py`, `market.py`, `piggy_banks.py`, `quant.py`, `transactions.py`

#### Schemas
| File | Purpose |
|------|---------|
| `streaming.py` | `LogChunk`, `ProgressChunk`, `ResultChunk`, `ErrorChunk`, `DataReference` |
| `contracts.py` | `ResponseType` enum (routing/logging only) |
| `registry.py` | `@agent_event` decorator for OpenAPI exposure |
| `base.py`, `accounts.py`, `agents.py`, `beancount.py`, `piggy_banks.py`, `quant.py`, `transactions.py` | Domain DTOs |

#### Streaming (v3.2 Markdown-First + Formula Transparency + References)
| Schema | Purpose |
|--------|---------|
| `LogChunk` | Agent activity logs (Anti-Dopamine UX) |
| `ProgressChunk` | Long-running operation progress |
| `ResultChunk` | Final response with `markdown` + `source_urls` + `formulas` + `references` |
| `ErrorChunk` | Graceful error handling |
| `DataReference` | Citation provenance metadata (label/value/source matching) |

**ResultChunk (v3.2)**:
```python
class ResultChunk:
    markdown: str                        # CFO response with [[citations]]
    source_urls: list[str] | None        # Scout reference links
    formulas: dict[str, str] | None      # LaTeX formulas (name → latex)
    references: list[DataReference]      # Provenance metadata for citations
```

### Agents

| Agent | Role | Key Files |
|-------|------|-----------|
| **Scout** | Web research, market intel, price extraction | `agent.py`, `sources.py`, `llm.py`, `memory.py`, `cache.py` |
| **Strategist** | CFO synthesis, markdown generation | `agent.py`, `formatters.py`, `models.py` |
| **Guardian** | Compliance, risk rules, auditing | `agent.py`, `auditor.py`, `rules.py`, `rulesets/*.yaml` |
| **Quant** | Financial calculations, simulations | `agent.py`, `engines/`, `simulations.py`, `reports.py`, `analytics.py`, `loader.py` |

#### Strategist Data Flow
```
Orchestrator
  │
  ├─ quant_data (from Quant tools)
  ├─ scout_payload (from Scout tools)
  ├─ cfo_knowledge (from KnowledgeStore RAG)
  ├─ memory_context (from MemoryService)
  └─ user_query
      │
      ▼
StrategistMcpServer.call()
      │
      ▼
StrategistAgent.synthesize()
  │
  ├─ build_system_prompt(cfo_knowledge)     ← prompts/strategist/system.py
  │     ├─ STRATEGIST_IDENTITY
  │     ├─ CITATION_SYSTEM
  │     ├─ build_cfo_knowledge_section()
  │     └─ OUTPUT_FORMAT
  │
  └─ _build_user_prompt()                    ← agents/strategist/formatters.py
        ├─ format_memory_context()
        ├─ format_quant_data()
        └─ format_scout_data()
```

#### Strategist Output Model (v5.0)
```python
class StrategistOutput:
    markdown: str           # Full response with inline [[citations]]
    source_citations: list  # From Scout
    source_urls: list       # Reference links
    confidence: float       # 0-1
```

#### Strategist Prompt Architecture (v6.0)
```
system.py (Runtime Prompts):
├── STRATEGIST_IDENTITY     # CFO persona, tone, analytical frameworks
├── CITATION_SYSTEM         # STRICT: "ALL NUMBERS MUST USE CITATIONS"
│   ├── Absolute Rule: Every number needs [[label:value:source]]
│   ├── Dual Pattern: [[Runway:2.5 months:calc]] ([[Reduction:34%:calc]])
│   └── Anti-patterns: Naked numbers are FORBIDDEN
├── OUTPUT_FORMAT           # Response depth by query complexity
│   ├── Simple: 1-3 sentences
│   ├── Moderate: 2-4 paragraphs
│   └── Complex: CFO Decision Memo (Bull/Bear/Verdict)
└── build_system_prompt()   # Assembles components + RAG knowledge

synthesis.py (LangFuse Templates):
├── CFO_MEMO_FORMAT         # I. Context → II. Bull → III. Bear → IV. Verdict
├── TACTICAL_OPTIONS_REQUIREMENTS  # 2-4 actionable options
└── Citation Integration Rules     # MANDATORY section
```

### Quant Engines
- `engines/cashflow.py`: CashFlowEngine (runway, burn, Monte Carlo, **LaTeX formula generation**)
- `engines/risk_model.py`: drawdown, sensitivity, stress tests
- `engines/valuation.py`: debt score, prepay vs invest
- `engines/scoring.py`: anomaly detection, burn stats
- `engines/market_data.py`: FX, macro data
- `engines/models.py`: shared engine models + **Formula dataclass (name, latex)**

#### LaTeX Formula Transparency
```
Quant Engine generates formulas → Pipeline extracts → ResultChunk carries → Frontend renders

cashflow.py:
├── opportunity_cost_formula()  # LaTeX for compound growth
├── runway_impact_formula()     # LaTeX for runway calculation
└── _generate_formulas()        # Collects formulas per analysis

models.py:
└── Formula(name: str, latex: str)  # Dataclass for formula metadata
```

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

### MCP Servers (32 Tools)
| Server | Tools | Purpose |
|--------|-------|---------|
| `quant/` | 23 tools | Financial data and calculations |
| `scout/` | 5 tools | External research |
| `strategist/` | 4 tools | Output synthesis |

- `base.py`: ToolSpec, ToolResult, BaseMcpServer protocol

### Prompts
- `assembler.py`: prompt assembly
- `registry.py`: prompt registry (LangFuse fallbacks)
- `shared/persona/`: vestry_core, skeptic_auditor
- `shared/rules/`: citation, json_output, safety_rails
- `shared/skills/`: chain_of_thought
- `strategist/`:
  | File | Purpose |
  |------|---------|
  | `system.py` | Runtime prompts: `STRATEGIST_IDENTITY`, `CITATION_SYSTEM`, `OUTPUT_FORMAT`, `build_system_prompt()`, `build_cfo_knowledge_section()` |
  | `synthesis.py` | LangFuse templates: `CFO_MEMO_FORMAT`, examples (imports CITATION_SYSTEM from system.py) |
- `scout/`: planner, synthesizer
- `guardian/auditor.py`: auditor prompt

### Utils
- `citations.py`: citation parsing/formatting
- `tracing.py`: Langfuse tracing setup

---

## Frontend (frontend/src/)

Current layout is **components-first**; target architecture is FSD.

### Pages
| Page | Route | Purpose |
|------|-------|---------|
| `landing/` | / | Marketing landing page |
| `ChatPage/` | /chat | Main CFO chat interface |
| `quant/` | /quant | Quant dashboard |
| `TransactionsPage/` | /transactions | Transaction list |
| `SavingsPage/` | /savings | Piggy bank management |
| `ChangelogPage/` | /changelog | Release notes / changelog |

**CRITICAL**: Pages must NOT render `<GlobalNav />`. It is rendered ONCE at `App.tsx` level with shared `marketData`.

### ChatPage Components
| File | Purpose |
|------|---------|
| `ChatPage.tsx` | Main layout (triptych: sessions \| chat \| wealth) |
| `ChatInput.tsx` | Message input |
| `ChatSessionSidebar.tsx` | Session history |
| `ThinkingBlock.tsx` | Streaming thinking indicator (minimalist typography) |
| `TranscriptRow.tsx` | Message rendering (markdown + citations) |
| `WealthSidebar.tsx` | Financial summary with doughnut chart |
| `MarketIntelligenceStrip.tsx` | Market data (deprecated, moved to GlobalNav) |
| `SourcesStack.tsx` | Citation sources |
| `TypewriterText.tsx` | Animated text display |
| `LeftNavigation.tsx` | Left nav panel |
| `NavIcon.tsx` | Navigation icons |
| `utils.tsx` | formatRunway, FinancialValue, formatTextWithHighlights |
| `types.ts` | ChatMessage, streaming event types |

### Widget Components (components/widgets/)
| Component | Purpose |
|-----------|---------|
| `Markdown.tsx` | Markdown rendering with citation support + **FormulaAccordion** |
| `CitationText.tsx` | Inline citation parser (`[[label:value:source]]`) |
| `ReferenceList.tsx` | Reference list rendering (numbered provenance metadata) |

#### Markdown.tsx Features
```tsx
<Markdown formulas={resultChunk.formulas}>
  {content}
</Markdown>

// FormulaAccordion: Collapsible "Calculation Transparency" section
// - Uses KaTeX for LaTeX rendering
// - humanizeFormulaName(): opportunity_cost_10yr → Opportunity Cost (10yr)
// - Dependencies: remark-math, rehype-katex, katex
```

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
| Hook | Purpose |
|------|---------|
| `useApi.ts` | Streaming API client with SSE |
| `useConsole.ts` | Console logger |
| `useMarketData.ts` | Centralized market data fetching (used by App.tsx for GlobalNav) |

### Shared
- `api/`: client, fetcher, hooks, schemas (267 generated types), streaming, types
- `config.ts`: environment config
- `index.ts`: exports

### Root
| File | Purpose |
|------|---------|
| `main.tsx` | React DOM entry point |
| `App.tsx` | App shell with routes + GlobalNav (single render point) |
| `index.css` | Global styles |

#### App.tsx Architecture
```tsx
function AppContent() {
  const { marketData, marketLoading } = useMarketData()  // Centralized fetch

  return (
    <>
      <GlobalNav marketData={marketData} marketLoading={marketLoading} />
      <Routes>
        {/* Pages render content only, NO GlobalNav */}
        <Route path="/" element={<LandingPage />} />
        <Route path="/chat" element={<ChatPage />} />
        ...
      </Routes>
    </>
  )
}
```

---

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry |
| `vestry/orchestrator/agent.py` | Two-phase orchestration |
| `vestry/orchestrator/scheduler.py` | Parallel execution with dependencies |
| `vestry/agents/strategist/agent.py` | CFO synthesis (~250 lines, refactored) |
| `vestry/agents/strategist/formatters.py` | Data formatters: `format_quant_data()`, `format_scout_data()`, `format_memory_context()` |
| `vestry/agents/strategist/models.py` | StrategistOutput (v5.0 markdown-first) |
| `vestry/prompts/strategist/system.py` | Runtime system prompt builder |
| `vestry/mcp_servers/quant/tools.py` | 23 quant tool definitions |
| `vestry/infrastructure/rag/store.py` | RagStore (pgvector) |
| `vestry/infrastructure/rag/knowledge_store.py` | KnowledgeStore (rag_knowledge) |
| `vestry/infrastructure/rag/loaders/charlie_loader.py` | Charlie knowledge ingestion |
| `vestry/infrastructure/repositories/firefly_db.py` | Enhanced SQL queries |
| `vestry/application/services/pipeline.py` | PipelineService (markdown assembly) |
| `vestry/application/services/references.py` | ReferenceCollector (citation provenance) |
| `vestry/presentation/schemas/streaming.py` | ResultChunk (markdown + source_urls + formulas + references) |
| `frontend/src/main.tsx` | React entry |
| `frontend/src/pages/ChatPage/ChatPage.tsx` | Main chat UI |
| `frontend/src/pages/ChatPage/TranscriptRow.tsx` | Message rendering |
| `frontend/src/components/widgets/CitationText.tsx` | Citation parser |
| `frontend/src/components/widgets/ReferenceList.tsx` | Reference list renderer |
| `frontend/src/components/ui/GlobalNav.tsx` | Global navigation |
| `justfile` | Task automation |
| `pyproject.toml` | Python dependencies |
| `frontend/package.json` | Node dependencies |
| `config/.env.local` | Environment variables |
| `scripts/sql/001_create_rag_tables.sql` | RAG table schema |
| `scripts/sql/002_create_knowledge_table.sql` | Knowledge table schema |

---

## Architecture Notes

### Data Flow (v5.0 Markdown-First)
```
User Query → Orchestrator
  ├─ Phase 1: RAG(data_tools) → LLM Planner → Scheduler → Quant/Scout
  ├─ Phase 2: RAG(output_tools) → LLM Planner → Strategist
  └─ Pipeline → ResultChunk(markdown, source_urls) → UI
```

### RAG Architecture
```
┌─────────────────────────────────────────────────────────────────┐
│                     RAG Usage                                    │
├─────────────────────────────────────────────────────────────────┤
│ 1. Tool RAG       │ rag_documents (agent_tools)                 │
│                   │ → retrieve_data_tools() / output_tools()    │
├───────────────────┼─────────────────────────────────────────────┤
│ 2. Memory RAG     │ rag_conversations                           │
│                   │ → memory.retrieve_context()                 │
├───────────────────┼─────────────────────────────────────────────┤
│ 3. Success Cases  │ rag_documents (success_cases)               │
│                   │ → stored for learning (confidence ≥0.8)     │
├───────────────────┼─────────────────────────────────────────────┤
│ 4. CFO Knowledge  │ rag_knowledge                               │
│                   │ → KnowledgeStore.search()                   │
└───────────────────┴─────────────────────────────────────────────┘
```

### Response Architecture (v5.0)
```
ResultChunk:
  markdown: str        # Full CFO response with [[citations]]
  source_urls: list    # Reference links from Scout
  formulas: dict       # Quant formula transparency
  references: list     # DataReference provenance metadata

Frontend:
  TranscriptRow → Markdown → CitationText → ReferenceList
```

### Key Patterns
- **Two-Phase RAG**: Phase 1 retrieves data tools, Phase 2 retrieves output tools with data context
- **Dependency Injection**: `inject_from` in ToolCallSpec allows chaining tool outputs
- **MCP Protocol**: Tools exposed via standardized ToolSpec/ToolResult
- **Markdown-First**: Strategist outputs markdown with inline `[[citations]]`
- **Citation System**: `[[label:value:source]]` for data provenance; ALL NUMBERS MUST BE CITED
- **Reference Collector**: Backend injects `DataReference[]` for citation matching
- **Formula Transparency**: Quant generates LaTeX → ResultChunk carries → Frontend KaTeX renders
- **Single GlobalNav**: Rendered ONCE in App.tsx; pages must NOT import/render GlobalNav
- **Minimalist Typography**: No uppercase, no tracking-wider, grayscale primary (emerald/red for trends only)

---

## File Counts

| Layer | Files |
|-------|-------|
| Backend (vestry/) | 132 Python files |
| Frontend (frontend/src/) | ~199 TS/TSX files |
| Generated API types | 267+ model files |
| Widget Components | 3 TSX files (Markdown + CitationText + ReferenceList) |
| MCP Tools | 32 total (23 quant, 5 scout, 4 strategist) |
| Pages | 6 (Landing, Chat, Quant, Transactions, Savings, Changelog) |

---

## Recent Changes

- **2026-02-05**: Citation Reference System (Backend Injection)
  - `streaming.py`: Added `DataReference` + `references` on `ResultChunk`
  - `application/services/references.py`: New `ReferenceCollector`
  - `agents/quant/agent.py`: Quant reference tracking for net worth, liquid assets, runway, simulations
- **2026-02-05**: LaTeX Formula Transparency (Full-Stack)
  - `cashflow.py`: Added LaTeX formula generation for opportunity cost, runway impact
  - `models.py`: Added `Formula` dataclass with name/latex fields
  - `pipeline.py`: Extract formulas from Quant results into ResultChunk
  - `streaming.py`: Added `formulas: dict[str, str] | None` to ResultChunk
  - `Markdown.tsx`: Added FormulaAccordion with collapsible "Calculation Transparency" section
  - Dependencies: remark-math, rehype-katex, katex for KaTeX rendering
  - Formulas bypass LLM entirely and render directly in frontend
- **2026-02-05**: Strategist Prompt v6.0 - Citation Enforcement
  - `system.py`: Complete rewrite with "ALL NUMBERS MUST USE CITATIONS" absolute rule
  - Dual citation pattern: `[[Runway:2.5 months:calc]] ([[Reduction:34%:calc]])`
  - Response depth calibration by query complexity
  - `synthesis.py`: Enhanced CFO Memo format, Tactical Options Requirements
  - `orchestrator/prompts/system.py`: Escaped JSON examples (LangChain fix)
- **2026-02-05**: Typography Compliance Fixes
  - Removed `uppercase tracking-wider` from 6 components
  - PiggyBankCard, PiggyBankDetailModal, ChatSessionSidebar, AnomaliesList, FormulaAccordion
  - All labels now use `tracking-tight` per minimalist-typography rules
- **2026-02-03**: GlobalNav centralization
  - Moved GlobalNav from page-level to App.tsx (single render point)
  - Created `useMarketData` hook for shared market data fetching
  - Removed duplicate GlobalNav from ChatPage, ChangelogPage, SavingsPage
  - Pages now render content only; GlobalNav is App-level concern
- **2026-02-03**: Quant transparency + shock configuration
  - Added shock profile parameters (mild/standard/severe) for `quant_deep_scan`
  - Emitted `indicator_values` for spending simulation, expenses, income, and cashflow logs
  - Fixed `get_income_by_period` date filter unpacking
- **2026-02-02 (evening)**: Strategist Agent Refactoring
  - Created `vestry/prompts/strategist/system.py`: Centralized runtime prompt components
    - `STRATEGIST_IDENTITY`, `CITATION_SYSTEM`, `OUTPUT_FORMAT`
    - `build_system_prompt()`, `build_cfo_knowledge_section()`
  - Created `vestry/agents/strategist/formatters.py`: Data formatting helpers
    - `format_quant_data()`, `format_scout_data()`, `format_memory_context()`
    - Number precision formatting (runway `:.1f`, debt score 0-1 → 0-100 conversion)
  - Refactored `agent.py`: ~650 → ~250 lines
    - System prompt imported externally via `build_system_prompt()`
    - User prompt uses formatters for explicit data injection
    - `_fallback_synthesize` simplified to ~35 lines
  - `synthesis.py` now imports `CITATION_SYSTEM` from `system.py` (single source of truth)
- **2026-02-02 (afternoon)**: Frontend Citation System Fix
  - Fixed duplicate citation rendering in `CitationText.tsx`
  - Improved bare citation regex with negative lookbehind `(?<!\[)`
  - Consistent list font styling in `Markdown.tsx`
- **2026-02-02**: Architecture v5.0 - SDUI → Markdown-first
  - Removed SDUI widget system (presenters, builders, widget schemas)
  - `StrategistOutput` simplified to single `markdown` field
  - `ResultChunk` now carries `markdown` + `source_urls` only
  - Frontend widgets reduced to `Markdown.tsx` + `CitationText.tsx`
- **2026-02-02**: Added Charlie CFO RAG infrastructure
  - `KnowledgeStore` for `rag_knowledge` table
  - `charlie_loader.py` for skill document ingestion
  - SQL schema: `002_create_knowledge_table.sql`
- **2026-02-02**: GlobalNav UI refinement (height 100px, smaller logo)
- **2026-02-02**: Fixed category-filtered expense queries
  - `get_expense_category_names()` in `firefly_db.py`
  - LLM Planner receives actual account names (74 categories)
