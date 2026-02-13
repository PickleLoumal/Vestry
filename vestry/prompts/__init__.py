"""
Vestry Prompt Management - Atomic Design System.

Centralized prompt management using atomic composition. Prompts are built
from reusable atoms (persona, rules, skills) and assembled at runtime.

Architecture:
    ```
    shared/                          # Reusable atoms
    ├── persona/                     # Agent personalities
    │   ├── vestry_core.py          # Core CFO persona
    │   └── skeptic_auditor.py      # Guardian skeptic voice
    ├── rules/                       # Output format constraints
    │   ├── json_output.py          # JSON response rules
    │   ├── citation.py             # Source citation requirements
    │   └── safety_rails.py         # Harmful content prevention
    └── skills/                      # Reasoning templates
        └── chain_of_thought.py     # Step-by-step reasoning

    strategist/                      # Strategist-specific prompts
    └── system.py                   # Runtime system prompt (v9.0)

    scout/                           # Scout-specific prompts
    ├── planner.py                  # Search planning prompt
    └── synthesizer.py              # Research synthesis prompt

    guardian/                        # Guardian-specific prompts
    └── auditor.py                  # Semantic audit prompt

    assembler.py                     # Runtime composition engine
    registry.py                      # Prompt version registry
    ```

Atomic Design Principles:
    1. **Single Responsibility**: Each atom handles one concern
    2. **Composability**: Atoms can be combined in any order
    3. **Versioning**: All atoms have semantic versions (v1, v2, etc.)
    4. **LangFuse Integration**: Prompt names map to LangFuse registry

Components:
    PromptAssembler:
        Runtime prompt builder. Fetches atoms, combines them,
        and injects template variables.

    get_prompt_assembler():
        Factory function returning configured singleton.

Example:
    Building a composite prompt::

        from vestry.prompts import get_prompt_assembler

        assembler = get_prompt_assembler()
        prompt = assembler.build(
            template="strategist/synthesis-v1",
            components=[
                "shared/persona/vestry-core-v1",
                "shared/rules/json-output-strict",
                "shared/skills/chain-of-thought-v1",
            ],
            variables={
                "user_query": "Should I sell my RSUs?",
                "quant_summary": quant_data,
            }
        )

See Also:
    - LangFuse dashboard for prompt version management
    - `vestry.prompts.shared`: Reusable atom definitions
"""

from datetime import date

from vestry.prompts.assembler import PromptAssembler, get_prompt_assembler


def get_date_header() -> str:
    """Return date line for injection at top of prompts. Format: Date: YYYY-MM-DD"""
    return f"Date: {date.today().isoformat()}"


__all__ = [
    "PromptAssembler",
    "get_prompt_assembler",
    "get_date_header",
]

