# Vestry Project Structure

*Last scanned: 2026-02-09T22:00Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: Transaction, Portfolio, Asset (AssetClass enum), CashFlowItem, PiggyBank
- `interfaces/`: IScoutAgent, IQuantAgent, IGuardianAgent, IStrategistAgent, IOrchestrator, IPipelineService, ITransactionRepository, IBeancountRepository, ILLMClient, IMarketDataClient
- `health.py`: DataHealthStatus enum, DataHealthReport for graceful degradation

### Application Layer
- `services/analysis.py`: AnalysisService — financial metrics and SDUI pipeline
- `services/beancount.py`: BeancountService — ledger hydration and BQL queries
- `services/pipeline.py`: PipelineService — multi-agent orchestration (Orchestrator → Scout/Quant → Strategist), streaming, memory storage
- `services/references.py`: ReferenceCollector — citation provenance tracking (DataReference assembly for Guardian verification)

### Infrastructure Layer
- `repositories/beancount.py`: BeancountRepository — ledger file operations
- `repositories/firefly.py`: FireflyTransactionRepository — Firefly III REST API
- `repositories/firefly_db.py`: FireflySQLRepository — direct MariaDB access
- `repositories/piggy_bank.py`: FireflyPiggyBankRepository — piggy bank operations
- `clients/llm.py`: AsyncLLMClient — OpenAI/Anthropic with streaming + structured output
- `clients/langchain_llm.py`: LangChain LLM wrapper
- `clients/market.py`: MarketDataClient — Yahoo Finance / Alpha Vantage
- `clients/xai_agent.py`: XAIAgentClient — x.ai Agent Tools web search
- `rag/store.py`: RagStore — ChromaDB vector storage and retrieval
- `rag/memory.py`: MemoryService — session memory and context management
- `rag/embeddings.py`: VoyageEmbeddingFunction — semantic embeddings
- `rag/collections.py`: RagCollections — collection lifecycle management
- `rag/knowledge_store.py`: Knowledge store for CFO principles
- `rag/models.py`: Interaction, MemoryContext, KnowledgeEntry models
- `rag/loaders/`: case_loader, charlie_loader, tool_loader

