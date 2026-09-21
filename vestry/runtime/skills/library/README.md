# Vestry built-in skills

Each subdirectory under `library/` is one runtime skill. The directory name is
the canonical id and **must** match the `name` field in `SKILL.md` frontmatter.

```
library/
  budget-reallocation/
    SKILL.md     # ← metadata + entrypoint protocol
    workflow.md  # ← optional companion reference file
    allocation-rules.md
  chain-of-thought/
    SKILL.md
```

All metadata lives in one YAML frontmatter contract at the top of `SKILL.md`
(Claude Code skill layout):

```markdown
---
name: budget-reallocation
display_name: Budget reallocation
version: "3"
priority: 82
description: Diagnostics-backed budget reallocation workflow.
when_to_use: Reallocate, rebalance, redesign, adjust, or propose a budget.
allowed_tools:
  - budget_get_plan
  - budget_history_read
  - analysis_exec
  - analysis_write
---

# Budget reallocation

…entrypoint protocol in markdown…
```

## Frontmatter fields

| Field                | Required | Type           | Default    | Notes                                                                                             |
|----------------------|----------|----------------|------------|---------------------------------------------------------------------------------------------------|
| `name`               | ✅       | string         | —          | Canonical skill id; must match the directory name.                                                |
| `description`        | ✅       | string         | —          | One-line summary shown in the LLM-visible catalog.                                                |
| `when_to_use`        | ✅       | string         | —          | Trigger conditions; appended to `description` in the catalog line.                                |
| `display_name`       | ✅       | string         | —          | Human-friendly title (UI / logs only).                                                            |
| `version`            | ✅       | string         | —          | Author-controlled semver-ish tag; surfaced as `(vN)` in the catalog line for debugging.            |
| `priority`           | ✅       | int            | —          | Higher → listed first. Stable tiebreak by id.                                                     |
| `allowed_tools`      |          | list[string]   | `[]`       | Advisory/catalog metadata only. Skill loading must not block calls to tools outside this list. |
| `aliases`            |          | list[string]   | `[]`       | Extra ids the LLM may pass to the `Skill` tool. Resolved to the canonical id at lookup time. Must not collide with another skill's `name` or `aliases`. |

## Companion files

Runtime skill directories may include Markdown companions, examples, and
references next to `SKILL.md`. The Skill tool follows Claude Code's disk-skill
contract by prefixing loaded prompt content with:

```text
Base directory for this skill: <absolute skill directory>
```

`SKILL.md` should remain the concise entrypoint and tell the model when deeper
guidance is useful. The Skill tool advertises the actual companion paths from
the directory, and the model loads one through the same Skill tool only when
needed. Companion files are not automatically inlined into `protocol_markdown`;
this keeps the primary skill prompt small and supports progressive disclosure
without a second manually maintained resource registry.

## Validation rules

- Missing `SKILL.md`, missing `---` fences, malformed YAML, unknown fields, or
  any missing/invalid required field raises a configuration error with the file
  path and reason. Built-in protocols must never disappear into a partial catalog.
- `name` must exactly match the directory name. `display_name`, `description`,
  `when_to_use`, and `version` must be non-empty strings; numeric versions are
  invalid. `priority` must be an integer.
- `allowed_tools` and `aliases`, when present, must be lists of
  non-empty strings. Scalar shorthand and alternate field names are invalid.
- `SKILL.md` must contain a non-empty Markdown body. Metadata is never exposed
  as a fallback protocol body.

## Availability

Normal chat can discover every built-in skill regardless of page, ledger, or
actor role. Automation runs retain their explicit assigned skill ids; onboarding
has no Skill tool. Discovery and loading use the same typed assignment, with no
frontmatter activation language or account-level enable flags.

Catalog previews and Skill loading read the same protocol body. Aliases resolve
to canonical ids before assignment checks. The assignment is checked before
returning an already-loaded acknowledgement or reading companion resources.
