"""
Vestry Prompt Management Module.

Atomic Prompt Design System for centralized prompt management.

Architecture:
- shared/: Atomic components (persona, rules, skills)
- strategist/: Strategist agent prompts
- scout/: Scout agent prompts
- guardian/: Guardian agent prompts
- assembler.py: PromptAssembler for runtime composition

Usage:
    from vestry.prompts import PromptAssembler, get_prompt_assembler

    assembler = get_prompt_assembler()
    prompt = assembler.build(
        "strategist/synthesis-v1",
        components=["shared/persona/vestry-core-v1"],
        financial_data=data
    )
"""

from vestry.prompts.assembler import PromptAssembler, get_prompt_assembler

__all__ = [
    "PromptAssembler",
    "get_prompt_assembler",
]

