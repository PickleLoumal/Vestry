# MCP Manual (Vestry)

This document describes how MCP (Model Context Protocol) is implemented in Vestry.
It is an in-process tool system that exposes agent capabilities as callable tools.

## Scope
- In-process MCP servers (no external MCP network)
- Tools are defined with JSON schemas and metadata
- Orchestrator selects, schedules, and executes tools

## Core Interfaces
- `vestry/mcp_servers/base.py`
  - `ToolSpec`: tool metadata (name, description, schemas, tags, examples)
  - `ToolCall`: tool invocation request
  - `ToolResult`: tool invocation response
  - `BaseMcpServer`: server interface (`list_tools`, `call_tool`)

## MCP Servers
- `vestry/mcp_servers/quant/`: financial analysis tools
- `vestry/mcp_servers/scout/`: research tools
- `vestry/mcp_servers/strategist/`: output formatting tools

Each server provides:
- `tools.py`: `ToolSpec` list
- `server.py`: `call_tool` implementation that calls the agent
- Optional schemas (e.g., `quant/schemas.py`)

## Tool Routing
- `vestry/orchestrator/tools.py`
  - `McpToolRouter` builds a map of tool name -> server
  - Tools can be called as `server.tool` or by unique short name

## Tool Scheduling
- `vestry/orchestrator/scheduler.py`
  - Executes tools with dependency resolution
  - Builds execution waves (parallel where possible)
  - Injects outputs into downstream tool args (`inject_from`)
  - Emits progress events via `on_event`

## Tool Discovery (RAG)
- `vestry/orchestrator/rag_retriever.py`
  - Indexes all `ToolSpec` entries into vector store
  - Phase 1: retrieve data tools (quant/scout)
  - Phase 2: retrieve output tools (strategist)

## Orchestrator Flow
- `vestry/orchestrator/agent.py`
  1. Retrieve data tools (RAG)
  2. LLM plans `ToolCallSpec` list
  3. Scheduler executes tools (parallel + dependencies)
  4. Summarize data results
  5. Retrieve output tools (RAG)
  6. LLM selects output tool and executes

## API Entry Points
- `vestry/presentation/routers/agents.py`
  - `/analyze`: synchronous response
  - `/analyze/stream`: NDJSON stream with progress events

## Example Tool Plan (Pseudo)
- `scout_web_search` -> returns price
- `quant_simulate_spending` (inject price from scout result)
- `strategist_simulation_matrix` to format final response

## Extension Checklist
1. Add `ToolSpec` to `<server>/tools.py`
2. Implement handler in `<server>/server.py`
3. Ensure inputs/outputs are JSON-serializable
4. Add tags/examples for better RAG retrieval
5. Avoid duplicate tool names across servers

## Common Pitfalls
- Duplicate tool names (ambiguous short calls)
- Circular dependencies in tool plan (scheduler will error)
- Non-serializable outputs (normalize to dict/list/primitive)
