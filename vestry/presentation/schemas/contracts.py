"""
Financial Contract Schemas (v1.0).

Defines structured output templates for different decision scenarios.
These schemas enforce type safety and drive the Strategist's output format.

Three Core Templates:
1. TacticalActionProtocol - RSU/TLH/Rebalance execution plans
2. StrategicSimulationMatrix - Buy vs Rent / FIRE path comparisons
3. DeepContextFramework - Financial concept explainers with eligibility checks

Architecture Note:
- All schemas use strict Pydantic validation
- Guardian compliance audit is embedded in tactical actions
- Frontend renders these as specialized widgets
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from vestry.presentation.schemas.base import STRICT_CONFIG


# =============================================================================
# Enums
# =============================================================================


class UrgencyLevel(str, Enum):
    """Urgency classification for tactical actions."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class CashFlowStatus(str, Enum):
    """Cash flow health assessment."""

    SAFE = "SAFE"
    MANAGEABLE = "MANAGEABLE"
    STRAINED = "STRAINED"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class RunwayStatus(str, Enum):
    """Financial runway assessment."""

    HEALTHY = "HEALTHY"
    ADEQUATE = "ADEQUATE"
    TIGHT = "TIGHT"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class EligibilityStatus(str, Enum):
    """Eligibility check status."""

    MET = "MET"
    NOT_MET = "NOT_MET"
    UNKNOWN = "UNKNOWN"
    REQUIRES_VERIFICATION = "REQUIRES_VERIFICATION"


class IntentType(str, Enum):
    """Tactical action intent types."""

    RSU_VESTING = "RSU_VESTING"
    TAX_LOSS_HARVEST = "TAX_LOSS_HARVEST"
    REBALANCE = "REBALANCE"
    ISO_EXERCISE = "ISO_EXERCISE"
    MEGA_BACKDOOR_ROTH = "MEGA_BACKDOOR_ROTH"
    LIQUIDITY_CHECK = "LIQUIDITY_CHECK"
    EXPENSE_SIMULATION = "EXPENSE_SIMULATION"


class ResponseType(str, Enum):
    """Output response type for frontend routing."""

    TACTICAL_ACTION = "tactical_action"
    SIMULATION_MATRIX = "simulation_matrix"
    DEEP_CONTEXT = "deep_context"
    GENERAL_ADVICE = "general_advice"


# =============================================================================
# Widget Specification per Response Type
# =============================================================================

RESPONSE_TYPE_WIDGETS: dict[ResponseType, dict] = {
    ResponseType.TACTICAL_ACTION: {
        "primary": ["markdown", "tactical_options"],
        "optional": ["stat_card", "source_links", "warning_banner"],
        "layout": "vertical",
        "requires_detailed_analysis": True,
    },
    ResponseType.SIMULATION_MATRIX: {
        "primary": ["markdown", "tradeoff"],
        "optional": ["bar_chart", "tactical_options", "source_links"],
        "layout": "vertical",
        "requires_detailed_analysis": True,
    },
    ResponseType.DEEP_CONTEXT: {
        "primary": ["markdown"],
        "optional": ["table", "source_links"],
        "layout": "vertical",
        "requires_detailed_analysis": False,
    },
    ResponseType.GENERAL_ADVICE: {
        "primary": ["markdown"],
        "optional": ["stat_card", "pie_chart", "bar_chart", "table"],
        "layout": "vertical",
        "requires_detailed_analysis": False,
    },
}


def get_widget_spec(response_type: ResponseType) -> dict:
    """Get widget specification for a response type.

    Args:
        response_type: The ResponseType enum value.

    Returns:
        Dict with primary, optional widgets and layout configuration.
    """
    return RESPONSE_TYPE_WIDGETS.get(response_type, RESPONSE_TYPE_WIDGETS[ResponseType.GENERAL_ADVICE])


# =============================================================================
# Shared Components
# =============================================================================


class MonetaryAmount(BaseModel):
    """Standardized monetary value with currency."""

    model_config = STRICT_CONFIG

    amount: Decimal = Field(..., description="Monetary amount")
    currency: str = Field(
        default="HKD",
        min_length=3,
        max_length=3,
        description="ISO 4217 currency code",
    )
    confidence_interval: str | None = Field(
        default=None,
        description="Confidence interval (e.g., '±2%')",
    )


