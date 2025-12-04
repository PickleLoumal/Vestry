"""
Vestry Pipeline (v2.0 - Hardened): Orchestrator-Driven Execution.

Flow: User Query -> Orchestrator (Plan) -> Scout + Quant (Parallel) -> Guardian -> Strategist

Key Features:
- Orchestrator-first architecture
- Graceful degradation on planning failure
- Parallel agent execution with error boundaries
- Full observability (reasoning logs)
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant import QuantAgent
from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.agents.scout import ScoutAgent
from vestry.agents.strategist import StrategistAgent
from vestry.orchestrator import Orchestrator, ExecutionPlan

logger = logging.getLogger(__name__)


async def run_pipeline(
    portfolio: list[str] | None = None, 
    query: str = "Portfolio and macro watch"
) -> Dict[str, Any]:
    """
    Execute the full Vestry analysis pipeline.
    
    v2.0 Architecture:
    1. Orchestrator plans execution based on user query
    2. Scout and Quant execute in parallel based on directives
    3. Guardian validates Quant output
    4. Strategist synthesizes final response
    
    Error Handling:
    - Orchestrator failure: Falls back to Deep Scan mode
    - Agent failure: Continues with available data
    - Complete failure: Returns error response
    """
    # Initialize agents
    orchestrator = Orchestrator()
    scout_agent = ScoutAgent()
    quant_agent = QuantAgent()
    guardian_agent = GuardianAgent()
    strategist_agent = StrategistAgent()

    try:
        # =====================================================
        # Phase 1: Planning (The Brain)
        # =====================================================
        plan = await _plan_execution(orchestrator, quant_agent, query)
        
        # Log reasoning for observability
        logger.info(f"[Pipeline] Orchestrator Reasoning: {plan.reasoning}")
        logger.info(f"[Pipeline] Plan: scout_search={plan.scout_config.should_search}, "
                   f"quant_mode={plan.quant_config.analysis_mode}")

        # =====================================================
        # Phase 2: Parallel Execution (Fan-out)
        # =====================================================
        scout_task = asyncio.create_task(
            scout_agent.execute(plan.scout_config),
            name="scout_execute"
        )
        quant_task = asyncio.create_task(
            quant_agent.execute(plan.quant_config),
            name="quant_execute"
        )
        
        # Wait for both with error handling
        results = await asyncio.gather(
            scout_task, 
            quant_task, 
            return_exceptions=True
        )
        
        # =====================================================
        # Phase 3: Result Unpacking & Error Handling
        # =====================================================
        scout_result, quant_result = results
        
        # Handle Scout result
        if isinstance(scout_result, Exception):
            logger.error(f"[Pipeline] Scout failed: {scout_result}")
            scout_payload = {}
        else:
            scout_payload = scout_result.model_dump()
        
        # Handle Quant result
        if isinstance(quant_result, Exception):
            logger.error(f"[Pipeline] Quant failed: {quant_result}")
            quant_dict = {"error": str(quant_result), "focus": "Error", "metrics": {}, "issues": []}
            quant_report_obj = None
        else:
            quant_report_obj = quant_result
            quant_dict = quant_result.model_dump()

        # =====================================================
        # Phase 4: Guardian Validation
        # =====================================================
        issues = []
        if isinstance(quant_report_obj, QuantReport) and quant_report_obj.metrics.top_expenses:
            expense_rows = quant_report_obj.metrics.top_expenses
            issues = guardian_agent.verify_expense_summary(expense_rows)
        
        quant_dict = guardian_agent.guard(quant_dict)
        all_issues = issues + quant_dict.get("issues", [])

        # =====================================================
        # Phase 5: Strategist Synthesis
        # =====================================================
        return await strategist_agent.synthesize(
            scout=scout_payload, 
            quant=quant_dict, 
            issues=all_issues,
            user_query=query
        )
        
    except Exception as e:
        logger.error(f"[Pipeline] Critical failure: {e}")
        return {
            "status": "error",
            "error": str(e),
            "recommendation": "Pipeline encountered a critical error. Please try again.",
            "query": query
        }
        
    finally:
        # Ensure resources are cleaned up
        await _cleanup_agents(orchestrator, scout_agent, strategist_agent)


async def _plan_execution(
    orchestrator: Orchestrator, 
    quant_agent: QuantAgent, 
    query: str
) -> ExecutionPlan:
    """
    Execute the planning phase with graceful degradation.
    
    Steps:
    1. Get account schema from Quant for context injection
    2. Call Orchestrator to generate plan
    3. On failure, return fallback plan
    """
    try:
        # Get account schema for context injection
        logger.info("[Pipeline] Fetching account schema for context...")
        account_schema = await quant_agent.get_account_schema_summary()
        logger.info(f"[Pipeline] Account schema: {len(account_schema)} categories")
        
        # Generate plan
        logger.info("[Pipeline] Orchestrator planning...")
        plan = await orchestrator.plan(query, account_schema=account_schema)
        
        return plan
        
    except Exception as e:
        logger.error(f"[Pipeline] Orchestrator planning failed: {e}")
        logger.info("[Pipeline] Falling back to default Deep Scan plan")
        return ExecutionPlan.fallback_default(f"Planning failed: {e}")


async def _cleanup_agents(
    orchestrator: Orchestrator,
    scout_agent: ScoutAgent, 
    strategist_agent: StrategistAgent
):
    """Clean up agent resources with error handling."""
    cleanup_tasks = [
        orchestrator.close(),
        scout_agent.close(),
        strategist_agent.close()
    ]
    
    results = await asyncio.gather(*cleanup_tasks, return_exceptions=True)
    
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            logger.warning(f"[Pipeline] Cleanup task {i} failed: {result}")


# =====================================================
# Legacy Function (Backward Compatibility)
# =====================================================

async def run_pipeline_legacy(
    portfolio: list[str] | None = None, 
    query: str = "Portfolio and macro watch"
) -> Dict[str, Any]:
    """
    Legacy pipeline for backward compatibility.
    Uses old Scout-first architecture without Orchestrator.
    
    DEPRECATED: Use run_pipeline() for new code.
    """
    from vestry.agents.scout import ScoutTask
    
    scout_agent = ScoutAgent()
    quant_agent = QuantAgent()
    guardian_agent = GuardianAgent()
    strategist_agent = StrategistAgent()

    try:
        # 1. Scout (Async)
        scout_task = ScoutTask(
            query=query,
            context=[f"ticker:{ticker}" for ticker in (portfolio or [])],
            depth="shallow",
        )
        scout_payload_obj = await scout_agent.gather(task=scout_task, portfolio=portfolio)
        scout_payload = scout_payload_obj.model_dump()

        # 2. Quant (Async) - Dynamic Dispatch based on Intent
        intent = scout_payload_obj.intent
        
        if intent.intent_type == "simulation" and intent.simulation_params:
            amount = intent.simulation_params.get("amount", 0.0)
            currency = intent.simulation_params.get("currency", "HKD")
            fx_rate = {"HKD": 1.0, "USD": 7.8, "JPY": 0.05}.get(currency, 1.0)
            
            quant_report_obj = await quant_agent.simulate_spending_plan(
                expense_amount=amount,
                expense_currency=currency,
                fx_rate=fx_rate
            )
        else:
            quant_report_obj = await quant_agent.perform_deep_scan()
        
        quant_dict = quant_report_obj.model_dump()
        
        # 3. Guardian (Sync)
        issues = []
        if isinstance(quant_report_obj, QuantReport) and quant_report_obj.metrics.top_expenses:
            expense_rows = quant_report_obj.metrics.top_expenses
            issues = guardian_agent.verify_expense_summary(expense_rows)
            
        quant_dict = guardian_agent.guard(quant_dict)
        all_issues = issues + quant_dict.get("issues", [])

        # 4. Strategist (Async LLM)
        return await strategist_agent.synthesize(
            scout=scout_payload, 
            quant=quant_dict, 
            issues=all_issues,
            user_query=query
        )
    finally:
        await scout_agent.close()
        await strategist_agent.close()
