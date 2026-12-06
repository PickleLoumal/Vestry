"""Local direction of a reported quantity in an authored or cited passage."""

import re
from dataclasses import dataclass

from vestry.attribution.quantity_parser import ParsedVisibleQuantity

_UP = r"\b(?:rose|risen|rise|rises|rising|grew|grown|gained?|gains?|increas(?:e[ds]?|ing)|climb(?:ed|s)?|jump(?:ed|s)?|rall(?:y|ied)|up|higher)\b|上涨|上漲|增长|增長|上扬|上揚|上升|攀升|上调|上調|涨幅|漲幅|升幅|增幅|升|涨|漲"
_DOWN = r"\b(?:fell|fall(?:s|en|ing)?|dropped|drops?|declin(?:e[ds]?|ing)|decreas(?:e[ds]?|ing)|slid|lost|lower|down)\b|下跌|下滑|下降|下调|下調|回落|减少|減少|跌幅|降幅|跌|降"
_VERBS = rf"(?P<up>{_UP})|(?P<down>{_DOWN})"
_BEFORE = re.compile(rf"(?:{_VERBS})(?P<link>(?:\s*(?:by|to|of|about|nearly|over|almost|approximately|了|至|到|约|約|逾|近|为|為|达|達))*\s*)$", re.I)
_AFTER = re.compile(rf"^\s*(?:{_VERBS})", re.I)
_NEGATION = re.compile(r"(?:\bnot|n['’]t|\bnever|未曾?|没有|沒有|并未|並未|不曾|未能)\s*$", re.I)
_CLAUSE = re.compile(r"[。；;，,！？!?\n]|(?<=[a-z])\.\s|\b(?:while|whereas|but|and)\b", re.I)
_PREDICATE = re.compile(_VERBS, re.I)
_HYPOTHETICAL = re.compile(r"\b(?:may|might|could|will|would|expected to|forecast to)\b|预计|預計|可能|将会|將會", re.I)
_LEVEL = re.compile(r"(?:\b(?:at|was|is|of)|为|為|报|報|录得|錄得)\s*$", re.I)
_SUBJECT = re.compile(r"[a-zA-Z]{2,}|[\u3400-\u9fff]{2,}")
_STOP = {"the", "by", "rate", "index", "was", "its", "a", "an"}


@dataclass(frozen=True)
class Trend:
    direction: int
    level: bool
    subject: frozenset[str]


def quantity_trend(text: str, q: ParsedVisibleQuantity) -> Trend | None:
    prefix = _CLAUSE.split(text[max(0, q.start - 96):q.start])[-1]
    match = _BEFORE.search(prefix)
    linked_to_level = False
    if match:
        subject = prefix[:match.start()]
        if _NEGATION.search(subject):
            return None
        linked_to_level = bool(re.search(r"\bto\b|[至到]", match["link"], re.I))
    else:
        match = _AFTER.match(text[q.end:q.end + 24])
        subject = prefix
    if match:
        direction = 1 if match["up"] else -1
    elif q.unit == "%" and not _LEVEL.search(prefix) and q.surface.strip().startswith(("+", "-", "−")):
        direction = 1 if q.surface.strip().startswith("+") else -1
    else:
        return None
    subjects = frozenset(w.lower() for w in _SUBJECT.findall(subject)) - _STOP
    return Trend(direction, linked_to_level, subjects)


def conflicting_trend(authored: Trend, cited: set[Trend]) -> bool:
    comparable = [trend for trend in cited if trend.level == authored.level]
    if not comparable:
        return False
    # Prefer the same named subject when two series report the same magnitude.
    related = [trend for trend in comparable if trend.subject & authored.subject]
    return all(trend.direction != authored.direction for trend in related or comparable)


def subject_directions(text: str):
    """Explicit predicates keyed by their local subject, for qualitative claims."""
    for clause in _CLAUSE.split(text):
        match = _PREDICATE.search(clause)
        if match is None:
            continue
        subject = clause[:match.start()].strip().lower()
        if _NEGATION.search(subject) or _HYPOTHETICAL.search(subject):
            continue
        subject = re.sub(r"^(?:the|a|an)\s+", "", subject)
        if subject and len(subject) <= 80 and _SUBJECT.search(subject):
            yield subject, 1 if match["up"] else -1
