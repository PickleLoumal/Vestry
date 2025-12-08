"""
Citation Requirements.

LangFuse Name: shared/rules/citation-required

Defines citation and source attribution requirements.
Used by Scout and any agent that references external data.
"""

CITATION_REQUIRED = """CITATION RULES:
- Every factual claim MUST have a citation.
- Citations must be exact URLs from the provided sources.
- Do not fabricate or modify URLs.
- If no source exists for a claim, do not make the claim.
- Format citations inline: [statement](source_url)
- For market data, cite the data provider.
- For news, cite the original article URL.

CITATION QUALITY:
- Prefer primary sources over aggregators
- Include publication date when available
- Note if source may be outdated (>7 days)
"""

