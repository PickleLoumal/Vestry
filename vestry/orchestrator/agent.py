"""
Tool-driven orchestrator using RAG + MCP tool routing.
"""

from __future__ import annotations

from typing import Any

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.domain.health import DataHealthReport
from vestry.infrastructure.clients.langchain_llm import get_langchain_llm
from vestry.infrastructure.rag import MemoryContext, RagStore
from vestry.logging import get_logger
from vestry.mcp_servers import QuantMcpServer, ScoutMcpServer
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord, ToolCallSpec
from vestry.orchestrator.prompts.system import (
    MEMORY_CONTEXT_SECTION,
    TOOL_PLANNER_SCHEMA,
    TOOL_PLANNER_SYSTEM,
)
from vestry.orchestrator.rag_retriever import RagToolRetriever
from vestry.orchestrator.tools import McpToolRouter

logger = get_logger(__name__)


class ToolPlan(BaseModel):
    output_schema: str = Field(default="general_advice")
    tool_calls: list[ToolCallSpec] = Field(default_factory=list)
    reasoning: str = Field(default="")


class Orchestrator:
    """
    Tool-driven Orchestrator.

    Uses RAG to retrieve relevant tools and an LLM to produce a tool plan.
    """

    def __init__(
        self,
        rag_store: RagStore | None = None,
        tool_router: McpToolRouter | None = None,
        llm: ChatOpenAI | None = None,
    ) -> None:
        self._rag_store = rag_store or RagStore()
        self._quant_server = QuantMcpServer()
        self._scout_server = ScoutMcpServer()
        self._tool_router = tool_router or McpToolRouter(
            [self._quant_server, self._scout_server]
        )
        self._retriever = RagToolRetriever(
            self._rag_store, [self._quant_server, self._scout_server]
        )
        self._llm = llm or get_langchain_llm()

    async def run(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
        memory_context: MemoryContext | None = None,
    ) -> OrchestrationResult:
        # No default tool calls - only call tools when LLM decides they're needed
        # account_schema can be passed explicitly if needed, otherwise left empty

        tool_docs = await self._retriever.retrieve(user_query)
        tools_text = self._format_tool_docs(tool_docs)

        plan = await self._plan_tools(user_query, tools_text, account_schema, memory_context)
        # Note: Empty tool_calls is allowed for conversational queries (hi, hello, etc.)
        # The Strategist will handle generating an appropriate response without data

        tool_results: list[ToolCallRecord] = []
        quant_report: QuantReport | SpendingSimulationReport | None = None
        scout_payload: dict[str, Any] | None = None
        health: DataHealthReport | None = None

        for call in plan.tool_calls:
            result = await self._tool_router.call(call.name, call.arguments)
            tool_results.append(
                ToolCallRecord(
                    name=call.name,
                    ok=result.ok,
                    output=result.output if isinstance(result.output, dict) else None,
                    error=result.error,
                )
            )

            if result.ok and isinstance(result.output, dict):
                if self._is_scout_tool(call.name):
                    scout_payload = self._merge_scout_payload(scout_payload, result.output)
                    continue

                report, health_report = self._extract_quant_result(result.output)
                if report is not None:
                    quant_report = report
                if health_report is not None:
                    health = health_report

        if health is None:
            health = DataHealthReport.healthy()

        return OrchestrationResult(
            output_schema=plan.output_schema,
            quant_report=quant_report,
            scout_payload=scout_payload,
            health=health,
            tool_calls=tool_results,
            reasoning=plan.reasoning,
        )

    async def close(self) -> None:
        """Clean up resources."""
        # Close RAG store connection pool
        await self._rag_store.close()

    async def _plan_tools(
        self,
        query: str,
        tools_text: str,
        account_schema: list[str] | None,
        memory_context: MemoryContext | None = None,
    ) -> ToolPlan:
        account_context = ""
        if account_schema:
            account_context = f"AccountSchema: {', '.join(account_schema[:30])}"

        # Format memory context for prompt injection
        memory_text = ""
        if memory_context and not memory_context.is_empty:
            memory_text = MEMORY_CONTEXT_SECTION.format(
                memory_context=memory_context.to_prompt_context()
            )

        # Build system prompt with optional memory context
        system_prompt = TOOL_PLANNER_SYSTEM
        if memory_text:
            system_prompt = f"{system_prompt}\n\n{memory_text}"
        system_prompt = f"{system_prompt}\n\n{TOOL_PLANNER_SCHEMA}"

        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system_prompt),
                (
                    "human",
                    "AvailableTools:\n{tools}\n\n{account_context}\nUserQuery: {query}",
                ),
            ]
        )
        parser = JsonOutputParser(pydantic_object=ToolPlan)
        # Use LangChain's native binding for JSON mode
        llm_with_json = self._llm.bind(
            response_format={"type": "json_object"},
            temperature=0.0,
        )
        chain = prompt | llm_with_json | parser

        try:
            result = await chain.ainvoke(
                {
                    "query": query,
                    "tools": tools_text,
                    "account_context": account_context,
                }
            )
            # JsonOutputParser returns dict, convert to ToolPlan
            if isinstance(result, dict):
                result = ToolPlan.model_validate(result)
            logger.debug(
                "tool_plan_generated",
                has_memory_context=memory_context is not None and not memory_context.is_empty,
                tool_count=len(result.tool_calls),
            )
            return result
        except Exception as exc:
            logger.warning("tool_plan_parse_failed", error=str(exc))
            return ToolPlan(output_schema="general_advice", tool_calls=[])

    def _format_tool_docs(self, tool_docs: list[dict[str, Any]]) -> str:
        if not tool_docs:
            return "None"
        lines: list[str] = []
        for doc in tool_docs:
            lines.append(doc.get("document", ""))
        return "\n---\n".join(lines)

    def _extract_quant_result(
        self, payload: dict[str, Any]
    ) -> tuple[QuantReport | SpendingSimulationReport | None, DataHealthReport | None]:
        report_data = payload.get("report")
        health_data = payload.get("health")

        report: QuantReport | SpendingSimulationReport | None = None
        health: DataHealthReport | None = None

        if isinstance(report_data, dict):
            try:
                report = QuantReport.model_validate(report_data)
            except Exception:
                try:
                    report = SpendingSimulationReport.model_validate(report_data)
                except Exception as exc:
                    logger.warning("quant_report_parse_failed", error=str(exc))

        if isinstance(health_data, dict):
            try:
                health = DataHealthReport(**health_data)
            except Exception as exc:
                logger.warning("health_parse_failed", error=str(exc))

        return report, health

    @staticmethod
    def _is_scout_tool(tool_name: str) -> bool:
        normalized = tool_name.split(".", 1)[-1]
        return normalized.startswith("scout_")

    def _merge_scout_payload(
        self,
        existing: dict[str, Any] | None,
        incoming: dict[str, Any],
    ) -> dict[str, Any]:
        if not existing:
            return dict(incoming)

        merged = dict(existing)

        def _merge_unique_list(
            current: list[Any] | None, new_values: list[Any] | None
        ) -> list[Any]:
            import json

            current = current or []
            new_values = new_values or []
            merged_list: list[Any] = []
            seen: set[str] = set()
            for item in current + new_values:
                if isinstance(item, (dict, list)):
                    key = json.dumps(item, sort_keys=True, default=str)
                else:
                    key = str(item)
                if key in seen:
                    continue
                seen.add(key)
                merged_list.append(item)
            return merged_list

        summary = incoming.get("summary")
        if summary:
            existing_summary = merged.get("summary")
            if not existing_summary:
                merged["summary"] = summary
            elif summary not in existing_summary:
                merged["summary"] = f"{existing_summary}\n{summary}"

        merged["signals"] = _merge_unique_list(
            merged.get("signals"), incoming.get("signals")
        )
        merged["social_signals"] = _merge_unique_list(
            merged.get("social_signals"), incoming.get("social_signals")
        )
        merged["source_urls"] = _merge_unique_list(
            merged.get("source_urls"), incoming.get("source_urls")
        )

        merged["market_data"] = {
            **(merged.get("market_data") or {}),
            **(incoming.get("market_data") or {}),
        }
        merged["macro_data"] = {
            **(merged.get("macro_data") or {}),
            **(incoming.get("macro_data") or {}),
        }

        merged["structured_citations"] = _merge_unique_list(
            merged.get("structured_citations"), incoming.get("structured_citations")
        )

        for key in [
            "source",
            "timestamp",
            "query",
            "intent",
            "extracted_price",
            "price_breakdown",
        ]:
            value = incoming.get(key)
            if value is not None:
                merged[key] = value

        return merged
