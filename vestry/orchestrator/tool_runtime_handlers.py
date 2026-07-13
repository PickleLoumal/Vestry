from __future__ import annotations

from typing import Any

from vestry.application.services.facts import FactCollector
from vestry.orchestrator.langgraph.types import freeze_json_value, thaw_json_value
from vestry.orchestrator.tool_contract import ToolHandler


def build_runtime_tool_handlers(
    *,
    custom_tool_handlers: dict[str, ToolHandler],
    fact_collector: FactCollector,
) -> dict[str, ToolHandler]:
    wrapped: dict[str, ToolHandler] = {}

    for tool_name, handler in custom_tool_handlers.items():

        async def _wrapped(
            arguments: dict[str, Any],
            *,
            _name: str = tool_name,
            _handler: ToolHandler = handler,
        ) -> dict[str, Any]:
            try:
                output = await _handler(arguments)
            except Exception as exc:
                summary = (
                    f"Tool '{_name}' failed: {exc.__class__.__name__}: {exc}"
                )
                error_output: dict[str, Any] = {
                    "error": True,
                    "error_type": exc.__class__.__name__,
                    "error_message": str(exc),
                    "summary": summary,
                }
                detail_builder = getattr(exc, "to_detail", None)
                if callable(detail_builder):
                    detail = detail_builder()
                    if isinstance(detail, dict):
                        error_output["error_detail"] = thaw_json_value(
                            freeze_json_value(detail)
                        )
                return error_output

            if not isinstance(output, dict):
                return {"value": output}

            raw_facts = output.get("facts")
            if not isinstance(raw_facts, list) or not raw_facts:
                return output

            materialized: list[dict[str, Any]] = []
            materialized_ids: set[str] = set()
            for raw_fact in raw_facts:
                if not isinstance(raw_fact, dict):
                    continue
                fact_payload = dict(raw_fact)
                fact_payload.setdefault("tool_name", _name)
                fact_row = fact_collector.add(**fact_payload)
                if fact_row.id in materialized_ids:
                    continue
                materialized_ids.add(fact_row.id)
                materialized.append(fact_row.model_dump(mode="json"))

            enriched = dict(output)
            enriched["facts"] = materialized
            return enriched

        wrapped[tool_name] = _wrapped

    return wrapped


__all__ = ["build_runtime_tool_handlers"]
