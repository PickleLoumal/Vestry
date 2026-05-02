"""Regression tests for purchase-affordability runway guidance."""


def test_purchase_guidance_requires_both_runway_assumptions():
    from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT

    assert "Zero-Income Emergency Coverage" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Net-Burn Runway" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "do not call the purchase categorically unsafe solely" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "liquidity caution / can buy only if income remains stable" in UNIFIED_AGENT_SYSTEM_PROMPT