### Presentation Layer
- `app.py`: FastAPI factory (create_app) with middleware, CORS, exception handlers
- `routers/agents.py`: POST /agents/analyze, /agents/analyze/stream, /agents/verify, GET /agents/sessions
- `routers/quant.py`: GET /quant/metrics, POST /quant/simulate/*
- `routers/beancount.py`: POST /beancount/query, GET /beancount/accounts
- `routers/market.py`: GET /market/quote/{symbol}, /market/history/{symbol}
- `routers/transactions.py`: CRUD /transactions
- `routers/accounts.py`: Account management
- `routers/categories.py`: Category management
- `routers/piggy_banks.py`: Piggy bank CRUD
- `routers/health.py`: GET /health, GET /ready
- `schemas/streaming.py`: LogChunk, ProgressChunk, ResultChunk, TextStreamChunk, ErrorChunk, DataReference
- `schemas/agents.py`: ChatStreamRequest, VerifyRequest, VerifyResponse, VerifiedClaimSchema, ChatStreamResponseV3, IntentInfo
- `schemas/contracts.py`: ResponseType enum
- `schemas/quant.py`: QuantMetrics, BurnRate, NetWorth, MonteCarloResult
- `schemas/piggy_banks.py`: Piggy bank request/response models
- `schemas/transactions.py`: Transaction CRUD schemas
- `schemas/accounts.py`: Account management schemas
- `schemas/beancount.py`: BQL query request/response schemas
- `schemas/base.py`: STRICT_CONFIG for all Pydantic models
- `schemas/registry.py`: @agent_event decorator, inject_schemas_to_openapi
- `dependencies/providers.py`: DI factory functions (composition root)
- `dependencies/auth.py`: verify_bearer_token

### Agents

#### Scout (`agents/scout/`)
- `agent.py`: ScoutAgent — external intelligence (web search, market data, social)
- `sources.py`: XAISearchClient, DuckDuckGoSearchClient, AsyncMarketDataClient
- `llm.py`: IntelligenceSynthesizer — combines search results
- `cache.py`: TTL-based cache for redundant search prevention
- `memory.py`: Session memory for context-aware queries
- `models.py`: ScoutTask, SearchResult, IntelligencePayload, Signal

#### Quant (`agents/quant/`)
- `agent.py`: QuantAgent — ledger analysis and financial metrics
- `analytics.py`: Core calculations (net worth, burn rate, cash flow, anomalies, rebalancing)
- `simulations.py`: Monte Carlo, scenario analysis, runway/shock simulations
- `reports.py`: Report builder (raw data → structured reports)
- `loader.py`: Beancount ledger hydration and BQL query execution
- `models.py`: QuantReport, QuantMetrics, SpendingSimulationReport, RiskAssessment
- `engines/cashflow.py`: Actuarial-grade cash flow modeling (Cashflower)
- `engines/market_data.py`: Market data bridge (FX rates, macro indicators)
- `engines/risk_model.py`: Portfolio risk analysis (CVaR, drawdown, correlation via Riskfolio-Lib)
- `engines/scoring.py`: Mathematical scoring functions (scipy geometric mean, sigmoid, anomaly detection)
- `engines/valuation.py`: Debt analysis and financial calcs (numpy-financial, mortgage)
- `engines/models.py`: Engine-specific data models (DebtProfile, PortfolioRiskMetrics, etc.)

#### Guardian (`agents/guardian/`) — *3-Phase Verification Pipeline*
- `agent.py`: GuardianAgent — quality assurance, LLM-first extraction, deterministic confirm, secondary verification
  - Phase 1: LLM extracts financial claims with type classification (data/derived/recommendation)
  - Phase 2: Deterministic matcher confirms claims against ground truth registry
  - Phase 3: Secondary verification — LLM generates formulas for unconfirmed derived claims → safe_eval computes → confirms against Quant balance
  - DI: Receives optional QuantMcpServer for Phase 3 balance lookups
- `auditor.py`: Auditor — adversarial validation of AI-generated responses
- `calc.py`: Safe arithmetic formula evaluator (AST-based, +−×÷ only, no arbitrary code)
- `ground_truth.py`: Ground truth registry builder (QuantReport + IntelligencePayload → flat GroundTruthEntry list)
- `normalizer.py`: Number normalizer — extracts and normalizes numbers from bilingual (EN/ZH) financial text
- `verification.py`: Verification models — ExtractedNumber, GroundTruthEntry, VerifiedClaim, VerificationMap
- `rules.py`: Rule engine (wash sale, capital gains, concentration risk, liquidity buffer, SEC disclosure)
- `models.py`: Issue, IssueSeverity, ValidationResult
- `rulesets/`: Extensible rule configuration

#### Strategist (`agents/strategist/`) — *v8.0 Citation-Free*
- `agent.py`: StrategistAgent — Virtual CFO synthesis (citation-free since v8.0)
- `formatters.py`: Data formatters for user prompt (Quant/Scout → prompt sections)
- `models.py`: Citation (legacy, for Scout URLs), StrategistOutput

### Orchestrator (`orchestrator/`)
- `agent.py`: Orchestrator — intent classification, RAG tool selection, MCP tool routing
- `models.py`: OrchestrationResult, QuantDirectives, ScoutDirectives, ToolCallRecord, ToolCallSpec
- `rag_retriever.py`: RagToolRetriever — RAG-based tool discovery
- `tools.py`: McpToolRouter — MCP-style tool routing
- `scheduler.py`: ToolScheduler — dependency-aware parallel tool execution
- `graphs/state.py`: State management for orchestration
- `prompts/system.py`: Orchestrator system prompt

### MCP Servers (`mcp_servers/`)
- `base.py`: BaseMcpServer protocol, ToolSpec, ToolCall, ToolResult
- `quant/server.py`: QuantMcpServer — financial tools (deep_scan, get_balance, get_expenses, get_income, get_cashflow, simulate_spending, analyze_drawdown, cashflow_*, risk_*, valuation_*, market_*, scoring_*)
- `quant/tools.py`: Quant tool definitions and schemas
- `quant/schemas.py`: Pydantic schemas for Quant MCP tool inputs
- `scout/server.py`: ScoutMcpServer — intelligence tools (full_intelligence, web_search, x_search)
- `scout/tools.py`: Scout tool definitions
- `strategist/server.py`: StrategistMcpServer — synthesis tools
- `strategist/tools.py`: Strategist tool definitions

### Prompts (`prompts/`)
- `assembler.py`: PromptAssembler — atomic prompt composition with LangFuse integration
- `registry.py`: Prompt registry mapping LangFuse names to fallback content
- `shared/persona/`: vestry_core (CFO persona), skeptic_auditor (Guardian voice)
- `shared/rules/`: json_output, citation, safety_rails
- `shared/skills/`: chain_of_thought reasoning template
- `scout/`: planner, synthesizer prompts
- `guardian/auditor.py`: GUARDIAN_AUDITOR semantic audit prompt
- `strategist/system.py`: build_system_prompt, STRATEGIST_IDENTITY, OUTPUT_FORMAT (v8.0 citation-free)
- `strategist/synthesis.py`: LangFuse templates (CFO_MEMO_FORMAT, STRATEGIST_OUTPUT_SCHEMA, TACTICAL_OPTIONS_REQUIREMENTS)

### Root-Level
- `config.py`: Centralized Settings (pydantic-settings, env vars)
- `logging.py`: Structured logging (structlog + JSON/pretty + OpenTelemetry)
- `utils/citations.py`: x.ai Agent Tools inline citation parser
- `utils/tracing.py`: OpenTelemetry async span helpers

---

## Frontend (frontend/src/)

### App (`app/`)
- `index.tsx`: React Router setup, QueryClient provider, route definitions
- `providers/index.ts`: Provider exports

### Pages (`pages/`)

#### ChatPage/ — Main chat interface (15 files)
- `ChatPage.tsx`: Streaming chat with thinking chain, session management, batched throttle
- `ChatInput.tsx`: Message input with submission
- `ChatSessionSidebar.tsx`: Session list sidebar
- `ThinkingBlock.tsx`: Collapsible thinking chain (OpenAI-style "Thought for Xs")
- `TranscriptRow.tsx`: Message row (user / strategist / loading states + source stack)
- `WealthSidebar.tsx`: Wealth summary sidebar
- `MarketIntelligenceStrip.tsx`: Market data strip
- `SourcesStack.tsx`: Source citations display
- `TypewriterText.tsx`: Typewriter effect
- `LeftNavigation.tsx`: Left navigation menu
- `NavIcon.tsx`: Navigation icon component
- `types.ts`: ChatMessage, SourceItem types
- `utils.tsx`: Utility functions
- `constants.ts`: Page constants
- `index.tsx`: Barrel export

#### Other Pages
- `ChangelogPage/`: Changelog display (index.tsx, data.ts)
- `landing/`: Landing page with hero, capabilities, architecture sections
- `quant/`: Quantitative dashboard with charts and metrics
- `SavingsPage/`: Piggy bank / savings goal management
- `TransactionsPage/`: Transaction journal with split view

### Components (`components/`)

#### widgets/
- `CitationText.tsx`: Citation parser — Vestry 3-part `[[label:value:source]]`, x.ai `[[N]](url)`, bare `[N]` (Guardian Phase 2 verification annotations)
- `Markdown.tsx`: Markdown renderer with citation + formula support
- `ReferenceList.tsx`: Reference list display

#### contracts/
- `ContractRenderer.tsx`: Structured agent output renderer
- `DeepContextCard.tsx`, `SimulationMatrixCard.tsx`, `TacticalActionCard.tsx`: Analysis cards

#### dashboard/
- `MetricCard.tsx`, `NetWorthCard.tsx`, `CashFlowChart.tsx`, `MonteCarloChart.tsx`
- `AnomaliesList.tsx`, `BreakdownPanel.tsx`, `InsightsPanel.tsx`
- `NetWorthTrendChart.tsx`, `StressTestChart.tsx`, `RebalancingWidget.tsx`

#### landing/
- `HeroSection.tsx`, `CapabilitiesSection.tsx`, `ArchitectureSection.tsx`
- `AgentChatDemo.tsx`, `ManifestoSection.tsx`, `PricingSection.tsx`, `RoadmapSection.tsx`
- `Navbar.tsx`, `Footer.tsx`, `FeatureCard.tsx`, `SectionHeader.tsx`, `motion.tsx`

#### layout/
- `Header.tsx`, `Console.tsx`, `ConfigPanel.tsx`, `OperationsBar.tsx`, `OperationsPanel.tsx`

#### ui/
- `Button.tsx`, `Card.tsx`, `Input.tsx`, `Select.tsx`, `DatePicker.tsx`
- `Icons.tsx`, `GlobalNav.tsx`, `GradualBlur.tsx`, `GlassSurface.jsx`, `Dither.tsx`

#### common/
- `Badge.tsx`, `Icon.tsx`

#### savings/
- `PiggyBankCard.tsx`, `CreatePiggyBankForm.tsx`, `PiggyBankDetailModal.tsx`, `api.ts`, `types.ts`

#### transactions/
- `TransactionCard.tsx`, `TransactionList.tsx`, `QuickAddForm.tsx`, `PeriodSelector.tsx`, `TransactionTypeSelector.tsx`, `api.ts`, `types.ts`

### Shared (`shared/`)
- `api/streaming.ts`: NDJSON streaming parser with Zod validation (LogChunk, ResultChunk, TextStreamChunk schemas)
- `api/fetcher.ts`: Custom fetch with auth + optional Zod validation
- `api/schema.ts`: Schema definitions
- `api/index.ts`: Barrel export
- `api/generated/model/`: ~282 TypeScript types from OpenAPI (Orval)
- `api/generated/endpoints/`: React Query hooks for REST endpoints (9 endpoint modules)
- `api/generated/zod/`: Zod schemas for REST validation
- `config.ts`: API base URL, app name, version

### Hooks (`hooks/`)
- `useApi.ts`: API configuration, health check, deep scan
- `useConsole.ts`: Console logging
- `useMarketData.ts`: Market data with auto-refresh

### Lib (`lib/`)
- `utils.ts`: cn (className merge), formatCurrency, parseBeancountAmount, delay

---

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry, middleware, CORS |
| `vestry/config.py` | Centralized env-based settings |
| `vestry/application/services/pipeline.py` | Multi-agent streaming pipeline |
| `vestry/orchestrator/agent.py` | Intent → tool selection → execution |
| `vestry/agents/strategist/agent.py` | Virtual CFO synthesis (v8.0 citation-free) |
| `vestry/agents/guardian/agent.py` | 3-phase verification pipeline (LLM → deterministic → secondary) |
| `vestry/agents/guardian/calc.py` | Safe arithmetic formula evaluator |
| `vestry/agents/guardian/verification.py` | Verification data models |
| `vestry/agents/guardian/ground_truth.py` | Ground truth registry builder |
| `vestry/mcp_servers/quant/server.py` | QuantMcpServer — 15+ financial tools |
| `vestry/presentation/dependencies/providers.py` | DI composition root |
| `vestry/prompts/strategist/system.py` | Strategist system prompt (v8.0) |
| `frontend/src/app/index.tsx` | React entry + routing |
| `frontend/src/pages/ChatPage/ChatPage.tsx` | Main chat UI with streaming |
| `frontend/src/shared/api/streaming.ts` | NDJSON stream parser + Zod |
| `frontend/src/components/widgets/CitationText.tsx` | Citation rendering engine |
| `pyproject.toml` | Python project config |
| `frontend/package.json` | Frontend dependencies |
| `justfile` | Task runner (dev, build, test) |
| `config/.env.local` | Environment variables |

---

## Architecture Notes

### Guardian 3-Phase Verification Pipeline

```
Strategist markdown
       ↓
Phase 1: LLM extracts claims with type (data/derived/recommendation)
       ↓
Phase 2: Deterministic confirm against ground truth registry
       ↓ (unconfirmed derived claims)
Phase 3: LLM generates formulas → safe_eval computes → verify against Quant balance
       ↓
VerificationMap → Frontend annotation engine (CitationText)
```

- Guardian receives QuantMcpServer via DI (providers.py)
- Phase 3 calls `quant_get_balance` for fresh financial snapshot
- `calc.py` safe evaluator: AST-restricted, arithmetic only
- Graceful fallback: Phase 3 skipped if Quant unavailable

### DI Flow (providers.py)

```
get_guardian_agent()  →  GuardianAgent(quant_server=QuantMcpServer())
get_pipeline_service() → PipelineService(orchestrator, guardian, strategist, memory, rag)
get_analysis_service() → AnalysisService(pipeline)
```

---

## Recent Changes (2026-02-09)

### Guardian Phase 2+3: Full Verification Pipeline
- **Implemented** 3-phase verification: LLM extraction → deterministic confirm → secondary formula verification
- **Added** `calc.py` — safe arithmetic evaluator (AST-based, no arbitrary code execution)
- **Added** `ground_truth.py` — builds flat GroundTruthEntry registry from Quant/Scout data
- **Added** `normalizer.py` — bilingual number extraction (HKD/USD/万/% patterns)
- **Added** `verification.py` — VerifiedClaim, VerificationMap, GroundTruthEntry models
- **Added** type classification in LLM prompt: data/derived/recommendation
- **Added** DI injection of QuantMcpServer into GuardianAgent for Phase 3 balance lookups
- **Added** `_secondary_verify()` method: formula generation + safe_eval + tolerance matching
- **Updated** `_confirm_candidates()` returns (confirmed, unconfirmed) tuple for Phase 3 input
- **Updated** `VerificationMap.layer_used` from Literal to str for dynamic layer composition

### v8.0: Citation-Free Strategist
- **Removed** entire `CITATION_SYSTEM` from Strategist prompts (~1000-1200 tokens saved per request)
- **Architecture**: Strategist generates plain text → Guardian verifies numbers post-hoc
