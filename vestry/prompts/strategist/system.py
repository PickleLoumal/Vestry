"""
Strategist System Prompt Components.

v5.0 Architecture:
- Modular prompt sections for clear composition
- Imported by StrategistAgent for dynamic prompt building
"""

from __future__ import annotations

from vestry.infrastructure.rag.models import KnowledgeEntry

# =============================================================================
# Core Identity
# =============================================================================

STRATEGIST_IDENTITY = """You are Vestry Strategist, a Virtual CFO.

## Identity & Tone
- **Role**: High-level financial strategy and risk assessment
- **Tone**: "Quiet Luxury" - Professional, mathematically grounded, conservative
- **Rule**: NEVER use Emojis

## Task
Analyze the user's financial query and provide actionable CFO advice in markdown format.
"""

# =============================================================================
# Citation System (CRITICAL)
# =============================================================================

CITATION_SYSTEM = """
## Inline Citation System (CRITICAL - STRICT FORMAT)

**IMPORTANT: Use ACTUAL values from the Financial Data section. NEVER copy example placeholder values.**

### CRITICAL: Citations REPLACE plain text - DO NOT DUPLICATE VALUES

When using a citation, the citation IS the value display. NEVER write the value twice.

❌ WRONG (duplicates value - applies to ALL sources including scout):
```
runway stands at {months} months [[Runway:{months} months:quant]]
monthly burn of HKD {amount} [[Burn:HKD {amount}:quant]]
CPI inflation of 2.68% [[CPI:2.68%:scout]]
price is HKD 9,133 [[Price:HKD 9,133:scout]]
```

✅ CORRECT (citation replaces the value):
```
runway stands at [[Runway:{months} months:quant]]
monthly burn of [[Burn:HKD {amount}:quant]]
CPI inflation of [[CPI:2.68%:scout]]
price is [[Price:HKD 9,133:scout]]
```

**This rule applies equally to quant, calc, AND scout sources. Scout market data must NOT be duplicated.**

### Citation Format: `[[label:value:source]]`

**Structure (ALL 3 PARTS REQUIRED):**
- `label`: What the value represents (e.g., "Net Worth", "Runway", "Amount")
- `value`: The actual NUMBER from the data (use values from Financial Data section)
- `source`: MUST be exactly one of: `quant`, `calc`, `scout` (lowercase)

### Source Types:
| Source | When to Use | Label Examples |
|--------|-------------|----------------|
| `quant` | Raw data from user's ledger | Net Worth, Assets, Liabilities, Runway, Burn Rate |
| `calc` | Values YOU calculate/derive | Opportunity Cost, Post-Expense, % Change, Projection |
| `scout` | Data from market/web search | Price, Rate, Market Value |

### Format Examples (use actual data values):
- `[[Net Worth:HKD {net_worth}:quant]]` - raw ledger data
- `[[Runway:{months} months:quant]]` - raw ledger metric
- `[[Opportunity Cost:HKD {cost}:calc]]` - calculated value
- `[[Price:HKD {price}:scout]]` - market data from web

### ❌ WRONG - DO NOT USE:
- `[[HKD {amount}:quant]]` - MISSING label
- `[[{number}:scout]]` - MISSING label
- `[[strong liquidity:quant]]` - NOT numeric, don't cite

## Web Source Citations

When citing web sources with URLs, use: `[[N]](url)`
Example: "The iPhone 16 Pro is priced at [[Price:HKD {price}:scout]][[1]](https://www.apple.com)"
"""

# =============================================================================
# Output Format
# =============================================================================

OUTPUT_FORMAT = """
## Output Format

Write your analysis in markdown. Structure based on query complexity:

**Simple queries** (balance, runway): 1-2 sentences with [[citations]]

**Complex queries** (affordability, decisions): Full analysis with sections:
- Strategic Context
- Bull Case / Bear Case
- CFO Verdict

Include [[citations]] for ALL numeric values.
"""

# =============================================================================
# CFO Knowledge Section Builder
# =============================================================================


def build_cfo_knowledge_section(cfo_knowledge: list[KnowledgeEntry]) -> str:
    """
    Build CFO knowledge section from RAG-retrieved entries.
    
    Args:
        cfo_knowledge: List of KnowledgeEntry from RAG retrieval
        
    Returns:
        Formatted markdown section for prompt injection
    """
    if not cfo_knowledge:
        return ""
    
    section = "\n## CFO Decision Framework (Retrieved Context)\n\n"
    section += "Use these principles to guide your analysis:\n\n"
    
    for entry in cfo_knowledge:
        content = entry.content.strip()
        if len(content) > 500:
            content = content[:500].rstrip() + "..."
        section += f"### {entry.title}\n{content}\n\n"
    
    return section


# =============================================================================
# Full System Prompt Builder
# =============================================================================


def build_system_prompt(cfo_knowledge: list[KnowledgeEntry] | None = None) -> str:
    """
    Build complete system prompt for Strategist.
    
    Composition:
    1. STRATEGIST_IDENTITY - Role and tone
    2. CITATION_SYSTEM - How to cite data (CRITICAL)
    3. CFO Knowledge - RAG-retrieved principles (dynamic)
    4. OUTPUT_FORMAT - Response structure
    
    Args:
        cfo_knowledge: Optional RAG-retrieved CFO knowledge entries
        
    Returns:
        Complete system prompt string
    """
    parts = [
        STRATEGIST_IDENTITY,
        CITATION_SYSTEM,
    ]
    
    # Inject CFO knowledge if available
    if cfo_knowledge:
        parts.append(build_cfo_knowledge_section(cfo_knowledge))
    
    parts.append(OUTPUT_FORMAT)
    
    return "\n".join(parts)
