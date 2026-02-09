"""
Guardian Agent - The Skeptical Auditor.

Quality assurance agent for validating agent outputs, flagging inconsistencies,
and ensuring regulatory/tax rule compliance.

Architecture:
    - **Rule-Based Checks**: Deterministic validation via YAML rulesets
    - **LLM Audit**: Semantic validation for natural language claims
    - **Issue Tracking**: Structured issues with severity levels
    - **Pass-Through Design**: Augments data with issues, doesn't block

Components:
    GuardianAgent:
        Main agent class. Combines rule-based and LLM auditing.

    auditor:
        LLM-based semantic auditor. Checks if Strategist advice
        aligns with Quant data and doesn't make unsupported claims.

    rules:
        Deterministic validation rules:
        - `check_required_keys()`: Ensure required fields present
        - `verify_expense_summary()`: Validate expense calculations

    models:
        Issue, IssueSeverity, ValidationResult.

    rulesets/:
        YAML rule definitions:
        - `risk_rules.yaml`: Portfolio risk thresholds
        - `tax_rules.yaml`: Tax optimization validations
        - `regulatory_rules.yaml`: Compliance checks

Issue Severities:
    - `INFO`: Observation, no action needed
    - `WARNING`: Potential concern, user should be aware
    - `ERROR`: Data inconsistency, affects reliability
    - `CRITICAL`: Regulatory/tax issue, requires attention

Example:
    Running validation pipeline::

        from vestry.agents.guardian import GuardianAgent

        agent = GuardianAgent()

        # Rule-based validation
        validated = agent.guard(quant_payload)

        # LLM semantic audit
        issues = await agent.audit(
            context=quant_summary,
            response=strategist_advice
        )
"""

from .agent import GuardianAgent
from .models import Issue, IssueSeverity, ValidationResult
from .verification import ExtractedNumber, GroundTruthEntry, VerificationMap, VerifiedClaim

__all__ = [
    "GuardianAgent",
    "ExtractedNumber",
    "GroundTruthEntry",
    "Issue",
    "IssueSeverity",
    "ValidationResult",
    "VerificationMap",
    "VerifiedClaim",
]
