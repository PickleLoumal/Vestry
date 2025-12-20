"""
Vestry Utilities - Shared Helper Functions.

Cross-cutting utility modules used across multiple layers.
These are pure functions with no domain-specific logic.

Modules:
    citations:
        Source citation extraction and formatting.
        - `extract_citations()`: Parse citations from text
        - `format_citations()`: Render citations as markdown

Usage Notes:
    Utilities should be stateless and have no side effects.
    They may import from standard library but not from Vestry modules.

Example:
    Using citation utilities::

        from vestry.utils.citations import extract_citations

        text = "According to [1], the market is bullish. [1] Bloomberg 2024"
        citations = extract_citations(text)
        # [Citation(id=1, source="Bloomberg 2024")]
"""

