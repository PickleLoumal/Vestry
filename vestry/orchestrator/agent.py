"""
LangGraph-based orchestrator for data collection.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Literal

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI

from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.infrastructure.clients.langchain_llm import get_orchestrator_llm
from vestry.infrastructure.rag import MemoryContext, RagStore
from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger
from vestry.orchestrator.graph import (
    astream_events_with_adapter,
    build_graph_messages,
    build_react_agent,
)
from vestry.orchestrator.models import OrchestrationResult, ToolCallRecord
from vestry.orchestrator.prompts.system import build_orchestrator_system_prompt

logger = get_logger(__name__)


class Orchestrator:
    """
    LangGraph wrapper that collects Quant/Scout data via tool calls.

    Strategist synthesis is intentionally excluded from this component. The
    streaming pipeline consumes OrchestrationResult and performs synthesis.
    """

    def __init__(
        self,
        rag_store: RagStore | None = None,
        all_tools: list[BaseTool] | None = None,
        llm: ChatOpenAI | None = None,
        knowledge_store: KnowledgeStore | None = None,
    ) -> None:
        self._rag_store = rag_store or RagStore()
        self._knowledge_store = knowledge_store or KnowledgeStore()
        self._llm = llm or get_orchestrator_llm()
        self._all_tools = all_tools or self._build_default_tools()
        self._graph = build_react_agent(
            all_tools=self._all_tools,
            llm=self._llm,
        )

    def _build_default_tools(self) -> list[BaseTool]:
        from vestry.agents.quant import QuantAgent
        from vestry.agents.scout import ScoutAgent
        from vestry.orchestrator.tools import create_all_tools

        return create_all_tools(
            quant_agent=QuantAgent(),
            scout_agent=ScoutAgent(),
        )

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
    ) -> OrchestrationResult:
        """
        Execute tool collection and return normalized orchestration result.
        """

        def emit(
            agent: Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
            action: str,
            phase: Literal["init", "memory", "tools", "synthesis", "complete"],
            metadata: dict[str, Any] | None = None,
        ) -> None:
            on_event(agent, action, phase, metadata)

        logger.info(
            "orchestrator_run_start",
            query_preview=user_query[:80],
            has_memory_context=memory_context is not None and not memory_context.is_empty,
            tool_count=len(self._all_tools),
        )

        cfo_knowledge: list[KnowledgeEntry] = []
        try:
            emit("orchestrator", "Retrieving CFO knowledge for planning", "init")
            cfo_knowledge = await self._knowledge_store.search(
                query=user_query,
                category="cfo",
                source="charlie",
                k=4,
            )
            if cfo_knowledge:
                emit(
                    "orchestrator",
                    f"Found {len(cfo_knowledge)} CFO knowledge entries",
                    "init",
                    {
                        "sources": [entry.title for entry in cfo_knowledge[:6]],
                        "sources_total": len(cfo_knowledge),
                    },
                )
        except Exception as exc:
            logger.warning("cfo_knowledge_retrieval_failed", error=str(exc))

        memory_text: str | None = None
        if memory_context and not memory_context.is_empty:
            memory_text = memory_context.to_prompt_context()
            emit(
                "orchestrator",
                f"Loaded {memory_context.total_interactions} memory interactions",
                "memory",
                {
                    "session_count": len(memory_context.session_interactions),
                    "similar_count": len(memory_context.similar_interactions),
                },
            )

        cfo_text: str | None = None
        if cfo_knowledge:
            items = [f"**{entry.title}**: {entry.content[:300]}" for entry in cfo_knowledge]
            cfo_text = "\n\n".join(items)

        success_case_section: str | None = None
        success_case_count = 0
        try:
            success_case_section, success_case_count = await self._build_success_case_section(
                user_query=user_query,
                limit=3,
            )
            if success_case_count:
                emit(
                    "orchestrator",
                    f"Loaded {success_case_count} historical success patterns",
                    "memory",
                    {"success_case_count": success_case_count},
                )
        except Exception as exc:
            logger.warning("success_case_retrieval_failed", error=str(exc))

        system_prompt = build_orchestrator_system_prompt(
            memory_context=memory_text,
            cfo_knowledge=cfo_text,
        )
        if success_case_section:
            system_prompt = f"{system_prompt}\n\n{success_case_section}"

        if account_schema:
            account_preview = ", ".join(account_schema[:40])
            system_prompt = (
                f"{system_prompt}\n\n"
                "## Account Schema Context\n"
                f"Known account categories: {account_preview}"
            )

        messages = build_graph_messages(user_query=user_query, system_prompt=system_prompt)

        emit(
            "orchestrator",
            "Starting LangGraph tool collection",
            "tools",
            {"tool_count": len(self._all_tools)},
        )

        tool_results: list[ToolCallRecord] = []
        quant_report: QuantReport | SpendingSimulationReport | None = None
        scout_payload: dict[str, Any] | None = None
        health: DataHealthReport | None = None
        fx_rates: dict[str, Any] | None = None

        async for event in astream_events_with_adapter(
            graph=self._graph,
            messages=messages,
            on_event=emit,
        ):
            event_name = event.get("event")
            tool_name = self._extract_tool_name(event)
            if not tool_name:
                continue

            if event_name == "on_tool_end":
                raw_output = self._extract_tool_output(event)
                output = self._normalize_tool_output(raw_output)

                tool_results.append(
                    ToolCallRecord(
                        name=tool_name,
                        ok=True,
                        output=output,
                    )
                )


                if output is None or not isinstance(output, dict):
                    continue

                if self._is_scout_tool(tool_name):
                    scout_payload = self._merge_scout_payload(scout_payload, output)
                    continue

                if self._is_market_fx_tool(tool_name):
                    fx_rates = output
                    continue

                report_candidate, health_candidate = self._extract_quant_result(output)
                if report_candidate is not None:
                    quant_report = report_candidate
                if health_candidate is not None:
                    health = health_candidate

            elif event_name == "on_tool_error":
                error_detail = self._extract_tool_error(event) or "Tool execution failed"
                logger.warning(
                    "orchestrator_tool_error",
                    tool=tool_name,
                    error=error_detail,
                )
                tool_results.append(
                    ToolCallRecord(
                        name=tool_name,
                        ok=False,
                        error=error_detail,
                    )
                )

        if fx_rates:
            if scout_payload is None:
                scout_payload = {}
            scout_payload["fx_rates"] = fx_rates

        if health is None:
            health = DataHealthReport.healthy()

        output_schema = self._infer_output_schema(quant_report)

        ok_count = sum(1 for record in tool_results if record.ok)
        fail_count = len(tool_results) - ok_count
        logger.info(
            "orchestrator_run_complete",
            output_schema=output_schema,
            tool_count=len(tool_results),
            ok_count=ok_count,
            fail_count=fail_count,
            tools_executed=[r.name for r in tool_results],
            has_quant_report=quant_report is not None,
            has_scout_payload=scout_payload is not None,
            health_status=health.status.value if hasattr(health.status, "value") else str(health.status),
        )

        emit(
            "orchestrator",
            "Tool collection complete",
            "complete",
            {"tool_calls": len(tool_results), "output_schema": output_schema},
        )

        return OrchestrationResult(
            output_schema=output_schema,
            quant_report=quant_report,
            scout_payload=scout_payload,
            health=health,
            tool_calls=tool_results,
            reasoning="langgraph_bigtool_data_collection",
            cfo_knowledge=cfo_knowledge,
        )

    async def close(self) -> None:
        await self._rag_store.close()
        await self._knowledge_store.close()

    async def _build_success_case_section(
        self,
        *,
        user_query: str,
        limit: int = 3,
    ) -> tuple[str | None, int]:
        """
        Retrieve similar successful query-to-tool mappings for prompt grounding.

        Returns:
            Tuple of (rendered_section, case_count).
        """
        try:
            rows = await self._rag_store.query(
                collection_name="success_cases",
                query_text=user_query,
                n_results=limit,
            )
        except Exception as exc:
            logger.warning("success_case_query_failed", error=str(exc))
            return None, 0

        if not rows:
            return None, 0

        rendered_lines: list[str] = []
        for row in rows:
            if not isinstance(row, dict):
                continue

            metadata = row.get("metadata")
            metadata_dict = metadata if isinstance(metadata, dict) else {}
            tools_used = metadata_dict.get("tools_used")
            tools = [tool for tool in tools_used if isinstance(tool, str)] if isinstance(tools_used, list) else []
            if not tools:
                tools = self._extract_tools_from_success_document(row.get("document"))
            if not tools:
                continue

            query_preview = metadata_dict.get("query_preview")
            if not isinstance(query_preview, str) or not query_preview.strip():
                query_preview = self._extract_query_preview_from_success_document(row.get("document"))
            preview_text = query_preview.strip() if isinstance(query_preview, str) else "N/A"

            similarity = row.get("similarity")
            similarity_suffix = (
                f" (similarity: {similarity:.2f})"
                if isinstance(similarity, (int, float))
                else ""
            )
            rendered_lines.append(
                f"- Query: {preview_text}\n"
                f"  Tools: {', '.join(tools[:8])}{similarity_suffix}"
            )

        if not rendered_lines:
            return None, 0

        section = (
            "## Historical Successful Tool Selections\n\n"
            "Reference the following prior successful tool patterns when relevant "
            "(guidance only; always adapt to the current user request):\n"
            + "\n".join(rendered_lines)
        )
        return section, len(rendered_lines)

    @staticmethod
    def _extract_query_preview_from_success_document(document: Any) -> str | None:
        if not isinstance(document, str):
            return None
        for line in document.splitlines():
            if line.lower().startswith("query:"):
                return line.split(":", 1)[1].strip()
        return None

    @staticmethod
    def _extract_tools_from_success_document(document: Any) -> list[str]:
        if not isinstance(document, str):
            return []
        for line in document.splitlines():
            if line.lower().startswith("tools:"):
                _, _, raw_tools = line.partition(":")
                return [tool.strip() for tool in raw_tools.split(",") if tool.strip()]
        return []

    @staticmethod
    def _extract_tool_name(event: dict[str, Any]) -> str | None:
        name = event.get("name")
        if isinstance(name, str) and name:
            return name
        metadata = event.get("metadata")
        if isinstance(metadata, dict):
            candidate = metadata.get("tool_name") or metadata.get("name")
            if isinstance(candidate, str) and candidate:
                return candidate
        return None

    @staticmethod
    def _extract_tool_output(event: dict[str, Any]) -> Any:
        data = event.get("data")
        if isinstance(data, dict):
            return data.get("output")
        return None

    @staticmethod
    def _normalize_tool_output(output: Any) -> dict[str, Any] | None:
        """
        Unwrap LangGraph ToolMessage and parse JSON content to dict.
        create_react_agent wraps tool returns in ToolMessage; content is JSON string.
        """
        if isinstance(output, dict):
            return output
        if isinstance(output, ToolMessage) and isinstance(output.content, str):
            content = output.content.strip()
            if content and content[0] in ("{", "["):
                try:
                    parsed = json.loads(content)
                    return parsed if isinstance(parsed, dict) else None
                except json.JSONDecodeError:
                    pass
        return None

    @staticmethod
    def _extract_tool_error(event: dict[str, Any]) -> str | None:
        data = event.get("data")
        if isinstance(data, dict):
            error = data.get("error")
            if error is not None:
                return str(error)
        error = event.get("error")
        if error is not None:
            return str(error)
        return None

    @staticmethod
    def _infer_output_schema(
        quant_report: QuantReport | SpendingSimulationReport | None,
    ) -> str:
        if isinstance(quant_report, SpendingSimulationReport):
            return "simulation_matrix"
        return "general_advice"

    @staticmethod
    def _is_scout_tool(tool_name: str) -> bool:
        normalized = tool_name.split(".", 1)[-1]
        return normalized.startswith("scout_")

    @staticmethod
    def _is_market_fx_tool(tool_name: str) -> bool:
        normalized = tool_name.split(".", 1)[-1]
        return normalized == "market_fx_rates"

    def _extract_quant_result(
        self,
        payload: dict[str, Any],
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
                normalized = dict(health_data)
                status = normalized.get("status")
                if isinstance(status, str):
                    normalized["status"] = DataHealthStatus(status)
                health = DataHealthReport(**normalized)
            except Exception as exc:
                logger.warning("health_parse_failed", error=str(exc))

        return report, health

    def _merge_scout_payload(
        self,
        existing: dict[str, Any] | None,
        incoming: dict[str, Any],
    ) -> dict[str, Any]:
        if not existing:
            return dict(incoming)

        merged = dict(existing)

        def merge_unique_list(
            current: list[Any] | None,
            new_values: list[Any] | None,
        ) -> list[Any]:
            import json

            current_values = current or []
            incoming_values = new_values or []
            result: list[Any] = []
            seen: set[str] = set()

            for item in current_values + incoming_values:
                if isinstance(item, (dict, list)):
                    key = json.dumps(item, sort_keys=True, default=str)
                else:
                    key = str(item)
                if key in seen:
                    continue
                seen.add(key)
                result.append(item)
            return result

        summary = incoming.get("summary")
        if summary:
            existing_summary = merged.get("summary")
            if not existing_summary:
                merged["summary"] = summary
            elif summary not in existing_summary:
                merged["summary"] = f"{existing_summary}\n{summary}"

        merged["signals"] = merge_unique_list(merged.get("signals"), incoming.get("signals"))
        merged["social_signals"] = merge_unique_list(
            merged.get("social_signals"),
            incoming.get("social_signals"),
        )
        merged["source_urls"] = merge_unique_list(
            merged.get("source_urls"),
            incoming.get("source_urls"),
        )
        merged["structured_citations"] = merge_unique_list(
            merged.get("structured_citations"),
            incoming.get("structured_citations"),
        )

        merged["market_data"] = {
            **(merged.get("market_data") or {}),
            **(incoming.get("market_data") or {}),
        }
        merged["macro_data"] = {
            **(merged.get("macro_data") or {}),
            **(incoming.get("macro_data") or {}),
        }

        for key in (
            "source",
            "timestamp",
            "query",
            "intent",
            "extracted_price",
            "price_breakdown",
        ):
            value = incoming.get(key)
            if value is not None:
                merged[key] = value

        return merged

