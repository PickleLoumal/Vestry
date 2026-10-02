"""Optional LLM judge for out-of-band claim/evidence entailment checks."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any, Final

from vestry.attribution.evaluation import (
    EvidenceNecessityResult,
    SemanticCheckRequest,
    SemanticCheckResult,
)
from vestry.prompts.registry import get_prompt

_SEMANTIC_CHECK_SCHEMA = {
    "name": "claim_evidence_semantic_check",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "relation",
            "confidence",
            "evidence_necessity",
            "explanation",
        ],
        "properties": {
            "relation": {
                "type": "string",
                "enum": ["supports", "contradicts", "insufficient"],
            },
            "confidence": {
                "type": "string",
                "description": "Decimal confidence between 0 and 1.",
            },
            "evidence_necessity": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["evidence_id", "necessity", "confidence"],
                    "properties": {
                        "evidence_id": {"type": "string"},
                        "necessity": {
                            "type": "string",
                            "enum": ["necessary", "redundant", "unknown"],
                        },
                        "confidence": {
                            "type": "string",
                            "description": "Decimal confidence between 0 and 1.",
                        },
                    },
                },
            },
            "explanation": {"type": "string"},
        },
    },
    "strict": True,
}

SEMANTIC_CHECKER_SYSTEM_PROMPT: Final[str] = get_prompt(
    "attribution/semantic-checker-v1"
)


class LLMSemanticChecker:
    """Model-routed semantic checker used only by ``ShadowEvaluationRunner``."""

    version = "claim-evidence-llm-v2"

    def __init__(
        self,
        *,
        provider_registry: Any | None = None,
        client_resolver: Callable[[], tuple[Any, str]] | None = None,
        enabled_resolver: Callable[[], bool] | None = None,
        response_text_extractor: Callable[[Any], str] | None = None,
        max_output_tokens: int | None = None,
    ) -> None:
        self._provider_registry = provider_registry
        self._client_resolver = client_resolver or self._resolve_client
        self._enabled_resolver = enabled_resolver or self._resolve_enabled
        self._response_text_extractor = (
            response_text_extractor or self._extract_response_text
        )
        self._max_output_tokens = max_output_tokens

    def enabled(self) -> bool:
        return bool(self._enabled_resolver())

    async def check(self, request: SemanticCheckRequest) -> SemanticCheckResult:
        if not self.enabled():
            raise RuntimeError("semantic checker is disabled for the current actor")
        client, model = self._client_resolver()
        if not getattr(client, "enabled", False):
            raise RuntimeError("semantic checker provider is disabled")

        evidence_ids = [item.evidence_id for item in request.evidence]
        payload = request.model_dump(mode="json")
        response = await client.create(
            model=model,
            input=[
                {"role": "system", "content": SEMANTIC_CHECKER_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"semantic_check": payload},
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                },
            ],
            stream=False,
            temperature=0.0,
            **(
                {"max_output_tokens": self._max_output_tokens}
                if self._max_output_tokens is not None
                else {}
            ),
            text={"format": {"type": "json_schema", **_SEMANTIC_CHECK_SCHEMA}},
            metadata={
                "usage_scenario": "attribution_evaluator",
                "run_id": request.claim.claim_id.split(":claim:", 1)[0],
                "claim_id": request.claim.claim_id,
                "edge_id": request.edge.edge_id if request.edge else None,
                "evidence_id": evidence_ids[0] if evidence_ids else "",
                "evidence_ids": evidence_ids,
            },
        )
        text = self._response_text_extractor(response)
        if not text.strip():
            raise ValueError("semantic checker returned empty content")
        raw = json.loads(text)
        if not isinstance(raw, Mapping):
            raise ValueError("semantic checker response must be a JSON object")

        necessity = tuple(
            EvidenceNecessityResult(
                evidence_id=str(item["evidence_id"]),
                necessity=str(item["necessity"]),
                confidence=Decimal(str(item["confidence"])),
            )
            for item in raw.get("evidence_necessity", ())
            if isinstance(item, Mapping)
        )
        return SemanticCheckResult(
            check_id=request.check_id,
            scope=request.scope,
            claim_id=request.claim.claim_id,
            edge_id=request.edge.edge_id if request.edge else None,
            relation=str(raw["relation"]),
            confidence=Decimal(str(raw["confidence"])),
            evaluator_version=self.version,
            evidence_necessity=necessity,
            explanation=str(raw["explanation"]),
        )

    def _resolve_enabled(self) -> bool:
        from vestry.runtime.model_routing import ModelSlot, resolve

        return bool(resolve(ModelSlot.ATTRIBUTION_EVALUATOR).enabled)

    def _resolve_client(self) -> tuple[Any, str]:
        from vestry.runtime.model_routing import ModelSlot, resolve_provider_client

        if self._provider_registry is None:
            raise RuntimeError("provider_registry is required for model routing")
        client, binding = resolve_provider_client(
            ModelSlot.ATTRIBUTION_EVALUATOR,
            provider_registry=self._provider_registry,
        )
        return client, binding.model

    @staticmethod
    def _extract_response_text(response: Any) -> str:
        from vestry.infrastructure.clients.xai_responses import extract_response_text

        return extract_response_text(response)


__all__ = ["SEMANTIC_CHECKER_SYSTEM_PROMPT", "LLMSemanticChecker"]
