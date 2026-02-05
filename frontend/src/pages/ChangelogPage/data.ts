export type ChangeType = 'Highlights' | 'Added' | 'Changed' | 'Fixed' | 'Security';

export interface ChangeItem {
  title: string;
  description: string;
}

export interface ChangeGroup {
  type: ChangeType;
  items: ChangeItem[];
}

export interface ChangelogEntry {
  version: string;
  date: string;
  tags: string[];
  title: string;
  description: string;
  groups: ChangeGroup[];
  link?: {
    text: string;
    url: string;
  };
}

export const CHANGELOG_DATA: ChangelogEntry[] = [
  {
    "version": "87ccf92",
    "date": "Dec 02, 2025",
    "tags": [
      "Core"
    ],
    "title": "Add new features and enhancements to Vestry",
    "description": "Add new features and enhancements to Vestry",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Expanded requirements.txt with...",
            "description": "Expanded `requirements.txt` with additional dependencies: redis, yfinance, openbb, httpx, tenacity, duckduckgo-search, pydantic, and chromadb."
          },
          {
            "title": "Modified .env.local for...",
            "description": "Modified `.env.local` for local development, including new API keys and updated Firefly API URL."
          },
          {
            "title": "Enhanced implementation plan documentation for...",
            "description": "Enhanced the implementation plan documentation for clarity on configuration changes."
          },
          {
            "title": "Introduced a new ChatDemoPage in",
            "description": "Introduced a new ChatDemoPage in the frontend and updated routing in App.tsx."
          },
          {
            "title": "Improved Icon",
            "description": "Improved Icon component with additional icons and updated HeroSection for better user experience."
          },
          {
            "title": "Refactored pipeline",
            "description": "Refactored pipeline logic in `pipeline.py` to support asynchronous operations and added new simulation features in `quant/agent.py`."
          },
          {
            "title": "Implemented new chat analysis",
            "description": "Implemented new chat analysis endpoint in the backend for spending scenario analysis."
          },
          {
            "title": "Added models for chat analysis requests in ...",
            "description": "Added models for chat analysis requests in `models.py` to support new functionality."
          },
          {
            "title": "Removed deprecated ScoutAgent implementation to",
            "description": "Removed deprecated ScoutAgent implementation to streamline the codebase."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated docker-compose.yml to...",
            "description": "Updated `docker-compose.yml` to mount the vestry directory."
          }
        ]
      }
    ]
  },
  {
    "version": "afc8059",
    "date": "Dec 03, 2025",
    "tags": [
      "Core"
    ],
    "title": "Enhance Vestry with new features and refactor existing code",
    "description": "Enhance Vestry with new features and refactor existing code",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added @tanstack/react-query and...",
            "description": "Added `@tanstack/react-query` and `zod` dependencies to the frontend."
          },
          {
            "title": "Refactored API calls in `useApi.ts` and `ChatDem...",
            "description": "Refactored API calls in `useApi.ts` and `ChatDemo.tsx` to use new endpoints."
          },
          {
            "title": "Modified QuantPage to...",
            "description": "Modified `QuantPage` to handle new API response structure."
          },
          {
            "title": "Introduced path aliases in tsconfig.app.json",
            "description": "Introduced path aliases in `tsconfig.app.json` for cleaner imports."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated linting and formatting scripts",
            "description": "Updated linting and formatting scripts to use `biome`."
          },
          {
            "title": "Updated Vite",
            "description": "Updated Vite configuration to support aliasing for source paths."
          },
          {
            "title": "Removed deprecated firefly_client.py and beanco...",
            "description": "Removed deprecated `firefly_client.py` and `beancount_adapter.py` files, transitioning to a repository pattern for data access."
          },
          {
            "title": "Enhanced error handling and logging in various",
            "description": "Enhanced error handling and logging in various components."
          },
          {
            "title": "Cleaned up unused code and improved overall project...",
            "description": "Cleaned up unused code and improved overall project structure."
          }
        ]
      }
    ]
  },
  {
    "version": "d3c46eb",
    "date": "Dec 04, 2025",
    "tags": [
      "Core"
    ],
    "title": "Refactor Vestry architecture and enhance functionality",
    "description": "Refactor Vestry architecture and enhance functionality",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added Google Gemini API keys to `.env.local...",
            "description": "Added Google Gemini API keys to `.env.local` for enhanced functionality."
          },
          {
            "title": "Introduced streaming responses in chat analysis",
            "description": "Introduced streaming responses in chat analysis endpoint for real-time updates."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated docker-compose.yml and...",
            "description": "Updated `docker-compose.yml` and `Dockerfile.brain` to use `vestry.presentation.app` for the FastAPI service."
          },
          {
            "title": "Removed deprecated scout_quant.py and convert_j...",
            "description": "Removed deprecated `scout_quant.py` and `convert_jan_oct.py` scripts to streamline the codebase."
          },
          {
            "title": "Enhanced start.sh with...",
            "description": "Enhanced `start.sh` with Docker status checks and improved frontend startup logic."
          },
          {
            "title": "Updated HTML structure in test.html",
            "description": "Updated HTML structure in `test.html` for better design consistency."
          },
          {
            "title": "Refactored chat analysis",
            "description": "Refactored chat analysis service to utilize an orchestrator-driven pipeline for improved performance and error handling."
          },
          {
            "title": "Improved logging",
            "description": "Improved logging configuration in `app.py` to suppress verbose third-party logs."
          },
          {
            "title": "Updated Quant agent and pipeline",
            "description": "Updated Quant agent and pipeline logic for better performance and error handling."
          }
        ]
      }
    ]
  },
  {
    "version": "5645a63",
    "date": "Dec 05, 2025",
    "tags": [
      "Logging"
    ],
    "title": "Enhance Vestry architecture with Dependency Injection and logging improvements",
    "description": "Enhance Vestry architecture with Dependency Injection and logging improvements",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added structured logging guidelines to",
            "description": "Added structured logging guidelines to the documentation for better observability."
          },
          {
            "title": "Deprecated legacy pipeline functions in favor of...",
            "description": "Deprecated legacy pipeline functions in favor of the new architecture, ensuring backward compatibility while encouraging new implementations."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated requirements.txt to...",
            "description": "Updated `requirements.txt` to include `pydantic-settings` and `structlog` for enhanced configuration and logging capabilities."
          },
          {
            "title": "Refactored pipeline",
            "description": "Refactored the pipeline architecture to utilize `PipelineService` with Dependency Injection, improving modularity and testability."
          },
          {
            "title": "Updated AnalysisService to...",
            "description": "Updated `AnalysisService` to inject `PipelineService`, facilitating cleaner service orchestration."
          },
          {
            "title": "Improved FastAPI application logging",
            "description": "Improved FastAPI application logging middleware for better request tracking and context management."
          }
        ]
      }
    ]
  },
  {
    "version": "5709dc6",
    "date": "Dec 05, 2025",
    "tags": [
      "Documentation"
    ],
    "title": "Update project configuration and dependencies; remove obsolete documentation",
    "description": "Update project configuration and dependencies; remove obsolete documentation",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added networkx and...",
            "description": "Added `networkx` and `pyvis` to `requirements.txt` for enhanced functionality."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated pyproject.toml to...",
            "description": "Updated `pyproject.toml` to include `vestry` as a known first-party package and adjusted section order for clarity."
          },
          {
            "title": "Removed outdated documentation files related",
            "description": "Removed outdated documentation files related to Firefly and Scout, streamlining the project structure."
          },
          {
            "title": "Updated binary files including .DS_Store",
            "description": "Updated binary files including `.DS_Store` and SQLite database to reflect recent changes."
          }
        ]
      }
    ]
  },
  {
    "version": "50b5444",
    "date": "Dec 07, 2025",
    "tags": [
      "Orchestrator",
      "SQL"
    ],
    "title": "Add SQL direct connection & default Orchestrator search",
    "description": "Add SQL direct connection & default Orchestrator search",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add FireflySQLRepository for direct MariaDB access...",
            "description": "Add FireflySQLRepository for direct MariaDB access (aiomysql)"
          },
          {
            "title": "Implement SQL fast path in QuantAgent...",
            "description": "Implement SQL fast path in QuantAgent (perform_deep_scan, simulate_spending_plan)"
          },
          {
            "title": "Add fallback to API/BQL when SQL connection fails",
            "description": "Add fallback to API/BQL when SQL connection fails"
          },
          {
            "title": "Add generic stream_chat endpoint with RAG support",
            "description": "Add generic stream_chat endpoint with RAG support"
          },
          {
            "title": "Add memorization of chat interactions",
            "description": "Add memorization of chat interactions"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Expose MariaDB port 3306 in docker-compose",
            "description": "Expose MariaDB port 3306 in docker-compose.yml"
          },
          {
            "title": "Default should_search=true for all queries",
            "description": "Default should_search=true for all queries"
          },
          {
            "title": "Only disable search for pure historical ledger queries",
            "description": "Only disable search for pure historical ledger queries"
          },
          {
            "title": "Improved prompt guidance for search_topic",
            "description": "Improved prompt guidance for search_topic generation"
          },
          {
            "title": "Integrate ChromaDB memory retrieval in chat planning",
            "description": "Integrate ChromaDB memory retrieval in chat planning"
          },
          {
            "title": "Smart target_tickers selection based on query context",
            "description": "Smart target_tickers selection based on query context"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix IndentationError in chat",
            "description": "Fix IndentationError in chat.py and agent.py"
          },
          {
            "title": "Fix ShockCase validation (all required fields)",
            "description": "Fix ShockCase validation (all required fields)"
          },
          {
            "title": "Fix ScoutMemory",
            "description": "Fix ScoutMemory.add() parameter (text= not content=)"
          },
          {
            "title": "TODO",
            "description": "TODO: Fix MariaDB external connection permissions (firefly@172.19.0.1 denied)"
          }
        ]
      }
    ]
  },
  {
    "version": "d232905",
    "date": "Dec 08, 2025",
    "tags": [
      "Prompts"
    ],
    "title": "实现原子化 Prompt 设计系统 + 基础设施优化",
    "description": "实现原子化 Prompt 设计系统 + 基础设施优化",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "justfile",
            "description": "justfile: 新增开发命令"
          },
          {
            "title": "pyproject",
            "description": "pyproject.toml: 添加 setuptools package discovery"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "vestry/prompts/ 模块：原子化 Prompt 管理",
            "description": "vestry/prompts/ 模块：原子化 Prompt 管理"
          },
          {
            "title": "shared/persona/",
            "description": "shared/persona/: CFO 和 Skeptic Auditor 人设"
          },
          {
            "title": "shared/skills/",
            "description": "shared/skills/: 思维链模板"
          },
          {
            "title": "assembler",
            "description": "assembler.py: PromptAssembler 运行时组装器"
          },
          {
            "title": "registry",
            "description": "registry.py: Prompt 名称 -> Fallback 映射"
          },
          {
            "title": "tests/test_prompt_assembler",
            "description": "tests/test_prompt_assembler.py: 23 个单元测试"
          },
          {
            "title": "scripts/setup_langfuse_prompts",
            "description": "scripts/setup_langfuse_prompts.py: LangFuse 设置助手"
          },
          {
            "title": "config",
            "description": "config: langfuse_environment, langfuse_cache_ttl 配置"
          },
          {
            "title": "Dockerfile",
            "description": "Dockerfile.ledger: Firefly III 数据库容器"
          },
          {
            "title": "opentelemetry",
            "description": "opentelemetry.ini: OTel 配置文件"
          },
          {
            "title": "所有 Agent 使用 PromptAssembler 替代直接 LangFuse 调用",
            "description": "所有 Agent 使用 PromptAssembler 替代直接 LangFuse 调用"
          },
          {
            "title": "strategist/agent",
            "description": "strategist/agent.py"
          },
          {
            "title": "scout/llm",
            "description": "scout/llm.py"
          },
          {
            "title": "guardian/auditor",
            "description": "guardian/auditor.py"
          },
          {
            "title": "langfuse 3",
            "description": "langfuse 3.x 兼容: `from langfuse import observe`"
          },
          {
            "title": "docker-compose",
            "description": "docker-compose.yml: 更新服务配置"
          },
          {
            "title": "test_firefly_sql_repo",
            "description": "test_firefly_sql_repo.py: AsyncMock 对 async context manager 模拟"
          },
          {
            "title": "test_quant_sql_integration",
            "description": "test_quant_sql_integration.py: QuantReport 属性路径"
          },
          {
            "title": "test_router",
            "description": "test_router.py: _build_system_prompt 参数签名"
          },
          {
            "title": "[ ] MariaDB 外部连接权限 (firefly@172",
            "description": "[ ] MariaDB 外部连接权限 (firefly@172.19.0.1 denied)"
          },
          {
            "title": "[ ] OpenTelemetry 集成完善",
            "description": "[ ] OpenTelemetry 集成完善"
          },
          {
            "title": "[ ] LangFuse UI 创建 shared/ 原子组件",
            "description": "[ ] LangFuse UI 创建 shared/ 原子组件"
          },
          {
            "title": "测试",
            "description": "94 passed ✅"
          }
        ]
      },
      {
        "type": "Security",
        "items": [
          {
            "title": "shared/rules/",
            "description": "shared/rules/: JSON 输出、安全红线、引用规则"
          }
        ]
      }
    ]
  },
  {
    "version": "30034da",
    "date": "Dec 16, 2025",
    "tags": [
      "Database"
    ],
    "title": "Update docker-compose.yml and justfile for database configuration and commands",
    "description": "Update docker-compose.yml and justfile for database configuration and commands",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added init-permissions.sql volume for database",
            "description": "Added init-permissions.sql volume for database initialization."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Enhanced FireflySQLRepository with improved SQL",
            "description": "Enhanced FireflySQLRepository with improved SQL queries and schema documentation for better data handling."
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Set fixed MYSQL_ROOT_PASSWORD and MYSQL_PASSWORD in...",
            "description": "Set fixed MYSQL_ROOT_PASSWORD and MYSQL_PASSWORD in docker-compose.yml for ledger_db service."
          },
          {
            "title": "Introduced new database commands in",
            "description": "Introduced new database commands in justfile for fixing permissions, connecting to MariaDB CLI, and resetting the database."
          }
        ]
      }
    ]
  },
  {
    "version": "deb0ae4",
    "date": "Dec 16, 2025",
    "tags": [
      "Core",
      "Agent"
    ],
    "title": "migrate LLM infrastructure from Gemini to x.ai Grok + Agent Tools",
    "description": "BREAKING CHANGE: Google Gemini support has been removed. Configure GROK_API_KEY and XAI_API_KEY instead.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add ISearchClient and IAgenticSearchClient...",
            "description": "Add ISearchClient and IAgenticSearchClient interfaces (Domain layer)"
          },
          {
            "title": "Add SearchResultDTO and AgentSearchResultDTO data...",
            "description": "Add SearchResultDTO and AgentSearchResultDTO data contracts"
          },
          {
            "title": "Implement feature gating for x_search, agentic_mode...",
            "description": "Implement feature gating for x_search, agentic_mode in Orchestrator"
          },
          {
            "title": "Add intelligent routing heuristics...",
            "description": "Add intelligent routing heuristics (should_use_agentic_mode, should_use_x_search)"
          },
          {
            "title": "Add Citation model with web/x source type support",
            "description": "Add Citation model with web/x source type support"
          },
          {
            "title": "Add tactical_options_enhanced with citation tracking",
            "description": "Add tactical_options_enhanced with citation tracking"
          },
          {
            "title": "Add advice_citations and citation_metadata fields",
            "description": "Add advice_citations and citation_metadata fields"
          },
          {
            "title": "Add /market/dashboard endpoint with real-time...",
            "description": "Add /market/dashboard endpoint with real-time yfinance data"
          },
          {
            "title": "Add",
            "description": "Add: XAI_API_KEY, xai_search_enabled, xai_x_search_enabled"
          },
          {
            "title": "Add",
            "description": "Add: xai_agentic_mode, xai_max_turns (1-20)"
          },
          {
            "title": "Add ChatPage route (/chat) with Swiss-style UI",
            "description": "Add ChatPage route (/chat) with Swiss-style UI"
          },
          {
            "title": "Add slide-up, fade-in, blink animations to index",
            "description": "Add slide-up, fade-in, blink animations to index.css"
          },
          {
            "title": "Add database backup (52MB)",
            "description": "Add database backup (52MB)"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Remove Google Gemini client and fallback logic...",
            "description": "Remove Google Gemini client and fallback logic (-130 LOC)"
          },
          {
            "title": "Consolidate on x",
            "description": "Consolidate on x.ai Grok API (OpenAI-compatible)"
          },
          {
            "title": "Simplify AsyncLLMClient to single-backend architecture",
            "description": "Simplify AsyncLLMClient to single-backend architecture"
          },
          {
            "title": "Support parallel fetching for FX, indices, and...",
            "description": "Support parallel fetching for FX, indices, and crypto quotes"
          },
          {
            "title": "Register market router in FastAPI app",
            "description": "Register market router in FastAPI app"
          },
          {
            "title": "Remove",
            "description": "Remove: GOOGLE_API_KEY, TAVILY_API_KEY"
          },
          {
            "title": "Integrate real market data from /market/dashboard API",
            "description": "Integrate real market data from /market/dashboard API"
          },
          {
            "title": "Update docker-compose",
            "description": "Update docker-compose.yml for database configuration"
          },
          {
            "title": "vestry/domain/interfaces/clients",
            "description": "vestry/domain/interfaces/clients.py, vestry/orchestrator/router.py,"
          },
          {
            "title": "vestry/presentation/routers/market",
            "description": "vestry/presentation/routers/market.py, frontend/src/pages/ChatPage.tsx"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Add MariaDB init-permissions",
            "description": "Add MariaDB init-permissions.sql and fix script"
          }
        ]
      }
    ]
  },
  {
    "version": "e0f30c2",
    "date": "Dec 16, 2025",
    "tags": [
      "Chat",
      "SQL"
    ],
    "title": "enhance ChatPage with SourcesStack component and improve SQL connection handling",
    "description": "enhance ChatPage with SourcesStack component and improve SQL connection handling",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added SourcesStack",
            "description": "Added SourcesStack component to display unique source citations in ChatPage."
          },
          {
            "title": "Updated FireflySQLRepository to implement a",
            "description": "Updated FireflySQLRepository to implement a singleton connection pool for improved performance."
          },
          {
            "title": "Introduced startup and shutdown events",
            "description": "Introduced startup and shutdown events in FastAPI app for pre-warming and cleaning up database connections."
          },
          {
            "title": "Updated schema documentation for new market data",
            "description": "Updated schema documentation for new market data endpoints and response structures."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Enhanced QuantAgent to log SQL",
            "description": "Enhanced QuantAgent to log SQL query performance and prevent fallback to API mode on SQL failure."
          },
          {
            "title": "This commit improves user experience by providing...",
            "description": "This commit improves user experience by providing source visibility and optimizes database interactions for better performance."
          }
        ]
      }
    ]
  },
  {
    "version": "ffc0b39",
    "date": "Dec 18, 2025",
    "tags": [
      "Orchestrator"
    ],
    "title": "implement cognitive engine upgrade with LangGraph + semantic routing",
    "description": "BREAKING CHANGE: Remove legacy router.py in favor of graph-based orchestration",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "financial reasoning engine",
            "description": "financial reasoning engine. Implements three-pillar architecture: modular"
          },
          {
            "title": "Add IntentTaxonomy with 17 financial intents across...",
            "description": "Add IntentTaxonomy with 17 financial intents across 6 domains"
          },
          {
            "title": "Implement SemanticRouter using voyage-finance-2...",
            "description": "Implement SemanticRouter using voyage-finance-2 embedding model"
          },
          {
            "title": "Create graphs/ directory with state management...",
            "description": "Create graphs/ directory with state management (AgentState)"
          },
          {
            "title": "Implement rsu_graph",
            "description": "Implement rsu_graph.py for RSU vesting decision trees"
          },
          {
            "title": "Implement buyrent_graph",
            "description": "Implement buyrent_graph.py for Buy vs Rent Monte Carlo simulations"
          },
          {
            "title": "Add rule functions",
            "description": "Add rule functions: wash_sale, concentration_risk, liquidity_buffer"
          },
          {
            "title": "Implement SEC disclosure requirement checks",
            "description": "Implement SEC disclosure requirement checks"
          },
          {
            "title": "Add MonetaryAmount, ComplianceAudit, ExecutionStep...",
            "description": "Add MonetaryAmount, ComplianceAudit, ExecutionStep sub-schemas"
          },
          {
            "title": "Create TacticalActionCard, SimulationMatrixCard,...",
            "description": "Create TacticalActionCard, SimulationMatrixCard, DeepContextCard"
          },
          {
            "title": "Implement ContractRenderer with type guards for...",
            "description": "Implement ContractRenderer with type guards for safe routing"
          },
          {
            "title": "Add Badge className prop for styling flexibility",
            "description": "Add Badge className prop for styling flexibility"
          },
          {
            "title": "Add openapi-export command to justfile",
            "description": "Add openapi-export command to justfile"
          },
          {
            "title": "frontend/src/components/contracts/",
            "description": "frontend/src/components/contracts/: 5 new components"
          },
          {
            "title": "Add",
            "description": "Add: langgraph, voyageai"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Transform Vestry Chat from probabilistic text...",
            "description": "Transform Vestry Chat from probabilistic text generator to deterministic"
          },
          {
            "title": "structure, decision-tree routing, and structured...",
            "description": "structure, decision-tree routing, and structured output contracts."
          },
          {
            "title": "Configure VOYAGE_API_KEY and VOYAGE_MODEL in settings",
            "description": "Configure VOYAGE_API_KEY and VOYAGE_MODEL in settings"
          },
          {
            "title": "Delete legacy router",
            "description": "Delete legacy router.py, migrate models.py to state.py"
          },
          {
            "title": "Externalize rules to YAML",
            "description": "Externalize rules to YAML: tax_rules, risk_rules, regulatory_rules"
          },
          {
            "title": "Define TacticalActionProtocol for execution-type...",
            "description": "Define TacticalActionProtocol for execution-type outputs"
          },
          {
            "title": "Define StrategicSimulationMatrix for...",
            "description": "Define StrategicSimulationMatrix for simulation-type outputs"
          },
          {
            "title": "Define DeepContextFramework for educational content",
            "description": "Define DeepContextFramework for educational content"
          },
          {
            "title": "Remove all Any type annotations across backend codebase",
            "description": "Remove all `Any` type annotations across backend codebase"
          },
          {
            "title": "Replace with specific Pydantic models, TypedDict,...",
            "description": "Replace with specific Pydantic models, TypedDict, and Protocols"
          },
          {
            "title": "Files",
            "description": "Files: chat.py, scout/*.py, quant/*.py, clients.py, citations.py"
          },
          {
            "title": "Configure just codegen-offline for offline type...",
            "description": "Configure just codegen-offline for offline type generation"
          },
          {
            "title": "Export all contract schemas via...",
            "description": "Export all contract schemas via /agents/chat/v3/stream endpoint"
          },
          {
            "title": "Centralize types in @/shared/api/types",
            "description": "Centralize types in @/shared/api/types.ts"
          },
          {
            "title": "Define frontend-only types",
            "description": "Define frontend-only types: ChatResponse, ExecutionLogEntry, ScoutSignal"
          },
          {
            "title": "Remove manual interface definitions from ChatDemo,...",
            "description": "Remove manual interface definitions from ChatDemo, ChatPage, AgentChatDemo"
          },
          {
            "title": "Replace all as any with proper type guards",
            "description": "Replace all `as any` with proper type guards"
          },
          {
            "title": "vestry/orchestrator/",
            "description": "vestry/orchestrator/: taxonomy.py, semantic_router.py, graphs/*"
          },
          {
            "title": "vestry/agents/guardian/",
            "description": "vestry/agents/guardian/: rules.py, rulesets/*.yaml"
          },
          {
            "title": "vestry/presentation/schemas/",
            "description": "vestry/presentation/schemas/: contracts.py, agents.py"
          },
          {
            "title": "frontend/src/shared/api/types",
            "description": "frontend/src/shared/api/types.ts: +150 lines of typed definitions"
          },
          {
            "title": "Configure",
            "description": "Configure: VOYAGE_API_KEY, VOYAGE_MODEL env vars"
          }
        ]
      }
    ]
  },
  {
    "version": "59b1ac3",
    "date": "Dec 18, 2025",
    "tags": [
      "Chat"
    ],
    "title": "consolidate dual chat services into unified ChatAnalysisServiceV3",
    "description": "BREAKING CHANGE: ChatAnalysisService (v2) removed, use ChatAnalysisServiceV3",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add backward compatibility alias",
            "description": "Add backward compatibility alias: ChatAnalysisService = ChatAnalysisServiceV3"
          },
          {
            "title": "This eliminates code debt from having two parallel...",
            "description": "This eliminates code debt from having two parallel chat implementations"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Merge chat",
            "description": "Merge chat.py (v2.1) into chat_v3.py (now v3.1)"
          },
          {
            "title": "Migrate stream_spending_scenario() for spending...",
            "description": "Migrate stream_spending_scenario() for spending simulation analysis"
          },
          {
            "title": "Update agents router to use unified service for all...",
            "description": "Update agents router to use unified service for all endpoints"
          },
          {
            "title": "Remove deprecated vestry/application/services/chat",
            "description": "Remove deprecated vestry/application/services/chat.py"
          },
          {
            "title": "Remove redundant ChatDemo",
            "description": "Remove redundant ChatDemo.tsx page (/chat-demo route)"
          },
          {
            "title": "Keep AgentChatDemo",
            "description": "Keep AgentChatDemo.tsx (landing page demo component)"
          },
          {
            "title": "Update App",
            "description": "Update App.tsx routes and pages/index.ts exports"
          },
          {
            "title": "POST /agents/chat/stream - now uses...",
            "description": "POST /agents/chat/stream - now uses ChatAnalysisServiceV3"
          },
          {
            "title": "POST /agents/chat/analyze - now uses...",
            "description": "POST /agents/chat/analyze - now uses ChatAnalysisServiceV3"
          },
          {
            "title": "POST /agents/chat/v3/stream - unchanged",
            "description": "POST /agents/chat/v3/stream - unchanged"
          },
          {
            "title": "and establishes a single source of truth for chat...",
            "description": "and establishes a single source of truth for chat functionality."
          }
        ]
      }
    ]
  },
  {
    "version": "d0d90cc",
    "date": "Dec 18, 2025",
    "tags": [
      "Chat",
      "Quant"
    ],
    "title": "consolidate backend services and fix Scout/Quant data flow",
    "description": "BREAKING CHANGE: Remove chat_v3.py, unify all chat logic into chat.py",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Implement parallel Scout + Quant execution via asyncio",
            "description": "Implement parallel Scout + Quant execution via asyncio.gather"
          },
          {
            "title": "Add current_position object for frontend...",
            "description": "Add current_position object for frontend runway/asset display"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Merge ChatAnalysisServiceV3 into ChatAnalysisService",
            "description": "Merge ChatAnalysisServiceV3 into ChatAnalysisService"
          },
          {
            "title": "Restructure _build_response to expose...",
            "description": "Restructure _build_response to expose simulation/current_position"
          },
          {
            "title": "Quant",
            "description": "Quant:"
          },
          {
            "title": "Change simulate_runway to return practical...",
            "description": "Change simulate_runway to return practical \"emergency runway\""
          },
          {
            "title": "(months_without_income) instead of theoretical 9999",
            "description": "(months_without_income) instead of theoretical 9999.0 for positive"
          },
          {
            "title": "cash flow scenarios, ensuring Dashboard and Chat...",
            "description": "cash flow scenarios, ensuring Dashboard and Chat show consistent values"
          },
          {
            "title": "Frontend",
            "description": "Frontend:"
          },
          {
            "title": "Remove redundant ChatDemo",
            "description": "Remove redundant ChatDemo.tsx page and route"
          },
          {
            "title": "Preserve AgentChatDemo",
            "description": "Preserve AgentChatDemo.tsx for landing page"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix QuantAgent method call (deep_scan ->...",
            "description": "Fix QuantAgent method call (deep_scan -> perform_deep_scan)"
          },
          {
            "title": "Fix TooltipItem import type error in NetWorthCard",
            "description": "Fix TooltipItem import type error in NetWorthCard.tsx"
          },
          {
            "title": "Fixes",
            "description": "Fixes: Scout data not displaying, Runway showing ∞ instead of actual months"
          }
        ]
      }
    ]
  },
  {
    "version": "122dfa5",
    "date": "Dec 19, 2025",
    "tags": [
      "Orchestrator"
    ],
    "title": "migrate to deterministic intent classification architecture",
    "description": "BREAKING CHANGE: SemanticRouter renamed to IntentClassifier, route() renamed to classify()",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added check_income intent...",
            "description": "Added `check_income` intent for income queries"
          },
          {
            "title": "Added check_expenses intent...",
            "description": "Added `check_expenses` intent for expense queries"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replace LLM-based probabilistic routing with...",
            "description": "Replace LLM-based probabilistic routing with deterministic semantic classification."
          },
          {
            "title": "This eliminates per-request LLM calls for intent...",
            "description": "This eliminates per-request LLM calls for intent detection, improving latency and cost."
          },
          {
            "title": "`semantic_router",
            "description": "`semantic_router.py` → `intent_classifier.py`"
          },
          {
            "title": "SemanticRouter → IntentClassifier",
            "description": "`SemanticRouter` → `IntentClassifier`"
          },
          {
            "title": "RouteResult → ClassificationResult",
            "description": "`RouteResult` → `ClassificationResult`"
          },
          {
            "title": "route() → classify()",
            "description": "`route()` → `classify()`"
          },
          {
            "title": "get_semantic_router() → get_intent_classifier()",
            "description": "`get_semantic_router()` → `get_intent_classifier()`"
          },
          {
            "title": "`vestry/orchestrator/orchestrator",
            "description": "`vestry/orchestrator/orchestrator.py`: Main Orchestrator class integrating"
          },
          {
            "title": "IntentClassifier + DirectiveBuilder (deterministic...",
            "description": "IntentClassifier + DirectiveBuilder (deterministic plan generation)"
          },
          {
            "title": "Updated fallback keyword mapping in",
            "description": "Updated fallback keyword mapping in IntentClassifier"
          },
          {
            "title": "Orchestrator",
            "description": "Orchestrator.plan() now uses:"
          },
          {
            "title": "1",
            "description": "1. IntentClassifier.classify() - Voyage AI embeddings (~50ms, no LLM)"
          },
          {
            "title": "2",
            "description": "2. DirectiveBuilder (inline) - Pure rule-based directive generation (~0ms)"
          },
          {
            "title": "Backward compatibility aliases preserved (marked...",
            "description": "Backward compatibility aliases preserved (marked DEPRECATED)"
          },
          {
            "title": "`vestry/orchestrator/router",
            "description": "`vestry/orchestrator/router.py` (old LLM-based Orchestrator)"
          },
          {
            "title": "`vestry/orchestrator/semantic_router",
            "description": "`vestry/orchestrator/semantic_router.py` (renamed to intent_classifier.py)"
          }
        ]
      }
    ]
  },
  {
    "version": "e8669ac",
    "date": "Dec 19, 2025",
    "tags": [
      "Orchestrator",
      "Scout"
    ],
    "title": "add LLM-powered QueryAnalyzer for intelligent Scout directives",
    "description": "Replace hardcoded rule-based Scout directive generation with LLM-powered query analysis using x.ai Grok API.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add QueryAnalyzer module in...",
            "description": "Add QueryAnalyzer module in vestry/orchestrator/query_analyzer.py"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Previous _build_scout_directives used rigid...",
            "description": "Previous _build_scout_directives used rigid domain/intent matching"
          },
          {
            "title": "Queries like \"recommend travel destination\" failed...",
            "description": "Queries like \"recommend travel destination\" failed to trigger web search"
          },
          {
            "title": "System couldn't handle open-ended questions...",
            "description": "System couldn't handle open-ended questions requiring external data"
          },
          {
            "title": "Solution",
            "description": "Solution:"
          },
          {
            "title": "Use Grok LLM to semantically analyze queries before...",
            "description": "Use Grok LLM to semantically analyze queries before agent execution"
          },
          {
            "title": "Determine needs_web_search, search_topic, tickers...",
            "description": "Determine needs_web_search, search_topic, tickers dynamically"
          },
          {
            "title": "Fallback to keyword heuristics when LLM unavailable",
            "description": "Fallback to keyword heuristics when LLM unavailable"
          },
          {
            "title": "Architecture",
            "description": "Architecture:"
          },
          {
            "title": "QueryAnalysisResult",
            "description": "QueryAnalysisResult: Pydantic schema for structured LLM output"
          },
          {
            "title": "QueryAnalyzer",
            "description": "QueryAnalyzer.analyze(): async method returning ScoutDirectives"
          },
          {
            "title": "Singleton access via get_query_analyzer()",
            "description": "Singleton access via get_query_analyzer()"
          },
          {
            "title": "~5s timeout with graceful fallback",
            "description": "~5s timeout with graceful fallback"
          },
          {
            "title": "Integration",
            "description": "Integration:"
          },
          {
            "title": "chat",
            "description": "chat.py: _execute_general_pipeline now uses QueryAnalyzer"
          },
          {
            "title": "Quant directives remain deterministic (internal...",
            "description": "Quant directives remain deterministic (internal data only)"
          },
          {
            "title": "Logs query analysis duration and results",
            "description": "Logs query analysis duration and results"
          },
          {
            "title": "This enables proper handling of",
            "description": "This enables proper handling of:"
          },
          {
            "title": "Travel/trip planning queries",
            "description": "Travel/trip planning queries"
          },
          {
            "title": "Product recommendation requests",
            "description": "Product recommendation requests"
          },
          {
            "title": "Market analysis questions",
            "description": "Market analysis questions"
          },
          {
            "title": "Any query requiring real-time external information",
            "description": "Any query requiring real-time external information"
          }
        ]
      }
    ]
  },
  {
    "version": "0e1cbed",
    "date": "Dec 19, 2025",
    "tags": [
      "Orchestrator",
      "Quant"
    ],
    "title": "add QueryAnalyzer + fix quant data pipeline",
    "description": "add QueryAnalyzer + fix quant data pipeline",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add vestry/orchestrator/query_analyzer",
            "description": "Add vestry/orchestrator/query_analyzer.py for LLM-powered Scout directives"
          },
          {
            "title": "Add ticker validation to filter garbage symbols...",
            "description": "Add ticker validation to filter garbage symbols (BAG, BUY, HERME)"
          },
          {
            "title": "Added _validate_tickers() with blocklist and",
            "description": "Added _validate_tickers() with blocklist and regex validation"
          },
          {
            "title": "ChatPage",
            "description": "ChatPage.tsx now supports both old (simulation) and new (metrics) structures"
          },
          {
            "title": "vestry/orchestrator/query_analyzer",
            "description": "vestry/orchestrator/query_analyzer.py (new)"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Intelligently determine search needs based on query...",
            "description": "Intelligently determine search needs based on query semantics"
          },
          {
            "title": "Increase timeout from 5s to 150s for Grok API calls",
            "description": "Increase timeout from 5s to 150s for Grok API calls"
          },
          {
            "title": "Improved prompt to clarify tickers",
            "description": "Improved prompt to clarify tickers are only for financial instruments"
          },
          {
            "title": "Root cause",
            "description": "Root cause: Double-nested quant_data structure"
          },
          {
            "title": "QuantReport wrapped twice",
            "description": "QuantReport wrapped twice: {\"metrics\": {\"metrics\": QuantMetrics}}"
          },
          {
            "title": "Toggle condition was backwards (theoreticalRunway...",
            "description": "Toggle condition was backwards (theoreticalRunway >= 9999 check)"
          },
          {
            "title": "4",
            "description": "4. Decouple header data from chat response:"
          },
          {
            "title": "Header NET ASSET VALUE and RUNWAY no longer...",
            "description": "Header NET ASSET VALUE and RUNWAY no longer overwritten by chat"
          },
          {
            "title": "Data comes from initial /quant/deepscan call only",
            "description": "Data comes from initial /quant/deepscan call only"
          },
          {
            "title": "Updated types.ts with NetWorthData, SurvivalRun...",
            "description": "Updated types.ts with NetWorthData, SurvivalRunwayData, BurnRateData"
          },
          {
            "title": "Files changed",
            "description": "Files changed:"
          },
          {
            "title": "vestry/orchestrator/__init__",
            "description": "vestry/orchestrator/__init__.py"
          },
          {
            "title": "vestry/application/services/chat",
            "description": "vestry/application/services/chat.py"
          },
          {
            "title": "vestry/agents/strategist/prompts",
            "description": "vestry/agents/strategist/prompts.py"
          },
          {
            "title": "frontend/src/pages/ChatPage",
            "description": "frontend/src/pages/ChatPage.tsx"
          },
          {
            "title": "frontend/src/shared/api/types",
            "description": "frontend/src/shared/api/types.ts"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "1",
            "description": "1. Fix yfinance garbage ticker requests:"
          },
          {
            "title": "2",
            "description": "2. Fix Liquid Assets = 0 display bug:"
          },
          {
            "title": "Fixed _build_final_response to correctly unwrap",
            "description": "Fixed _build_final_response to correctly unwrap nested structure"
          },
          {
            "title": "Frontend now correctly reads quant_data",
            "description": "Frontend now correctly reads quant_data.metrics.net_worth.total_assets"
          },
          {
            "title": "3",
            "description": "3. Fix runway toggle logic:"
          },
          {
            "title": "Now correctly switches between emergency and...",
            "description": "Now correctly switches between emergency and theoretical modes"
          }
        ]
      }
    ]
  },
  {
    "version": "ffe5810",
    "date": "Dec 19, 2025",
    "tags": [
      "Quant",
      "Chat"
    ],
    "title": "Enhance chat.py quant data handling",
    "description": "Enhance chat.py quant data handling",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Improved quant data extraction",
            "description": "Improved quant data extraction logic in ChatAnalysisService to handle both direct and wrapped QuantReport structures, ensuring accurate retrieval of metrics."
          }
        ]
      }
    ]
  },
  {
    "version": "0c9e997",
    "date": "Dec 20, 2025",
    "tags": [
      "SDUI",
      "UI"
    ],
    "title": "implement Server-Driven UI architecture with atomic widgets",
    "description": "BREAKING CHANGE: Replaces streaming chat with structured SDUI responses",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Introduces a complete Server-Driven UI (SDUI)...",
            "description": "Introduces a complete Server-Driven UI (SDUI) system that eliminates"
          },
          {
            "title": "Add run_sdui() method returning structured...",
            "description": "Add `run_sdui()` method returning structured `WidgetResponse`"
          },
          {
            "title": "Implement health-based routing",
            "description": "Implement health-based routing: CRITICAL → error, EMPTY → onboarding"
          },
          {
            "title": "New EntityExtractor",
            "description": "New `EntityExtractor`: LLM-powered entity extraction with CoT reasoning"
          },
          {
            "title": "New EntityValidator",
            "description": "New `EntityValidator`: Cross-validation and disambiguation"
          },
          {
            "title": "New DirectiveBuilder",
            "description": "New `DirectiveBuilder`: Intent-to-directive mapping for Quant/Scout"
          },
          {
            "title": "Add investment_decision intent for...",
            "description": "Add `investment_decision` intent for investment-related queries"
          },
          {
            "title": "Add few-shot examples for S&P500, travel...",
            "description": "Add few-shot examples for S&P500, travel recommendations"
          },
          {
            "title": "Add StrategistOutputV2 with semantic display_intent...",
            "description": "Add `StrategistOutputV2` with semantic `display_intent` field"
          },
          {
            "title": "Add synthesize_sdui() method with simplified prompt",
            "description": "Add `synthesize_sdui()` method with simplified prompt"
          },
          {
            "title": "Add citation support (source_citations, source_urls)",
            "description": "Add citation support (`source_citations`, `source_urls`)"
          },
          {
            "title": "Add execute_with_health() returning...",
            "description": "Add `execute_with_health()` returning `QuantResultWithHealth`"
          },
          {
            "title": "New DataHealthReport with...",
            "description": "New `DataHealthReport` with HEALTHY/PARTIAL/EMPTY/UNAVAILABLE states"
          },
          {
            "title": "New BasePresenter ABC with helper methods...",
            "description": "New `BasePresenter` ABC with helper methods (`_sources_section()`, etc.)"
          },
          {
            "title": "New Endpoint (`vestry/presentation/routers/agents.py`)",
            "description": "POST `/agents/sdui/analyze` returning `WidgetResponse`"
          },
          {
            "title": "New `orval",
            "description": "New `orval.config.ts` for OpenAPI codegen"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "\"Zero-Data Hallucination\" and enables dynamic,...",
            "description": "\"Zero-Data Hallucination\" and enables dynamic, context-aware rendering"
          },
          {
            "title": "based on user query intent",
            "description": "based on user query intent."
          },
          {
            "title": "Integrate DataHealthReport for nuanced data...",
            "description": "Integrate DataHealthReport for nuanced data integrity checks"
          },
          {
            "title": "Extract and pass Scout signals/source_urls to LLM...",
            "description": "Extract and pass Scout signals/source_urls to LLM context"
          },
          {
            "title": "Graceful degradation for SQL failures",
            "description": "Graceful degradation for SQL failures"
          },
          {
            "title": "PresenterRouter",
            "description": "`PresenterRouter`: Maps display_intent → Presenter class"
          },
          {
            "title": "Atomic presenters",
            "description": "Atomic presenters: Metric, Expense, Simulation, Tactical, Error, Onboarding"
          },
          {
            "title": "Recursive layout protocol",
            "description": "Recursive layout protocol: Section → Group → Widget"
          },
          {
            "title": "11 atomic widgets",
            "description": "11 atomic widgets: StatCard, PieChart, BarChart, LineChart, Table,"
          },
          {
            "title": "Markdown, TacticalOptions, SystemError, Onboarding,...",
            "description": "Markdown, TacticalOptions, SystemError, Onboarding, WarningBanner, SourceLinks"
          },
          {
            "title": "11 atomic React components matching backend schemas",
            "description": "11 atomic React components matching backend schemas"
          },
          {
            "title": "Swiss International Typographic Style aesthetic",
            "description": "Swiss International Typographic Style aesthetic"
          },
          {
            "title": "SectionRenderer",
            "description": "`SectionRenderer`: Recursive layout with row/column/grid modes"
          },
          {
            "title": "SourceLinks",
            "description": "`SourceLinks`: Stacked favicon icons with \"X sources\" display"
          },
          {
            "title": "Switch from streaming to SDUI endpoint",
            "description": "Switch from streaming to SDUI endpoint"
          },
          {
            "title": "Use LayoutRenderer for structured widget display",
            "description": "Use `LayoutRenderer` for structured widget display"
          },
          {
            "title": "Reduce layout width, vertical spacing per Swiss Style",
            "description": "Reduce layout width, vertical spacing per Swiss Style"
          },
          {
            "title": "Generated types and Zod schemas in generated/",
            "description": "Generated types and Zod schemas in `generated/`"
          },
          {
            "title": "`streaming",
            "description": "`streaming.ts` for NDJSON validation"
          },
          {
            "title": "Remove card-like layouts, heavy shadows",
            "description": "Remove card-like layouts, heavy shadows"
          },
          {
            "title": "Black/white/gray palette with minimal signal colors",
            "description": "Black/white/gray palette with minimal signal colors"
          },
          {
            "title": "Conditional top_expenses check based on metrics...",
            "description": "Conditional `top_expenses` check based on metrics presence"
          },
          {
            "title": "Compatible with both QuantReport and...",
            "description": "Compatible with both QuantReport and SpendingSimulationReport"
          },
          {
            "title": "vestry/domain/health",
            "description": "vestry/domain/health.py"
          },
          {
            "title": "vestry/orchestrator/directive_builder",
            "description": "vestry/orchestrator/directive_builder.py"
          },
          {
            "title": "vestry/orchestrator/entity_extractor",
            "description": "vestry/orchestrator/entity_extractor.py"
          },
          {
            "title": "vestry/orchestrator/entity_validator",
            "description": "vestry/orchestrator/entity_validator.py"
          },
          {
            "title": "vestry/presentation/presenters/*",
            "description": "vestry/presentation/presenters/*.py (7 files)"
          },
          {
            "title": "vestry/presentation/schemas/widgets",
            "description": "vestry/presentation/schemas/widgets.py"
          },
          {
            "title": "frontend/src/components/widgets/*",
            "description": "frontend/src/components/widgets/*.tsx (13 files)"
          },
          {
            "title": "frontend/orval",
            "description": "frontend/orval.config.ts"
          },
          {
            "title": "vestry/agents/strategist/{agent,models}",
            "description": "vestry/agents/strategist/{agent,models}.py"
          },
          {
            "title": "vestry/agents/quant/{agent,models}",
            "description": "vestry/agents/quant/{agent,models}.py"
          },
          {
            "title": "vestry/application/services/pipeline",
            "description": "vestry/application/services/pipeline.py"
          },
          {
            "title": "vestry/orchestrator/taxonomy",
            "description": "vestry/orchestrator/taxonomy.py"
          },
          {
            "title": "vestry/prompts/strategist/synthesis",
            "description": "vestry/prompts/strategist/synthesis.py"
          },
          {
            "title": "frontend/src/pages/ChatPage",
            "description": "frontend/src/pages/ChatPage.tsx"
          },
          {
            "title": "And more",
            "description": "And more..."
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "WidgetRenderer",
            "description": "`WidgetRenderer`: Dynamic component dispatch with error boundary"
          },
          {
            "title": "Typography hierarchy fixes (TacticalOptions, Markdown)",
            "description": "Typography hierarchy fixes (TacticalOptions, Markdown)"
          }
        ]
      }
    ]
  },
  {
    "version": "cd2ca75",
    "date": "Dec 20, 2025",
    "tags": [
      "Documentation"
    ],
    "title": "enhance documentation across modules with detailed architecture and usage examples",
    "description": "enhance documentation across modules with detailed architecture and usage examples",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added key",
            "description": "Added key features and examples for agents, application services, and orchestrator modules."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated module docstrings to provide comprehe...",
            "description": "Updated module docstrings to provide comprehensive descriptions of architecture, components, and usage patterns."
          },
          {
            "title": "Improved clarity on dependency rules",
            "description": "Improved clarity on dependency rules and design principles for each layer of the application."
          },
          {
            "title": "Enhanced prompt management documentation with ...",
            "description": "Enhanced prompt management documentation with atomic design principles and reusable components."
          }
        ]
      }
    ]
  },
  {
    "version": "13b6e27",
    "date": "Dec 21, 2025",
    "tags": [
      "Logging",
      "Agent"
    ],
    "title": "enhance logging and error handling across agents and services",
    "description": "enhance logging and error handling across agents and services",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replaced print statements with structured logging...",
            "description": "Replaced print statements with structured logging in various agents (Scout, Quant, Strategist, Guardian) to improve observability."
          },
          {
            "title": "Updated error handling to log",
            "description": "Updated error handling to log exceptions with detailed context, including error types and relevant parameters."
          },
          {
            "title": "Refactored agent execution methods to",
            "description": "Refactored agent execution methods to utilize logging for start, completion, and failure events, enhancing traceability."
          },
          {
            "title": "Improved documentation in the LLM",
            "description": "Improved documentation in the LLM client and Firefly transaction repository for better clarity on initialization and error states."
          }
        ]
      }
    ]
  },
  {
    "version": "9d677e0",
    "date": "Dec 21, 2025",
    "tags": [
      "Observability"
    ],
    "title": "integrate OpenTelemetry for enhanced observability",
    "description": "integrate OpenTelemetry for enhanced observability",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added Jaeger",
            "description": "Added Jaeger service to docker-compose for distributed tracing."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Configured OpenTelemetry settings in the",
            "description": "Configured OpenTelemetry settings in the application, including OTLP endpoint and service name."
          },
          {
            "title": "Enhanced logging to include OpenTelemetry",
            "description": "Enhanced logging to include OpenTelemetry trace context, allowing correlation between logs and traces."
          },
          {
            "title": "Updated documentation to guide users",
            "description": "Updated documentation to guide users on configuring OpenTelemetry for local development."
          }
        ]
      }
    ]
  },
  {
    "version": "052ebc7",
    "date": "Dec 21, 2025",
    "tags": [
      "Chat",
      "SDUI"
    ],
    "title": "enhance logging, add SDUI streaming, and decouple ChatPage",
    "description": "Major changes across frontend and backend:",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add structured JSON logs for production (vestry/logging",
            "description": "Add structured JSON logs for production (vestry/logging.py)"
          },
          {
            "title": "Add SDUI streaming endpoint...",
            "description": "Add SDUI streaming endpoint (/agents/sdui/analyze/stream)"
          },
          {
            "title": "Implement run_sdui_stream() in PipelineService with...",
            "description": "Implement run_sdui_stream() in PipelineService with NDJSON events"
          },
          {
            "title": "Add progress tracking (0",
            "description": "Add progress tracking (0.0-1.0) and duration metrics"
          },
          {
            "title": "Add supporting files",
            "description": "Add supporting files: types.ts, constants.ts, utils.tsx, index.tsx"
          },
          {
            "title": "Add shimmer animations and agent color bars (index",
            "description": "Add shimmer animations and agent color bars (index.css)"
          },
          {
            "title": "Update imports to use new ChatPage structure",
            "description": "Update imports to use new ChatPage structure"
          },
          {
            "title": "Add streaming endpoint types",
            "description": "Add streaming endpoint types"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Enhance logging configuration with JSON formatting...",
            "description": "Enhance logging configuration with JSON formatting and dev mode filtering"
          },
          {
            "title": "Filter noisy fields (trace_id, span_id) in...",
            "description": "Filter noisy fields (trace_id, span_id) in development console"
          },
          {
            "title": "Shorten logger names for cleaner output",
            "description": "Shorten logger names for cleaner output"
          },
          {
            "title": "Stream real-time agent execution updates",
            "description": "Stream real-time agent execution updates"
          },
          {
            "title": "Refactor _deep_scan_with_health() to use...",
            "description": "Refactor _deep_scan_with_health() to use perform_deep_scan()"
          },
          {
            "title": "Ensure chat analysis and sidebar use identical...",
            "description": "Ensure chat analysis and sidebar use identical parameters"
          },
          {
            "title": "Force time_window_months=12 for consistency",
            "description": "Force time_window_months=12 for consistency"
          },
          {
            "title": "Optimize Strategist prompt building",
            "description": "Optimize Strategist prompt building"
          },
          {
            "title": "Simplify SDUI prompt construction logic",
            "description": "Simplify SDUI prompt construction logic"
          },
          {
            "title": "Remove redundant financial data formatting",
            "description": "Remove redundant financial data formatting"
          },
          {
            "title": "Frontend",
            "description": "Frontend:"
          },
          {
            "title": "Decouple ChatPage",
            "description": "Decouple ChatPage.tsx (959 lines) into modular structure"
          },
          {
            "title": "Extract 8 UI components",
            "description": "Extract 8 UI components: ChatPage, TranscriptRow, ChatInput,"
          },
          {
            "title": "LeftNavigation, MarketIntelligenceStrip, WealthSidebar,",
            "description": "LeftNavigation, MarketIntelligenceStrip, WealthSidebar,"
          },
          {
            "title": "SourcesStack, NavIcon",
            "description": "SourcesStack, NavIcon"
          },
          {
            "title": "API",
            "description": "API:"
          },
          {
            "title": "Regenerate OpenAPI types and Zod schemas",
            "description": "Regenerate OpenAPI types and Zod schemas"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix Quant data consistency (single source of truth)",
            "description": "Fix Quant data consistency (single source of truth)"
          }
        ]
      }
    ]
  },
  {
    "version": "f78105c",
    "date": "Dec 21, 2025",
    "tags": [
      "Core"
    ],
    "title": "Implement SSOT architecture and enhance product price discovery",
    "description": "Major architectural refactoring to enforce Single Source of Truth (SSOT) for financial metrics and improve product affordability simulation with intelligent price discovery.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add IMPACT analysis sidebar that only displays when...",
            "description": "Add IMPACT analysis sidebar that only displays when simulation data exists"
          },
          {
            "title": "Create shared _execute_scout_and_prepare_quant()...",
            "description": "Create shared `_execute_scout_and_prepare_quant()` method to ensure"
          },
          {
            "title": "Add _extract_price_from_scout() method using LLM...",
            "description": "Add `_extract_price_from_scout()` method using LLM (xAI Grok) for"
          },
          {
            "title": "Add _extract_product_from_query() helper for...",
            "description": "Add `_extract_product_from_query()` helper for product name extraction"
          },
          {
            "title": "Add search queries for product pricing if amount is 0",
            "description": "Add search queries for product pricing if amount is 0"
          },
          {
            "title": "**base",
            "description": "**base.py**: Add `quant_data` to `WidgetResponse.metadata` for frontend"
          },
          {
            "title": "Add savings_rate calculation to QuantMetrics model",
            "description": "Add `savings_rate` calculation to `QuantMetrics` model"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replace individual state (netAssetValue,...",
            "description": "Replace individual state (`netAssetValue`, `liquidityRunway`) with unified"
          },
          {
            "title": "quantMetrics state holding complete `QuantReport",
            "description": "`quantMetrics` state holding complete `QuantReport.metrics` object (SSOT)"
          },
          {
            "title": "Remove logic that overwrites sidebar data from SDUI...",
            "description": "Remove logic that overwrites sidebar data from SDUI responses"
          },
          {
            "title": "Sidebar now completely independent of chat content,...",
            "description": "Sidebar now completely independent of chat content, only populated from"
          },
          {
            "title": "initial /quant/deepscan call",
            "description": "initial `/quant/deepscan` call"
          },
          {
            "title": "Increase max content width from max-w-4xl to...",
            "description": "Increase max content width from `max-w-4xl` to `max-w-6xl` for better layout"
          },
          {
            "title": "Remove income toggle functionality (no more...",
            "description": "Remove income toggle functionality (no more `includeFutureIncome` state)"
          },
          {
            "title": "Remove emoji-based verdict indicators, replace with...",
            "description": "Remove emoji-based verdict indicators, replace with minimal color dots"
          },
          {
            "title": "Remove lightning bolt icon (Zap) for professional...",
            "description": "Remove lightning bolt icon (Zap) for professional appearance"
          },
          {
            "title": "Refactor SDUI rendering into two-column layout...",
            "description": "Refactor SDUI rendering into two-column layout (content + IMPACT box)"
          },
          {
            "title": "IMPACT box shows",
            "description": "IMPACT box shows:"
          },
          {
            "title": "Net Worth Impact (before → after)",
            "description": "Net Worth Impact (before → after)"
          },
          {
            "title": "Runway Impact (before → after)",
            "description": "Runway Impact (before → after)"
          },
          {
            "title": "Expense details and post-impact cash flow",
            "description": "Expense details and post-impact cash flow"
          },
          {
            "title": "Simplify runway calculation to use...",
            "description": "Simplify runway calculation to use `runway_pre_months`/`runway_post_months`"
          },
          {
            "title": "directly (emergency runway only, no theoretical...",
            "description": "directly (emergency runway only, no theoretical runway toggle)"
          },
          {
            "title": "Refactor to receive full QuantMetrics object...",
            "description": "Refactor to receive full `QuantMetrics` object instead of individual values"
          },
          {
            "title": "Dynamically calculate all financial metrics from SSOT",
            "description": "Dynamically calculate all financial metrics from SSOT:"
          },
          {
            "title": "Net Worth, Total Assets, Liabilities",
            "description": "Net Worth, Total Assets, Liabilities"
          },
          {
            "title": "Monthly Burn, Savings Rate",
            "description": "Monthly Burn, Savings Rate"
          },
          {
            "title": "Runway, Risk Score",
            "description": "Runway, Risk Score"
          },
          {
            "title": "Remove all hardcoded values",
            "description": "Remove all hardcoded values"
          },
          {
            "title": "consistent Scout → Price Extraction → Quant flow...",
            "description": "consistent Scout → Price Extraction → Quant flow across both endpoints"
          },
          {
            "title": "Reorder execution",
            "description": "Reorder execution: Scout now runs BEFORE Quant when price discovery needed"
          },
          {
            "title": "intelligent price extraction from search results",
            "description": "intelligent price extraction from search results"
          },
          {
            "title": "Support automatic currency conversion (USD/EUR/CNY...",
            "description": "Support automatic currency conversion (USD/EUR/CNY → HKD)"
          },
          {
            "title": "Both run_sdui() and run_sdui_stream() now use...",
            "description": "Both `run_sdui()` and `run_sdui_stream()` now use shared logic"
          },
          {
            "title": "Modify _build_quant_directives() to preserve...",
            "description": "Modify `_build_quant_directives()` to preserve `simulation_params` even"
          },
          {
            "title": "when amount=0 (allows Pipeline to discover price...",
            "description": "when `amount=0` (allows Pipeline to discover price via Scout)"
          },
          {
            "title": "Enhance _build_simulation_params() to extract...",
            "description": "Enhance `_build_simulation_params()` to extract `product_name` from"
          },
          {
            "title": "validated entities",
            "description": "validated entities"
          },
          {
            "title": "from user queries (supports Apple products, luxury...",
            "description": "from user queries (supports Apple products, luxury brands, gaming consoles)"
          },
          {
            "title": "Update prompt to explicitly instruct LLM to",
            "description": "Update prompt to explicitly instruct LLM to:"
          },
          {
            "title": "Set intent_type=\"simulation\" even when amount not...",
            "description": "Set `intent_type=\"simulation\"` even when amount not specified"
          },
          {
            "title": "Include product_name in simulation_params when...",
            "description": "Include `product_name` in `simulation_params` when product mentioned"
          },
          {
            "title": "consumption",
            "description": "consumption"
          },
          {
            "title": "**simulation_presenter",
            "description": "**simulation_presenter.py**: Remove redundant stat cards (Verdict, Assets,"
          },
          {
            "title": "Runway, Expense) - now displayed in IMPACT sidebar only",
            "description": "Runway, Expense) - now displayed in IMPACT sidebar only"
          },
          {
            "title": "**tactical_presenter",
            "description": "**tactical_presenter.py**: Remove Net Worth/Runway/Monthly Burn stat cards"
          },
          {
            "title": "to avoid duplication with sidebar",
            "description": "to avoid duplication with sidebar"
          },
          {
            "title": "**fallback_presenter",
            "description": "**fallback_presenter.py**: Remove key metrics display (now in sidebar)"
          },
          {
            "title": "Calculate savings rate as (avg_net_flow /...",
            "description": "Calculate savings rate as `(avg_net_flow / avg_income) * 100` in reports.py"
          },
          {
            "title": "`firefly_db",
            "description": "`firefly_db.py` (liability accounts breakdown logs)"
          },
          {
            "title": "`strategist/agent",
            "description": "`strategist/agent.py` (net worth logging)"
          },
          {
            "title": "`quant/agent",
            "description": "`quant/agent.py` (deep scan logging)"
          },
          {
            "title": "1",
            "description": "1. **SSOT Enforcement**: All financial metrics originate from Quant module,"
          },
          {
            "title": "ensuring consistency across sidebar and SDUI displays",
            "description": "ensuring consistency across sidebar and SDUI displays"
          },
          {
            "title": "2",
            "description": "2. **Price Discovery**: System now automatically searches for product prices"
          },
          {
            "title": "when user mentions product name without explicit...",
            "description": "when user mentions product name without explicit amount (e.g., \"Apple Vision"
          },
          {
            "title": "Pro\", \"Chanel bag\")",
            "description": "Pro\", \"Chanel bag\")"
          },
          {
            "title": "3",
            "description": "3. **UI/UX Refinement**: Professional investment bank report aesthetic:"
          },
          {
            "title": "No emojis",
            "description": "No emojis"
          },
          {
            "title": "Minimal color dot indicators",
            "description": "Minimal color dot indicators"
          },
          {
            "title": "Removed toggle buttons",
            "description": "Removed toggle buttons"
          },
          {
            "title": "Clean separation between static sidebar and dynamic...",
            "description": "Clean separation between static sidebar and dynamic IMPACT analysis"
          },
          {
            "title": "consistency, improved error handling",
            "description": "consistency, improved error handling"
          },
          {
            "title": "WealthSidebar prop changed from netAssetValue to...",
            "description": "`WealthSidebar` prop changed from `netAssetValue` to `quantMetrics`"
          },
          {
            "title": "TranscriptRow no longer accepts...",
            "description": "`TranscriptRow` no longer accepts `globalNetAssetValue`/`globalLiquidityRunway`"
          },
          {
            "title": "SDUI presenters no longer render key metrics stat...",
            "description": "SDUI presenters no longer render key metrics stat cards (moved to sidebar)"
          },
          {
            "title": "Confirmed sidebar remains independent of chat queries",
            "description": "Confirmed sidebar remains independent of chat queries"
          },
          {
            "title": "Tested product price discovery for \"Apple Vision...",
            "description": "Tested product price discovery for \"Apple Vision Pro\" and \"Chanel bag\""
          },
          {
            "title": "Validated IMPACT box only appears when simulation...",
            "description": "Validated IMPACT box only appears when simulation data exists"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Asset Allocation (Cash/Invest/Fixed breakdown)",
            "description": "Asset Allocation (Cash/Invest/Fixed breakdown)"
          },
          {
            "title": "Remove all debug instrumentation logs",
            "description": "Remove all debug instrumentation logs"
          },
          {
            "title": "Remove all debug logging from",
            "description": "Remove all debug logging from:"
          },
          {
            "title": "4",
            "description": "4. **Code Quality**: Removed all debug instrumentation, shared logic for"
          },
          {
            "title": "Verified sidebar displays correct data from initial...",
            "description": "Verified sidebar displays correct data from initial `/quant/deepscan` call"
          }
        ]
      }
    ]
  },
  {
    "version": "587aef9",
    "date": "Dec 22, 2025",
    "tags": [
      "Core"
    ],
    "title": "Enhance financial analysis with dynamic profile detection and currency handling",
    "description": "Enhance financial analysis with dynamic profile detection and currency handling",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Introduced dynamic financial profile analysis",
            "description": "Introduced dynamic financial profile analysis in the Quant agent, allowing for tailored financial advice based on user data."
          },
          {
            "title": "Added functionality to detect primary",
            "description": "Added functionality to detect primary currency from accounts, improving consistency in financial reporting."
          },
          {
            "title": "Refactored various methods to utilize",
            "description": "Refactored various methods to utilize the new financial structure and profile data, ensuring accurate and context-aware financial insights."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated net worth calculations to",
            "description": "Updated net worth calculations to include average monthly expenses for liquidity coverage."
          },
          {
            "title": "Enhanced the financial structure model",
            "description": "Enhanced the financial structure model to include operational net worth, liquidity coverage months, and debt quality score."
          },
          {
            "title": "Updated API responses to include",
            "description": "Updated API responses to include financial structure and profile information, facilitating better user understanding of their financial health."
          }
        ]
      }
    ]
  },
  {
    "version": "72d3198",
    "date": "Dec 22, 2025",
    "tags": [
      "Core"
    ],
    "title": "Add financial engineering libraries and remove deprecated pipeline module",
    "description": "Add financial engineering libraries and remove deprecated pipeline module",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Introduced new dependencies for financial",
            "description": "Introduced new dependencies for financial engineering: `scipy`, `numpy-financial`, `mortgage`, `riskfolio-lib`, and `cashflower` to enhance financial analysis capabilities."
          },
          {
            "title": "Updated various",
            "description": "Updated various components to ensure compatibility with the new financial engines and removed legacy code."
          },
          {
            "title": "Enhanced `QuantAgent` to utilize new engines f...",
            "description": "Enhanced the `QuantAgent` to utilize new engines for calculations, delegating all mathematical operations to specialized modules."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Removed deprecated `pipeline.py`",
            "description": "Removed the deprecated `pipeline.py` module, consolidating functionality into the `PipelineService` for improved architecture and maintainability."
          }
        ]
      }
    ]
  },
  {
    "version": "99104b0",
    "date": "Dec 22, 2025",
    "tags": [
      "Strategist"
    ],
    "title": "implement CFO-level decision memo with inline citations and enhanced risk visualization",
    "description": "BREAKING CHANGE: Strategist output format now requires detailed_analysis for all CFO queries",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add SpendingRiskAssessment model aggregating",
            "description": "Add `SpendingRiskAssessment` model aggregating:"
          },
          {
            "title": "Add Inline Citation System",
            "description": "Add Inline Citation System: `[[label:value:source]]` format"
          },
          {
            "title": "Add TradeoffWidget schema (unused, kept for future use)",
            "description": "Add `TradeoffWidget` schema (unused, kept for future use)"
          },
          {
            "title": "Add TradeoffWidget to widget union type",
            "description": "Add `TradeoffWidget` to widget union type"
          },
          {
            "title": "Update test assertions to match new model formats",
            "description": "Update test assertions to match new model formats"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Refactor simulate_spending_plan() to lightweight...",
            "description": "Refactor `simulate_spending_plan()` to lightweight coordinator pattern"
          },
          {
            "title": "Delegate data retrieval to `analytics",
            "description": "Delegate data retrieval to `analytics.get_financial_snapshot()`"
          },
          {
            "title": "Delegate risk calculations to `CashFlowEngine",
            "description": "Delegate risk calculations to `CashFlowEngine.simulate_spending_with_risk()`"
          },
          {
            "title": "Concentration risk, opportunity cost, liquidity...",
            "description": "Concentration risk, opportunity cost, liquidity coverage"
          },
          {
            "title": "Stress test results, Monte Carlo bankruptcy probability",
            "description": "Stress test results, Monte Carlo bankruptcy probability"
          },
          {
            "title": "Bull/Bear factors for decision analysis",
            "description": "Bull/Bear factors for decision analysis"
          },
          {
            "title": "SimulationPresenter",
            "description": "`SimulationPresenter`: Remove TradeoffWidget, render professional CFO memo format"
          },
          {
            "title": "TacticalPresenter",
            "description": "`TacticalPresenter`: Reorder sections (Summary → Memo → Options), ensure detailed_analysis always visible"
          },
          {
            "title": "Both presenters now output structured Markdown...",
            "description": "Both presenters now output structured Markdown instead of card-based UI"
          },
          {
            "title": "Complete rewrite of STRATEGIST_SDUI_V3",
            "description": "Complete rewrite of `STRATEGIST_SDUI_V3`:"
          },
          {
            "title": "Identity shift",
            "description": "Identity shift: \"Data Analyst\" → \"Virtual CFO\""
          },
          {
            "title": "quant = Real ledger data (green badge)",
            "description": "`quant` = Real ledger data (green badge)"
          },
          {
            "title": "scout = Market intelligence (blue badge)",
            "description": "`scout` = Market intelligence (blue badge)"
          },
          {
            "title": "calc = Derived calculations (amber badge)",
            "description": "`calc` = Derived calculations (amber badge)"
          },
          {
            "title": "Enforce CFO Decision Memo structure",
            "description": "Enforce CFO Decision Memo structure:"
          },
          {
            "title": "I",
            "description": "I. Strategic Context"
          },
          {
            "title": "II",
            "description": "II. Decision Rationale (Bull Case)"
          },
          {
            "title": "III",
            "description": "III. Risk Analysis (Bear Case)"
          },
          {
            "title": "IV",
            "description": "IV. CFO Verdict"
          },
          {
            "title": "Remove word count limits for simulation queries",
            "description": "Remove word count limits for simulation queries"
          },
          {
            "title": "Explicitly prohibit Emojis",
            "description": "Explicitly prohibit Emojis"
          },
          {
            "title": "`Markdown",
            "description": "`Markdown.tsx`: Parse and render inline citations as colored badges"
          },
          {
            "title": "`TranscriptRow",
            "description": "`TranscriptRow.tsx`: Enhance Impact Analysis sidebar:"
          },
          {
            "title": "Display comprehensive Risk Metrics (concentration,...",
            "description": "Display comprehensive Risk Metrics (concentration, opportunity cost, debt quality)"
          },
          {
            "title": "Show recommendation verdict with color coding",
            "description": "Show recommendation verdict with color coding"
          },
          {
            "title": "Preserve simulation before/after comparison",
            "description": "Preserve simulation before/after comparison"
          },
          {
            "title": "Update `MonteCarloResult",
            "description": "Update `MonteCarloResult.success_rate` to percentage (0-100) instead of decimal"
          },
          {
            "title": "Update BurnRate and SurvivalRunway models for...",
            "description": "Update `BurnRate` and `SurvivalRunway` models for consistency"
          },
          {
            "title": "Relax precision requirements for edge cases",
            "description": "Relax precision requirements for edge cases"
          },
          {
            "title": "All financial data points are now traceable via...",
            "description": "All financial data points are now traceable via inline citations"
          },
          {
            "title": "Decision memos follow institutional-grade structure",
            "description": "Decision memos follow institutional-grade structure"
          },
          {
            "title": "Risk metrics are comprehensively displayed in...",
            "description": "Risk metrics are comprehensively displayed in Impact Analysis sidebar"
          },
          {
            "title": "Users can distinguish between ledger data, market...",
            "description": "Users can distinguish between ledger data, market data, and calculations"
          }
        ]
      }
    ]
  },
  {
    "version": "48fe615",
    "date": "Dec 22, 2025",
    "tags": [
      "Core"
    ],
    "title": "Update font usage and add variable font support",
    "description": "Update font usage and add variable font support",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Introduced @fontsource-variable/inter to...",
            "description": "Introduced `@fontsource-variable/inter` to enhance typography across the frontend."
          },
          {
            "title": "Updated various",
            "description": "Updated various components to reflect the new font settings, ensuring a cohesive design throughout the application."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replaced instances of \"JetBrains Mono\" and...",
            "description": "Replaced instances of \"JetBrains Mono\" and \"Playfair Display\" with \"Inter Variable\" and \"ui-monospace\" for a more consistent and modern font experience."
          },
          {
            "title": "Modified the database file chroma.sqlite3,",
            "description": "Modified the database file `chroma.sqlite3`, indicating a change in the underlying data structure or content."
          }
        ]
      }
    ]
  },
  {
    "version": "3832fae",
    "date": "Dec 23, 2025",
    "tags": [
      "Scout",
      "Agent"
    ],
    "title": "Enable agentic mode for all affordability checks to fix price extraction",
    "description": "This commit fixes a critical issue where affordability queries for non-product items (e.g., trips, experiences) failed to trigger Quant simulation mode, preventing the IMPACT Card from displaying in the frontend.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Enhance Scout price extraction",
            "description": "Enhance Scout price extraction: Add extracted_price and price_breakdown"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "directive_builder",
            "description": "directive_builder.py, enabling agentic mode for ALL affordability_check"
          },
          {
            "title": "intents regardless of entity extraction results",
            "description": "intents regardless of entity extraction results"
          },
          {
            "title": "fields to IntelligencePayload model and...",
            "description": "fields to IntelligencePayload model and SCOUT_SYNTHESIZER prompt"
          },
          {
            "title": "Improve Pipeline price extraction",
            "description": "Improve Pipeline price extraction: Prioritize Scout's direct price field,"
          },
          {
            "title": "fallback to LLM extraction from search results with...",
            "description": "fallback to LLM extraction from search results with better product context"
          },
          {
            "title": "Remove TradeoffWidget",
            "description": "Remove TradeoffWidget: Remove TradeoffWidget rendering from"
          },
          {
            "title": "SimulationPresenter (replaced by existing IMPACT...",
            "description": "SimulationPresenter (replaced by existing IMPACT Card in frontend)"
          },
          {
            "title": "Strengthen Strategist prompt",
            "description": "Strengthen Strategist prompt: Ensure tactical options are always provided"
          },
          {
            "title": "for show_simulation_result and show_tactical_advice...",
            "description": "for show_simulation_result and show_tactical_advice intents"
          },
          {
            "title": "Frontend",
            "description": "Frontend:"
          },
          {
            "title": "Remove TradeoffWidget component",
            "description": "Remove TradeoffWidget component: Delete Tradeoff.tsx and remove from"
          },
          {
            "title": "WidgetRenderer mapping (user explicitly rejected...",
            "description": "WidgetRenderer mapping (user explicitly rejected this widget)"
          },
          {
            "title": "citation parsing in TacticalOptions to properly...",
            "description": "citation parsing in TacticalOptions to properly render [[N]](url) format"
          },
          {
            "title": "Refactor Markdown widget",
            "description": "Refactor Markdown widget: Use shared CitationText component for consistent"
          },
          {
            "title": "citation rendering across widgets",
            "description": "citation rendering across widgets"
          },
          {
            "title": "Root Cause",
            "description": "Root Cause:"
          },
          {
            "title": "Agentic mode was only enabled when validated",
            "description": "Agentic mode was only enabled when validated.products existed, but"
          },
          {
            "title": "EntityExtractor doesn't recognize \"trip\" as a product",
            "description": "EntityExtractor doesn't recognize \"trip\" as a product. This caused:"
          },
          {
            "title": "1",
            "description": "1. x.ai search to return only summaries (no full price data)"
          },
          {
            "title": "2",
            "description": "2. Scout price extraction to fail"
          },
          {
            "title": "3",
            "description": "3. Pipeline fallback extraction to fail"
          },
          {
            "title": "4",
            "description": "4. Quant to use deep_scan instead of simulation mode"
          },
          {
            "title": "5",
            "description": "5. Frontend IMPACT Card to not display"
          },
          {
            "title": "Impact",
            "description": "Impact:"
          },
          {
            "title": "Price extraction works for trips, experiences, and...",
            "description": "Price extraction works for trips, experiences, and other non-product queries"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix agentic mode activation",
            "description": "Fix agentic mode activation: Remove requirement for validated.products in"
          },
          {
            "title": "Fix citation rendering",
            "description": "Fix citation rendering: Extract CitationText component for reuse, fix"
          },
          {
            "title": "Affordability queries now correctly trigger Quant...",
            "description": "Affordability queries now correctly trigger Quant simulation mode"
          },
          {
            "title": "IMPACT Card displays correctly with simulation...",
            "description": "IMPACT Card displays correctly with simulation results (runway, risk, etc.)"
          },
          {
            "title": "Citation rendering fixed in Recommended Actions section",
            "description": "Citation rendering fixed in Recommended Actions section"
          }
        ]
      }
    ]
  },
  {
    "version": "95e5124",
    "date": "Jan 10, 2026",
    "tags": [
      "Chat UI",
      "Chat"
    ],
    "title": "implement liquid glass design system with dynamic floating components",
    "description": "BREAKING CHANGE: Chat interface layout restructured with new component hierarchy",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added TypeScript declarations (GlassSurface.d.ts)",
            "description": "Added TypeScript declarations (`GlassSurface.d.ts`)"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Complete UI overhaul of ChatPage with premium...",
            "description": "Complete UI overhaul of ChatPage with premium \"Liquid Glass\" aesthetic inspired by"
          },
          {
            "title": "modern design systems (Apple VisionOS, React Bits)",
            "description": "modern design systems (Apple VisionOS, React Bits)."
          },
          {
            "title": "FloatingStatusPill",
            "description": "`FloatingStatusPill`: Unified top bar with market ticker + agent status"
          },
          {
            "title": "Dynamic width animation (squeeze on process start,...",
            "description": "Dynamic width animation (squeeze on process start, expand on idle)"
          },
          {
            "title": "Cubic-bezier easing for premium motion feel",
            "description": "Cubic-bezier easing for premium motion feel"
          },
          {
            "title": "Breathing LED indicator with CSS animations",
            "description": "Breathing LED indicator with CSS animations"
          },
          {
            "title": "GradualBlur",
            "description": "`GradualBlur`: Top/bottom content masks for smooth scroll fade effects"
          },
          {
            "title": "Exponential blur distribution",
            "description": "Exponential blur distribution"
          },
          {
            "title": "Configurable strength and opacity",
            "description": "Configurable strength and opacity"
          },
          {
            "title": "LeftNavigation",
            "description": "`LeftNavigation`: Transformed from floating pill to full-height sidebar"
          },
          {
            "title": "Expandable/collapsible (60px ↔ 260px)",
            "description": "Expandable/collapsible (60px ↔ 260px)"
          },
          {
            "title": "User profile section migrated from WealthSidebar",
            "description": "User profile section migrated from WealthSidebar"
          },
          {
            "title": "Sectioned layout",
            "description": "Sectioned layout: Primary Actions → Workspace Nav → User Profile"
          },
          {
            "title": "NavIcon",
            "description": "`NavIcon`: Extended with `expanded` prop for inline labels"
          },
          {
            "title": "Installed GlassSurface from react-bits",
            "description": "Installed `GlassSurface` from react-bits.dev registry"
          },
          {
            "title": "CSS animations",
            "description": "CSS animations: `led-breath-idle`, `led-breath-active`, `ticker-scroll`"
          },
          {
            "title": "MarketIntelligenceStrip (replaced by...",
            "description": "`MarketIntelligenceStrip` (replaced by FloatingStatusPill)"
          },
          {
            "title": "Redundant user profile section in WealthSidebar",
            "description": "Redundant user profile section in WealthSidebar"
          },
          {
            "title": "All glass components share unified parameters for...",
            "description": "All glass components share unified parameters for visual consistency"
          },
          {
            "title": "Animations use `cubic-bezier(0",
            "description": "Animations use `cubic-bezier(0.23, 1, 0.32, 1)` for organic motion"
          },
          {
            "title": "GlassSurface leverages SVG filters for chromatic...",
            "description": "GlassSurface leverages SVG filters for chromatic aberration effects"
          }
        ]
      }
    ]
  },
  {
    "version": "7ee0506",
    "date": "Jan 10, 2026",
    "tags": [
      "Chat UI",
      "Chat"
    ],
    "title": "update GradualBlur properties and enhance LeftNavigation layout",
    "description": "update GradualBlur properties and enhance LeftNavigation layout",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Adjusted GradualBlur component properties for...",
            "description": "Adjusted GradualBlur component properties for improved visual effects: height set to 3rem, exponential blur enabled, strength increased to 5, divCount reduced to 4, and opacity lowered to 0.6."
          },
          {
            "title": "Refactored LeftNavigation",
            "description": "Refactored LeftNavigation component to streamline layout and user experience: reduced collapsed and expanded widths, simplified toggle button functionality, and improved navigation item presentation."
          },
          {
            "title": "Updated NavIcon",
            "description": "Updated NavIcon component styles for better alignment and interaction feedback."
          }
        ]
      }
    ]
  },
  {
    "version": "cb75a56",
    "date": "Jan 10, 2026",
    "tags": [
      "UI"
    ],
    "title": "update dependencies and enhance UI components",
    "description": "update dependencies and enhance UI components",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Updated package-lock.json and...",
            "description": "Updated `package-lock.json` and `package.json` to include new dependencies: `@react-three/fiber`, `@react-three/postprocessing`, `postprocessing`, and `three` for improved 3D rendering capabilities."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Refactored SectionRenderer to...",
            "description": "Refactored `SectionRenderer` to support delayed visibility for sections, enhancing user experience with staggered animations."
          },
          {
            "title": "Improved ChatInput component...",
            "description": "Improved `ChatInput` component with dynamic width handling and a refined input design using `GlassSurface`."
          },
          {
            "title": "Enhanced FloatingStatusPill with...",
            "description": "Enhanced `FloatingStatusPill` with color-coded agent status indicators and improved layout for better visibility."
          },
          {
            "title": "Adjusted LeftNavigation and WealthSidebar for a...",
            "description": "Adjusted `LeftNavigation` and `WealthSidebar` for a more cohesive design and user-friendly navigation experience."
          }
        ]
      }
    ]
  },
  {
    "version": "8d2f515",
    "date": "Jan 10, 2026",
    "tags": [
      "Wealth Sidebar"
    ],
    "title": "enhance financial metrics visualization and add monthly snapshots",
    "description": "enhance financial metrics visualization and add monthly snapshots",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added month-over-month change in net",
            "description": "Added month-over-month change in net worth and historical monthly snapshots for trend visualization."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Integrated Chart.js for a doughnut",
            "description": "Integrated Chart.js for a doughnut chart displaying asset allocation."
          },
          {
            "title": "Refactored UI",
            "description": "Refactored UI components for improved layout and user experience, including updated asset vs. debt ratio display and detailed asset breakdown by category."
          },
          {
            "title": "Enhanced styling for better readability",
            "description": "Enhanced styling for better readability and consistency across financial metrics."
          }
        ]
      }
    ]
  },
  {
    "version": "907e881",
    "date": "Jan 10, 2026",
    "tags": [
      "Chat UI",
      "Chat"
    ],
    "title": "adjust animation durations and typewriter speeds for improved user experience",
    "description": "adjust animation durations and typewriter speeds for improved user experience",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Increased animation duration for FloatingStatusPill...",
            "description": "Increased animation duration for FloatingStatusPill and Liquid Glass Agent Status Button from 700ms to 1200ms for smoother transitions."
          },
          {
            "title": "Slowed down TypewriterText speed from 15 to 35 for...",
            "description": "Slowed down TypewriterText speed from 15 to 35 for a more natural reading pace."
          },
          {
            "title": "Adjusted TypewriterLines lineDelay from 300ms to...",
            "description": "Adjusted TypewriterLines lineDelay from 300ms to 400ms and charSpeed from 10 to 25 for enhanced readability."
          }
        ]
      }
    ]
  },
  {
    "version": "a56b5a8",
    "date": "Jan 11, 2026",
    "tags": [
      "API",
      "Chat"
    ],
    "title": "remove deprecated chat analysis and deep scan functionalities",
    "description": "remove deprecated chat analysis and deep scan functionalities",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Eliminated the deepScan and chatAnalyze methods...",
            "description": "Eliminated the `deepScan` and `chatAnalyze` methods from the `ApiClient` class, streamlining the API client interface."
          },
          {
            "title": "Removed associated types and schemas",
            "description": "Removed associated types and schemas related to chat analysis and deep scan from the codebase."
          },
          {
            "title": "Updated API hooks to reflect",
            "description": "Updated API hooks to reflect the removal of these functionalities, ensuring cleaner and more maintainable code."
          },
          {
            "title": "Adjusted related documentation and comments to...",
            "description": "Adjusted related documentation and comments to align with the current API structure."
          }
        ]
      }
    ]
  },
  {
    "version": "fcf705b",
    "date": "Jan 11, 2026",
    "tags": [
      "API",
      "Chat"
    ],
    "title": "remove deprecated endpoints and streamline chat streaming functionality",
    "description": "remove deprecated endpoints and streamline chat streaming functionality",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Adjusted related components and types to align with...",
            "description": "Adjusted related components and types to align with the new API structure, improving overall code quality and reducing technical debt."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Eliminated outdated endpoints related to deep scan...",
            "description": "Eliminated outdated endpoints related to deep scan and chat streaming from the API schema, enhancing clarity and maintainability."
          },
          {
            "title": "Updated request and response schemas to refle...",
            "description": "Updated request and response schemas to reflect the removal of deprecated features, ensuring a cleaner API interface."
          },
          {
            "title": "Enhanced documentation to accurately represent",
            "description": "Enhanced documentation to accurately represent the current state of the API."
          }
        ]
      }
    ]
  },
  {
    "version": "e8d15a3",
    "date": "Jan 11, 2026",
    "tags": [
      "Core"
    ],
    "title": "implement intent-driven architecture and optimize citation system",
    "description": "BREAKING CHANGE: Remove SDUI architecture, migrate to Intent -> Taxonomy -> OutputSchema flow",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add RESPONSE_TYPE_WIDGETS mapping to contracts",
            "description": "Add RESPONSE_TYPE_WIDGETS mapping to contracts.py"
          },
          {
            "title": "Add get_widget_spec() helper to taxonomy",
            "description": "Add get_widget_spec() helper to taxonomy.py"
          },
          {
            "title": "Frontend updated to use new endpoint path",
            "description": "Frontend updated to use new endpoint path"
          },
          {
            "title": "Add explicit WHAT TO CITE vs WHAT NOT TO CITE...",
            "description": "Add explicit WHAT TO CITE vs WHAT NOT TO CITE guidelines"
          },
          {
            "title": "Frontend must use new endpoint",
            "description": "Frontend must use new endpoint: /agents/analyze/stream"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Remove dual LLM decision layer (IntentClassifier +...",
            "description": "Remove dual LLM decision layer (IntentClassifier + Strategist display_intent)"
          },
          {
            "title": "Establish single-source Intent -> Taxonomy ->...",
            "description": "Establish single-source Intent -> Taxonomy -> OutputSchema -> Strategist -> Presenter flow"
          },
          {
            "title": "Strategist now generates content only, no UI decisions",
            "description": "Strategist now generates content only, no UI decisions"
          },
          {
            "title": "Presenter routing based on ResponseType enum...",
            "description": "Presenter routing based on ResponseType enum instead of display_intent strings"
          },
          {
            "title": "Taxonomy now drives widget selection via output_schema",
            "description": "Taxonomy now drives widget selection via output_schema"
          },
          {
            "title": "Merge deep_scan_sdui() into deep_scan() with...",
            "description": "Merge deep_scan_sdui() into deep_scan() with required_agents support"
          },
          {
            "title": "Update ExecutionPlan to include full Intent object",
            "description": "Update ExecutionPlan to include full Intent object"
          },
          {
            "title": "Pipeline now conditionally calls agents based on...",
            "description": "Pipeline now conditionally calls agents based on required_agents"
          },
          {
            "title": "Pass output_schema directly to Strategist",
            "description": "Pass output_schema directly to Strategist"
          },
          {
            "title": "Remove DisplayIntent type and display_intent field...",
            "description": "Remove DisplayIntent type and display_intent field from StrategistOutput"
          },
          {
            "title": "Rename StrategistOutputV2 -> StrategistOutput",
            "description": "Rename StrategistOutputV2 -> StrategistOutput"
          },
          {
            "title": "Update synthesize() to accept output_schema",
            "description": "Update synthesize() to accept output_schema: ResponseType parameter"
          },
          {
            "title": "Remove synthesize_sdui() and related fallback methods",
            "description": "Remove synthesize_sdui() and related fallback methods"
          },
          {
            "title": "Remove display_intent from Strategist prompt system",
            "description": "Remove display_intent from Strategist prompt system"
          },
          {
            "title": "Update PresenterRouter to use route_by_schema() method",
            "description": "Update PresenterRouter to use route_by_schema() method"
          },
          {
            "title": "Consolidate metric/expense/cashflow/fallback...",
            "description": "Consolidate metric/expense/cashflow/fallback presenters into GeneralPresenter"
          },
          {
            "title": "Presenter routing now uses ResponseType enum mapping",
            "description": "Presenter routing now uses ResponseType enum mapping"
          },
          {
            "title": "Delete legacy SDUI files and code",
            "description": "Delete legacy SDUI files and code"
          },
          {
            "title": "Remove widget_registry",
            "description": "Remove widget_registry.py (replaced by RESPONSE_TYPE_WIDGETS)"
          },
          {
            "title": "Clean up unused display_intent references",
            "description": "Clean up unused display_intent references"
          },
          {
            "title": "Update API endpoints",
            "description": "Update API endpoints: /agents/sdui/analyze -> /agents/analyze"
          },
          {
            "title": "Remove SDUI naming conventions",
            "description": "Remove SDUI naming conventions"
          },
          {
            "title": "Strict citation format enforcement",
            "description": "Strict citation format enforcement: only match [[label:value:quant|calc|scout]]"
          },
          {
            "title": "Remove 2-part citation support ([[value",
            "description": "Remove 2-part citation support ([[value:source]]) to prevent false positives"
          },
          {
            "title": "Only numeric values are highlighted as citations",
            "description": "Only numeric values are highlighted as citations"
          },
          {
            "title": "Emphasize only numeric values require citation format",
            "description": "Emphasize only numeric values require citation format"
          },
          {
            "title": "Prohibit parenthetical source notes like \"(source",
            "description": "Prohibit parenthetical source notes like \"(source: HKD100000)\""
          },
          {
            "title": "Require strict 3-part format",
            "description": "Require strict 3-part format: [[label:value:source]]"
          },
          {
            "title": "Update synthesis",
            "description": "Update synthesis.py prompt registry to match agent.py instructions"
          },
          {
            "title": "Mandate markdown formatting with bold section...",
            "description": "Mandate markdown formatting with bold section headers on separate lines"
          },
          {
            "title": "Require 2-4 substantive sentences per section (I-IV)",
            "description": "Require 2-4 substantive sentences per section (I-IV)"
          },
          {
            "title": "Increase max_tokens from 2048 to 4096 for detailed...",
            "description": "Increase max_tokens from 2048 to 4096 for detailed responses"
          },
          {
            "title": "Ensure consistent formatting across agent",
            "description": "Ensure consistent formatting across agent.py and synthesis.py"
          },
          {
            "title": "Remove X-Trace-Id header (conflicts with Firefly...",
            "description": "Remove X-Trace-Id header (conflicts with Firefly III UUID format requirements)"
          },
          {
            "title": "Rely on standard W3C traceparent header via...",
            "description": "Rely on standard W3C traceparent header via OpenTelemetry auto-instrumentation"
          },
          {
            "title": "Estimated time savings",
            "description": "Estimated time savings:"
          },
          {
            "title": "Simple queries",
            "description": "Simple queries: ~45s (64% reduction) - no Strategist display_intent call"
          },
          {
            "title": "Complex queries",
            "description": "Complex queries: ~40s (33% reduction) - conditional agent execution"
          },
          {
            "title": "Citation format now strictly enforced",
            "description": "Citation format now strictly enforced: only [[label:value:quant|calc|scout]]"
          },
          {
            "title": "Non-numeric text will not be highlighted as citations",
            "description": "Non-numeric text will not be highlighted as citations"
          },
          {
            "title": "All presenters consolidated into GeneralPresenter...",
            "description": "All presenters consolidated into GeneralPresenter for non-tactical responses"
          },
          {
            "title": "vestry/presentation/presenters/metric_presenter",
            "description": "vestry/presentation/presenters/metric_presenter.py"
          },
          {
            "title": "vestry/presentation/presenters/expense_presenter",
            "description": "vestry/presentation/presenters/expense_presenter.py"
          },
          {
            "title": "vestry/presentation/presenters/cashflow_presenter",
            "description": "vestry/presentation/presenters/cashflow_presenter.py"
          },
          {
            "title": "vestry/presentation/presenters/fallback_presenter",
            "description": "vestry/presentation/presenters/fallback_presenter.py"
          },
          {
            "title": "vestry/presentation/schemas/widget_registry",
            "description": "vestry/presentation/schemas/widget_registry.py"
          },
          {
            "title": "vestry/agents/strategist/agent",
            "description": "vestry/agents/strategist/agent.py"
          },
          {
            "title": "vestry/agents/strategist/models",
            "description": "vestry/agents/strategist/models.py"
          },
          {
            "title": "vestry/prompts/strategist/synthesis",
            "description": "vestry/prompts/strategist/synthesis.py"
          },
          {
            "title": "vestry/application/services/pipeline",
            "description": "vestry/application/services/pipeline.py"
          },
          {
            "title": "vestry/presentation/presenters/router",
            "description": "vestry/presentation/presenters/router.py"
          },
          {
            "title": "vestry/presentation/routers/agents",
            "description": "vestry/presentation/routers/agents.py"
          },
          {
            "title": "frontend/src/pages/ChatPage/ChatPage",
            "description": "frontend/src/pages/ChatPage/ChatPage.tsx"
          },
          {
            "title": "frontend/src/components/widgets/CitationText",
            "description": "frontend/src/components/widgets/CitationText.tsx"
          },
          {
            "title": "vestry/infrastructure/repositories/firefly",
            "description": "vestry/infrastructure/repositories/firefly.py"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Non-numeric text no longer incorrectly highlighted",
            "description": "Non-numeric text no longer incorrectly highlighted"
          },
          {
            "title": "Fix account_type parameter",
            "description": "Fix account_type parameter: liabilities -> liability (singular)"
          }
        ]
      }
    ]
  },
  {
    "version": "ae10d9b",
    "date": "Jan 26, 2026",
    "tags": [
      "Frontend",
      "Performance"
    ],
    "title": "improve accessibility, performance, and UX compliance",
    "description": "CRITICAL: Performance Optimizations",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add aria-labels to all icon-only buttons (ChatInput...",
            "description": "Add aria-labels to all icon-only buttons (ChatInput send button)"
          },
          {
            "title": "Add aria-label to form inputs without visible labels",
            "description": "Add aria-label to form inputs without visible labels"
          },
          {
            "title": "Add aria-hidden=\"true\" to decorative icons (Check,...",
            "description": "Add aria-hidden=\"true\" to decorative icons (Check, Globe, ArrowUp)"
          },
          {
            "title": "Implement focus-visible styles for all interactive...",
            "description": "Implement focus-visible styles for all interactive elements"
          },
          {
            "title": "Add autocomplete=\"off\" to prevent password manager...",
            "description": "Add autocomplete=\"off\" to prevent password manager interference"
          },
          {
            "title": "Add try-catch wrappers for localStorage access",
            "description": "Add try-catch wrappers for localStorage access"
          },
          {
            "title": "Create getStorageItem/setStorageItem helper functions",
            "description": "Create getStorageItem/setStorageItem helper functions"
          },
          {
            "title": "Add prefers-reduced-motion media query support",
            "description": "Add prefers-reduced-motion media query support"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Combine fetchInitialMetrics and fetchMarketData...",
            "description": "Combine fetchInitialMetrics and fetchMarketData into single useEffect"
          },
          {
            "title": "Use Promise",
            "description": "Use Promise.allSettled for parallel execution"
          },
          {
            "title": "Reduces initial load time by ~50%",
            "description": "Reduces initial load time by ~50%"
          },
          {
            "title": "HIGH",
            "description": "HIGH: Accessibility Improvements"
          },
          {
            "title": "Button and Input components now have visible focus...",
            "description": "Button and Input components now have visible focus rings"
          },
          {
            "title": "MEDIUM",
            "description": "MEDIUM: Error Handling & User Preferences"
          },
          {
            "title": "Prevents crashes in incognito/private browsing mode",
            "description": "Prevents crashes in incognito/private browsing mode"
          },
          {
            "title": "Respects user's motion preferences",
            "description": "Respects user's motion preferences"
          },
          {
            "title": "Disables animations when reduced motion is preferred",
            "description": "Disables animations when reduced motion is preferred"
          },
          {
            "title": "Maintains content visibility without animation",
            "description": "Maintains content visibility without animation"
          },
          {
            "title": "LOW",
            "description": "LOW: Typography & Polish"
          },
          {
            "title": "Replace \"",
            "description": "Replace \"...\" with proper ellipsis \"…\" in all user-facing text"
          },
          {
            "title": "Loading states, placeholders, and agent action messages",
            "description": "Loading states, placeholders, and agent action messages"
          },
          {
            "title": "Improves typographic consistency",
            "description": "Improves typographic consistency"
          },
          {
            "title": "Files changed",
            "description": "Files changed:"
          },
          {
            "title": "pages/ChatPage/ChatInput",
            "description": "pages/ChatPage/ChatInput.tsx (accessibility, typography)"
          },
          {
            "title": "pages/ChatPage/TranscriptRow",
            "description": "pages/ChatPage/TranscriptRow.tsx (aria-hidden, typography)"
          },
          {
            "title": "components/ui/Button",
            "description": "components/ui/Button.tsx (focus styles)"
          },
          {
            "title": "components/ui/Input",
            "description": "components/ui/Input.tsx (focus styles, autocomplete)"
          },
          {
            "title": "hooks/useApi",
            "description": "hooks/useApi.ts (localStorage error handling)"
          },
          {
            "title": "index",
            "description": "index.css (prefers-reduced-motion support)"
          },
          {
            "title": "Complies with",
            "description": "Complies with:"
          },
          {
            "title": "Web Interface Guidelines (Vercel)",
            "description": "Web Interface Guidelines (Vercel)"
          },
          {
            "title": "React Best Practices (Vercel Engineering)",
            "description": "React Best Practices (Vercel Engineering)"
          },
          {
            "title": "WCAG 2",
            "description": "WCAG 2.1 accessibility standards"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix API waterfall in ChatPage by parallelizing...",
            "description": "Fix API waterfall in ChatPage by parallelizing initial data fetches"
          },
          {
            "title": "Fix keyboard navigation (Enter key handling with...",
            "description": "Fix keyboard navigation (Enter key handling with Shift support)"
          },
          {
            "title": "pages/ChatPage/ChatPage",
            "description": "pages/ChatPage/ChatPage.tsx (API waterfall fix)"
          },
          {
            "title": "Multiple component files (typography fixes)",
            "description": "Multiple component files (typography fixes)"
          }
        ]
      }
    ]
  },
  {
    "version": "27bc776",
    "date": "Jan 26, 2026",
    "tags": [
      "Core"
    ],
    "title": "update financial metrics handling and improve CSV import logic",
    "description": "update financial metrics handling and improve CSV import logic",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Updated the Firefly importer to",
            "description": "Updated the Firefly importer to create accounts with opening balances and streamline transaction imports."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Adjusted the handling of monthly burn rates in the...",
            "description": "Adjusted the handling of monthly burn rates in the WealthSidebar and QuantPage to use actual values from runway calculations instead of historical averages."
          },
          {
            "title": "Enhanced the CSV importer to",
            "description": "Enhanced the CSV importer to parse and process transactions more effectively, including improved error handling and metadata parsing."
          },
          {
            "title": "Refactored the CashFlowEngine to include",
            "description": "Refactored the CashFlowEngine to include yearly paths for Monte Carlo simulations, providing better insights into financial projections."
          },
          {
            "title": "Files changed",
            "description": "Files changed:"
          },
          {
            "title": "Updated .cursorignore to exclude unnecessary",
            "description": "Updated .cursorignore to exclude unnecessary data files."
          },
          {
            "title": "Modified frontend",
            "description": "Modified frontend components for better financial metric accuracy."
          },
          {
            "title": "Enhanced CSV import",
            "description": "Enhanced CSV import logic in scripts/firefly/csv_importer.py."
          },
          {
            "title": "Improved transaction processing and account",
            "description": "Improved transaction processing and account creation in the Firefly importer."
          },
          {
            "title": "This refactor aims to enhance the accuracy of...",
            "description": "This refactor aims to enhance the accuracy of financial metrics and streamline the import process for better user experience and data integrity."
          }
        ]
      }
    ]
  },
  {
    "version": "63a183f",
    "date": "Jan 27, 2026",
    "tags": [
      "Transactions",
      "UI"
    ],
    "title": "add full CRUD transaction management with React UI",
    "description": "Implement complete transaction management feature for daily bookkeeping:",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add create, update, delete operations to...",
            "description": "Add create, update, delete operations to FireflyTransactionRepository"
          },
          {
            "title": "Add accounts retrieval by transaction type (asset,...",
            "description": "Add accounts retrieval by transaction type (asset, expense, revenue)"
          },
          {
            "title": "Create categories router with CRUD endpoints",
            "description": "Create categories router with CRUD endpoints"
          },
          {
            "title": "Add Pydantic schemas for transaction requests/responses",
            "description": "Add Pydantic schemas for transaction requests/responses"
          },
          {
            "title": "Create TransactionsPage with period selector and...",
            "description": "Create TransactionsPage with period selector and transaction list"
          },
          {
            "title": "Add TransactionCard, TransactionList, and...",
            "description": "Add TransactionCard, TransactionList, and QuickAddForm components"
          },
          {
            "title": "Implement API layer with TanStack Query hooks for...",
            "description": "Implement API layer with TanStack Query hooks for transactions"
          },
          {
            "title": "Add DatePicker and Select UI components",
            "description": "Add DatePicker and Select UI components"
          },
          {
            "title": "Add dev token fallback in API fetcher for...",
            "description": "Add dev token fallback in API fetcher for development mode"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Extend transactions router with POST, PUT, DELETE...",
            "description": "Extend transactions router with POST, PUT, DELETE endpoints"
          },
          {
            "title": "Frontend",
            "description": "Frontend:"
          },
          {
            "title": "Configure QueryClientProvider in App",
            "description": "Configure QueryClientProvider in App.tsx with default options"
          }
        ]
      }
    ]
  },
  {
    "version": "a3cc302",
    "date": "Jan 27, 2026",
    "tags": [
      "Firefly"
    ],
    "title": "enhance transaction fetching with pagination support",
    "description": "enhance transaction fetching with pagination support",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added pagination parameters (limit and",
            "description": "Added pagination parameters (limit and max_pages) to the transaction fetching method in FireflyTransactionRepository."
          },
          {
            "title": "Implemented loop to handle multiple",
            "description": "Implemented a loop to handle multiple pages of results, improving data retrieval efficiency."
          },
          {
            "title": "Added error logging for failed",
            "description": "Added error logging for failed fetch attempts and checks for empty data responses to ensure robustness."
          }
        ]
      }
    ]
  },
  {
    "version": "e5cab6f",
    "date": "Jan 27, 2026",
    "tags": [
      "Transactions",
      "Backend"
    ],
    "title": "increase backend limit and enhance transaction list handling",
    "description": "increase backend limit and enhance transaction list handling",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Adjusted frontend components to reflect the new...",
            "description": "Adjusted frontend components to reflect the new limit, ensuring proper pagination and data retrieval for monthly views."
          },
          {
            "title": "Enhanced the QuickAddForm to allow",
            "description": "Enhanced the QuickAddForm to allow decimal input for transaction amounts, improving user experience."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated the backend limit for",
            "description": "Updated the backend limit for transaction fetching from 100 to 500 to accommodate larger datasets."
          },
          {
            "title": "Refactored date handling in TransactionList",
            "description": "Refactored date handling in TransactionList to format dates in local timezone, avoiding UTC conversion issues."
          }
        ]
      }
    ]
  },
  {
    "version": "d58879b",
    "date": "Jan 27, 2026",
    "tags": [
      "Frontend"
    ],
    "title": "enhance layout and improve date handling in forms",
    "description": "enhance layout and improve date handling in forms",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added GlobalNav",
            "description": "Added GlobalNav component to App.tsx for consistent navigation across pages."
          },
          {
            "title": "Updated QuickAddForm to use local",
            "description": "Updated QuickAddForm to use local date formatting, improving accuracy in date handling."
          },
          {
            "title": "Adjusted padding in various pages to accommodate...",
            "description": "Adjusted padding in various pages to accommodate the new navigation layout, ensuring a cohesive design."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Changed tags input to a",
            "description": "Changed tags input to a dropdown selector for better user experience and consistency."
          },
          {
            "title": "Refactored category selection to prevent",
            "description": "Refactored category selection to prevent layout shifts and improve accessibility."
          }
        ]
      }
    ]
  },
  {
    "version": "ea4d27a",
    "date": "Jan 28, 2026",
    "tags": [
      "Quant",
      "API"
    ],
    "title": "piggy banks API + dashboard UI overhaul + quant enhancements",
    "description": "piggy banks API + dashboard UI overhaul + quant enhancements",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add PiggyBank and PiggyBankEvent domain entities",
            "description": "Add PiggyBank and PiggyBankEvent domain entities"
          },
          {
            "title": "Implement FireflyPiggyBankRepository with Firefly...",
            "description": "Implement FireflyPiggyBankRepository with Firefly III API integration"
          },
          {
            "title": "Create REST endpoints",
            "description": "Create REST endpoints: CRUD + money add/remove operations"
          },
          {
            "title": "Add new NetWorthTrendChart component",
            "description": "Add new NetWorthTrendChart component"
          },
          {
            "title": "Add categories endpoints",
            "description": "Add categories endpoints"
          },
          {
            "title": "Add Zod validation schemas for runtime safety",
            "description": "Add Zod validation schemas for runtime safety"
          },
          {
            "title": "Quant Agent",
            "description": "Enhance reports.py with additional metrics"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Follow Clean Architecture",
            "description": "Follow Clean Architecture: Domain → Infrastructure → Presentation"
          },
          {
            "title": "Refactor all dashboard components with improved styling",
            "description": "Refactor all dashboard components with improved styling:"
          },
          {
            "title": "BreakdownPanel, CashFlowChart, InsightsPanel",
            "description": "BreakdownPanel, CashFlowChart, InsightsPanel"
          },
          {
            "title": "MonteCarloChart, NetWorthCard, StressTestChart",
            "description": "MonteCarloChart, NetWorthCard, StressTestChart"
          },
          {
            "title": "Enhance Quant page layout and data visualization",
            "description": "Enhance Quant page layout and data visualization"
          },
          {
            "title": "Update Card component styling",
            "description": "Update Card component styling"
          },
          {
            "title": "Regenerate TypeScript types from OpenAPI spec",
            "description": "Regenerate TypeScript types from OpenAPI spec"
          },
          {
            "title": "Expand transaction model types",
            "description": "Expand transaction model types"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Minor Fixes",
            "description": "Update SystemError, ChatInput, TransactionsPage components"
          }
        ]
      }
    ]
  },
  {
    "version": "b3623fe",
    "date": "Jan 29, 2026",
    "tags": [
      "Savings",
      "Firefly"
    ],
    "title": "add piggy bank management with Firefly III v2 integration",
    "description": "add piggy bank management with Firefly III v2 integration",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add SavingsPage route with navigation in GlobalNav",
            "description": "Add SavingsPage route with navigation in GlobalNav"
          },
          {
            "title": "Implement full CRUD operations for piggy banks in...",
            "description": "Implement full CRUD operations for piggy banks in backend repository"
          },
          {
            "title": "Parse event dates from multiple possible fields...",
            "description": "Parse event dates from multiple possible fields (date, created_at)"
          },
          {
            "title": "Add framer-motion dependency and TextShimmer...",
            "description": "Add framer-motion dependency and TextShimmer component for chat UI"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Handle accounts array structure for...",
            "description": "Handle accounts array structure for account_id/account_name extraction"
          },
          {
            "title": "Update current_amount via accounts payload (not...",
            "description": "Update current_amount via accounts payload (not direct field)"
          },
          {
            "title": "Generate frontend API types and Zod schemas for...",
            "description": "Generate frontend API types and Zod schemas for piggy bank endpoints"
          },
          {
            "title": "Remove global custom scrollbar styles to prevent...",
            "description": "Remove global custom scrollbar styles to prevent layout shift on page navigation"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix Firefly III v2 API compatibility",
            "description": "Fix Firefly III v2 API compatibility:"
          }
        ]
      }
    ]
  },
  {
    "version": "9124688",
    "date": "Jan 30, 2026",
    "tags": [
      "Orchestrator",
      "RAG"
    ],
    "title": "migrate to RAG + MCP tool-driven architecture",
    "description": "BREAKING CHANGE: Replace static Intent-Directive orchestrator with dynamic RAG-based tool selection. Convert Quant and Scout from service pattern to MCP server pattern.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Implement PostgreSQL + pgvector for tool...",
            "description": "Implement PostgreSQL + pgvector for tool description retrieval"
          },
          {
            "title": "scripts/sql/001_create_rag_tables",
            "description": "scripts/sql/001_create_rag_tables.sql: pgvector schema migration"
          },
          {
            "title": "Add",
            "description": "Add: asyncpg, pgvector, langchain, langchain-openai"
          },
          {
            "title": "Implements Phase 1-3 of RAG-MCP architecture...",
            "description": "Implements Phase 1-3 of RAG-MCP architecture transformation."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replace IntentClassifier + DirectiveBuilder with...",
            "description": "Replace IntentClassifier + DirectiveBuilder with LangChain Agent"
          },
          {
            "title": "Convert Quant Agent to MCP server (17+ tools exposed)",
            "description": "Convert Quant Agent to MCP server (17+ tools exposed)"
          },
          {
            "title": "Convert Scout Agent to MCP server (5 tools exposed)",
            "description": "Convert Scout Agent to MCP server (5 tools exposed)"
          },
          {
            "title": "Simplify PipelineService",
            "description": "Simplify PipelineService: Orchestrator -> Guardian -> Strategist"
          },
          {
            "title": "vestry/infrastructure/rag/",
            "description": "vestry/infrastructure/rag/: Async pgvector RAG store (Voyage AI embeddings)"
          },
          {
            "title": "vestry/infrastructure/clients/langchain_llm",
            "description": "vestry/infrastructure/clients/langchain_llm.py: x.ai LangChain adapter"
          },
          {
            "title": "vestry/mcp_servers/quant/",
            "description": "vestry/mcp_servers/quant/: Quant MCP server wrapping QuantAgent"
          },
          {
            "title": "vestry/mcp_servers/scout/",
            "description": "vestry/mcp_servers/scout/: Scout MCP server wrapping ScoutAgent"
          },
          {
            "title": "vestry/orchestrator/agent",
            "description": "vestry/orchestrator/agent.py: RAG-based tool planner"
          },
          {
            "title": "vestry/orchestrator/rag_retriever",
            "description": "vestry/orchestrator/rag_retriever.py: Tool retrieval from pgvector"
          },
          {
            "title": "vestry/orchestrator/tools",
            "description": "vestry/orchestrator/tools.py: MCP tool router"
          },
          {
            "title": "Query -> RAG retrieves tools -> LLM plans calls ->...",
            "description": "Query -> RAG retrieves tools -> LLM plans calls -> MCP tools execute"
          },
          {
            "title": "-> Guardian validates -> Strategist synthesizes ->...",
            "description": "-> Guardian validates -> Strategist synthesizes -> Response"
          },
          {
            "title": "orchestrator",
            "description": "orchestrator.py, taxonomy.py, intent_classifier.py, directive_builder.py"
          },
          {
            "title": "entity_extractor",
            "description": "entity_extractor.py, entity_validator.py, quick_reply.py"
          },
          {
            "title": "graphs/ (rsu_graph, buyrent_graph, state)",
            "description": "graphs/ (rsu_graph, buyrent_graph, state)"
          },
          {
            "title": "Remove",
            "description": "Remove: chromadb"
          }
        ]
      }
    ]
  },
  {
    "version": "4dd0273",
    "date": "Jan 30, 2026",
    "tags": [
      "Memory"
    ],
    "title": "implement conversation history memory system",
    "description": "Phase 4: Add session-based conversation memory and success case learning to enable context continuity across multi-turn conversations.",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "MemoryService",
            "description": "MemoryService: Session-based + semantic retrieval from rag_conversations"
          },
          {
            "title": "Interaction/MemoryContext models for memory data...",
            "description": "Interaction/MemoryContext models for memory data structures"
          },
          {
            "title": "rag_conversations table with session_id index and...",
            "description": "rag_conversations table with session_id index and vector search"
          },
          {
            "title": "Key features",
            "description": "Key features:"
          },
          {
            "title": "Session history retrieval (exact match on session_id)",
            "description": "Session history retrieval (exact match on session_id)"
          },
          {
            "title": "Cross-session semantic search for similar past queries",
            "description": "Cross-session semantic search for similar past queries"
          },
          {
            "title": "Automatic success case storage (confidence >= 0",
            "description": "Automatic success case storage (confidence >= 0.8) to rag_documents"
          },
          {
            "title": "Memory context injection into Orchestrator prompts",
            "description": "Memory context injection into Orchestrator prompts"
          },
          {
            "title": "Integration points",
            "description": "Integration points:"
          },
          {
            "title": "PipelineService",
            "description": "PipelineService: Memory retrieval before orchestration, storage after"
          },
          {
            "title": "ChatStreamRequest",
            "description": "ChatStreamRequest: session_id field with UUID default"
          },
          {
            "title": "DI wiring",
            "description": "DI wiring: MemoryService + RagStore singletons in providers"
          }
        ]
      }
    ]
  },
  {
    "version": "ffdc2a3",
    "date": "Jan 31, 2026",
    "tags": [
      "Memory",
      "Strategist"
    ],
    "title": "integrate conversation context into Strategist for follow-up handling",
    "description": "integrate conversation context into Strategist for follow-up handling",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add conversation history section to Strategist user...",
            "description": "Add conversation history section to Strategist user prompt"
          },
          {
            "title": "Add CRITICAL section requiring quant_deep_scan for...",
            "description": "Add CRITICAL section requiring quant_deep_scan for money questions"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Pass memory_context to Strategist",
            "description": "Pass memory_context to Strategist.synthesize() enabling contextual responses"
          },
          {
            "title": "Update IStrategistAgent interface with...",
            "description": "Update IStrategistAgent interface with memory_context parameter"
          },
          {
            "title": "Frontend",
            "description": "Frontend: persist session_id across requests for memory continuity"
          },
          {
            "title": "refactor(orchestrator)",
            "description": "refactor(orchestrator): remove automatic tool calls for cleaner architecture"
          },
          {
            "title": "Remove default quant_get_accounts call on every request",
            "description": "Remove default quant_get_accounts call on every request"
          },
          {
            "title": "Remove fallback to quant_deep_scan when no tools...",
            "description": "Remove fallback to quant_deep_scan when no tools planned"
          },
          {
            "title": "Tools now only execute when LLM explicitly decides...",
            "description": "Tools now only execute when LLM explicitly decides they're needed"
          },
          {
            "title": "Aligns behavior with Scout MCP (no implicit tool calls)",
            "description": "Aligns behavior with Scout MCP (no implicit tool calls)"
          },
          {
            "title": "Use or fallback instead of `",
            "description": "Use `or` fallback instead of `.get(key, default)` for tactical_options"
          },
          {
            "title": "Prevents ValidationError when LLM returns...",
            "description": "Prevents ValidationError when LLM returns {\"tactical_options\": null}"
          },
          {
            "title": "docs(prompts)",
            "description": "docs(prompts): improve tool selection guidance for financial queries"
          },
          {
            "title": "Clarify quant_get_accounts returns names only, not...",
            "description": "Clarify quant_get_accounts returns names only, not amounts"
          },
          {
            "title": "Escape JSON braces in schema template to prevent...",
            "description": "Escape JSON braces in schema template to prevent prompt injection"
          },
          {
            "title": "Simplify memory context instructions to avoid...",
            "description": "Simplify memory context instructions to avoid skipping necessary tools"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "fix(strategist)",
            "description": "fix(strategist): handle explicit null values from LLM responses"
          }
        ]
      }
    ]
  },
  {
    "version": "8efd8ed",
    "date": "Jan 31, 2026",
    "tags": [
      "Chat",
      "UI"
    ],
    "title": "enhance chat session management and UI improvements",
    "description": "enhance chat session management and UI improvements",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added session management",
            "description": "Added session management features in ChatPage, allowing users to select and create new chat sessions."
          },
          {
            "title": "Refactored layout structure in ChatPage",
            "description": "Refactored layout structure in ChatPage to accommodate new session sidebar and enhance overall user experience."
          },
          {
            "title": "Introduced a new method in",
            "description": "Introduced a new method in AnalysisService to retrieve active session IDs, enhancing backend capabilities."
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Updated ChatInput",
            "description": "Updated ChatInput component for improved layout and responsiveness."
          },
          {
            "title": "Improved styling consistency across TranscriptRow",
            "description": "Improved styling consistency across TranscriptRow for better readability."
          }
        ]
      }
    ]
  },
  {
    "version": "95bb248",
    "date": "Jan 31, 2026",
    "tags": [
      "Chat"
    ],
    "title": "refactor triptych layout with independent scrolling columns",
    "description": "LAYOUT ARCHITECTURE",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Implement three-column triptych layout with...",
            "description": "Implement three-column triptych layout with independent scroll contexts"
          },
          {
            "title": "Add GradualBlur effect at top of chat transcript area",
            "description": "Add GradualBlur effect at top of chat transcript area"
          },
          {
            "title": "Maintain bottom-aligned messages for new sessions...",
            "description": "Maintain bottom-aligned messages for new sessions (flex spacer)"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Each column (sessions, chat, wealth sidebar) now...",
            "description": "Each column (sessions, chat, wealth sidebar) now scrolls independently"
          },
          {
            "title": "UI/UX IMPROVEMENTS",
            "description": "UI/UX IMPROVEMENTS"
          },
          {
            "title": "Restore floating pill input with gradient...",
            "description": "Restore floating pill input with gradient transparency overlay"
          },
          {
            "title": "TYPOGRAPHY CONSISTENCY",
            "description": "TYPOGRAPHY CONSISTENCY"
          },
          {
            "title": "Align chat page typography with Transactions page...",
            "description": "Align chat page typography with Transactions page (Swiss Style)"
          },
          {
            "title": "Replace font-bold with font-mono for labels and...",
            "description": "Replace font-bold with font-mono for labels and metadata"
          },
          {
            "title": "Standardize uppercase tracking and zinc-400 color...",
            "description": "Standardize uppercase tracking and zinc-400 color scheme"
          },
          {
            "title": "Remove conflicting sticky positioning from...",
            "description": "Remove conflicting sticky positioning from MarketIntelligenceStrip"
          },
          {
            "title": "Delete unused FloatingStatusPill component",
            "description": "Delete unused FloatingStatusPill component"
          },
          {
            "title": "BACKEND (RAG/Memory)",
            "description": "BACKEND (RAG/Memory)"
          },
          {
            "title": "Enhance conversation context handling in pipeline",
            "description": "Enhance conversation context handling in pipeline"
          },
          {
            "title": "Update agent interfaces and memory models",
            "description": "Update agent interfaces and memory models"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix page height overflow issue when loading long...",
            "description": "Fix page height overflow issue when loading long conversation history"
          },
          {
            "title": "Resolve input box displacement bug during content...",
            "description": "Resolve input box displacement bug during content expansion"
          },
          {
            "title": "Account for fixed GlobalNav (48px) with proper padding",
            "description": "Account for fixed GlobalNav (48px) with proper padding"
          },
          {
            "title": "BUG FIXES",
            "description": "BUG FIXES"
          },
          {
            "title": "Fix currency symbol display (¥ → $) in...",
            "description": "Fix currency symbol display (¥ → $) in WealthSidebar tooltips"
          },
          {
            "title": "Simplify ChatSessionSidebar layout (remove internal...",
            "description": "Simplify ChatSessionSidebar layout (remove internal fixed height)"
          }
        ]
      }
    ]
  },
  {
    "version": "22c19cf",
    "date": "Jan 31, 2026",
    "tags": [
      "UI"
    ],
    "title": "unify typography system and add custom SF-style icon library",
    "description": "TYPOGRAPHY UNIFICATION",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Create `Icons",
            "description": "Create `Icons.tsx` with SF Symbols-inspired SVG components"
          },
          {
            "title": "Implement consistent 1",
            "description": "Implement consistent 1.5px stroke weight matching Apple design language"
          },
          {
            "title": "ChatSessionSidebar",
            "description": "ChatSessionSidebar: Add search filter, improve session list UX with"
          },
          {
            "title": "WealthSidebar",
            "description": "WealthSidebar: Add icons to all metric labels (Net Worth, Burn, Savings,"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Remove all-caps styling from labels and headings...",
            "description": "Remove all-caps styling from labels and headings across ChatPage"
          },
          {
            "title": "Normalize letter-spacing by replacing...",
            "description": "Normalize letter-spacing by replacing `tracking-widest`/`tracking-[0.2em]`"
          },
          {
            "title": "with standard tracking-normal",
            "description": "with standard `tracking-normal`"
          },
          {
            "title": "Improve color contrast",
            "description": "Improve color contrast: upgrade from zinc-300/400 to zinc-500/600 for"
          },
          {
            "title": "better readability on light backgrounds",
            "description": "better readability on light backgrounds"
          },
          {
            "title": "Standardize font sizes to 11px/12px/13px scale for...",
            "description": "Standardize font sizes to 11px/12px/13px scale for UI elements"
          },
          {
            "title": "Replace font-mono with font-medium for cleaner,...",
            "description": "Replace `font-mono` with `font-medium` for cleaner, more modern aesthetic"
          },
          {
            "title": "CUSTOM ICON LIBRARY",
            "description": "CUSTOM ICON LIBRARY"
          },
          {
            "title": "Icons",
            "description": "Icons: Plus, Search, Clock, Check, ShieldCheck, TrendingUp, TrendingDown,"
          },
          {
            "title": "NetWorth, Burn, Savings, Runway, Risk, Allocation",
            "description": "NetWorth, Burn, Savings, Runway, Risk, Allocation"
          },
          {
            "title": "Replace lucide-react imports with custom icons in",
            "description": "Replace lucide-react imports with custom icons in:"
          },
          {
            "title": "ChatSessionSidebar (Plus, Search, Clock)",
            "description": "ChatSessionSidebar (Plus, Search, Clock)"
          },
          {
            "title": "TranscriptRow (Check, ShieldCheck)",
            "description": "TranscriptRow (Check, ShieldCheck)"
          },
          {
            "title": "MarketIntelligenceStrip (TrendingUp, TrendingDown)",
            "description": "MarketIntelligenceStrip (TrendingUp, TrendingDown)"
          },
          {
            "title": "WealthSidebar (all metric icons)",
            "description": "WealthSidebar (all metric icons)"
          },
          {
            "title": "COMPONENT REFINEMENTS",
            "description": "COMPONENT REFINEMENTS"
          },
          {
            "title": "animated active indicator, update button styling",
            "description": "animated active indicator, update button styling"
          },
          {
            "title": "Runway, Risk, Allocation) for visual hierarchy",
            "description": "Runway, Risk, Allocation) for visual hierarchy"
          },
          {
            "title": "TranscriptRow",
            "description": "TranscriptRow: Simplify loading state, improve verified badge styling"
          },
          {
            "title": "MarketIntelligenceStrip",
            "description": "MarketIntelligenceStrip: Remove status indicator, clean up ticker styling"
          },
          {
            "title": "GlobalNav",
            "description": "GlobalNav: Update mobile menu section title styling"
          },
          {
            "title": "with improved accessibility and visual consistency...",
            "description": "with improved accessibility and visual consistency across the application."
          }
        ]
      }
    ]
  },
  {
    "version": "a0a331c",
    "date": "Jan 31, 2026",
    "tags": [
      "Orchestrator",
      "RAG"
    ],
    "title": "implement two-phase RAG-driven tool orchestration",
    "description": "Refactor orchestrator from linear pipeline to two-phase architecture:",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add ToolScheduler for parallel execution with...",
            "description": "Add ToolScheduler for parallel execution with dependency resolution"
          },
          {
            "title": "Implement tool chaining via depends_on/inject_from...",
            "description": "Implement tool chaining via depends_on/inject_from patterns"
          },
          {
            "title": "Add StrategistMcpServer for output generation tools",
            "description": "Add StrategistMcpServer for output generation tools"
          },
          {
            "title": "Add SimulationContractBuilder for typed contract...",
            "description": "Add SimulationContractBuilder for typed contract generation"
          },
          {
            "title": "Add contract_response field for simulation_matrix...",
            "description": "Add contract_response field for simulation_matrix responses"
          },
          {
            "title": "Add dual-path rendering (SDUI via data, Contract...",
            "description": "Add dual-path rendering (SDUI via data, Contract via contract_response)"
          },
          {
            "title": "Regenerate API types for new response structure",
            "description": "Regenerate API types for new response structure"
          },
          {
            "title": "Add OUTPUT_PLANNER_SYSTEM/SCHEMA for strategist...",
            "description": "Add OUTPUT_PLANNER_SYSTEM/SCHEMA for strategist tool selection"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Phase 1",
            "description": "Phase 1: Data tool selection (RAG → LLM → parallel execution)"
          },
          {
            "title": "Phase 2",
            "description": "Phase 2: Output tool selection (RAG → LLM → strategist rendering)"
          },
          {
            "title": "Key changes",
            "description": "Key changes:"
          },
          {
            "title": "Backend Orchestration",
            "description": "Backend Orchestration:"
          },
          {
            "title": "Split tool planning into DataToolPlan and...",
            "description": "Split tool planning into DataToolPlan and OutputToolPlan"
          },
          {
            "title": "Update RagToolRetriever with separate data/output...",
            "description": "Update RagToolRetriever with separate data/output tool retrieval"
          },
          {
            "title": "Pipeline Architecture",
            "description": "Pipeline Architecture:"
          },
          {
            "title": "Migrate PipelineService to return ResultChunk...",
            "description": "Migrate PipelineService to return ResultChunk (dual-path response)"
          },
          {
            "title": "Remove direct Strategist",
            "description": "Remove direct Strategist.synthesize() - now via MCP tools"
          },
          {
            "title": "Strategist Agent",
            "description": "Strategist Agent:"
          },
          {
            "title": "Extract output mode instructions to dedicated modes",
            "description": "Extract output mode instructions to dedicated modes.py"
          },
          {
            "title": "Simplify agent by delegating schema logic to output...",
            "description": "Simplify agent by delegating schema logic to output modes"
          },
          {
            "title": "Frontend Streaming",
            "description": "Frontend Streaming:"
          },
          {
            "title": "Update ResultChunk schema with contract_response...",
            "description": "Update ResultChunk schema with contract_response support"
          },
          {
            "title": "Update ChatPage/TranscriptRow for contract response...",
            "description": "Update ChatPage/TranscriptRow for contract response handling"
          },
          {
            "title": "Prompts",
            "description": "Prompts:"
          },
          {
            "title": "Update TOOL_PLANNER_SYSTEM with tool chaining...",
            "description": "Update TOOL_PLANNER_SYSTEM with tool chaining documentation"
          },
          {
            "title": "Simplify memory context instructions",
            "description": "Simplify memory context instructions"
          }
        ]
      }
    ]
  },
  {
    "version": "1d6d578",
    "date": "Feb 01, 2026",
    "tags": [
      "Frontend"
    ],
    "title": "add Grok XML citation support and unify widget typography",
    "description": "add Grok XML citation support and unify widget typography",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add parser for <grok",
            "description": "Add parser for <grok:render type=\"render_inline_citation\"> XML tags"
          },
          {
            "title": "CitationText",
            "description": "CitationText: new Grok XML citation regex pattern"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "in CitationText to handle Grok API's internal...",
            "description": "in CitationText to handle Grok API's internal citation format"
          },
          {
            "title": "Unify all SDUI widget titles to match contract...",
            "description": "Unify all SDUI widget titles to match contract component style:"
          },
          {
            "title": "Change from text-[9px] uppercase tracking-[0",
            "description": "Change from text-[9px] uppercase tracking-[0.2em] to text-[11px]"
          },
          {
            "title": "Remove forced uppercase and wide letter-spacing",
            "description": "Remove forced uppercase and wide letter-spacing"
          },
          {
            "title": "Standardize on text-zinc-500 color across all...",
            "description": "Standardize on text-zinc-500 color across all components"
          },
          {
            "title": "Affected components",
            "description": "Affected components:"
          },
          {
            "title": "SectionRenderer, StatCard, PieChart, BarChart,...",
            "description": "SectionRenderer, StatCard, PieChart, BarChart, LineChart,"
          },
          {
            "title": "Table, TacticalOptions, WarningBanner, Markdown",
            "description": "Table, TacticalOptions, WarningBanner, Markdown: title styling"
          },
          {
            "title": "TacticalActionCard",
            "description": "TacticalActionCard: metric labels and section headers"
          }
        ]
      }
    ]
  },
  {
    "version": "abd0054",
    "date": "Feb 01, 2026",
    "tags": [
      "Streaming"
    ],
    "title": "implement fine-grained event streaming through tool execution pipeline",
    "description": "Add on_event callback propagation from Orchestrator through ToolScheduler, McpToolRouter, and MCP servers to enable real-time UI updates during tool execution. Scout agent now emits granular events for search, market data, and synthesis phases.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add OpenAI-style ThinkingBlock component with...",
            "description": "Add OpenAI-style ThinkingBlock component with collapsible step display"
          },
          {
            "title": "Add fine-grained events in Scout, Quant, and...",
            "description": "Add fine-grained events in Scout, Quant, and Strategist MCP servers"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Preserve thinking chain in final response (persists...",
            "description": "Preserve thinking chain in final response (persists after completion)"
          },
          {
            "title": "Simplify TranscriptRow layout by removing metadata...",
            "description": "Simplify TranscriptRow layout by removing metadata column"
          },
          {
            "title": "Position thinking block above response content",
            "description": "Position thinking block above response content"
          },
          {
            "title": "Backend changes",
            "description": "Backend changes:"
          },
          {
            "title": "Extend BaseMcpServer",
            "description": "Extend BaseMcpServer.call_tool() with on_event callback parameter"
          },
          {
            "title": "Propagate callback through McpToolRouter and...",
            "description": "Propagate callback through McpToolRouter and ToolScheduler"
          },
          {
            "title": "Update ScoutAgent",
            "description": "Update ScoutAgent.execute() and internal methods to emit step events"
          },
          {
            "title": "This enables users to see detailed progress like...",
            "description": "This enables users to see detailed progress like \"Querying x.ai\","
          },
          {
            "title": "\"Found 8 results\", \"Synthesizing 3 sources\" during...",
            "description": "\"Found 8 results\", \"Synthesizing 3 sources\" during analysis."
          }
        ]
      }
    ]
  },
  {
    "version": "5fd4a8a",
    "date": "Feb 01, 2026",
    "tags": [
      "Streaming"
    ],
    "title": "resolve event loop blocking in real-time thinking updates",
    "description": "The frontend thinking block was not updating in real-time because synchronous I/O operations were blocking the asyncio event loop, preventing events from being yielded to the client until external API calls completed.",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "x",
            "description": "x.ai SDK chat.stream() is a synchronous generator that blocked for 20-55s"
          },
          {
            "title": "Voyage AI embedding calls were synchronous blocking I/O",
            "description": "Voyage AI embedding calls were synchronous blocking I/O"
          },
          {
            "title": "Changes",
            "description": "Changes:"
          },
          {
            "title": "Wrap x",
            "description": "Wrap x.ai streaming methods with asyncio.to_thread() (xai_agent.py)"
          },
          {
            "title": "_stream_search, _stream_social, _stream_agentic now...",
            "description": "_stream_search, _stream_social, _stream_agentic now run in thread pool"
          },
          {
            "title": "Wrap embedding calls with asyncio",
            "description": "Wrap embedding calls with asyncio.to_thread() (store.py, memory.py)"
          },
          {
            "title": "Refactor frontend throttle to batch streaming...",
            "description": "Refactor frontend throttle to batch streaming updates (ChatPage.tsx)"
          },
          {
            "title": "Improve ThinkingBlock UI with grouped agent steps...",
            "description": "Improve ThinkingBlock UI with grouped agent steps and visual timeline"
          },
          {
            "title": "Store thinking_steps in session history for replay...",
            "description": "Store thinking_steps in session history for replay (pipeline.py, models.py)"
          },
          {
            "title": "Increase RAG retrieval_k from 6 to 20 for better...",
            "description": "Increase RAG retrieval_k from 6 to 20 for better tool coverage"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix strategist prompt to use actual data values...",
            "description": "Fix strategist prompt to use actual data values instead of placeholders"
          }
        ]
      }
    ]
  },
  {
    "version": "8feb5ff",
    "date": "Feb 02, 2026",
    "tags": [
      "UI"
    ],
    "title": "implement Swiss minimalist typography system for ThinkingBlock",
    "description": "BREAKING CHANGE: ThinkingBlock visual design completely overhauled",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add timeline component with dot-line design and...",
            "description": "Add timeline component with dot-line design and embedded gap effect"
          },
          {
            "title": "Implement 25+ action pattern matchers for semantic...",
            "description": "Implement 25+ action pattern matchers for semantic text formatting:"
          },
          {
            "title": "Add ticker price display with change_percent...",
            "description": "Add ticker price display with change_percent (red/green at 60% opacity)"
          },
          {
            "title": "Add change_percent to MarketDataSnapshot in sources",
            "description": "Add change_percent to MarketDataSnapshot in sources.py"
          },
          {
            "title": "Documentation",
            "description": "Add .cursor/skills/minimalist-typography/SKILL.md"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Replace colored agent badges with pure typography...",
            "description": "Replace colored agent badges with pure typography hierarchy"
          },
          {
            "title": "Tool lifecycle",
            "description": "Tool lifecycle: Starting/Completed/Failed with monospace tool names"
          },
          {
            "title": "Data operations",
            "description": "Data operations: Found/Fetched/Searching with count emphasis"
          },
          {
            "title": "Planning",
            "description": "Planning: Planned N tools with inline tool list (· separator)"
          },
          {
            "title": "Status",
            "description": "Status: Analysis complete, Response ready, synthesis patterns"
          },
          {
            "title": "Apply formatting to active steps (TextShimmer wraps...",
            "description": "Apply formatting to active steps (TextShimmer wraps formatted content)"
          },
          {
            "title": "Remove hover-only metadata display, always visible now",
            "description": "Remove hover-only metadata display, always visible now"
          },
          {
            "title": "Numbers",
            "description": "Numbers: text-zinc-700 (emphasized)"
          },
          {
            "title": "Tool names",
            "description": "Tool names: font-mono text-zinc-700 (technical)"
          },
          {
            "title": "Descriptions",
            "description": "Descriptions: text-zinc-500 (medium gray)"
          },
          {
            "title": "Remove all bold from data values",
            "description": "Remove all bold from data values"
          },
          {
            "title": "Fetch regularMarketChangePercent from yfinance full...",
            "description": "Fetch regularMarketChangePercent from yfinance full info"
          },
          {
            "title": "Support multiple column names in OpenBB fallback",
            "description": "Support multiple column names in OpenBB fallback"
          },
          {
            "title": "Remove bold styling from non-header text (minimalist)",
            "description": "Remove bold styling from non-header text (minimalist)"
          },
          {
            "title": "Pre-process Grok XML citations to [N] format before...",
            "description": "Pre-process Grok XML citations to [N] format before parsing"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Verb prefixes",
            "description": "Verb prefixes: text-zinc-400 (muted)"
          }
        ]
      }
    ]
  },
  {
    "version": "5c8b505",
    "date": "Feb 02, 2026",
    "tags": [
      "Quant"
    ],
    "title": "enhance get_expenses with advanced filtering and analysis",
    "description": "Significantly expand quant_get_expenses tool capabilities to support sophisticated financial analysis queries with 8 new parameters.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Extended firefly_db",
            "description": "Extended firefly_db.get_expenses_by_period() with 9 new parameters"
          },
          {
            "title": "Added _build_comparison_period() helper for MoM...",
            "description": "Added _build_comparison_period() helper for MoM/YoY calculations"
          },
          {
            "title": "None (all new parameters are optional, backward...",
            "description": "None (all new parameters are optional, backward compatible)"
          },
          {
            "title": "Existing calls without new parameters continue to work",
            "description": "Existing calls without new parameters continue to work"
          },
          {
            "title": "New parameters can be added incrementally",
            "description": "New parameters can be added incrementally"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Custom date range",
            "description": "Custom date range: start_date, end_date (overrides period preset)"
          },
          {
            "title": "Comparison modes",
            "description": "Comparison modes: compare_to (prev_period, yoy) with change percentage"
          },
          {
            "title": "Multi-category filtering",
            "description": "Multi-category filtering: categories[], exclude_categories[]"
          },
          {
            "title": "Amount range filters",
            "description": "Amount range filters: min_amount, max_amount"
          },
          {
            "title": "Aggregation granularity",
            "description": "Aggregation granularity: group_by (day, week, month, category)"
          },
          {
            "title": "Sorting options",
            "description": "Sorting options: sort_by (amount, percentage, name)"
          },
          {
            "title": "Transaction details",
            "description": "Transaction details: include_transactions boolean"
          },
          {
            "title": "Enhanced Response Schema:",
            "description": "Enhanced Response Schema:"
          },
          {
            "title": "comparison",
            "description": "comparison: {compare_to, prev_total, change_pct, change_amount}"
          },
          {
            "title": "trend",
            "description": "trend: [{period, amount, percentage}] when group_by is time-based"
          },
          {
            "title": "transactions",
            "description": "transactions: [{date, description, category, amount}] when requested"
          },
          {
            "title": "filters",
            "description": "filters: metadata about applied filters"
          },
          {
            "title": "Technical Changes",
            "description": "Technical Changes:"
          },
          {
            "title": "Enhanced SQL queries with dynamic",
            "description": "Enhanced SQL queries with dynamic WHERE/HAVING clauses"
          },
          {
            "title": "Support for time-based grouping (DATE_FORMAT) and...",
            "description": "Support for time-based grouping (DATE_FORMAT) and category aggregation"
          },
          {
            "title": "Currency conversion and rate handling preserved",
            "description": "Currency conversion and rate handling preserved"
          },
          {
            "title": "RAG Optimization",
            "description": "RAG Optimization:"
          },
          {
            "title": "Reduced rag_retrieval_k default from 20 → 12",
            "description": "Reduced rag_retrieval_k default from 20 → 12"
          },
          {
            "title": "Improves semantic filtering (43% coverage vs 71%)",
            "description": "Improves semantic filtering (43% coverage vs 71%)"
          },
          {
            "title": "Better balance between relevance and complex query...",
            "description": "Better balance between relevance and complex query support"
          },
          {
            "title": "Breaking Changes",
            "description": "Breaking Changes:"
          },
          {
            "title": "Migration",
            "description": "Migration:"
          },
          {
            "title": "Examples",
            "description": "Examples:"
          },
          {
            "title": "\"Compare my Food expenses to last month\" →...",
            "description": "\"Compare my Food expenses to last month\" → compare_to=\"prev_period\""
          },
          {
            "title": "\"Show daily expense trend for January\" → group_by=\"day\"",
            "description": "\"Show daily expense trend for January\" → group_by=\"day\""
          },
          {
            "title": "\"Expenses from 2024-01-01 to 2024-03-31\" →...",
            "description": "\"Expenses from 2024-01-01 to 2024-03-31\" → start_date/end_date"
          },
          {
            "title": "\"Large expenses over 1000 HKD\" → min_amount=1000",
            "description": "\"Large expenses over 1000 HKD\" → min_amount=1000"
          },
          {
            "title": "Files Changed",
            "description": "Files Changed:"
          },
          {
            "title": "vestry/mcp_servers/quant/tools",
            "description": "vestry/mcp_servers/quant/tools.py: Extended ToolSpec schema"
          },
          {
            "title": "vestry/mcp_servers/quant/server",
            "description": "vestry/mcp_servers/quant/server.py: Parameter pass-through"
          },
          {
            "title": "vestry/infrastructure/repositories/firefly_db",
            "description": "vestry/infrastructure/repositories/firefly_db.py: SQL query enhancements"
          },
          {
            "title": "vestry/config",
            "description": "vestry/config.py: RAG retrieval k optimization"
          }
        ]
      }
    ]
  },
  {
    "version": "952db2e",
    "date": "Feb 02, 2026",
    "tags": [
      "Frontend",
      "UI"
    ],
    "title": "remove Audit Report UI component from TranscriptRow",
    "description": "Remove the Impact Card (Audit Report) UI component that displayed financial metrics inline above chat content. This component showed Assets comparison, Runway comparison, and Risk Profile metrics but was determined to be redundant with the main SDUI widget system.",
    "groups": [
      {
        "type": "Changed",
        "items": [
          {
            "title": "Impact Card section with \"Audit Report\" header",
            "description": "Impact Card section with \"Audit Report\" header"
          },
          {
            "title": "Assets before/after comparison display",
            "description": "Assets before/after comparison display"
          },
          {
            "title": "Runway before/after comparison display",
            "description": "Runway before/after comparison display"
          },
          {
            "title": "Risk Profile section (Concentration, Emergency,...",
            "description": "Risk Profile section (Concentration, Emergency, Equity metrics)"
          },
          {
            "title": "Status indicator (Safe/Warning/Critical) with color...",
            "description": "Status indicator (Safe/Warning/Critical) with color coding"
          },
          {
            "title": "Cleanup",
            "description": "Cleanup:"
          },
          {
            "title": "Removed unused imports: formatRunway, motion",
            "description": "Removed unused imports: formatRunway, motion (framer-motion)"
          },
          {
            "title": "Removed 28+ unused variables from",
            "description": "Removed 28+ unused variables from SDUI widget response parsing:"
          },
          {
            "title": "metadata, quantData, simulation, riskAssessment",
            "description": "metadata, quantData, simulation, riskAssessment"
          },
          {
            "title": "liquidAssetsPre/Post, runwayPre/Post",
            "description": "liquidAssetsPre/Post, runwayPre/Post"
          },
          {
            "title": "concentrationRatio, liquidityCoverage,...",
            "description": "concentrationRatio, liquidityCoverage, recommendation, netWorth"
          },
          {
            "title": "Simplified TranscriptRow component logic",
            "description": "Simplified TranscriptRow component logic"
          },
          {
            "title": "Rationale",
            "description": "Rationale:"
          },
          {
            "title": "Audit Report data is already available in SDUI...",
            "description": "Audit Report data is already available in SDUI widget responses"
          },
          {
            "title": "Reduces component complexity and maintenance burden",
            "description": "Reduces component complexity and maintenance burden"
          },
          {
            "title": "Eliminates duplicate data display",
            "description": "Eliminates duplicate data display"
          },
          {
            "title": "Improves code clarity by removing dead code paths",
            "description": "Improves code clarity by removing dead code paths"
          },
          {
            "title": "Breaking Changes",
            "description": "Breaking Changes:"
          },
          {
            "title": "Audit Report UI no longer displayed in chat interface",
            "description": "Audit Report UI no longer displayed in chat interface"
          },
          {
            "title": "Users should rely on SDUI widgets for financial metrics",
            "description": "Users should rely on SDUI widgets for financial metrics"
          },
          {
            "title": "Migration",
            "description": "Migration:"
          },
          {
            "title": "No API changes required",
            "description": "No API changes required"
          },
          {
            "title": "Frontend consumers should use SDUI widget system...",
            "description": "Frontend consumers should use SDUI widget system for metrics"
          },
          {
            "title": "Files Changed",
            "description": "Files Changed:"
          },
          {
            "title": "frontend/src/pages/ChatPage/TranscriptRow",
            "description": "frontend/src/pages/ChatPage/TranscriptRow.tsx: Removed Impact Card (~100 lines)"
          }
        ]
      }
    ]
  },
  {
    "version": "6ca8792",
    "date": "Feb 02, 2026",
    "tags": [
      "Agent",
      "Identity"
    ],
    "title": "implement identity management system with manual skills",
    "description": "Introduce a comprehensive agent identity system that enables persistent persona, preferences, and project knowledge. Replaces automatic hooks with manual skill-based triggers for controlled identity evolution.",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Files Added",
            "description": "Files Added:"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "SOUL",
            "description": "SOUL.md: Core behavioral directives and operational modes"
          },
          {
            "title": "IDENTITY",
            "description": "IDENTITY.md: User preferences and learned patterns"
          },
          {
            "title": "CHRONICLE",
            "description": "CHRONICLE.md: Session memory log with SUCCESS/FAILURE/PATTERN entries"
          },
          {
            "title": "PROJECT_STRUCTURE",
            "description": "PROJECT_STRUCTURE.md: Current project architecture map"
          },
          {
            "title": "TOC",
            "description": "TOC.md: Identity file index and navigation"
          },
          {
            "title": "Reference Library",
            "description": "Reference Library:"
          },
          {
            "title": "reference/vestry-architecture",
            "description": "reference/vestry-architecture.md: Clean Architecture + FSD rules"
          },
          {
            "title": "reference/MCP_manul",
            "description": "reference/MCP_manul.md: MCP tool architecture documentation"
          },
          {
            "title": "Migrated from",
            "description": "Migrated from .cursor/rules/vestry-architecture.mdc (deprecated)"
          },
          {
            "title": "Manual Skills",
            "description": "Manual Skills:"
          },
          {
            "title": "/reflection",
            "description": "/reflection: Trigger self-reflection and update CHRONICLE/IDENTITY/SOUL"
          },
          {
            "title": "/vestry",
            "description": "/vestry: Scan project structure and update PROJECT_STRUCTURE.md"
          },
          {
            "title": "Always Apply Rule",
            "description": "Always Apply Rule:"
          },
          {
            "title": "agent-soul",
            "description": "agent-soul.mdc: Auto-injects identity context at session start"
          },
          {
            "title": "References TOC",
            "description": "References TOC.md for identity file navigation"
          },
          {
            "title": "Loads core identity files (SOUL, IDENTITY,...",
            "description": "Loads core identity files (SOUL, IDENTITY, CHRONICLE, PROJECT_STRUCTURE)"
          },
          {
            "title": "Reference docs loaded on-demand",
            "description": "Reference docs loaded on-demand"
          },
          {
            "title": "Hook System Changes",
            "description": "Hook System Changes:"
          },
          {
            "title": "Removed automatic hooks: sessionStart, stop,",
            "description": "Removed automatic hooks: sessionStart, stop, afterFileEdit"
          },
          {
            "title": "Empty hooks",
            "description": "Empty hooks.json configuration"
          },
          {
            "title": "Hook scripts preserved as utility tools (not...",
            "description": "Hook scripts preserved as utility tools (not auto-triggered)"
          },
          {
            "title": "Architecture Migration",
            "description": "Architecture Migration:"
          },
          {
            "title": "Moved vestry-architecture",
            "description": "Moved vestry-architecture.mdc → identity/reference/vestry-architecture.md"
          },
          {
            "title": "Removed always-applied",
            "description": "Removed always-applied architecture rule"
          },
          {
            "title": "Architecture knowledge now on-demand reference, not...",
            "description": "Architecture knowledge now on-demand reference, not forced context"
          },
          {
            "title": "Benefits",
            "description": "Benefits:"
          },
          {
            "title": "Controlled identity evolution (manual triggers vs...",
            "description": "Controlled identity evolution (manual triggers vs automatic)"
          },
          {
            "title": "Session-start context injection via rules (not hooks)",
            "description": "Session-start context injection via rules (not hooks)"
          },
          {
            "title": "Complex identity structure with TOC and reference...",
            "description": "Complex identity structure with TOC and reference library"
          },
          {
            "title": "Project structure kept fresh via /vestry scans",
            "description": "Project structure kept fresh via /vestry scans"
          },
          {
            "title": "Better separation",
            "description": "Better separation: rules for context, hooks for side effects"
          },
          {
            "title": "Breaking Changes",
            "description": "Breaking Changes:"
          },
          {
            "title": "Automatic hooks no longer trigger",
            "description": "Automatic hooks no longer trigger"
          },
          {
            "title": "Architecture rules no longer always-applied",
            "description": "Architecture rules no longer always-applied"
          },
          {
            "title": "Identity updates require manual /reflection trigger",
            "description": "Identity updates require manual /reflection trigger"
          },
          {
            "title": "Migration",
            "description": "Migration:"
          },
          {
            "title": "Use /reflection to update identity files",
            "description": "Use /reflection to update identity files"
          },
          {
            "title": "Use /vestry to refresh project structure",
            "description": "Use /vestry to refresh project structure"
          },
          {
            "title": "Identity auto-loaded at session start (no action...",
            "description": "Identity auto-loaded at session start (no action needed)"
          },
          {
            "title": "",
            "description": ".cursor/identity/SOUL.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/IDENTITY.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/CHRONICLE.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/PROJECT_STRUCTURE.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/TOC.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/reference/vestry-architecture.md"
          },
          {
            "title": "",
            "description": ".cursor/identity/reference/MCP_manul.md"
          },
          {
            "title": "",
            "description": ".cursor/skills/reflection/SKILL.md"
          },
          {
            "title": "",
            "description": ".cursor/skills/vestry-structure/SKILL.md"
          },
          {
            "title": "",
            "description": ".cursor/rules/agent-soul.mdc"
          },
          {
            "title": "Files Modified",
            "description": "Files Modified:"
          },
          {
            "title": "",
            "description": ".cursor/hooks.json: Removed all automatic triggers"
          },
          {
            "title": "Files Deleted",
            "description": "Files Deleted:"
          },
          {
            "title": "",
            "description": ".cursor/rules/vestry-architecture.mdc: Migrated to identity/reference/"
          }
        ]
      }
    ]
  },
  {
    "version": "749b4b3",
    "date": "Feb 02, 2026",
    "tags": [
      "Orchestrator"
    ],
    "title": "pass account schema to LLM planner for accurate category matching",
    "description": "Problem:",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added get_expense_category_names() method to Fi...",
            "description": "Added get_expense_category_names() method to FireflySQLRepository"
          },
          {
            "title": "vestry/infrastructure/repositories/firefly_db",
            "description": "vestry/infrastructure/repositories/firefly_db.py: +15 lines (new method)"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "LLM planner was guessing category names (e",
            "description": "LLM planner was guessing category names (e.g., [\"Subscriptions\", \"App\"])"
          },
          {
            "title": "Guessed names didn't match actual database account...",
            "description": "Guessed names didn't match actual database account names (e.g., \"App 订阅\", \"App 订阅/效率\")"
          },
          {
            "title": "SQL queries returned 0 results (categories_count",
            "description": "SQL queries returned 0 results (categories_count: 0, total_expense: 0)"
          },
          {
            "title": "Users couldn't get category-filtered expense breakdowns",
            "description": "Users couldn't get category-filtered expense breakdowns"
          },
          {
            "title": "Root Cause",
            "description": "Root Cause:"
          },
          {
            "title": "PipelineService",
            "description": "PipelineService.run() and run_stream() didn't pass account_schema to orchestrator.run()"
          },
          {
            "title": "LLM planner had no reference to actual account...",
            "description": "LLM planner had no reference to actual account names, leading to mismatched category filters"
          },
          {
            "title": "Solution",
            "description": "Solution:"
          },
          {
            "title": "Returns list of all expense account names from database",
            "description": "Returns list of all expense account names from database"
          },
          {
            "title": "Modified PipelineService to initialize sql_repo",
            "description": "Modified PipelineService to initialize sql_repo and fetch account schema"
          },
          {
            "title": "Updated both run() and run_stream()",
            "description": "Updated both run() and run_stream() methods to pass account_schema to orchestrator"
          },
          {
            "title": "Impact",
            "description": "Impact:"
          },
          {
            "title": "LLM planner now receives actual account names (74...",
            "description": "LLM planner now receives actual account names (74 categories)"
          },
          {
            "title": "Categories parameter matches database exactly (e",
            "description": "Categories parameter matches database exactly (e.g., [\"App 订阅\", \"App 订阅/AI\"])"
          },
          {
            "title": "Files Changed",
            "description": "Files Changed:"
          },
          {
            "title": "vestry/application/services/pipeline",
            "description": "vestry/application/services/pipeline.py: +9 lines (schema fetching + 2 call sites)"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "SQL queries return correct filtered results...",
            "description": "SQL queries return correct filtered results (total_expense: 1584.89)"
          },
          {
            "title": "Category-filtered expense queries now work correctly",
            "description": "Category-filtered expense queries now work correctly"
          }
        ]
      }
    ]
  },
  {
    "version": "80d1c4e",
    "date": "Feb 02, 2026",
    "tags": [
      "Frontend"
    ],
    "title": "update GlobalNav layout and styling",
    "description": "Changes:",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Added date section and market",
            "description": "Added date section and market data display"
          },
          {
            "title": "Added custom logo font (UnifrakturMaguntia)",
            "description": "Added custom logo font (UnifrakturMaguntia)"
          },
          {
            "title": "Removed backdrop blur, added border-bottom",
            "description": "Removed backdrop blur, added border-bottom"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Increased nav height to 140px for 2-row layout",
            "description": "Increased nav height to 140px for 2-row layout"
          },
          {
            "title": "Updated font stack to match",
            "description": "Updated font stack to match ChatPage (system fonts)"
          },
          {
            "title": "Improved spacing and layout structure",
            "description": "Improved spacing and layout structure"
          },
          {
            "title": "Files Changed",
            "description": "Files Changed:"
          },
          {
            "title": "frontend/src/components/ui/GlobalNav",
            "description": "frontend/src/components/ui/GlobalNav.css"
          },
          {
            "title": "frontend/src/components/ui/GlobalNav",
            "description": "frontend/src/components/ui/GlobalNav.tsx"
          },
          {
            "title": "frontend/src/pages/ChatPage/ChatPage",
            "description": "frontend/src/pages/ChatPage/ChatPage.tsx"
          },
          {
            "title": "frontend/src/pages/ChatPage/ChatSessionSidebar",
            "description": "frontend/src/pages/ChatPage/ChatSessionSidebar.tsx"
          }
        ]
      }
    ]
  },
  {
    "version": "1f3ab16",
    "date": "Feb 02, 2026",
    "tags": [
      "Frontend",
      "Market"
    ],
    "title": "typography refinement & market data integration",
    "description": "typography refinement & market data integration",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "**Market Data Integration**",
            "description": "**Market Data Integration**: Added live market ticker display with NYT-style rotation"
          },
          {
            "title": "Added overflow count indicator (+N)",
            "description": "Added overflow count indicator (+N) when total sources exceed displayed items"
          },
          {
            "title": "**Layout Integration**",
            "description": "**Layout Integration**: Updated padding-top from 48px to 140px to accommodate taller GlobalNav"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Overview",
            "description": "Refined frontend UI components with improved typography consistency, integrated live market data into GlobalNav, and streamlined visual animations for a cleaner Swiss-style design aesthetic."
          },
          {
            "title": "Rotates through indices, crypto, and FX rates every...",
            "description": "Rotates through indices, crypto, and FX rates every 5 seconds"
          },
          {
            "title": "Color-coded trend indicators (green for up, red for...",
            "description": "Color-coded trend indicators (green for up, red for down)"
          },
          {
            "title": "Loading state handling for market data fetch",
            "description": "Loading state handling for market data fetch"
          },
          {
            "title": "Tabular-nums font for consistent number alignment",
            "description": "Tabular-nums font for consistent number alignment"
          },
          {
            "title": "**Typography Refinement**",
            "description": "**Typography Refinement**:"
          },
          {
            "title": "Updated color palette to zinc",
            "description": "Updated color palette to zinc scale (zinc-900, zinc-500, zinc-400)"
          },
          {
            "title": "Font stack aligned with ChatPage (Inter Variable +...",
            "description": "Font stack aligned with ChatPage (Inter Variable + system fallback)"
          },
          {
            "title": "Reduced font weights for date section (500/400...",
            "description": "Reduced font weights for date section (500/400 instead of 700/600)"
          },
          {
            "title": "Improved visual hierarchy with muted",
            "description": "Improved visual hierarchy with muted secondary text"
          },
          {
            "title": "**Layout Adjustments**",
            "description": "**Layout Adjustments**:"
          },
          {
            "title": "Increased height to 140px to accommodate two-row layout",
            "description": "Increased height to 140px to accommodate two-row layout"
          },
          {
            "title": "Better spacing and alignment for market section",
            "description": "Better spacing and alignment for market section"
          },
          {
            "title": "Removed navigation link underlines per",
            "description": "Removed navigation link underlines per design requirements"
          },
          {
            "title": "**Removed TextShimmer**",
            "description": "**Removed TextShimmer**: Replaced animated shimmer effect with static text for cleaner, more professional appearance"
          },
          {
            "title": "**Source Display Logic**",
            "description": "**Source Display Logic**:"
          },
          {
            "title": "Prioritize source_urls (with clickable links) over...",
            "description": "Prioritize `source_urls` (with clickable links) over `sources` (domain-only)"
          },
          {
            "title": "Prevent duplicate source display when both fields...",
            "description": "Prevent duplicate source display when both fields contain same domains"
          },
          {
            "title": "Improved alignment with items-center for",
            "description": "Improved alignment with `items-center` for source badges"
          },
          {
            "title": "Consistent currency formatting across asset...",
            "description": "Consistent currency formatting across asset breakdown sections"
          },
          {
            "title": "**Animation Cleanup**",
            "description": "**Animation Cleanup**: Removed fade-in/slide-in animations for immediate content rendering"
          },
          {
            "title": "Simplified rendering logic without animation delays",
            "description": "Simplified rendering logic without animation delays"
          },
          {
            "title": "**Market Data Flow**",
            "description": "**Market Data Flow**: Integrated market data and loading state into GlobalNav component"
          },
          {
            "title": "Removed MarketIntelligenceStrip",
            "description": "Removed MarketIntelligenceStrip component (functionality consolidated into GlobalNav)"
          },
          {
            "title": "Removed Components",
            "description": "**text-shimmer.tsx**: Deleted unused shimmer animation component (57 lines removed)"
          },
          {
            "title": "Market ticker rotation uses stable ref-based...",
            "description": "Market ticker rotation uses stable ref-based counting to prevent index out-of-bounds"
          },
          {
            "title": "Memoized ticker items array to prevent unnecessary...",
            "description": "Memoized ticker items array to prevent unnecessary re-renders"
          },
          {
            "title": "Source overflow calculation uses `Math",
            "description": "Source overflow calculation uses `Math.max()` of both total fields for accuracy"
          },
          {
            "title": "All color values standardized to Tailwind zinc...",
            "description": "All color values standardized to Tailwind zinc palette for consistency"
          },
          {
            "title": "Maintains Swiss International Typographic Style...",
            "description": "Maintains Swiss International Typographic Style principles:"
          },
          {
            "title": "Clean, purposeful whitespace",
            "description": "Clean, purposeful whitespace"
          },
          {
            "title": "Structured visual hierarchy",
            "description": "Structured visual hierarchy"
          },
          {
            "title": "Muted secondary information",
            "description": "Muted secondary information"
          },
          {
            "title": "Emphasis on readability over decoration",
            "description": "Emphasis on readability over decoration"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "**Currency Display Fix**",
            "description": "**Currency Display Fix**: Changed currency symbol from `$` to `HK$` for accurate financial representation"
          }
        ]
      }
    ]
  },
  {
    "version": "e6e7923",
    "date": "Feb 02, 2026",
    "tags": [
      "Arch",
      "SDUI"
    ],
    "title": "migrate from SDUI to markdown-first response architecture",
    "description": "migrate from SDUI to markdown-first response architecture",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "scripts/sql/002_create_knowledge_table",
            "description": "scripts/sql/002_create_knowledge_table.sql: Knowledge table schema"
          },
          {
            "title": "1",
            "description": "1. SDUI added complexity without proportional UX benefit"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Major architectural simplification removing...",
            "description": "Major architectural simplification removing Server-Driven UI (SDUI) widget system"
          },
          {
            "title": "in favor of markdown-first responses with inline...",
            "description": "in favor of markdown-first responses with inline [[citations]]. This reduces"
          },
          {
            "title": "frontend-backend coupling and eliminates ~2500...",
            "description": "frontend-backend coupling and eliminates ~2500 lines of presentation layer code."
          },
          {
            "title": "ResultChunk schema",
            "description": "`ResultChunk` schema: `{response_type, data, contract_response}` → `{markdown, source_urls}`"
          },
          {
            "title": "StrategistOutput",
            "description": "`StrategistOutput`: Multi-field structure → single `markdown` field"
          },
          {
            "title": "Removed PresenterRouter",
            "description": "Removed `PresenterRouter`, all presenters, and widget schemas"
          },
          {
            "title": "Removed 14 SDUI widget",
            "description": "Removed 14 SDUI widget components (BarChart, PieChart, StatCard, Table, etc.)"
          },
          {
            "title": "TranscriptRow now renders markdown directly instead...",
            "description": "`TranscriptRow` now renders markdown directly instead of widget tree"
          },
          {
            "title": "vestry/presentation/presenters/ (6 files, ~800 LOC)",
            "description": "vestry/presentation/presenters/ (6 files, ~800 LOC)"
          },
          {
            "title": "vestry/presentation/builders/ (2 files, ~200 LOC)",
            "description": "vestry/presentation/builders/ (2 files, ~200 LOC)"
          },
          {
            "title": "vestry/presentation/schemas/widgets",
            "description": "vestry/presentation/schemas/widgets.py (~340 LOC)"
          },
          {
            "title": "vestry/presentation/schemas/widget_registry",
            "description": "vestry/presentation/schemas/widget_registry.py (~200 LOC)"
          },
          {
            "title": "vestry/presentation/schemas/contracts",
            "description": "vestry/presentation/schemas/contracts.py (500+ LOC → 16 LOC)"
          },
          {
            "title": "frontend/src/components/widgets/ (14 TSX files,...",
            "description": "frontend/src/components/widgets/ (14 TSX files, ~1200 LOC)"
          },
          {
            "title": "vestry/agents/strategist/models",
            "description": "vestry/agents/strategist/models.py: v4→v5 StrategistOutput (markdown-first)"
          },
          {
            "title": "vestry/agents/strategist/agent",
            "description": "vestry/agents/strategist/agent.py: Removed SDUI output formatting"
          },
          {
            "title": "vestry/application/services/pipeline",
            "description": "vestry/application/services/pipeline.py: Inline markdown error/onboarding"
          },
          {
            "title": "Deleted vestry/agents/strategist/modes",
            "description": "Deleted vestry/agents/strategist/modes.py (ResponseType instructions)"
          },
          {
            "title": "vestry/infrastructure/rag/knowledge_store",
            "description": "vestry/infrastructure/rag/knowledge_store.py: KnowledgeStore for rag_knowledge"
          },
          {
            "title": "vestry/infrastructure/rag/loaders/charlie_loader",
            "description": "vestry/infrastructure/rag/loaders/charlie_loader.py: Parse skill documents"
          },
          {
            "title": "Updated rag/models.py with KnowledgeEntry",
            "description": "Updated rag/models.py with KnowledgeEntry"
          },
          {
            "title": "GlobalNav",
            "description": "GlobalNav: Height 140px→100px, logo 52px→38px, removed border-top"
          },
          {
            "title": "PROJECT_STRUCTURE",
            "description": "PROJECT_STRUCTURE.md: Updated RAG architecture documentation"
          },
          {
            "title": "2",
            "description": "2. Markdown with [[citations]] provides sufficient structure for CFO responses"
          },
          {
            "title": "3",
            "description": "3. Enables faster iteration on response formatting"
          },
          {
            "title": "4",
            "description": "4. Reduces frontend bundle size (~15KB widget code removed)"
          },
          {
            "title": "5",
            "description": "5. Prepares architecture for Charlie CFO knowledge retrieval"
          }
        ]
      }
    ]
  },
  {
    "version": "80395ca",
    "date": "Feb 02, 2026",
    "tags": [
      "Strategist",
      "Prompts"
    ],
    "title": "refactor agent architecture with prompt separation & enhance CoT UX",
    "description": "refactor agent architecture with prompt separation & enhance CoT UX",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add reasoning metadata to chain-of-thought emit calls",
            "description": "Add `reasoning` metadata to chain-of-thought emit calls"
          },
          {
            "title": "Add cursor-pointer for clickable affordance",
            "description": "Add `cursor-pointer` for clickable affordance"
          },
          {
            "title": "Add auto-resize up to 200px max height",
            "description": "Add auto-resize up to 200px max height"
          },
          {
            "title": "Add favicon stack for source URLs (max 5 visible)",
            "description": "Add favicon stack for source URLs (max 5 visible)"
          },
          {
            "title": "Update IDENTITY",
            "description": "Update IDENTITY.md with new preferences"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Extract system prompt to...",
            "description": "Extract system prompt to `vestry/prompts/strategist/system.py`"
          },
          {
            "title": "STRATEGIST_IDENTITY, CITATION_SYSTEM, OUTPUT_FORMAT...",
            "description": "`STRATEGIST_IDENTITY`, `CITATION_SYSTEM`, `OUTPUT_FORMAT` constants"
          },
          {
            "title": "build_system_prompt(),...",
            "description": "`build_system_prompt()`, `build_cfo_knowledge_section()` builders"
          },
          {
            "title": "Extract data formatters to...",
            "description": "Extract data formatters to `vestry/agents/strategist/formatters.py`"
          },
          {
            "title": "format_quant_data(), format_scout_data(),...",
            "description": "`format_quant_data()`, `format_scout_data()`, `format_memory_context()`"
          },
          {
            "title": "Number precision formatting (runway",
            "description": "Number precision formatting (runway :.1f, debt score 0-1 → 0-100)"
          },
          {
            "title": "Refactor agent",
            "description": "Refactor agent.py: ~650 → ~250 lines (orchestration only)"
          },
          {
            "title": "`synthesis",
            "description": "`synthesis.py` now imports `CITATION_SYSTEM` from system.py (single source of truth)"
          },
          {
            "title": "Update tool planning emit format",
            "description": "Update tool planning emit format: \"Planned N tools:\" (simplified)"
          },
          {
            "title": "Chevron arrow now hover-only (`opacity-0 group-hover",
            "description": "Chevron arrow now hover-only (`opacity-0 group-hover:opacity-100`)"
          },
          {
            "title": "Display reasoning metadata row when available",
            "description": "Display `reasoning` metadata row when available"
          },
          {
            "title": "Replace GlassSurface with minimal white textarea",
            "description": "Replace GlassSurface with minimal white textarea"
          },
          {
            "title": "Remove separate send button (return key only)",
            "description": "Remove separate send button (return key only)"
          },
          {
            "title": "Simplified status indicator",
            "description": "Simplified status indicator: \"processing\" / \"return\""
          },
          {
            "title": "Hover scale effect on favicon icons",
            "description": "Hover scale effect on favicon icons"
          },
          {
            "title": "Overflow count badge for >5 sources",
            "description": "Overflow count badge for >5 sources"
          },
          {
            "title": "Adjust list styling",
            "description": "Adjust list styling: `list-disc pl-5` (standard bullets)"
          },
          {
            "title": "h5 → h3 with larger font (15px semibold)",
            "description": "h5 → h3 with larger font (15px semibold)"
          },
          {
            "title": "Simplify regex with negative lookbehind (?<!\\[)",
            "description": "Simplify regex with negative lookbehind `(?<!\\[)`"
          },
          {
            "title": "Remove Grok XML handling (pre-processed upstream)",
            "description": "Remove Grok XML handling (pre-processed upstream)"
          },
          {
            "title": "Layout",
            "description": "ChatPage sidebar: 240px → 380px"
          },
          {
            "title": "Update CHRONICLE",
            "description": "Update CHRONICLE.md with session learnings"
          },
          {
            "title": "Update PROJECT_STRUCTURE",
            "description": "Update PROJECT_STRUCTURE.md for v5.0 markdown-first architecture"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Fix regex",
            "description": "Fix regex: support both \"Planned N tools:\" and \"Planned N data tools:\""
          }
        ]
      }
    ]
  },
  {
    "version": "67c3d85",
    "date": "Feb 02, 2026",
    "tags": [
      "Scout"
    ],
    "title": "align action string with metadata for accurate source overflow display",
    "description": "align action string with metadata for accurate source overflow display",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add regex pattern for new format",
            "description": "Add regex pattern for new format: `/Found\\s+\\d+\\s+results\\s+from\\s+(\\d+)\\s+sources/`"
          },
          {
            "title": "ThinkingBlock",
            "description": "ThinkingBlock: Add `cursor-pointer` for clickable affordance"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "\"Found 30 results from web + X\" but displayed 6...",
            "description": "\"Found 30 results from web + X\" but displayed 6 badges + \"+13\" = 19, not 30."
          },
          {
            "title": "Root cause",
            "description": "Root cause: semantic mismatch between action string and metadata:"
          },
          {
            "title": "Action",
            "description": "Action: \"Found 23 results\" (total search items)"
          },
          {
            "title": "Metadata",
            "description": "Metadata: `sources_total: 12` (unique domains)"
          },
          {
            "title": "Users expected +N to match the number in the action...",
            "description": "Users expected +N to match the number in the action string."
          },
          {
            "title": "Change emit format from \"Found {N} results\" to...",
            "description": "Change emit format from `\"Found {N} results\"` to `\"Found {N} results from {M} sources\"`"
          },
          {
            "title": "Change emit format from \"Found {N} results from web...",
            "description": "Change emit format from `\"Found {N} results from web + X\"` to same unified format"
          },
          {
            "title": "Both results count AND sources count now visible in...",
            "description": "Both results count AND sources count now visible in action string"
          },
          {
            "title": "Extract sources count (M) for overflow calculation,...",
            "description": "Extract sources count (M) for overflow calculation, not results count (N)"
          },
          {
            "title": "Render with minimalist-typography",
            "description": "Render with minimalist-typography: Found (muted) **23** results from (muted) **12** sources"
          },
          {
            "title": "Fallback to metadata totals when action doesn't...",
            "description": "Fallback to metadata totals when action doesn't match pattern"
          },
          {
            "title": "ThinkingBlock",
            "description": "ThinkingBlock: Chevron arrow now hover-only (`opacity-0 group-hover:opacity-100`)"
          },
          {
            "title": "ChatInput",
            "description": "ChatInput: Reduce shadow intensity, remove borders for cleaner look"
          },
          {
            "title": "TranscriptRow",
            "description": "TranscriptRow: Remove redundant source overflow badge (count shown in text)"
          },
          {
            "title": "Before",
            "description": "Before: `action: \"Found 23 results from web + X\", sourcesTotal: 12, overflow: 6`"
          },
          {
            "title": "After",
            "description": "After: `action: \"Found 23 results from 12 sources\", actionCount: 12, overflow: 6`"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "ThinkingBlock Sources row showed incorrect +N...",
            "description": "ThinkingBlock Sources row showed incorrect `+N` overflow count. Action said"
          },
          {
            "title": "Verified via Debug Mode runtime logs",
            "description": "Verified via Debug Mode runtime logs:"
          },
          {
            "title": "Overflow now correctly shows +6 (12 sources - 6...",
            "description": "Overflow now correctly shows `+6` (12 sources - 6 displayed = 6 remaining)."
          }
        ]
      }
    ]
  },
  {
    "version": "0cc19d1",
    "date": "Feb 03, 2026",
    "tags": [
      "Quant",
      "MCP"
    ],
    "title": "consolidate MCP tools and add configurable shock analysis",
    "description": "consolidate MCP tools and add configurable shock analysis",
    "groups": [
      {
        "type": "Added",
        "items": [
          {
            "title": "Add shock_profile enum to quant_deep_scan",
            "description": "Add `shock_profile` enum to quant_deep_scan: mild/standard/severe"
          },
          {
            "title": "New QuantDirectives fields",
            "description": "New QuantDirectives fields: shock_profile, shock_income_drop_pct,"
          }
        ]
      },
      {
        "type": "Changed",
        "items": [
          {
            "title": "Remove cashflow_simulate_discrete_expense tool (22...",
            "description": "Remove `cashflow_simulate_discrete_expense` tool (22 → 21 tools)"
          },
          {
            "title": "Retain quant_simulate_spending as single spending...",
            "description": "Retain `quant_simulate_spending` as single spending simulation endpoint"
          },
          {
            "title": "Auto-fetches financial snapshot (no manual param...",
            "description": "Auto-fetches financial snapshot (no manual param passing)"
          },
          {
            "title": "Provides full risk assessment (opportunity cost,...",
            "description": "Provides full risk assessment (opportunity cost, liquidity coverage)"
          },
          {
            "title": "Emits rich indicator_values for UI transparency",
            "description": "Emits rich indicator_values for UI transparency"
          },
          {
            "title": "mild",
            "description": "mild: income -10%, expense +5%"
          },
          {
            "title": "standard",
            "description": "standard: income -20%, expense +15% (default)"
          },
          {
            "title": "severe",
            "description": "severe: income -30%, expense +20%"
          },
          {
            "title": "\"conservative/safe/保守\" → severe shock",
            "description": "\"conservative/safe/保守\" → severe shock"
          },
          {
            "title": "\"aggressive/激进\" → mild shock",
            "description": "\"aggressive/激进\" → mild shock"
          },
          {
            "title": "shock_expense_increase_pct",
            "description": "shock_expense_increase_pct"
          },
          {
            "title": "Emit indicator_values on tool completion for",
            "description": "Emit `indicator_values` on tool completion for:"
          },
          {
            "title": "quant_simulate_spending",
            "description": "quant_simulate_spending: runway change, recommendation, concentration,"
          },
          {
            "title": "emergency fund, opportunity cost",
            "description": "emergency fund, opportunity cost"
          },
          {
            "title": "quant_get_expenses",
            "description": "quant_get_expenses: total, categories, top category, vs prev period"
          },
          {
            "title": "quant_get_income",
            "description": "quant_get_income: total, sources, top source"
          },
          {
            "title": "quant_get_cashflow",
            "description": "quant_get_cashflow: avg income/expense/net per month"
          },
          {
            "title": "quant_deep_scan",
            "description": "quant_deep_scan: net worth, runway, burn rate"
          },
          {
            "title": "Surface...",
            "description": "Surface shock_profile/income_drop_pct/expense_increase_pct in metadata"
          },
          {
            "title": "ThinkingBlock",
            "description": "ThinkingBlock: display shock parameters (profile, income %, expense %)"
          },
          {
            "title": "with minimalist typography compliance",
            "description": "with minimalist typography compliance"
          }
        ]
      },
      {
        "type": "Fixed",
        "items": [
          {
            "title": "Orchestrator auto-resolves profile from query sentiment",
            "description": "Orchestrator auto-resolves profile from query sentiment:"
          },
          {
            "title": "Bug Fix",
            "description": "Fix `get_income_by_period` date filter tuple unpacking in firefly_db.py"
          }
        ]
      }
    ]
  }
];
