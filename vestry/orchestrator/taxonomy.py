"""
Intent Taxonomy for Vestry (v1.0).

Defines the cognitive map for financial queries.
Maps user intents to agent workflows and output schemas.

Architecture:
- IntentDomain: High-level financial domains
- Intent: Specific queryable intents with agent routing
- INTENT_REGISTRY: Pre-defined intent examples for semantic matching
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from vestry.presentation.schemas.contracts import ResponseType


class IntentDomain(str, Enum):
    """
    High-level financial domains for user queries.

    Each domain maps to a set of related intents and
    typically involves specific agent combinations.
    """

    LIQUIDITY = "liquidity"
    """流动性管理: 现金流分析、大额支出规划、Runway检查"""

    EQUITY_COMP = "equity_comp"
    """股权薪酬: RSU归属、ISO行权、ESPP策略"""

    TAX_OPT = "tax_optimization"
    """税务优化: 亏损收割、退休账户策略、资本利得规划"""

    INVESTMENT = "investment"
    """投资策略: 资产配置、再平衡、风险评估"""

    CONCEPT = "concept"
    """概念解释: 金融术语、策略解释、资格检查"""

    NET_WORTH_ANALYSIS = "net_worth_analysis"
    """净资产分析: 财务状况评估、资产结构分析、动态财务配置文件检测"""

    GENERAL = "general"
    """通用查询: 不匹配特定场景的一般性问题"""


@dataclass
class Intent:
    """
    A specific financial intent with routing metadata.

    Attributes:
        code: Unique intent identifier (snake_case)
        domain: Parent domain
        sub_domain: More specific categorization
        description: Human-readable description
        example_queries: Example queries that match this intent
        required_agents: Ordered list of agents to invoke
        output_schema: Which output template to use
        priority: Higher priority intents are checked first
    """

    code: str
    domain: IntentDomain
    sub_domain: str
    description: str
    example_queries: list[str] = field(default_factory=list)
    required_agents: list[str] = field(
        default_factory=lambda: ["scout", "quant", "guardian", "strategist"]
    )
    output_schema: ResponseType = ResponseType.GENERAL_ADVICE
    priority: int = 0


# =============================================================================
# Intent Registry
# =============================================================================

INTENT_REGISTRY: list[Intent] = [
    # -------------------------------------------------------------------------
    # LIQUIDITY Domain
    # -------------------------------------------------------------------------
    Intent(
        code="analyze_burn_rate",
        domain=IntentDomain.LIQUIDITY,
        sub_domain="cash_flow",
        description="Analyze monthly burn rate and spending patterns",
        example_queries=[
            "What is my burn rate?",
            "How much am I spending per month?",
            "Analyze my monthly expenses",
            "我每月花多少钱？",
            "我的烧钱率是多少？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.GENERAL_ADVICE,
        priority=10,
    ),
    Intent(
        code="check_runway",
        domain=IntentDomain.LIQUIDITY,
        sub_domain="cash_flow",
        description="Calculate financial runway / survival months",
        example_queries=[
            "What is my runway?",
            "How many months can I survive?",
            "What's my survival runway?",
            "我能撑多久？",
            "我的财务跑道有多长？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.GENERAL_ADVICE,
        priority=10,
    ),
    Intent(
        code="affordability_check",
        domain=IntentDomain.LIQUIDITY,
        sub_domain="expense_planning",
        description="Simulate a large expense and check affordability",
        example_queries=[
            "Can I afford a trip to Tokyo?",
            "Should I spend 30k on a vacation?",
            "Is it safe to buy a new car?",
            "Can I afford to spend $50,000?",
            "I want to buy a watch, is that ok?",
            "I want to buy an iPhone, is it affordable?",
            "Is it ok to buy a laptop?",
            "I'm thinking of buying a TV, can I afford it?",
            "Should I buy an Apple Vision Pro?",
            "我能负担得起去东京旅行吗？",
            "花3万块去旅行安全吗？",
            "我想买一个手表，可以吗？",
            "买一台电脑，负担得起吗？",
        ],
        required_agents=["scout", "quant", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=20,
    ),
    Intent(
        code="check_income",
        domain=IntentDomain.LIQUIDITY,
        sub_domain="income_analysis",
        description="Query and analyze income over a time period",
        example_queries=[
            "What is my income?",
            "How much did I earn last month?",
            "What was my income this year?",
            "Show me my salary history",
            "What is my average monthly income?",
            "我的收入是多少？",
            "上个月我赚了多少钱？",
            "我今年的收入是多少？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.GENERAL_ADVICE,
        priority=15,
    ),
    Intent(
        code="check_expenses",
        domain=IntentDomain.LIQUIDITY,
        sub_domain="expense_analysis",
        description="Query and analyze expenses over a time period",
        example_queries=[
            "What are my expenses?",
            "How much did I spend last month?",
            "What were my expenses this year?",
            "Show me my spending breakdown",
            "What is my average monthly expense?",
            "Where does my money go?",
            "我的支出是多少？",
            "上个月我花了多少钱？",
            "我的钱都花在哪了？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.GENERAL_ADVICE,
        priority=15,
    ),
    # -------------------------------------------------------------------------
    # EQUITY_COMP Domain
    # -------------------------------------------------------------------------
    Intent(
        code="rsu_vesting_strategy",
        domain=IntentDomain.EQUITY_COMP,
        sub_domain="rsu",
        description="RSU vesting strategy: hold vs sell-to-cover",
        example_queries=[
            "Should I sell my RSUs?",
            "What should I do with my vesting RSUs?",
            "RSU vesting strategy for my Google stock",
            "Should I hold or sell my company stock?",
            "我应该卖掉RSU吗？",
            "公司股票归属后该怎么处理？",
        ],
        required_agents=["scout", "quant", "guardian", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=30,
    ),
    Intent(
        code="iso_exercise_decision",
        domain=IntentDomain.EQUITY_COMP,
        sub_domain="iso",
        description="ISO exercise timing and AMT impact analysis",
        example_queries=[
            "Should I exercise my ISOs?",
            "When should I exercise my stock options?",
            "ISO exercise and AMT calculation",
            "What's the tax impact of exercising ISOs?",
            "我应该行使期权吗？",
        ],
        required_agents=["scout", "quant", "guardian", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=30,
    ),
    Intent(
        code="concentration_risk",
        domain=IntentDomain.EQUITY_COMP,
        sub_domain="risk",
        description="Single stock concentration risk assessment",
        example_queries=[
            "Is my portfolio too concentrated?",
            "Should I diversify my company stock?",
            "What's my concentration risk?",
            "Too much tech exposure?",
            "我的投资组合是否过于集中？",
        ],
        required_agents=["quant", "guardian", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=25,
    ),
    # -------------------------------------------------------------------------
    # TAX_OPT Domain
    # -------------------------------------------------------------------------
    Intent(
        code="tax_loss_harvesting",
        domain=IntentDomain.TAX_OPT,
        sub_domain="loss_harvesting",
        description="Identify tax-loss harvesting opportunities",
        example_queries=[
            "Any tax loss harvesting opportunities?",
            "Should I harvest losses?",
            "Which positions should I sell for tax loss?",
            "TLH opportunities in my portfolio",
            "有税务亏损收割的机会吗？",
        ],
        required_agents=["scout", "quant", "guardian", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=25,
    ),
    Intent(
        code="mega_backdoor_roth",
        domain=IntentDomain.TAX_OPT,
        sub_domain="retirement",
        description="Mega Backdoor Roth eligibility and strategy",
        example_queries=[
            "Can I do a mega backdoor Roth?",
            "Am I eligible for mega backdoor Roth?",
            "How does mega backdoor Roth work?",
            "什么是超级后门Roth？",
        ],
        required_agents=["guardian", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=20,
    ),
    Intent(
        code="capital_gains_planning",
        domain=IntentDomain.TAX_OPT,
        sub_domain="capital_gains",
        description="Capital gains tax planning and optimization",
        example_queries=[
            "How can I minimize capital gains tax?",
            "Long-term vs short-term gains strategy",
            "Capital gains tax optimization",
            "如何减少资本利得税？",
        ],
        required_agents=["quant", "guardian", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=20,
    ),
    # -------------------------------------------------------------------------
    # INVESTMENT Domain
    # -------------------------------------------------------------------------
    Intent(
        code="investment_decision",
        domain=IntentDomain.INVESTMENT,
        sub_domain="decision",
        description="Investment decision analysis for specific assets or amounts",
        example_queries=[
            "Should I invest in S&P500?",
            "Is it ok to invest 3000 in stocks?",
            "I want to invest in AAPL, is that a good idea?",
            "Should I buy VOO?",
            "Is investing 5000 in index funds safe?",
            "Can I invest 10k in crypto?",
            "我应该投资标普500吗？",
            "投资3000块买股票可以吗？",
        ],
        required_agents=["scout", "quant", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=25,
    ),
    Intent(
        code="portfolio_rebalance",
        domain=IntentDomain.INVESTMENT,
        sub_domain="allocation",
        description="Portfolio rebalancing recommendations",
        example_queries=[
            "Should I rebalance my portfolio?",
            "Rebalancing recommendations",
            "Is my asset allocation optimal?",
            "What's the best rebalance move?",
            "我应该重新平衡投资组合吗？",
        ],
        required_agents=["scout", "quant", "strategist"],
        output_schema=ResponseType.TACTICAL_ACTION,
        priority=20,
    ),
    Intent(
        code="buy_vs_rent",
        domain=IntentDomain.INVESTMENT,
        sub_domain="real_estate",
        description="Buy vs rent housing decision analysis",
        example_queries=[
            "Should I buy or rent?",
            "Is it better to buy a house or rent?",
            "Buy vs rent analysis",
            "Should I buy an apartment?",
            "我应该买房还是租房？",
        ],
        required_agents=["scout", "quant", "strategist"],
        output_schema=ResponseType.SIMULATION_MATRIX,
        priority=25,
    ),
    Intent(
        code="fire_planning",
        domain=IntentDomain.INVESTMENT,
        sub_domain="retirement",
        description="FIRE (Financial Independence) path planning",
        example_queries=[
            "When can I retire?",
            "FIRE number calculation",
            "How long until financial independence?",
            "What's my path to FIRE?",
            "我什么时候可以退休？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.SIMULATION_MATRIX,
        priority=20,
    ),
    Intent(
        code="savings_projection",
        domain=IntentDomain.INVESTMENT,
        sub_domain="savings",
        description="Future savings projection and analysis",
        example_queries=[
            "How much will I save this year?",
            "Savings projection for next year",
            "What's my projected net worth?",
            "明年我能存多少钱？",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.SIMULATION_MATRIX,
        priority=15,
    ),
    # -------------------------------------------------------------------------
    # CONCEPT Domain
    # -------------------------------------------------------------------------
    Intent(
        code="explain_qsbs",
        domain=IntentDomain.CONCEPT,
        sub_domain="tax_concepts",
        description="Explain QSBS (Qualified Small Business Stock)",
        example_queries=[
            "What is QSBS?",
            "Explain QSBS to me",
            "Am I eligible for QSBS?",
            "QSBS tax benefits",
            "什么是QSBS？",
        ],
        required_agents=["guardian", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=15,
    ),
    Intent(
        code="explain_wash_sale",
        domain=IntentDomain.CONCEPT,
        sub_domain="tax_concepts",
        description="Explain wash sale rule",
        example_queries=[
            "What is the wash sale rule?",
            "Explain wash sale",
            "How to avoid wash sale?",
            "什么是洗售规则？",
        ],
        required_agents=["guardian", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=15,
    ),
    Intent(
        code="explain_amt",
        domain=IntentDomain.CONCEPT,
        sub_domain="tax_concepts",
        description="Explain Alternative Minimum Tax",
        example_queries=[
            "What is AMT?",
            "How does AMT work?",
            "Will I trigger AMT?",
            "什么是替代最低税？",
        ],
        required_agents=["guardian", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=15,
    ),
    # -------------------------------------------------------------------------
    # NET_WORTH_ANALYSIS Domain
    # -------------------------------------------------------------------------
    Intent(
        code="net_worth_analysis",
        domain=IntentDomain.NET_WORTH_ANALYSIS,
        sub_domain="financial_health",
        description="Comprehensive financial health and net worth analysis",
        example_queries=[
            "What's my net worth?",
            "How is my financial health?",
            "Analyze my financial structure",
            "我的净资产是多少？",
            "我的财务状况如何？",
            "我的资产结构分析",
            "What's my financial profile?",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=20,
    ),
    Intent(
        code="financial_profile_analysis",
        domain=IntentDomain.NET_WORTH_ANALYSIS,
        sub_domain="profile_detection",
        description="Dynamic financial profile detection and personalized optimization advice",
        example_queries=[
            "What's my financial profile?",
            "Analyze my financial situation",
            "What type of investor am I?",
            "我的财务配置文件是什么？",
            "Optimize my finances",
        ],
        required_agents=["quant", "strategist"],
        output_schema=ResponseType.DEEP_CONTEXT,
        priority=25,
    ),
    # -------------------------------------------------------------------------
    # GENERAL Domain (Fallback)
    # -------------------------------------------------------------------------
    Intent(
        code="general_advice",
        domain=IntentDomain.GENERAL,
        sub_domain="general",
        description="General financial advice and queries",
        example_queries=[
            "How am I doing financially?",
            "Give me financial advice",
            "What should I focus on?",
            "我的财务状况如何？",
        ],
        required_agents=["scout", "quant", "strategist"],
        output_schema=ResponseType.GENERAL_ADVICE,
        priority=0,
    ),
]


def get_intent_by_code(code: str) -> Intent | None:
    """Look up an intent by its code."""
    for intent in INTENT_REGISTRY:
        if intent.code == code:
            return intent
    return None


def get_intents_by_domain(domain: IntentDomain) -> list[Intent]:
    """Get all intents for a given domain."""
    return [i for i in INTENT_REGISTRY if i.domain == domain]


def get_all_example_queries() -> list[tuple[str, str]]:
    """
    Get all example queries with their intent codes.
    
    Returns:
        List of (query, intent_code) tuples for building embeddings.
    """
    examples = []
    for intent in INTENT_REGISTRY:
        for query in intent.example_queries:
            examples.append((query, intent.code))
    return examples


def get_widget_spec_for_intent(intent_code: str) -> dict:
    """
    Get widget specification for an intent based on its output_schema.

    Args:
        intent_code: The intent code to look up.

    Returns:
        Dict with primary, optional widgets and layout configuration.
        Returns empty dict if intent not found.
    """
    from vestry.presentation.schemas.contracts import RESPONSE_TYPE_WIDGETS

    intent = get_intent_by_code(intent_code)
    if intent:
        return RESPONSE_TYPE_WIDGETS.get(intent.output_schema, {})
    return {}

