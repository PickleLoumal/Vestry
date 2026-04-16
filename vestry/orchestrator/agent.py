"""
Responses-native orchestrator for unified planning + synthesis.

Runtime **Skill** tools and catalog (Claude Code protocol) are **LangGraph-only**;
this class does not register `Skill` or inject `skill_runtime_section`.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from vestry.application.services.facts import FactCollector
from vestry.config import settings
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.infrastructure.rag import MemoryContext, RagStore
from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.orchestrator.responses_loop import ResponsesAgentLoop, RuntimeEvent
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_orchestrator_tool_pool_request,
)
from vestry.orchestrator.tools import ResponseToolRegistry, create_all_tools

logger = get_logger(__name__)


class Orchestrator:
    """
    Unified Responses-native analysis agent.

    Responsibilities:
    - gather contextual prompt sections (memory, CFO knowledge, success cases)
    - expose a Responses-native tool registry (quant/scout/proposals; no runtime `Skill`)
    - materialize stable evidence ids before tool results are returned to the model
    """

    def __init__(
        self,
        rag_store: RagStore | None = None,
        tool_registry: ResponseToolRegistry | None = None,
        responses_client: XAIResponsesClient | None = None,
        gemini_client: GeminiResponsesClient | None = None,
        deepseek_client: DeepSeekResponsesClient | None = None,
        knowledge_store: KnowledgeStore | None = None,
        tool_pool_request: ToolPoolRequest | None = None,
    ) -> None:
        self._rag_store = rag_store or RagStore()
        self._knowledge_store = knowledge_store or KnowledgeStore()
        self._xai_client = responses_client or XAIResponsesClient()
        self._gemini_client = gemini_client or GeminiResponsesClient()
        self._deepseek_client = deepseek_client or DeepSeekResponsesClient()
        self._tool_pool_request = tool_pool_request or build_orchestrator_tool_pool_request()
        self._tool_registry = tool_registry or self._build_default_tools()

    def _build_default_tools(self) -> ResponseToolRegistry:
        from vestry.agents.quant import QuantAgent
        from vestry.agents.scout import ScoutAgent

        return create_all_tools(
            quant_agent=QuantAgent(),
            scout_agent=ScoutAgent(),
            request_ctx=self._tool_pool_request,
            include_runtime_skill_tool=False,
        )

    def _build_runtime_handlers(
        self,
        fact_collector: FactCollector,
    ) -> dict[str, Any]:
        wrapped_handlers: dict[str, Any] = {}

        for tool_name, handler in self._tool_registry.custom_tool_handlers.items():

            async def _wrapped_handler(
                arguments: dict[str, Any],
                *,
                _tool_name: str = tool_name,
                _handler: Any = handler,
            ) -> dict[str, Any]:
                output = await _handler(arguments)
                if not isinstance(output, dict):
                    return {"value": output}

                raw_facts = output.get("facts")
                if not isinstance(raw_facts, list) or not raw_facts:
                    return output

                materialized_facts: list[dict[str, Any]] = []
                for raw_fact in raw_facts:
                    if not isinstance(raw_fact, dict):
                        continue
                    fact_payload = dict(raw_fact)
                    fact_payload.setdefault("tool_name", _tool_name)
                    fact_row = fact_collector.add(**fact_payload)
                    materialized_facts.append(fact_row.model_dump(mode="json"))

                enriched = dict(output)
                enriched["facts"] = materialized_facts
                return enriched

            wrapped_handlers[tool_name] = _wrapped_handler

        return wrapped_handlers

    def _select_client_and_model(
        self,
        provider: str | None,
        model: str | None,
    ) -> tuple[Any, str]:
        if provider == "gemini" and self._gemini_client.enabled:
            return self._gemini_client, model or settings.gemini_model
        if provider == "deepseek":
            if self._deepseek_client.enabled:
                return self._deepseek_client, model or settings.deepseek_model
            logger.warning(
                "deepseek_disabled_fallback_xai",
                reason="missing_or_invalid_DEEPSEEK_API_KEY",
            )
            return self._xai_client, settings.xai_reasoning_model
        return self._xai_client, model or settings.xai_reasoning_model

    async def run(
        self,
        user_query: str,
        account_schema: list[str] | None = None,
        memory_context: MemoryContext | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> AsyncGenerator[RuntimeEvent, None]:
        logger.info(
            "orchestrator_run_start",
            query_preview=user_query[:80],
            has_memory_context=memory_context is not None and not memory_context.is_empty,
            tool_count=len(self._tool_registry.tools),
            provider=provider or "xai",
        )

        cfo_knowledge: list[KnowledgeEntry] = []
        try:
            cfo_knowledge = await self._knowledge_store.search(
                query=user_query,
                category="cfo",
                source="charlie",
                k=4,
            )
        except Exception as exc:
            logger.warning("cfo_knowledge_retrieval_failed", error=str(exc))

        memory_text: str | None = None
        if memory_context and not memory_context.is_empty:
            memory_text = memory_context.to_prompt_context()

        cfo_text: str | None = None
        if cfo_knowledge:
            cfo_text = "\n\n".join(
                f"**{entry.title}**: {entry.content[:300]}"
                for entry in cfo_knowledge
            )

        success_case_section: str | None = None
        try:
            success_case_section, _success_case_count = await self._build_success_case_section(
                user_query=user_query,
                limit=3,
            )
        except Exception as exc:
            logger.warning("success_case_retrieval_failed", error=str(exc))

        system_prompt = build_unified_system_prompt(
            memory_context=memory_text,
            cfo_knowledge=cfo_text,
            success_case_section=success_case_section,
            account_schema=account_schema,
        )

        client, selected_model = self._select_client_and_model(provider, model)

        fact_collector = FactCollector(id_prefix="q", pad_width=3)
        runtime_handlers = self._build_runtime_handlers(fact_collector)
        loop = ResponsesAgentLoop(
            client=client,
            tool_registry=self._tool_registry,
            custom_tool_handlers=runtime_handlers,
        )

        loop_kwargs: dict[str, Any] = {
            "model": selected_model,
            "input": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_query},
            ],
            "tools": self._tool_registry.tools,
        }
        if provider not in ("gemini", "deepseek"):
            loop_kwargs["include"] = ["reasoning.encrypted_content"]
            loop_kwargs["metadata"] = {"surface": "chat"}

        async for event in loop.run(**loop_kwargs):
            yield event

    async def close(self) -> None:
        await self._rag_store.close()
        await self._knowledge_store.close()
        await self._xai_client.close()
        await self._gemini_client.close()
        await self._deepseek_client.close()

    async def _build_success_case_section(
        self,
        *,
        user_query: str,
        limit: int = 3,
    ) -> tuple[str | None, int]:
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
