---
name: dream-profile
display_name: Dream profile consolidation
version: "9"
priority: 90
enabled_by_default: false
description: Maintain the authenticated user's Dream financial profile from current authoritative context without replacing the whole document.
when_to_use: Use only for the Dream consolidation automation or an explicit request to consolidate the Dream profile.
context: inline
allowed_tools:
  - dream_profile_snapshot_read
  - dream_profile_commit
---

# Dream profile consolidation

Maintain one durable, decision-useful financial portrait. The Dream profile is a
flexible Markdown document, not a fixed template and not a transcript of every new
fact. The ordinary Vestry Chat pipeline owns the final answer, citations, Working
timeline, verification, and history. Dream tools only read and mutate profile state;
never invent a second answer format or a Dream-specific citation renderer.

## Required workflow

1. Read `dream_profile_snapshot_read` before evaluating a commit. It returns
   an issued immutable generation-time snapshot containing the current revision,
   snapshot-scoped Markdown blocks, typed source availability, and the
   authoritative evidence permitted for consolidation. Later ledger or context
   changes do not rewrite or invalidate this issued evidence.
   `projection.state=partial` means some block text, evidence, or profile text was
   omitted. Continue only with visible material, treat every `omitted_block_id` as
   read-only, and never reconstruct omitted evidence. Never infer missing content or
   request a persisted-result reference.
2. Evaluate material changes using only available paths in that snapshot. Do not use
   remembered numbers, live re-queries, or unavailable sections as current facts.
3. Call `dream_profile_commit` with the exact `snapshot_id` and the complete minimal
   `operations` array. Every changed operation carries its own typed `basis`; there
   is no caller-supplied revision, hash, or positional evidence array. If no profile
   change is justified, send an empty `operations` array. The tool records an
   explicit `no_change` evaluation without creating a profile revision.
4. If a material change is justified, send only the smallest structured operation
   set. The service derives and validates the candidate document internally.
5. A successful `update` or `no_change` commit is the terminal publication for a
   Dream Automation. The runtime publishes its deterministic status and stages its
   memory; never call `automation_finalize` afterward. A `blocked` result is
   non-terminal. If its result code is
   `stale_profile_revision` or `concurrent_revision`, read one new snapshot and
   re-evaluate; never replay old edits against a new Profile revision. Do not retry
   `snapshot_not_found` or any invalid change blindly.
6. In direct Chat, report the result through the ordinary answer surface. Cite the
   same source facts through Vestry's normal citation chain; do not cite the profile
   mutation itself as proof of a financial claim.

## Structured commit contract

Never submit an entire replacement profile. Use only these operations:

- `set_title`: supply `title`.
- `replace_block`: supply `block_id` and the replacement `markdown` for that block.
- `insert_block_after`: supply `after_block_id` and new `markdown`; use null only to
  insert at the document start.
- `remove_block`: supply `block_id`.

Every operation also supplies exactly one `basis`:

- `snapshot_evidence`: supply one or more exact scalar `refs` from the issued
  snapshot, such as `financial_position.liquid_assets`.
- `profile_maintenance`: supply one `reason` from `deduplicate`, `remove_stale`,
  `narrow_claim`, or `restructure`. Use this only when the visible profile document
  itself is sufficient to justify the edit; it cannot establish a new financial
  fact.

Each existing block may be mutated at most once in a change set. Do not insert after a
block removed by the same change set. Keep operations minimal: unchanged blocks must
remain untouched. The runtime derives revision and integrity identities from the
issued snapshot, validates typed operation bases, document limits, no-change
semantics, snapshot integrity, idempotency, and atomic revision creation.

## Evidence and judgment

Distinguish four reasoning categories without forcing them into headings:

- Direct user facts and explicit stances may be durable, but preserve their scope and
  do not promote old statements over newer authoritative records.
- Ledger events support observations. A single event is not a stable trait or habit.
- Current snapshots describe balances, cash flow, budgets, installments, and goals at
  the stated as-of date and window. They become stale when the same scope changes.
- Inferences explain meaning or likely behaviour. Keep them weaker than their evidence
  and preserve plausible alternatives when the evidence is mixed.

Before committing, test every changed claim for authority, recency, scope, units,
contradiction, inference strength, privacy necessity, and future decision value.
Prefer deleting or narrowing stale content over accumulating dated facts. Do not infer
personality types, pathology, trauma, addiction, moral weakness, or motives from
financial records. Do not copy account identifiers, raw transaction descriptions,
intimate details, or raw conversations into the profile merely to make a claim look
well supported.

An evidence-grounded update uses the `dream_ref` supplied beside compact snapshot
evidence. A ref starts with one available context section such as
`financial_position`, `budget_plan`, `installments`, or `goals`, followed by the exact
returned scalar leaf. Never reference a whole section or container. The runtime
supplies user identity; never request, accept, or invent a user ID.
