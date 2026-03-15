"""
Rules Atoms - Output Format and Safety Guidelines.

Rules define constraints and requirements for LLM outputs:
- JSON format specifications
- Safety and compliance boundaries
"""

from vestry.prompts.shared.rules.json_output import JSON_OUTPUT_STRICT
from vestry.prompts.shared.rules.safety_rails import SAFETY_RAILS_V1

__all__ = [
    "JSON_OUTPUT_STRICT",
    "SAFETY_RAILS_V1",
]

