"""Conditional skill activation based on `paths` frontmatter patterns.

A skill's ``paths`` list is a small, author-friendly DSL that gates whether the
skill is visible to the LLM in the catalog. Three pattern shapes are supported:

* ``"/budgets/**"``, ``"/quant"``, ``"/*"`` — fnmatch globs against the current
  frontend route (``current_route``).
* ``"ledger:<id>"`` — exact match against the active ledger id.
* ``"actor_role:<role>"`` — exact match against the actor's role.

If any single pattern matches, the skill is activated. An empty pattern list
means the skill is always visible (the previous behavior). Unknown prefixes log
a warning and are treated as non-matching so a typo never silently activates a
restricted skill.
"""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase

from vestry.logging import get_logger

logger = get_logger(__name__)

_LEDGER_PREFIX = "ledger:"
_ACTOR_ROLE_PREFIX = "actor_role:"


def _matches_route(pattern: str, current_route: str | None) -> bool:
    if current_route is None:
        return False
    route = current_route.strip()
    if not route:
        return False
    if fnmatchcase(route, pattern):
        return True
    if pattern.endswith("/**"):
        # Treat `/foo/**` as matching `/foo` itself too — typical author intent.
        prefix = pattern[:-3]
        if prefix and (route == prefix or route == prefix.rstrip("/")):
            return True
    return False


def match_skill_paths(
    patterns: Iterable[str] | None,
    *,
    current_route: str | None = None,
    active_ledger_id: str | None = None,
    actor_role: str | None = None,
) -> bool:
    """Return ``True`` when the skill should be visible.

    See module docstring for the supported pattern shapes.
    """
    materialized = tuple(
        p for p in (patterns or ()) if isinstance(p, str) and p.strip()
    )
    if not materialized:
        return True

    ledger = active_ledger_id.strip() if isinstance(active_ledger_id, str) else None
    role = actor_role.strip() if isinstance(actor_role, str) else None

    for raw in materialized:
        pattern = raw.strip()
        if not pattern:
            continue
        if pattern.startswith(_LEDGER_PREFIX):
            wanted = pattern[len(_LEDGER_PREFIX) :].strip()
            if wanted and ledger and wanted == ledger:
                return True
            continue
        if pattern.startswith(_ACTOR_ROLE_PREFIX):
            wanted = pattern[len(_ACTOR_ROLE_PREFIX) :].strip()
            if wanted and role and wanted == role:
                return True
            continue
        if pattern.startswith("/") or any(ch in pattern for ch in "*?["):
            if _matches_route(pattern, current_route):
                return True
            continue
        logger.warning(
            "skill_path_pattern_unknown",
            pattern=pattern,
            hint=(
                "Expected a route glob (e.g. `/budgets/**`), `ledger:<id>`, "
                "or `actor_role:<role>`."
            ),
        )

    return False


__all__ = ["match_skill_paths"]
