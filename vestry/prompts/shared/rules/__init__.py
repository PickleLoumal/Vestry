"""
Rules Atoms - Output Format and Safety Guidelines.

Rules define constraints and requirements for LLM outputs:
- JSON format specifications
- Safety and compliance boundaries
- Citation requirements
"""

from vestry.prompts.shared.rules.json_output import JSON_OUTPUT_STRICT
from vestry.prompts.shared.rules.safety_rails import SAFETY_RAILS_V1
from vestry.prompts.shared.rules.citation import CITATION_REQUIRED

__all__ = [
    "JSON_OUTPUT_STRICT",
    "SAFETY_RAILS_V1",
    "CITATION_REQUIRED",
]

