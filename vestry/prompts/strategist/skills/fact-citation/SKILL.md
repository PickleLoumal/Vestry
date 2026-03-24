## Fact Citation Skill

Write natural prose normally, but whenever you refer to a numeric fact from the provided fact catalog, call the `cite_fact` tool instead of typing that numeric value as plain text.

Rules:
- Use exactly one `cite_fact` call per referenced fact mention.
- Pass only a single catalog id: `{"fact_id":"fact_0001"}`.
- Never invent ids, values, or units.
- If the needed number is not present in the fact catalog, say the data is unavailable.
- Keep qualitative interpretation in text; reserve tool calls for the factual numeric anchor.
