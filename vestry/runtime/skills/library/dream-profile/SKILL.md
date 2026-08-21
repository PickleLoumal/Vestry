---
name: dream-profile
display_name: Dream profile consolidation
version: "8"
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

1. Resolve `dream_profile_snapshot_read` with `tool_search` using an exact-name
   lookup, invoke the returned `tool_ref` through `use_tool`, and do this exactly
   once for the current attempt. It returns
   an issued immutable generation-time snapshot containing the current revision,
   snapshot-scoped Markdown blocks, hashes, typed source availability, and the
   authoritative evidence permitted for consolidation. Later ledger or context
   changes do not rewrite or invalidate this issued evidence.
   `projection.state=partial` means some block text, evidence, or profile text was
   omitted. Continue only with visible material, treat every `omitted_block_id` as
   read-only, and never reconstruct omitted evidence. Never infer missing content or
   request a persisted-result reference.
2. Evaluate material changes using only available paths in that snapshot. Do not use
   remembered numbers, live re-queries, or unavailable sections as current facts.
3. Resolve `dream_profile_commit` with an exact-name `tool_search`, then invoke it
   once through `use_tool` with the exact `snapshot_id`,
   `base_revision_id`, and every context path materially evaluated in
   `evidence_refs`. For an update, bind each ref to its zero-based operation index
   using `<operation_index>:<section>.<leaf-path>`; every operation needs at least
   one binding. If no profile change is justified, send an empty `operations`
   array; the tool records an explicit `no_change` evaluation without creating a
   profile revision.
4. If a material change is justified, send only the smallest structured operation
   set. The service derives and validates the candidate document internally.
5. Treat `blocked` as a completed safe outcome. If the result code is
   `stale_profile_revision` or `concurrent_revision`, read one new snapshot and
   re-evaluate; never replay old edits against a new Profile revision. Do not retry
   `snapshot_not_found`, `snapshot_profile_mismatch`, or any other blocked or invalid
   change blindly.
6. Report the result through the ordinary Chat answer surface. Cite the same source
   facts through Vestry's normal citation chain; do not cite the profile mutation
   itself as proof of a financial claim.

## Structured commit contract

Never submit an entire replacement profile. Use only these operations:

- `set_title`: supply `title` and the snapshot's `expected_title_hash`.
- `replace_block`: supply `block_id`, `expected_content_hash`, and the replacement
  `markdown` for that block.
- `insert_block_after`: supply `after_block_id` and new `markdown`; use null only to
  insert at the document start.
- `remove_block`: supply `block_id` and `expected_content_hash`.

Each existing block may be mutated at most once in a change set. Do not insert after a
block removed by the same change set. Keep operations minimal: unchanged blocks must
remain untouched. The runtime validates block hashes, operation-bound scalar evidence
paths, document limits, profile revision, context fingerprint, no-change semantics,
snapshot integrity, idempotency, and atomic revision creation. The context fingerprint
identifies the issued evidence; it is not a live-context equality gate at commit time.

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

An update requires at least one resolvable `evidence_ref` per operation, such as
`0:financial_position.liquid_assets`. After the operation prefix, a path starts with
one available context section such as `financial_position`, `budget_plan`,
`installments`, or `goals`, followed by the exact returned scalar leaf. Use the
`dream_ref` supplied beside compact snapshot evidence; never reference a whole section
or container. The runtime supplies user identity; never request, accept, or invent a
user ID.
