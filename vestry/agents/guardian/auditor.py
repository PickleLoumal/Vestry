"""
Guardian Auditor.

Performs adversarial validation of AI-generated responses.

Architecture (v2.1 - Atomic Prompts):
- Uses PromptAssembler for centralized prompt management
- Supports component composition from shared atoms
"""

from __future__ import annotations

import json

from vestry.agents.guardian.models import Issue, IssueSeverity, ValidationResult
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger
from vestry.prompts import PromptAssembler, get_date_header, get_prompt_assembler
from vestry.prompts.guardian import GUARDIAN_AUDITOR

logger = get_logger(__name__)


class Auditor:
    def __init__(
        self,
        llm_client: AsyncLLMClient | None = None,
        prompt_assembler: PromptAssembler | None = None,
    ):
        self.llm = llm_client or AsyncLLMClient()
        self.prompts = prompt_assembler or get_prompt_assembler()

    async def audit_response(self, context: str, response: str) -> ValidationResult:
        """
        Adversarial check: Does the response accurately reflect the context?
        """
        # Build system prompt from atomic components
        system_prompt = self.prompts.build(
            "guardian/auditor-v1",
            components=[
                "shared/persona/skeptic-auditor-v1",
                "shared/rules/json-output-strict",
            ],
            fallback=GUARDIAN_AUDITOR,
        )
        system_prompt = f"{get_date_header()}\n\n{system_prompt}"

        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"CONTEXT:\n{context}\n\nRESPONSE:\n{response}",
            },
        ]

        try:
            raw_json = await self.llm.chat(messages, json_mode=True)
            data = json.loads(raw_json)

            issues = []
            for iss in data.get("issues", []):
                # Safe conversion of severity string to Enum
                severity_str = iss.get("severity", "warning").lower()
                try:
                    severity = IssueSeverity(severity_str)
                except ValueError:
                    severity = IssueSeverity.WARNING

                issues.append(
                    Issue(
                        code=iss.get("code", "AUDIT_FAIL"),
                        message=iss.get("message", "Unknown issue"),
                        severity=severity,
                    )
                )

            return ValidationResult(is_valid=data.get("valid", True), issues=issues)
        except Exception as e:
            logger.exception(
                "guardian_auditor_check_failed",
                error=str(e),
                error_type=type(e).__name__,
            )
            return ValidationResult(is_valid=True, issues=[])  # Fail open if LLM fails