class ComplianceAudit(BaseModel):
    """Guardian compliance verification result."""

    model_config = STRICT_CONFIG

    guardian_verified: bool = Field(
        ..., description="Whether Guardian has verified this action"
    )
    verification_timestamp: datetime = Field(
        default_factory=datetime.now,
        description="When verification was performed",
    )
    disclaimer_codes: list[str] = Field(
        default_factory=list,
        description="Applicable regulatory disclaimer codes (e.g., 'SEC_RULE_144')",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Compliance warnings or red flags",
    )
    blocked: bool = Field(
        default=False,
        description="Whether this action is blocked by compliance rules",
    )
    block_reason: str | None = Field(
        default=None,
        description="Reason for blocking if blocked=True",
    )


# =============================================================================
# Template 1: Tactical Action Protocol
# =============================================================================


class SummaryCard(BaseModel):
    """Executive summary for tactical actions."""

    model_config = STRICT_CONFIG

    headline: str = Field(
        ...,
        max_length=100,
        description="One-line action recommendation",
    )
    urgency_level: UrgencyLevel = Field(
        ..., description="How urgent is this action"
    )
    primary_rationale: str = Field(
        ...,
        max_length=500,
        description="Main reason for this recommendation",
    )


class QuantitativeImpact(BaseModel):
    """Numerical impact assessment."""

    model_config = STRICT_CONFIG

    cash_inflow_estimate: MonetaryAmount | None = Field(
        default=None, description="Expected cash inflow"
    )
    cash_outflow_estimate: MonetaryAmount | None = Field(
        default=None, description="Expected cash outflow"
    )
    tax_liability_reserved: MonetaryAmount | None = Field(
        default=None, description="Tax liability to reserve"
    )
    opportunity_cost: str | None = Field(
        default=None, description="Opportunity cost description"
    )
    net_impact: MonetaryAmount | None = Field(
        default=None, description="Net financial impact"
    )


class ExecutionStep(BaseModel):
    """A single step in the execution plan."""

    model_config = STRICT_CONFIG

    step_number: int = Field(..., ge=1, description="Step sequence number")
    action: str = Field(..., description="Action to perform")
    details: str | None = Field(default=None, description="Additional details")
    estimated_value: MonetaryAmount | None = Field(
        default=None, description="Monetary value involved"
    )
    deadline: str | None = Field(
        default=None, description="Deadline or timing consideration"
    )


class TacticalActionProtocol(BaseModel):
    """
    Template A: Tactical Action Protocol.

    Used for: RSU vesting, tax-loss harvesting, portfolio rebalancing,
    ISO exercise decisions.

    Design Metaphor: Pilot's pre-flight checklist.
    Emphasizes: Accuracy, step-by-step execution, risk disclosure.
    """

    model_config = STRICT_CONFIG

    response_type: Literal[ResponseType.TACTICAL_ACTION] = Field(
        default=ResponseType.TACTICAL_ACTION
    )
    decision_id: str = Field(..., description="Unique decision identifier (UUID)")
    intent: IntentType = Field(..., description="Type of tactical action")
    summary_card: SummaryCard = Field(..., description="Executive summary")
    quantitative_impact: QuantitativeImpact = Field(
        ..., description="Numerical impact assessment"
    )
    execution_plan: list[ExecutionStep] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="Ordered list of execution steps",
    )
    compliance_audit: ComplianceAudit = Field(
        ..., description="Guardian verification result"
    )
    data_sources: list[str] = Field(
        default_factory=list,
        description="Data sources used for this analysis",
    )


# =============================================================================
# Template 2: Strategic Simulation Matrix
# =============================================================================


class ScenarioOutcome(BaseModel):
    """Outcome metrics for a single scenario."""

    model_config = STRICT_CONFIG

    net_worth_outcome: MonetaryAmount = Field(
        ..., description="Projected net worth at end of simulation"
    )
    liquidity_score: int = Field(
        ...,
        ge=0,
        le=100,
        description="Liquidity score (0-100)",
    )
    risk_level: Literal["low", "medium", "high"] = Field(
        ..., description="Risk classification"
    )
    key_assumptions: list[str] = Field(
        default_factory=list,
        description="Key assumptions for this scenario",
    )


class Scenario(BaseModel):
    """A single simulation scenario."""

    model_config = STRICT_CONFIG

    scenario_id: str = Field(..., description="Scenario identifier (e.g., 'A', 'B')")
    scenario_name: str = Field(..., description="Human-readable scenario name")
    description: str = Field(..., description="Scenario description")
    outcome: ScenarioOutcome = Field(..., description="Projected outcome")


class DecisionMetrics(BaseModel):
    """Key decision metrics comparing scenarios."""

    model_config = STRICT_CONFIG

    crossover_point: str | None = Field(
        default=None,
        description="When one scenario starts outperforming another",
    )
    break_even_horizon: str | None = Field(
        default=None, description="Break-even time horizon"
    )
    recommended_scenario: str = Field(
        ..., description="Recommended scenario ID"
    )
    confidence_level: int = Field(
        ...,
        ge=0,
        le=100,
        description="Confidence in recommendation (0-100%)",
    )


