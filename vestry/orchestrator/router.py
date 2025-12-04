"""
Orchestrator Router (v2.0 - Hardened).

The Chief of Staff for Vestry: translates user queries into structured directives.
Implements Context Injection, Resilience, and Zero-Trust principles.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import List

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.orchestrator.models import ExecutionPlan, QuantDirectives, ScoutDirectives

logger = logging.getLogger(__name__)


class Orchestrator:
    """
    The Prefrontal Cortex of Vestry.
    
    Responsibilities:
    - Analyze user intent
    - Inject context (date, account schema)
    - Generate structured execution plans
    - Graceful degradation on failure
    
    CRITICAL: This class does NOT access databases or external APIs.
    It only performs reasoning via LLM.
    """
    
    def __init__(self):
        self.llm = AsyncLLMClient()
    
    async def close(self):
        """Clean up LLM client resources."""
        if self.llm:
            await self.llm.close()
    
    async def plan(
        self, 
        user_query: str, 
        account_schema: List[str] | None = None
    ) -> ExecutionPlan:
        """
        Generate an execution plan from user query.
        
        Args:
            user_query: Natural language query from user
            account_schema: Top-2 level account names from the ledger
                           (e.g., ["Assets:Bank", "Expenses:Food", "Liabilities:CreditCard"])
        
        Returns:
            ExecutionPlan with directives for Scout and Quant agents
        
        RESILIENCE: On any failure, returns fallback_default() plan.
        """
        current_date = datetime.now().strftime("%Y-%m-%d")
        
        # Handle disabled LLM
        if not self.llm.enabled:
            logger.warning("Orchestrator: LLM not enabled. Returning fallback plan.")
            return ExecutionPlan.fallback_default("LLM not configured")
        
        # Build context-aware system prompt
        system_prompt = self._build_system_prompt(current_date, account_schema or [])
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"User Query: {user_query}"}
        ]
        
        try:
            # Call LLM with JSON mode
            response_text = await self.llm.chat(
                messages,
                max_tokens=1024,
                temperature=0.0,  # Deterministic for routing
                json_mode=True
            )
            
            # Parse and validate response
            plan = self._parse_response(response_text, current_date)
            
            # Log reasoning for observability
            logger.info(f"Orchestrator Plan Reasoning: {plan.reasoning}")
            
            return plan
            
        except json.JSONDecodeError as e:
            logger.error(f"Orchestrator JSON parse failed: {e}")
            return ExecutionPlan.fallback_default(f"Fallback due to JSON parse error: {e}")
        
        except Exception as e:
            logger.error(f"Orchestrator planning failed: {e}")
            return ExecutionPlan.fallback_default(f"Fallback due to error: {e}")
    
    def _build_system_prompt(self, current_date: str, account_schema: List[str]) -> str:
        """
        Build the context-injected system prompt.
        
        Injects:
        - Current date (for temporal understanding)
        - Account schema (for category awareness)
        """
        schema_context = ""
        if account_schema:
            schema_context = f"""
AVAILABLE ACCOUNT CATEGORIES (use these as reference for target_categories_intent):
{', '.join(account_schema[:50])}  # Limit to prevent context overflow
"""
        
        return f"""You are the Chief of Staff (Orchestrator) for Vestry, a personal finance intelligence system.

TODAY'S DATE: {current_date}
{schema_context}

YOUR ROLE:
- Analyze the user's financial query
- Generate a structured ExecutionPlan to dispatch to two agents:
  1. Scout Agent: Gathers external data (web search, market quotes)
  2. Quant Agent: Analyzes internal ledger data (Beancount)

CRITICAL RULES:
1. You do NOT answer the question. You only PLAN what data to gather.
2. MINIMIZE COSTS:
   - Set scout_config.should_search=false unless external data is truly needed
   - Use 'specific_query' mode for targeted questions, not 'deep_scan'
3. INTENT KEYWORDS ONLY:
   - For target_categories_intent, provide simple keywords like ["Coffee", "Travel"]
   - Do NOT generate full account paths like "Expenses:Food:Coffee"
4. TIME AWARENESS:
   - "Last month" means 1 month from today ({current_date})
   - "This year" means from January to now
5. Be CONCISE in reasoning.

OUTPUT FORMAT (strict JSON):
{{
    "intent_summary": "Technical one-liner of user intent",
    "current_date_context": "{current_date}",
    "quant_config": {{
        "analysis_mode": "deep_scan" | "specific_query" | "simulation" | "balance_check",
        "target_categories_intent": ["keyword1", "keyword2"],
        "time_window_months": 1-60,
        "simulation_params": null | {{"amount": float, "currency": "HKD", "frequency": "one-off"}}
    }},
    "scout_config": {{
        "should_search": true | false,
        "search_topic": "exact search query or empty string",
        "target_tickers": ["AAPL", "BTC-USD"],
        "fetch_macro": true | false
    }},
    "reasoning": "Brief explanation of why this plan was chosen"
}}
"""
    
    def _parse_response(self, response_text: str, current_date: str) -> ExecutionPlan:
        """
        Parse LLM response into ExecutionPlan with validation.
        
        Handles common LLM output quirks (markdown fences, etc.)
        """
        # Clean up potential markdown code fences
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", response_text.strip(), flags=re.MULTILINE)
        
        # Attempt to extract JSON object if wrapped in other text
        if not cleaned.startswith("{"):
            match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
            if match:
                cleaned = match.group(0)
        
        # Parse JSON
        data = json.loads(cleaned)
        
        # Inject current_date_context if missing (LLM sometimes forgets)
        if "current_date_context" not in data:
            data["current_date_context"] = current_date
        
        # Validate and construct ExecutionPlan
        return ExecutionPlan.model_validate(data)

