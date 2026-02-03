# Vestry Structure Skill

Scan and update the project architecture map. Use when user says "vestry", "/vestry", "update structure", "scan project", or wants to refresh the project layout knowledge.

## When to Use

- User says "/vestry" or "vestry structure"
- After significant project changes (new modules, refactoring)
- When Agent seems unaware of current project layout
- Periodically to keep architecture map fresh

## Output Files

Update `.cursor/identity/PROJECT_STRUCTURE.md` with the scanned structure.
Keep `.cursor/identity/TOC.md` accurate if new reference docs are added.

## Scan Process

### Step 1: Scan Backend Structure

Scan `vestry/` directory following Clean Architecture layers:

```
vestry/
├── domain/           # Core business logic (NO external deps)
│   ├── entities/     # Data structures
│   └── interfaces/   # Abstract protocols
├── application/      # Use cases & orchestration
│   └── services/     # Business logic services
├── infrastructure/   # External adapters
│   ├── repositories/ # Data access implementations
│   ├── clients/      # External API clients
│   └── rag/          # RAG/Vector search
├── presentation/     # HTTP layer
│   ├── routers/      # FastAPI endpoints
│   ├── schemas/      # Pydantic DTOs
│   └── dependencies/ # DI setup
├── agents/           # AI Agents
├── orchestrator/     # Agent orchestration
└── mcp_servers/      # MCP tool servers
```

For each directory, identify:
- Key files and their purpose
- Public interfaces/exports
- Dependencies between layers

### Step 2: Scan Frontend Structure

Scan `frontend/src/` following Feature-Sliced Design. If the current layout diverges (e.g., `components/`-first), note that explicitly in PROJECT_STRUCTURE.

```
frontend/src/
├── app/              # Global config, providers, routing
├── pages/            # Route compositions
├── widgets/          # Complex UI blocks
├── features/         # User interactions
├── entities/         # Business domain UI
└── shared/           # Reusable infrastructure
    ├── api/          # API client
    ├── ui/           # UI components
    ├── lib/          # Utilities
    └── hooks/        # Custom hooks
```

### Step 3: Identify Key Entry Points

Document:
- Backend entry: `vestry/presentation/app.py`
- Frontend entry: `frontend/src/main.tsx`
- Frontend app root: `frontend/src/app/index.tsx`
- Config files: `pyproject.toml`, `package.json`, `justfile`
- Environment: `config/.env.local`

### Step 4: Summarize current session


### Step 5: Update PROJECT_STRUCTURE.md

Write the scanned structure to `.cursor/identity/PROJECT_STRUCTURE.md` in this format:

```markdown
# Vestry Project Structure

*Last scanned: YYYY-MM-DDTHH:MM:SSZ*

## Backend (vestry/)

### Domain Layer
- `entities/`: [list key entities]
- `interfaces/`: [list key protocols]

### Application Layer
- `services/`: [list services and their purpose]

### Infrastructure Layer
- `repositories/`: [implementations]
- `clients/`: [external clients]
- `rag/`: [RAG components]

### Presentation Layer
- `routers/`: [API endpoints]
- `schemas/`: [DTOs]

### Agents
- [list agents and their roles]

## Frontend (frontend/src/)

### Pages
- [list pages]

### Features
- [list features]

### Widgets
- [list widgets]

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry |
| `frontend/src/app/index.tsx` | React entry |
| ... | ... |

## Recent Changes

- [Note any significant changes since last scan]
```

### Step 5: Confirm Update

Report:
- Files scanned
- New modules discovered
- Any structural issues detected (circular deps, misplaced files)

## Quick Scan Commands

Use these to gather structure quickly:

```bash
# Backend structure
find vestry -type f -name "*.py" | head -50

# Frontend structure  
find frontend/src -type f -name "*.tsx" | head -50

# Key exports
grep -r "^class\|^def\|^export" vestry/domain --include="*.py" | head -20
```

## Architecture Reference

Use `.cursor/identity/reference/vestry-architecture.md` as the authoritative reference for Clean Architecture and FSD rules.

## Integration

After updating PROJECT_STRUCTURE.md, the agent-soul.mdc rule will automatically reference it in future conversations.
