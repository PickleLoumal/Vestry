"""
Tool-driven orchestrator using RAG + MCP tool routing.
"""

from __future__ import annotations

from typing import Any, Callable, Literal

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.domain.health import DataHealthReport
from vestry.infrastructure.clients.langchain_llm import get_langchain_llm
from vestry.infrastructure.rag import MemoryContext, RagStore
from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger
from vestry.mcp_servers import QuantMcpServer, ScoutMcpServer, StrategistMcpServer
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord, ToolCallSpec
from vestry.orchestrator.prompts.system import (
    CFO_KNOWLEDGE_SECTION,
    MEMORY_CONTEXT_SECTION,
    OUTPUT_PLANNER_SCHEMA,
    OUTPUT_PLANNER_SYSTEM,
    TOOL_PLANNER_SCHEMA,
    TOOL_PLANNER_SYSTEM,
)
from vestry.orchestrator.rag_retriever import RagToolRetriever
from vestry.orchestrator.scheduler import ToolScheduler
from vestry.orchestrator.tools import McpToolRouter

logger = get_logger(__name__)

SHOCK_PROFILE_PRESETS: dict[str, tuple[float, float]] = {
    "mild": (0.1, 0.05),
    "standard": (0.2, 0.15),
    "severe": (0.3, 0.2),
}

CONSERVATIVE_SHOCK_HINTS = (
    "safe",
    "conservative",
    "low risk",
    "risk averse",
    "risk-averse",
    "cautious",
    "保守",
    "稳健",
    "低风险",
    "风险低",
    "安全",
    "谨慎",
)

AGGRESSIVE_SHOCK_HINTS = (
    "aggressive",
    "high risk",
    "risk seeking",
    "risk-seeking",
    "speculative",
    "激进",
    "高风险",
    "冒险",
    "进取",
)

class DataToolPlan(BaseModel):
    tool_calls: list[ToolCallSpec] = Field(default_factory=list)
    reasoning: str = Field(default="")