class SensitivityAnalysis(BaseModel):
    """Sensitivity analysis for key variables."""

    model_config = STRICT_CONFIG

    variable: str = Field(..., description="Variable being analyzed")
    base_value: str = Field(..., description="Base value used")
    impact_statement: str = Field(
        ..., description="How changes affect the outcome"
    )


class StrategicSimulationMatrix(BaseModel):
    """
    Template B: Strategic Simulation Matrix.

    Used for: Buy vs Rent, FIRE path planning, career change impact,
    major life decision comparisons.

    Design Metaphor: Parallel universe comparison view.
    Emphasizes: Long-term outcome differences, sensitivity analysis.
    """

    model_config = STRICT_CONFIG

    response_type: Literal[ResponseType.SIMULATION_MATRIX] = Field(
        default=ResponseType.SIMULATION_MATRIX
    )
    simulation_title: str = Field(
        ..., description="Title of the simulation"
    )
    simulation_horizon: str = Field(
        ..., description="Time horizon (e.g., '10 years')"
    )
    scenarios: list[Scenario] = Field(
        ...,
        min_length=2,
        max_length=5,
        description="Scenarios being compared",
    )
    decision_metrics: DecisionMetrics = Field(
        ..., description="Comparison metrics"
    )
    sensitivity_analysis: list[SensitivityAnalysis] = Field(
        default_factory=list,
        description="Sensitivity analyses for key variables",
    )
    monte_carlo_iterations: int | None = Field(
        default=None,
        description="Number of Monte Carlo iterations if used",
    )
    data_sources: list[str] = Field(
        default_factory=list,
        description="Data sources used",
    )


# =============================================================================
# Template 3: Deep Context Framework
# =============================================================================


class EligibilityItem(BaseModel):
    """A single eligibility requirement check."""

    model_config = STRICT_CONFIG

    requirement: str = Field(..., description="Requirement description")
    status: EligibilityStatus = Field(..., description="Current status")
    notes: str | None = Field(
        default=None, description="Additional notes or action items"
    )


class DeepContextFramework(BaseModel):
    """
    Template C: Deep Context Framework.

    Used for: Explaining QSBS, Mega Backdoor Roth, RSU taxation,
    complex financial concepts with personalized eligibility checks.

    Design Metaphor: Interactive encyclopedia with eligibility checker.
    Emphasizes: Education, personalized applicability.
    """

    model_config = STRICT_CONFIG

    response_type: Literal[ResponseType.DEEP_CONTEXT] = Field(
        default=ResponseType.DEEP_CONTEXT
    )
    concept_id: str = Field(
        ..., description="Unique concept identifier (e.g., 'MEGA_BACKDOOR_ROTH')"
    )
    concept_name: str = Field(..., description="Human-readable concept name")
    eli5_explanation: str = Field(
        ...,
        description="Explain Like I'm 5 - simple explanation",
    )
    detailed_explanation: str | None = Field(
        default=None,
        description="More detailed technical explanation",
    )
    eligibility_checklist: list[EligibilityItem] = Field(
        default_factory=list,
        description="Personalized eligibility requirements",
    )
    guardian_warning: str | None = Field(
        default=None,
        description="Important warnings or caveats from Guardian",
    )
    related_concepts: list[str] = Field(
        default_factory=list,
        description="Related financial concepts to explore",
    )
    external_references: list[str] = Field(
        default_factory=list,
        description="External resources (IRS publications, etc.)",
    )


# =============================================================================
# General Advice Response (Fallback)
# =============================================================================


class GeneralAdviceResponse(BaseModel):
    """
    Fallback response for queries that don't fit specialized templates.

    Used when: Query doesn't match tactical/simulation/context patterns.
    """

    model_config = STRICT_CONFIG

    response_type: Literal[ResponseType.GENERAL_ADVICE] = Field(
        default=ResponseType.GENERAL_ADVICE
    )
    status: Literal["ok", "warning", "critical"] = Field(
        default="ok", description="Overall status"
    )
    advice: str = Field(..., description="Main advice content")
    assessment: dict = Field(
        default_factory=dict,
        description="Assessment details",
    )
    tactical_options: list[str] = Field(
        default_factory=list,
        description="Available tactical options",
    )
    data_sources: list[str] = Field(
        default_factory=list,
        description="Data sources used",
    )


# =============================================================================
# Union Type for Response Routing
# =============================================================================

ChatContractResponse = (
    TacticalActionProtocol
    | StrategicSimulationMatrix
    | DeepContextFramework
    | GeneralAdviceResponse
)

