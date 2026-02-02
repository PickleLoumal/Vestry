"""
Strategist MCP tool specifications.

Defines 4 output tools corresponding to the 4 ResponseType modes:
- strategist_tactical_action → TACTICAL_ACTION
- strategist_simulation_matrix → SIMULATION_MATRIX
- strategist_deep_context → DEEP_CONTEXT
- strategist_general_advice → GENERAL_ADVICE
"""

from __future__ import annotations

from typing import Any

from vestry.mcp_servers.base import ToolSpec


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }


# Common input properties for all strategist tools
_COMMON_PROPERTIES = {
    "scout_payload": {
        "type": "object",
        "description": "Scout search results (optional)",
    },
    "quant_data": {
        "type": "object",
        "description": "Quant financial data (required for most tools)",
    },
    "issues": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Data quality issues from Guardian",
    },
    "user_query": {
        "type": "string",
        "description": "Original user query",
    },
    "memory_context": {
        "type": "object",
        "description": "Conversation history context (optional)",
    },
    "cfo_knowledge": {
        "type": "array",
        "items": {"type": "object"},
        "description": "Retrieved CFO knowledge entries (optional)",
    },
}


STRATEGIST_TOOL_SPECS: list[ToolSpec] = [
    ToolSpec(
        name="strategist_tactical_action",
        server="strategist",
        description="""Generate tactical action decision memo.

Applicable scenarios:
- RSU vesting decisions ("Should I sell my RSU?", "我应该卖掉 RSU 吗？")
- Tax loss harvesting ("Help me do tax loss harvesting")
- Portfolio rebalancing ("Do I need to rebalance?", "需要 rebalance 吗？")
- ISO exercise decisions ("Should I exercise my ISO?")

Output format: Markdown CFO Decision Memo (I-IV chapter structure)
- I. Strategic Context
- II. Decision Rationale (Bull Case)
- III. Risk Analysis (Bear Case)
- IV. CFO Verdict

Required data: quant_data (required), scout_payload (optional)""",
        input_schema=_schema(
            _COMMON_PROPERTIES,
            required=["quant_data", "user_query"],
        ),
        output_schema={"type": "object", "description": "StrategistOutput with tactical action memo"},
        tags=["strategist", "tactical", "action", "decision", "rsu", "tax", "rebalance"],
        examples=[
            "Should I sell my RSU now?",
            "我应该卖掉 RSU 吗？",
            "Help me do tax loss harvesting",
            "帮我做税务损失收割",
            "Do I need to rebalance my portfolio?",
            "需要再平衡投资组合吗？",
            "Should I exercise my ISO?",
        ],
    ),
    ToolSpec(
        name="strategist_simulation_matrix",
        server="strategist",
        description="""Generate simulation comparison matrix for scenario analysis.

Applicable scenarios:
- Spending simulation ("Can I afford this iPhone?", "我能买得起吗？")
- Buy vs rent comparison ("Should I buy or rent?", "买房还是租房？")
- FIRE planning path comparison ("How many years to FIRE?")
- Major financial decision multi-scenario analysis

Output format: Markdown scenario comparison
- 2-3 comparison scenarios (e.g., "Buy Now" vs "Defer Purchase")
- Decision metrics (recommended scenario, confidence, opportunity cost)
- Sensitivity analysis

Trigger condition: SHOULD select this tool when quant_data contains simulation field

Required data: quant_data.simulation (required)""",
        input_schema=_schema(
            _COMMON_PROPERTIES,
            required=["quant_data", "user_query"],
        ),
        output_schema={"type": "object", "description": "StrategistOutput for simulation matrix"},
        tags=["strategist", "simulation", "comparison", "matrix", "afford", "buy", "rent", "fire"],
        examples=[
            "Can I afford this?",
            "我能买得起吗？",
            "Can I afford this trip?",
            "Should I buy or rent?",
            "买房还是租房？",
            "How many years until FIRE?",
            "FIRE 规划需要多少年？",
        ],
    ),
    ToolSpec(
        name="strategist_deep_context",
        server="strategist",
        description="""Generate deep concept explanation for financial education and eligibility checks.

Applicable scenarios:
- Concept explanation ("What is QSBS?", "什么是 QSBS？", "What is Mega Backdoor Roth?")
- Eligibility checks ("Am I eligible for QSBS?", "我符合 QSBS 条件吗？")
- Rule explanations ("How is RSU taxed?", "RSU 税务怎么算？")

Output format: Educational markdown content
- ELI5 simple explanation
- Detailed technical explanation (optional)
- Eligibility checklist (if applicable)

Required data: quant_data (optional), primarily relies on LLM knowledge""",
        input_schema=_schema(
            _COMMON_PROPERTIES,
            required=["user_query"],
        ),
        output_schema={"type": "object", "description": "StrategistOutput with educational content"},
        tags=["strategist", "education", "concept", "eligibility", "explain", "qsbs", "roth"],
        examples=[
            "What is QSBS?",
            "什么是 QSBS？",
            "How does Mega Backdoor Roth work?",
            "Mega Backdoor Roth 怎么操作？",
            "How is RSU taxed?",
            "RSU 税务怎么计算？",
            "Am I eligible for QSBS?",
            "我符合 QSBS 条件吗？",
        ],
    ),
    ToolSpec(
        name="strategist_general_advice",
        server="strategist",
        description="""Generate general financial advice for overviews and simple queries.

Applicable scenarios:
- Financial overview ("What is my net worth?", "我的净资产是多少？", "How is my financial status?")
- Simple questions ("How long is my runway?", "runway 还有多久？")
- Basic queries (questions that don't require complex analysis)

Output format: Concise markdown summary
- 1-3 sentence core answer
- Key data references (with [[citation]] format)

Required data: quant_data (usually required)""",
        input_schema=_schema(
            _COMMON_PROPERTIES,
            required=["user_query"],
        ),
        output_schema={"type": "object", "description": "StrategistOutput with general advice"},
        tags=["strategist", "general", "overview", "advice", "summary", "networth", "runway"],
        examples=[
            "What is my net worth?",
            "我的净资产是多少？",
            "How is my financial status?",
            "财务状况怎么样？",
            "How long is my runway?",
            "runway 还有多久？",
            "What is my asset allocation?",
            "资产分布情况？",
        ],
    ),
]
