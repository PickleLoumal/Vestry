"""Resolve an authored page URL against captured evidence without guessing a passage."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from urllib.parse import urlsplit, urlunsplit

from vestry.attribution.contracts import EvidenceItem

WEB_REFERENCE_MARKER = re.compile(
    r"【\d+†L\d+(?:-L?\d+)?】|\[\d+†L\d+(?:-L?\d+)?\]|"
    r"\[(?:(?:来源|來源|source)\s*[:：]\s*)?ref_\d+\]", re.I
)


def _page_key(url: str) -> str:
    # Campaign attribution is independent of resource identity. Preserve other
    # query parameters, fragments, and escaping exactly as the provider returned.
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    query = "&".join(
        param for param in parsed.query.split("&")
        if not param.partition("=")[0].casefold().startswith("utm_")
    )
    return urlunsplit(parsed._replace(query=query))


class WebSourceIndex:
    def __init__(self, items: Iterable[EvidenceItem]) -> None:
        self.pages: dict[str, list[EvidenceItem]] = defaultdict(list)
        for item in items:
            url = item.metadata.get("url")
            if item.source == "web" and isinstance(url, str) and url:
                self.pages[_page_key(url)].append(item)

    def resolve(self, url: str, explicit: Collection[str] = ()) -> str | None:
        items = self.pages.get(_page_key(url), ())
        selected = [i for i in items if i.evidence_id in explicit]
        if selected:
            items = selected
        if not items:
            return None
        passages = [i for i in items if not i.locator.endswith(("/title", "/url"))]
        candidates = passages or items
        # Identical captures may share a presentation. Different passages
        # require the author/provider to identify which one supports the claim.
        if len({i.display_value for i in candidates}) != 1:
            return None
        return min(i.evidence_id for i in candidates)
