from __future__ import annotations
import json
from typing import Dict, Any
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.agents.guardian.models import ValidationResult, Issue, IssueSeverity

class Auditor:
    def __init__(self, llm_client: AsyncLLMClient | None = None):
        self.llm = llm_client or AsyncLLMClient()

    async def audit_response(self, context: str, response: str) -> ValidationResult:
        """
        Adversarial check: Does the response accurately reflect the context?
        """
        system_prompt = """You are an adversarial auditor for a financial AI.
        Your job is to verify that the generated response is factually supported by the provided data context.
        Check for:
        1. Hallucinations (claims not in data)
        2. Numeric inconsistencies
        3. tone/safety issues
        
        Return JSON:
        {
            "valid": boolean,
            "issues": [{"code": str, "message": str, "severity": "warning"|"critical"}]
        }
        """
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"CONTEXT:\n{context}\n\nRESPONSE:\n{response}"}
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

                issues.append(Issue(
                    code=iss.get("code", "AUDIT_FAIL"),
                    message=iss.get("message", "Unknown issue"),
                    severity=severity
                ))
                
            return ValidationResult(
                is_valid=data.get("valid", True),
                issues=issues
            )
        except Exception as e:
            print(f"Auditor check failed: {e}")
            return ValidationResult(is_valid=True, issues=[]) # Fail open if LLM fails

