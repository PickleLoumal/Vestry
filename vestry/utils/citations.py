"""
Citation Parsing Utilities for x.ai Agent Tools.

Parses and processes inline citations from x.ai agent responses.
Supports both web citations and X/Twitter citations.

x.ai Inline Citation Format (per official docs):
- Markdown: [[N]](url) where N is sequential starting from 1
- Multiple citations appear adjacent: [[1]](url1)[[2]](url2)[[3]](url3)
- Citation numbers are reused if the same source is cited again
- Citations typically placed at end of sentences

Structured InlineCitation object (response.inline_citations):
  - id: Display number as string ("1", "2", ...)
  - start_index: Character position of first '[' in [[N]](url)
  - end_index: Character position after closing ')' (exclusive, Python slice style)
  - web_citation.url: URL for web sources (HasField check required)
  - x_citation.url: URL for X/Twitter sources (HasField check required)

Example:
  Content: "The market is up.[[1]](https://x.ai/news/)[[2]](https://x.com/status/123)"
  Citation 1: id="1", start_index=17, end_index=44, web_citation.url="https://x.ai/news/"
  Citation 2: id="2", start_index=44, end_index=82, x_citation.url="https://x.com/status/123"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol

from vestry.logging import get_logger


class CitationLike(Protocol):
    """Protocol for x.ai inline citation objects."""

    id: str
    start_index: int
    end_index: int

logger = get_logger(__name__)

# Regex pattern for x.ai citation format: [[N]](url)
CITATION_PATTERN = re.compile(r"\[\[(\d+)\]\]\(([^)]+)\)")


@dataclass
class ParsedCitation:
    """Parsed inline citation from x.ai response."""

    id: str
    url: str
    source_type: Literal["web", "x"]
    start_index: int
    end_index: int
    text_snippet: str = ""  # The text that was cited


@dataclass
class CitationMetadata:
    """Metadata about citations in a response."""

    total_count: int
    web_count: int
    x_count: int
    unique_urls: list[str]


def parse_inline_citations(
    content: str,
    inline_citations: list[CitationLike],
) -> tuple[str, list[ParsedCitation]]:
    """
    Parse x.ai inline citations from response.

    Args:
        content: The response content containing [[N]](url) citations.
        inline_citations: List of structured citation objects from x.ai.

    Returns:
        Tuple of (cleaned_content, parsed_citations):
        - cleaned_content: Content with citation markers intact
        - parsed_citations: List of ParsedCitation objects with full metadata
    """
    parsed = []

    for citation in inline_citations:
        # Extract basic info
        citation_id = str(getattr(citation, "id", "")) if hasattr(citation, "id") else ""
        start_index = getattr(citation, "start_index", 0) if hasattr(citation, "start_index") else 0
        end_index = getattr(citation, "end_index", 0) if hasattr(citation, "end_index") else 0

        # Determine source type and URL
        url = ""
        source_type: Literal["web", "x"] = "web"

        # Handle protobuf-style HasField for x.ai SDK
        if hasattr(citation, "HasField"):
            if citation.HasField("web_citation"):
                url = citation.web_citation.url
                source_type = "web"
            elif citation.HasField("x_citation"):
                url = citation.x_citation.url
                source_type = "x"
        # Handle dict-style citations (from parsed JSON)
        elif isinstance(citation, dict):
            url = citation.get("url", "")
            source_type = citation.get("source_type", "web")
            citation_id = citation.get("id", "")
            start_index = citation.get("start_index", 0)
            end_index = citation.get("end_index", 0)

        # Extract cited text snippet if indices are valid
        text_snippet = ""
        if 0 <= start_index < end_index <= len(content):
            text_snippet = content[start_index:end_index]

        parsed.append(
            ParsedCitation(
                id=citation_id,
                url=url,
                source_type=source_type,
                start_index=start_index,
                end_index=end_index,
                text_snippet=text_snippet,
            )
        )

    logger.debug(
        "citations_parsed",
        total=len(parsed),
        web=sum(1 for c in parsed if c.source_type == "web"),
        x=sum(1 for c in parsed if c.source_type == "x"),
    )

    return content, parsed


def extract_citations_from_markdown(content: str) -> list[ParsedCitation]:
    """
    Extract citations from Markdown content using regex.

    Useful when structured inline_citations are not available.

    Args:
        content: Content with [[N]](url) citations.

    Returns:
        List of ParsedCitation objects.
    """
    citations = []

    for match in CITATION_PATTERN.finditer(content):
        citation_id = match.group(1)
        url = match.group(2)

        # Determine source type from URL
        source_type: Literal["web", "x"] = "x" if "twitter.com" in url or "x.com" in url else "web"

        citations.append(
            ParsedCitation(
                id=citation_id,
                url=url,
                source_type=source_type,
                start_index=match.start(),
                end_index=match.end(),
                text_snippet=match.group(0),
            )
        )

    return citations


def remove_citation_markers(content: str) -> str:
    """
    Remove citation markers from content.

    Transforms "market is up [[1]](url)" to "market is up"

    Args:
        content: Content with citation markers.

    Returns:
        Content with markers removed.
    """
    return CITATION_PATTERN.sub("", content).strip()


def format_citations_as_footnotes(
    content: str,
    citations: list[ParsedCitation],
) -> str:
    """
    Format citations as footnotes at the end of content.

    Args:
        content: Original content with citations.
        citations: List of parsed citations.

    Returns:
        Content with footnotes section appended.
    """
    if not citations:
        return content

    # Remove inline markers
    clean_content = remove_citation_markers(content)

    # Build footnotes section
    footnotes = ["\n\n---\n**Sources:**"]
    for citation in citations:
        source_icon = "📱" if citation.source_type == "x" else "🌐"
        footnotes.append(f"[{citation.id}] {source_icon} {citation.url}")

    return clean_content + "\n".join(footnotes)


def get_citation_metadata(citations: list[ParsedCitation]) -> CitationMetadata:
    """
    Get metadata summary about citations.

    Args:
        citations: List of parsed citations.

    Returns:
        CitationMetadata with counts and unique URLs.
    """
    web_count = sum(1 for c in citations if c.source_type == "web")
    x_count = sum(1 for c in citations if c.source_type == "x")
    unique_urls = list(set(c.url for c in citations if c.url))

    return CitationMetadata(
        total_count=len(citations),
        web_count=web_count,
        x_count=x_count,
        unique_urls=unique_urls,
    )


def citations_to_dict(citations: list[ParsedCitation]) -> list[dict[str, str | int]]:
    """
    Convert citations to dictionary format for serialization.

    Args:
        citations: List of ParsedCitation objects.

    Returns:
        List of dictionaries.
    """
    return [
        {
            "id": c.id,
            "url": c.url,
            "source_type": c.source_type,
            "start_index": c.start_index,
            "end_index": c.end_index,
            "text_snippet": c.text_snippet,
        }
        for c in citations
    ]

