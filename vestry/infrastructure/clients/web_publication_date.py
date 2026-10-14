"""Read explicit publication metadata without executing page code or inferring dates."""

from __future__ import annotations

import json
import re
from datetime import datetime
from html.parser import HTMLParser


def _date(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[Tt ].+)?", value):
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value


class PublicationDateParser(HTMLParser):
    """Prefer page-level metadata; ignore modified dates and unrelated JSON-LD nodes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.explicit: list[str] = []
        self.structured: list[str] = []
        self.script: list[str] | None = None

    @property
    def published_at(self) -> str | None:
        candidates = self.explicit or self.structured
        # Conflicting publication dates are not safe to present as one fact.
        dates = {value[:10] for value in candidates}
        return candidates[0] if len(dates) == 1 else None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if (
            tag == "script"
            and (attributes.get("type") or "").lower() == "application/ld+json"
        ):
            self.script = []
        if tag == "meta":
            key = (
                attributes.get("property")
                or attributes.get("name")
                or attributes.get("itemprop")
                or ""
            ).lower()
            if key in {
                "article:published_time",
                "datepublished",
                "date.published",
                "pubdate",
                "parsely-pub-date",
                "dc.date.issued",
                "dcterms.issued",
            }:
                value = _date(attributes.get("content"))
                if value:
                    self.explicit.append(value)
        if (
            tag == "time"
            and "datePublished" in (attributes.get("itemprop") or "").split()
        ):
            value = _date(attributes.get("datetime"))
            if value:
                self.explicit.append(value)

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)

    def handle_endtag(self, tag):
        if tag != "script" or self.script is None:
            return
        raw = "".join(self.script)
        self.script = None
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            return
        # Only root / graph / main-entity nodes, never recommendation or comment trees.
        nodes = payload if isinstance(payload, list) else [payload]
        visited = 0
        while nodes and visited < 256:
            node = nodes.pop(0)
            visited += 1
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            if isinstance(graph, list):
                nodes.extend(graph)
            entity = node.get("mainEntity")
            if isinstance(entity, dict):
                nodes.append(entity)
            kinds = node.get("@type", [])
            kinds = [kinds] if isinstance(kinds, str) else kinds
            if not isinstance(kinds, list):
                continue
            if any(
                kind in {"Article", "NewsArticle", "BlogPosting", "Report", "WebPage"}
                for kind in kinds
                if isinstance(kind, str)
            ):
                value = _date(node.get("datePublished"))
                if value:
                    self.structured.append(value)