class OutputToolPlan(BaseModel):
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
        knowledge_store: KnowledgeStore | None = None,
    ) -> None:
        self._rag_store = rag_store or RagStore()
        self._knowledge_store = knowledge_store or KnowledgeStore()
        self._quant_server = QuantMcpServer()
        self._scout_server = ScoutMcpServer()
        self._strategist_server = StrategistMcpServer()
        self._tool_router = tool_router or McpToolRouter(
            [self._quant_server, self._scout_server, self._strategist_server]
        )
        self._retriever = RagToolRetriever(
            self._rag_store,
            [self._quant_server, self._scout_server, self._strategist_server],
        )
        self._scheduler = ToolScheduler(self._tool_router)
        self._llm = llm or get_langchain_llm()

    async def run(
        self,
        user_query: str,
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ],
        account_schema: list[str] | None = None,
        memory_context: MemoryContext | None = None,
        skip_strategist: bool = False,
    ) -> OrchestrationResult:
        """
        Run orchestration with streaming event callback.

        Args:
            user_query: The user's query
            on_event: Callback for streaming events to UI.
                      Signature: (agent, action, phase, metadata) -> None
            account_schema: Optional list of account types for context
            memory_context: Optional memory context from previous interactions
            skip_strategist: If True, skip Phase 2 strategist execution.
                            Data tools + output planning still run, but the
                            strategist LLM call is deferred to the caller
                            (for streaming synthesis).

        Returns:
            OrchestrationResult with all data from the orchestration.
            When skip_strategist=True, strategist_output will be None.
        """

        def emit(
            agent: Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
            action: str,
            phase: Literal["init", "memory", "tools", "synthesis", "complete"],
            metadata: dict[str, Any] | None = None,
        ) -> None:
            """Emit event to callback if provided."""
            on_event(agent, action, phase, metadata)

        logger.info(
            "orchestrator_run_start",
            query_preview=user_query[:80],
            has_memory_context=memory_context is not None and not memory_context.is_empty,
        )

        # ═══════════════════════════════════════════════════════════════════════
        # PRE-PHASE: Retrieve CFO Knowledge for Tool Planning
        # ═══════════════════════════════════════════════════════════════════════
        cfo_knowledge: list[KnowledgeEntry] = []
        try:
            emit("orchestrator", "Retrieving CFO knowledge for planning", "init")
            logger.info("cfo_knowledge_retrieval_start", phase="pre")
            cfo_knowledge = await self._knowledge_store.search(
                query=user_query,
                category="cfo",
                source="charlie",
                k=4,
            )
            logger.info(
                "cfo_knowledge_retrieval_complete",
                phase="pre",
                result_count=len(cfo_knowledge),
            )
            # Emit CFO knowledge titles for chain-of-thought display
            if cfo_knowledge:
                emit(
                    "orchestrator",
                    f"Found {len(cfo_knowledge)} CFO knowledge entries",
                    "init",
                    {
                        "sources": [k.title for k in cfo_knowledge[:6]],
                        "sources_total": len(cfo_knowledge),
                    },
                )
        except Exception as exc:
            logger.warning("cfo_knowledge_retrieval_failed", phase="pre", error=str(exc))

        # ═══════════════════════════════════════════════════════════════════════
        # PHASE 1: Data Tool Selection (RAG → LLM → Execute)
        # ═══════════════════════════════════════════════════════════════════════
        emit("orchestrator", "Retrieving relevant tools from knowledge base", "tools")
        logger.info("phase1_rag_retrieval_start", phase="data_tools")
        data_tool_docs = await self._retriever.retrieve_data_tools(user_query)
        data_tools_text = self._format_tool_docs(data_tool_docs)

        # Log retrieved tools for debugging
        retrieved_data_tools = [
            doc.get("metadata", {}).get("tool_name", "unknown")
            for doc in data_tool_docs
        ]
        logger.info(
            "phase1_rag_retrieval_complete",
            phase="data_tools",
            retrieved_count=len(data_tool_docs),
            tools=retrieved_data_tools,
        )
        emit(
            "orchestrator",
            f"Found {len(data_tool_docs)} relevant tools",
            "tools",
            {"tools": retrieved_data_tools},
        )

        emit("orchestrator", "Planning data collection strategy", "tools")
        logger.info("phase1_llm_planning_start", phase="data_tools")
        data_plan = await self._plan_data_tools(
            user_query, data_tools_text, account_schema, memory_context, cfo_knowledge
        )
        planned_data_tools = [call.name for call in data_plan.tool_calls]
        logger.info(
            "phase1_llm_planning_complete",
            phase="data_tools",
            planned_count=len(data_plan.tool_calls),
            tools=planned_data_tools,
            reasoning=data_plan.reasoning[:200] if data_plan.reasoning else None,
        )
        # Build metadata with tools and optional reasoning preview
        plan_metadata: dict[str, Any] = {"tools": planned_data_tools}
        if data_plan.reasoning:
            # Truncate reasoning for display (first sentence or 100 chars)
            reasoning_preview = data_plan.reasoning.split(".")[0][:100]
            if len(data_plan.reasoning) > len(reasoning_preview):
                reasoning_preview += "..."
            plan_metadata["reasoning"] = reasoning_preview
        emit(
            "orchestrator",
            f"Planned {len(data_plan.tool_calls)} tools: {', '.join(planned_data_tools) or 'none'}",
            "tools",
            plan_metadata,
        )

        # Inject shock parameters for deep_scan if planner omitted them
        self._apply_quant_shock_profile(data_plan.tool_calls, user_query)

        # Execute tools using scheduler (parallel + dependency resolution)
        # The scheduler now handles fine-grained events via the on_event callback
        logger.info(
            "phase1_scheduler_execution_start",
            tool_count=len(data_plan.tool_calls),
            has_dependencies=any(call.depends_on for call in data_plan.tool_calls),
        )

        tool_results, tool_outputs = await self._scheduler.execute(
            data_plan.tool_calls, on_event=emit
        )

        # Extract results from tool outputs
        quant_report: QuantReport | SpendingSimulationReport | None = None
        scout_payload: dict[str, Any] | None = None
        health: DataHealthReport | None = None
        fx_rates: dict[str, Any] | None = None

        for record in tool_results:
            if not record.ok or not record.output:
                continue

            if self._is_scout_tool(record.name):
                scout_payload = self._merge_scout_payload(scout_payload, record.output)
            elif self._is_market_fx_tool(record.name):
                # Capture FX rates separately — not a QuantReport
                fx_rates = record.output
                logger.debug(
                    "phase1_fx_rates_captured",
                    source=record.name,
                    rate_count=len(record.output) if isinstance(record.output, dict) else 0,
                )
            else:
                report, health_report = self._extract_quant_result(record.output)
                if report is not None:
                    quant_report = report
                    logger.debug(
                        "phase1_quant_report_extracted",
                        report_type=type(report).__name__,
                        source=record.name,
                    )
                if health_report is not None:
                    health = health_report

        # Inject FX rates into scout_payload so Strategist can use real rates
        if fx_rates:
            if scout_payload is None:
                scout_payload = {}
            scout_payload["fx_rates"] = fx_rates
            logger.info("phase1_fx_rates_injected_into_scout", has_scout=bool(scout_payload))

        if health is None:
            health = DataHealthReport.healthy()

        logger.info(
            "phase1_execution_complete",
            tools_executed=len(tool_results),
            tools_succeeded=sum(1 for r in tool_results if r.ok),
            has_quant_report=quant_report is not None,
            quant_report_type=type(quant_report).__name__ if quant_report else None,
            has_scout_payload=scout_payload is not None,
            health_status=health.status.value,
        )

        # ═══════════════════════════════════════════════════════════════════════
        # PHASE 2: Output Tool Selection (RAG → LLM → Execute)
        # ═══════════════════════════════════════════════════════════════════════
        logger.info("phase2_data_summary_build_start", phase="output_tools")
        data_summary = self._build_data_summary(
            user_query=user_query,
            quant_report=quant_report,
            scout_payload=scout_payload,
            health=health,
            tool_calls=tool_results,
        )
        logger.debug(
            "phase2_data_summary_built",
            summary_preview=data_summary[:300] if data_summary else None,
            summary_lines=data_summary.count("\n") + 1 if data_summary else 0,
        )

        logger.info("phase2_rag_retrieval_start", phase="output_tools")
        output_tool_docs = await self._retriever.retrieve_output_tools(
            user_query, data_summary=data_summary
        )
        output_tools_text = self._format_tool_docs(output_tool_docs)

        # Log retrieved output tools
        retrieved_output_tools = [
            doc.get("metadata", {}).get("tool_name", "unknown")
            for doc in output_tool_docs
        ]
        logger.info(
            "phase2_rag_retrieval_complete",
            phase="output_tools",
            retrieved_count=len(output_tool_docs),
            tools=retrieved_output_tools,
        )

        logger.info("phase2_llm_planning_start", phase="output_tools")
        output_plan = await self._plan_output_tool(
            user_query, output_tools_text, data_summary, memory_context
        )
        planned_output_tools = [call.name for call in output_plan.tool_calls]
        logger.info(
            "phase2_llm_planning_complete",
            phase="output_tools",
            planned_count=len(output_plan.tool_calls),
            tools=planned_output_tools,
            reasoning=output_plan.reasoning[:200] if output_plan.reasoning else None,
        )

        # CFO knowledge already retrieved in pre-phase, reuse for strategist
        logger.info(
            "phase2_cfo_knowledge_reuse",
            knowledge_count=len(cfo_knowledge),
        )

        strategist_output: dict[str, Any] | None = None
        output_schema = self._infer_output_schema(quant_report)
        logger.debug(
            "phase2_output_schema_inferred",
            output_schema=output_schema,
            quant_report_type=type(quant_report).__name__ if quant_report else None,
        )

        if not output_plan.tool_calls:
            fallback_tool = self._default_output_tool(output_schema)
            output_plan = OutputToolPlan(
                tool_calls=[ToolCallSpec(name=fallback_tool, arguments={})],
                reasoning="fallback_no_output_plan",
            )
            logger.warning(
                "phase2_fallback_triggered",
                reason="llm_returned_empty_plan",
                inferred_output_schema=output_schema,
                fallback_tool=fallback_tool,
            )

        if skip_strategist:
            logger.info(
                "phase2_strategist_skipped",
                reason="streaming_mode",
                output_schema=output_schema,
                planned_tool=output_plan.tool_calls[0].name if output_plan.tool_calls else None,
            )
            emit("strategist", "Strategist deferred to streaming mode", "synthesis", None)
        elif output_plan.tool_calls:
            if len(output_plan.tool_calls) > 1:
                logger.warning(
                    "phase2_multiple_tools_planned",
                    tool_count=len(output_plan.tool_calls),
                    using_first=output_plan.tool_calls[0].name,
                )
            call = output_plan.tool_calls[0]

            quant_payload: dict[str, Any] = (
                quant_report.model_dump() if quant_report else {}
            )
            arguments = dict(call.arguments or {})
            arguments["scout_payload"] = scout_payload
            arguments["quant_data"] = quant_payload
            arguments["issues"] = quant_payload.get("issues", [])
            arguments["user_query"] = user_query
            arguments["memory_context"] = memory_context
            arguments["cfo_knowledge"] = cfo_knowledge

            logger.info(
                "phase2_execution_start",
                tool_name=call.name,
                has_quant_data=bool(quant_payload),
                has_scout_payload=scout_payload is not None,
            )
            emit("strategist", f"Synthesizing response via {call.name.split('.')[-1]}", "synthesis")
            result = await self._tool_router.call(call.name, arguments, emit)
            tool_results.append(
                ToolCallRecord(
                    name=call.name,
                    ok=result.ok,
                    output=result.output if isinstance(result.output, dict) else None,
                    error=result.error,
                )
            )
            logger.info(
                "phase2_execution_complete",
                tool_name=call.name,
                ok=result.ok,
                error=result.error[:100] if result.error else None,
            )

            if result.ok and isinstance(result.output, dict):
                strategist_output = result.output.get("strategist_output")
                output_schema = result.output.get("response_type", output_schema)
                logger.info(
                    "phase2_strategist_output_extracted",
                    response_type=output_schema,
                    has_strategist_output=strategist_output is not None,
                )

        reasoning_parts = [
            part
            for part in [data_plan.reasoning, output_plan.reasoning]
            if part
        ]

        # ═══════════════════════════════════════════════════════════════════════
        # ORCHESTRATION COMPLETE
        # ═══════════════════════════════════════════════════════════════════════
        all_tools_used = [r.name for r in tool_results]
        logger.info(
            "orchestrator_run_complete",
            output_schema=output_schema,
            total_tools_executed=len(tool_results),
            tools_used=all_tools_used,
            has_strategist_output=strategist_output is not None,
            health_status=health.status.value,
        )

        return OrchestrationResult(
            output_schema=output_schema,
            quant_report=quant_report,
            scout_payload=scout_payload,
            health=health,
            strategist_output=strategist_output,
            tool_calls=tool_results,
            reasoning=" | ".join(reasoning_parts) if reasoning_parts else None,
            cfo_knowledge=cfo_knowledge,
        )

    async def close(self) -> None:
        """Clean up resources."""
        # Close RAG store connection pool
        await self._rag_store.close()
        await self._knowledge_store.close()

    async def _plan_data_tools(
        self,
        query: str,
        tools_text: str,
        account_schema: list[str] | None,
        memory_context: MemoryContext | None = None,
        cfo_knowledge: list[KnowledgeEntry] | None = None,
    ) -> DataToolPlan:
        account_context = ""
        if account_schema:
            account_context = f"AccountSchema: {', '.join(account_schema[:30])}"

        # Format memory context for prompt injection
        memory_text = ""
        if memory_context and not memory_context.is_empty:
            memory_text = MEMORY_CONTEXT_SECTION.format(
                memory_context=memory_context.to_prompt_context()
            )

        # Format CFO knowledge for prompt injection
        cfo_text = ""
        if cfo_knowledge:
            knowledge_items = []
            for entry in cfo_knowledge:
                knowledge_items.append(f"**{entry.title}**: {entry.content[:300]}")
            cfo_text = CFO_KNOWLEDGE_SECTION.format(
                cfo_knowledge="\n\n".join(knowledge_items)
            )

        # Build system prompt with optional memory and CFO knowledge context
        system_prompt = TOOL_PLANNER_SYSTEM
        if cfo_text:
            system_prompt = f"{system_prompt}\n\n{cfo_text}"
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
        parser = JsonOutputParser(pydantic_object=DataToolPlan)
        # Use LangChain's native binding for JSON mode
        # max_tokens=2048: planning JSON needs more output space than default 800
        # (Gemini tokenizer is less efficient, 800 causes flaky truncation)
        llm_with_json = self._llm.bind(
            response_format={"type": "json_object"},
            temperature=0.0,
            max_tokens=2048,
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
            # JsonOutputParser returns dict, convert to DataToolPlan
            if isinstance(result, dict):
                result = DataToolPlan.model_validate(result)
            logger.debug(
                "data_tool_plan_generated",
                has_memory_context=memory_context is not None and not memory_context.is_empty,
                has_cfo_knowledge=bool(cfo_knowledge),
                cfo_knowledge_count=len(cfo_knowledge) if cfo_knowledge else 0,
                tool_count=len(result.tool_calls),
            )
            return result
        except Exception as exc:
            logger.warning("tool_plan_parse_failed", error=str(exc))
            return DataToolPlan(tool_calls=[])

    async def _plan_output_tool(
        self,
        query: str,
        tools_text: str,
        data_summary: str,
        memory_context: MemoryContext | None = None,
    ) -> OutputToolPlan:
        # Format memory context for prompt injection
        memory_text = ""
        if memory_context and not memory_context.is_empty:
            memory_text = MEMORY_CONTEXT_SECTION.format(
                memory_context=memory_context.to_prompt_context()
            )

        system_prompt = OUTPUT_PLANNER_SYSTEM
        if memory_text:
            system_prompt = f"{system_prompt}\n\n{memory_text}"
        system_prompt = f"{system_prompt}\n\n{OUTPUT_PLANNER_SCHEMA}"

        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system_prompt),
                (
                    "human",
                    "AvailableTools:\n{tools}\n\nUserQuery: {query}\n\nDataSummary:\n{data_summary}",
                ),
            ]
        )
        parser = JsonOutputParser(pydantic_object=OutputToolPlan)
        llm_with_json = self._llm.bind(
            response_format={"type": "json_object"},
            temperature=0.0,
            max_tokens=2048,
        )
        chain = prompt | llm_with_json | parser

        try:
            result = await chain.ainvoke(
                {
                    "query": query,
                    "tools": tools_text,
                    "data_summary": data_summary or "No data summary available.",
                }
            )
            if isinstance(result, dict):
                result = OutputToolPlan.model_validate(result)
            logger.debug(
                "output_tool_plan_generated",
                has_memory_context=memory_context is not None and not memory_context.is_empty,
                tool_count=len(result.tool_calls),
            )
            return result
        except Exception as exc:
            logger.warning("output_tool_plan_parse_failed", error=str(exc))
            return OutputToolPlan(tool_calls=[])

    def _build_data_summary(
        self,
        user_query: str,
        quant_report: QuantReport | SpendingSimulationReport | None,
        scout_payload: dict[str, Any] | None,
        health: DataHealthReport | None,
        tool_calls: list[ToolCallRecord],
    ) -> str:
        lines: list[str] = [f"User query: {user_query}"]

        if tool_calls:
            ok_tools = [call.name for call in tool_calls if call.ok]
            lines.append(
                f"Tools executed: {', '.join(ok_tools) if ok_tools else 'none'}"
            )

        if health:
            lines.append(f"Data health: {health.status.value}")
            if health.missing_data_types:
                lines.append(
                    f"Missing data types: {', '.join(health.missing_data_types)}"
                )

        if quant_report:
            if isinstance(quant_report, SpendingSimulationReport):
                sim = quant_report.simulation
                lines.append(
                    "Simulation: "
                    f"status={sim.status}, "
                    f"expense={sim.expense_buffered_hkd} {sim.expense_currency}, "
                    f"runway_pre={sim.runway_pre_months}, "
                    f"runway_post={sim.runway_post_months}"
                )
                risk = quant_report.risk_assessment
                if risk:
                    lines.append(
                        "Risk assessment: "
                        f"recommendation={risk.recommendation}, "
                        f"concentration_ratio={risk.concentration_ratio}"
                    )
            else:
                metrics = quant_report.metrics
                net_worth = metrics.net_worth
                if net_worth:
                    lines.append(
                        "Net worth: "
                        f"assets={net_worth.total_assets}, "
                        f"liabilities={net_worth.total_liabilities}, "
                        f"net_worth={net_worth.net_worth}"
                    )
                runway = metrics.survival_runway
                if runway:
                    lines.append(
                        f"Runway: {runway.months} months ({runway.status})"
                    )
                burn = metrics.burn_rate
                if burn:
                    lines.append(f"Burn rate mean: {burn.mean}")
                if quant_report.issues:
                    lines.append(
                        f"Quant issues: {', '.join(quant_report.issues[:3])}"
                    )

        if scout_payload:
            if summary := scout_payload.get("summary"):
                lines.append(f"Scout summary: {summary[:300]}")
            if extracted_price := scout_payload.get("extracted_price"):
                lines.append(f"Extracted price: {extracted_price}")
            signals = scout_payload.get("signals")
            if isinstance(signals, list) and signals:
                lines.append(f"Scout signals count: {len(signals)}")

        return "\n".join(lines) if lines else "No data tools returned results."

    @staticmethod
    def _infer_output_schema(
        quant_report: QuantReport | SpendingSimulationReport | None,
    ) -> str:
        if isinstance(quant_report, SpendingSimulationReport):
            return "simulation_matrix"
        return "general_advice"

    @staticmethod
    def _default_output_tool(output_schema: str) -> str:
        match output_schema:
            case "simulation_matrix":
                return "strategist_simulation_matrix"
            case "tactical_action":
                return "strategist_tactical_action"
            case "deep_context":
                return "strategist_deep_context"
            case _:
                return "strategist_general_advice"

    def _format_tool_docs(self, tool_docs: list[dict[str, Any]]) -> str:
        if not tool_docs:
            return "None"
        lines: list[str] = []
        for doc in tool_docs:
            lines.append(doc.get("document", ""))
        return "\n---\n".join(lines)

    def _resolve_shock_profile(self, user_query: str) -> tuple[str, float, float]:
        query = user_query.lower()
        if any(term in query for term in CONSERVATIVE_SHOCK_HINTS):
            profile = "severe"
        elif any(term in query for term in AGGRESSIVE_SHOCK_HINTS):
            profile = "mild"
        else:
            profile = "standard"
        income_drop_pct, expense_increase_pct = SHOCK_PROFILE_PRESETS[profile]
        return profile, income_drop_pct, expense_increase_pct

    def _apply_quant_shock_profile(
        self, tool_calls: list[ToolCallSpec], user_query: str
    ) -> None:
        if not tool_calls:
            return
        profile, income_drop_pct, expense_increase_pct = self._resolve_shock_profile(
            user_query
        )
        updated_tools: list[str] = []
        for call in tool_calls:
            normalized = call.name.split(".", 1)[-1]
            if normalized != "quant_deep_scan":
                continue
            args = dict(call.arguments or {})
            has_income = "shock_income_drop_pct" in args
            has_expense = "shock_expense_increase_pct" in args
            if not has_income:
                args["shock_income_drop_pct"] = income_drop_pct
            if not has_expense:
                args["shock_expense_increase_pct"] = expense_increase_pct
            if "shock_profile" not in args and (not has_income or not has_expense):
                args["shock_profile"] = profile
            call.arguments = args
            updated_tools.append(call.name)
        if updated_tools:
            logger.info(
                "quant_shock_profile_applied",
                profile=profile,
                income_drop_pct=income_drop_pct,
                expense_increase_pct=expense_increase_pct,
                tools=updated_tools,
            )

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

    @staticmethod
    def _is_market_fx_tool(tool_name: str) -> bool:
        normalized = tool_name.split(".", 1)[-1]
        return normalized == "market_fx_rates"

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
