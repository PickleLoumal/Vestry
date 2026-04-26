# Vestry built-in skills

Each subdirectory under `library/` is one runtime skill. The directory name is
the canonical id and **must** match the `name` field in `SKILL.md` frontmatter.

```
library/
  travel-budget/
    SKILL.md     # ← metadata + entrypoint protocol
    workflow.md  # ← optional companion reference files
  fact-citation/
    SKILL.md
  chain-of-thought/
    SKILL.md
```

The legacy `manifest.json` file is **deprecated and removed**. All metadata
lives in YAML frontmatter at the top of `SKILL.md` (Claude Code skill layout):

```markdown
---
name: travel-budget
display_name: Travel budget & affordability
version: "3"
priority: 80
enabled_by_default: true
description: Trip affordability, travel scenarios, FX, runway.
when_to_use: Travel cost, vacation affordability, post-trip runway, FX.
allowed_tools:
  - quant_get_balance
  - cashflow_project_runway
  - market_fx_rates
paths:
  - /budgets/**
  - /quant/**
  - ledger:demo
aliases:
  - travel
  - vacation-budget
context: inline
hooks:
  on_load: hooks/log_load.py
---

# Travel budget & affordability

…entrypoint protocol in markdown…
```

## Frontmatter fields

| Field                | Required | Type           | Default    | Notes                                                                                             |
|----------------------|----------|----------------|------------|---------------------------------------------------------------------------------------------------|
| `name`               | ✅       | string         | —          | Canonical skill id; must match the directory name.                                                |
| `description`        | ✅       | string         | —          | One-line summary shown in the LLM-visible catalog.                                                |
| `when_to_use`        | ✅       | string         | —          | Trigger conditions; appended to `description` in the catalog line.                                |
| `display_name`       |          | string         | `name`     | Human-friendly title (UI / logs only).                                                            |
| `version`            |          | string         | `"1"`      | Author-controlled semver-ish tag; surfaced as `(vN)` in the catalog line for debugging.            |
| `priority`           |          | int            | `50`       | Higher → listed first. Stable tiebreak by id.                                                     |
| `enabled_by_default` |          | bool           | `true`     | Per-actor preferences override this.                                                              |
| `allowed_tools`      |          | list[string]   | `[]`       | Tools this skill is allowed to call. When the runtime supports hard whitelisting, calls outside this set are blocked while the skill is active. |
| `paths`              |          | list[string]   | `[]`       | Conditional activation. Glob match against the current frontend route (e.g. `/budgets/**`) and `ledger:<id>` / `actor_role:<role>` keys. Empty → always visible. |
| `aliases`            |          | list[string]   | `[]`       | Extra ids the LLM may pass to the `Skill` tool. Resolved to the canonical id at lookup time. Must not collide with another skill's `name` or `aliases`. |
| `context`            |          | enum           | `"inline"` | **Reserved.** `"inline"` runs the skill in the parent context. `"fork"` is parsed but **not yet enforced** — it currently degrades to inline with a warning. |
| `agent`              |          | string \| null | `null`     | **Reserved.** Optional sub-agent id to delegate the skill body to. Currently parsed only; loader logs a warning and runs inline. |
| `hooks`              |          | mapping        | `{}`       | **Reserved.** `{event: relative_script_path}` — paths are stored on the manifest for a future hook engine; **scripts are not executed yet**. |

## Companion files

Runtime skill directories may include companion markdown, examples, references,
or scripts next to `SKILL.md`. The Skill tool follows Claude Code's disk-skill
contract by prefixing loaded prompt content with:

```text
Base directory for this skill: <absolute skill directory>
```

`SKILL.md` should remain the concise entrypoint and explicitly tell the model
which companion files to read when deeper guidance is needed. Companion files
are not automatically inlined into `protocol_markdown`; this keeps the primary
skill prompt small and supports progressive disclosure.

## Validation rules

- Missing `SKILL.md`, missing `---` fences, malformed YAML, or any missing
  required field → the skill is **skipped** with a warning. The backend never
  fails to start because of one bad skill.
- A leftover `manifest.json` in a skill directory is ignored but logs a
  `skill_legacy_manifest_present` warning so you remember to delete it.
- `paths` patterns:
  - `/foo/**` etc. — `fnmatch` against the request's `current_route`.
  - `ledger:<id>` — exact match against the active ledger id.
  - `actor_role:<role>` — exact match against the actor's role.
  - Empty list → always visible (default).
- `version` should be a non-empty string. Numeric values are coerced; empty /
  unsupported types fall back to `"1"` with a warning.

## Reserved fields & roadmap

The next runtime PR is expected to:

1. Wire `paths` into `format_skill_catalog_markdown` so disabled-by-route
   skills disappear from the catalog the LLM sees.
2. Wire `aliases` into `SkillRegistry.get` so the LLM can call
   `Skill(skill="travel")` and the loader resolves it to `travel-budget`.
3. Honor `context: "fork"`, `agent`, and `hooks` via a real
   `SkillHookEngine` + `tool_scheduler` `pre_tool_call` interceptor.

Until then, those fields are **parsed** (and visible on `SkillManifest`) but
not yet enforced.
