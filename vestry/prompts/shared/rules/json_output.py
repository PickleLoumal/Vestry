"""
JSON Output Rules.

LangFuse Name: shared/rules/json-output-strict

Defines strict JSON output format requirements.
Used by all agents that need structured output.
"""

JSON_OUTPUT_STRICT = """OUTPUT FORMAT RULES:
- You MUST output a valid JSON object.
- NO markdown formatting (no ```json blocks).
- NO explanatory text before or after the JSON.
- Adhere STRICTLY to the schema provided.
- All required fields must be present.
- Use null for optional fields without data.
- Numbers must be actual numbers, not strings.
- Dates must be ISO 8601 format (YYYY-MM-DD).
"""

