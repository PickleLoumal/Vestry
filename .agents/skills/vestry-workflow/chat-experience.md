# Vestry Chat Experience

Use this module with `frontend-design.md` for answer rendering, Working
timelines, tool activity, citations, Evidence L1/L2, and verification motion.

## Contents

1. [One answer surface](#one-answer-surface)
2. [Citation rendering](#citation-rendering)
3. [Working timeline](#working-timeline)
4. [Tool row layout](#tool-row-layout)
5. [Evidence L1](#evidence-l1)
6. [Evidence L2](#evidence-l2)
7. [Verification motion](#verification-motion)
8. [Screenshot refinement](#screenshot-refinement)
9. [Validation checklist](#validation-checklist)

## One Answer Surface

The in-progress draft and finalized answer are two states of one message.

- Render live preview inside the answer block, not in a separate transcript
  branch with unrelated styling.
- Use the same Markdown, table, heading, list, typography, spacing, citation,
  and `MoneyParts` primitives for preview and final output.
- Finalization reconciles/replaces the preview under one stable message ID.
- Do not show preview and final copies at the same time.
- Preserve scroll anchoring and selection where possible during replacement.
- Do not delay all answer text solely to make the final version easier to
  verify. Use claim-local confidence/repair from `citation-provenance.md`.
- When a `[value:alias]` becomes complete, replace it in place with its
  canonical evidence value. Do not expose a partial/internal alias.
- Apply retract + replacement in one state batch so the value does not flash
  empty. Normalize duplicate currency prefixes/suffixes in both preview and
  final output.
- Cache already completed Markdown blocks and reparse only the unfinished tail
  during streaming; do not reparse/remount the entire long answer per delta.

Perceived streaming improvements must not create a “rough draft dialect” whose
tables, fonts, headings, or citation spacing differ from the final answer.

`answerRevealOrigin` is how the next mount reveals. Live ingest of an
unsettled identity typewriters, including a canonical-first batch that
already carries the terminal frame — the row keeps the reveal cursor from
the Working placeholder so settlement cannot snap the first paint to the
full answer. Replay, persisted history, and `mark_stream_complete` write
`immediate`, so opening a session or remounting a finished turn paints in
place. Do not derive a second origin in the row from `streamComplete`.

## Citation Rendering

- Numeric evidence bindings render in paragraphs, headings, table cells, list
  items, and other structured Markdown.
- Underline the value itself with the shared FactSpan language; never underline
  the label or simulate it with `border-b`.
- A heading does not lose its underline merely because its font size/weight
  differs from body text.
- Keep accepted compact Chat answer heading sizes aligned across preview and
  final: H1 18px, H2 15px, H3 13px, H4 12px, unless a newer design decision
  changes them.
- Evidence-count updates and verified-value replacement may occur live without
  remounting the entire answer.
- Verification summary may expose useful aggregate counts (evidence references,
  citation groups, claims, or formulas) without leaking internal aliases.
- Hover/focus cards use the same normalized evidence record in live and restored
  transcripts.
- Do not render an uncited exact amount as trustworthy merely because the
  surrounding paragraph has one narrative citation.
- Never expose run-local model evidence references. Resolve them into canonical
  values and citation groups; do not render a second value chip when authored
  prose already carries the same bound value.
- A reference-authored draft never enters legacy visible-quantity recovery.
  Detached value-only markers are withheld unless a typed table cell supplies
  the claim anchor.

## Working Timeline

Show real work early, including pre-model stages described in
`chat-runtime.md`. Keep labels concise and user-facing.

- One stage/tool owns one row with a stable key.
- Lifecycle updates mutate that row instead of mounting duplicates.
- Only active work shimmers.
- Completed, failed, interrupted, or superseded rows stop animating.
- The newest row receives the active state; array index drift must not animate
  the preceding row.
- Permission continuation and history hydration preserve the row identity.
- “Preparing request” or equivalent must not mount twice or remain above the
  current active tool indefinitely.
- Merge a temporary Preparing row into the backend-assigned formal row while
  retaining one React key.
- `reasoning_window_started` may create the active Thinking row before its first
  text delta; an empty reasoning window must still terminalize cleanly.
- A late `tool_call` cannot regress an already completed `tool_result` to
  running.
- In a parallel tool group, animate the active group heading rather than every
  child simultaneously.
- In a serial tool group, keep the group expanded for its complete active
  lifecycle. Preserve an explicit user override and auto-collapse only after
  the group reaches a terminal state.
- Timeline throttling may batch high-frequency upserts and collapse consecutive
  Thinking items, but must preserve causal order, stable row identity, and all
  terminal transitions.

Working is an activity history, not decorative loading copy. Do not synthesize
stages the runtime did not perform.

## Tool Row Layout

- Keep icon, title, status, and optional metadata on a stable shared grid.
- Status changes must not shift the tool title or attach a result to the wrong
  row.
- Use semantic icons for the actual capability/state; do not reuse one generic
  icon for unrelated properties.
- Vertically center icons with their text. Avoid `items-start` plus compensating
  padding for a one-line row.
- Failure stays on the owning row and does not turn every later row into a
  loading state.
- Long tool sequences remain compact and readable; event batching must not
  alter their causal order.
- Keep tool permission and proposal-group approval as visibly distinct gates.
  Granting execution permission is not approval to write financial data; Chat
  text is not a substitute for the proposal decision surface.

## Evidence L1

Evidence L1 is the compact identity/value row. Apply the latest July 21 rules:

- Render amounts through shared `MoneyParts` (`296.43 HKD` class of output),
  not a currency picker or flag pill.
- Transaction identity shows its useful name and muted date. Omit the redundant
  `Expense` pill from L1.
- Category labels omit `Expense:`/`Income:` prefixes when context already
  establishes the category type.
- Budget-category evidence shows the category name (for example `Software`)
  plus muted period context (for example `Last 6 complete months`).
- The circular evidence count has a subtle approximately 2px gap before the
  following content.
- Remove native HTML `title` tooltips that create an unrelated gray hover box;
  keep VestrySelection's normal neutral row hover.
- Do not add a More-options ellipsis/popover when it contains no meaningful
  action. Preserve real copy, feedback, regenerate, verification, and sources
  actions owned elsewhere.

## Evidence L2

Evidence L2 is a label-less VestrySelection-style detail flyout.

- Do not repeat the L1 title inside L2.
- Do not render a `Properties` subtitle.
- Use symmetric label-less shell padding `pt-1 pb-1`; do not reserve title air.
- Use compact local pills: approximately 20px high, 11px text, 8px horizontal
  padding, 4px internal gap, and 12px account-brand mark. These dimensions are
  local to Evidence L2, not a global shared-pill rewrite.
- Category is an ordinary property row using the category/`#` semantic icon and
  category pill; it is not a separate card/region.
- Transaction L2 may retain an `Expense`/`Income` property when it adds detail,
  even though L1 omits the redundant pill.
- Humanize enum/method tokens and split stable `calculation_method` metadata
  into meaningful rows rather than exposing a semicolon-delimited string.

Examples:

```text
period=last_6_complete_months
  -> Period · Last 6 complete months

category_type=variable_observed
  -> Category behavior · Variable spending

active_months=6
  -> Months with spending · 6

zero_months=0
  -> Months with no spending · 0
```

When period context is already shown as muted L1 metadata for a budget
category, do not repeat the same period property in L2.

### Evidence types

Route supported evidence types through one shared L2 entry point and resolver
family. Adding a component without opening the type at the entry gate is an
unreachable implementation, not completion.

- Preserve existing transaction behavior while adding aggregate, calculation,
  user, web, or other evidence resolvers.
- Ordinary web text must not be misclassified as a user quote.
- Confidence shown in L2 comes from the current claim assessment/verification
  result when available, not a stale raw-source default.
- Accessibility labels use the same humanized names and prefix rules as visual
  labels.

## Verification Motion

Citation-verification motion has a product behavior contract. A performance
task does not authorize changing it.

- Preserve path, displacement, scale, opacity, color, glow, repetition count,
  duration, and easing unless the user explicitly requests a visual change.
- Profile state churn, React remounts, motion keys, stage-label churn, layout,
  and paint before changing the animation engine.
- Memoization/render isolation is acceptable only when it preserves behavior.
- Respect reduced motion.
- The attempted CSS replacement from July 21 was explicitly rolled back; the
  current implementation is the baseline to inspect, not an invitation to
  restore that patch.

## Screenshot Refinement

For Chat screenshots, identify which layer owns the defect before editing:

```text
event lifecycle
  -> projector/reducer
  -> message/row identity
  -> structured renderer
  -> evidence resolver
  -> shared primitive
  -> local geometry
```

- Repeated loading rows are usually identity/lifecycle defects, not spacing.
- Missing citation underlines may originate in parser/structured-renderer
  coverage, not CSS.
- Missing L2 content may originate in evidence normalization or type routing,
  not the flyout component.
- A crop does not identify the owning node. Read the component tree and inspect
  the actual diff before changing padding.
- A collapsed user-message fade terminates in the user-message bubble's own
  background variable. Do not hard-code a separate neutral color that drifts
  when the bubble tone changes.

## Validation Checklist

- [ ] Preview and final render through the same structured renderer.
- [ ] Final replaces preview under one message identity.
- [ ] Headings and tables support numeric citation bindings.
- [ ] Working stages correspond to real runtime events.
- [ ] Tool/stage rows have stable identity and terminal lifecycle.
- [ ] Serial groups respect active lifecycle and explicit user expansion state.
- [ ] Batched/collapsed timeline updates preserve causal and terminal events.
- [ ] No duplicate preparation row or stale shimmer remains.
- [ ] Tool permission and proposal approval remain distinct surfaces.
- [ ] L1 uses `MoneyParts`, compact identity, and no redundant controls.
- [ ] Evidence count spacing is present.
- [ ] L2 has no title/Properties subtitle and uses `pt-1 pb-1`.
- [ ] L2 method/meta labels are human-readable.
- [ ] Category uses the ordinary property-row treatment.
- [ ] Native title tooltip and empty More-options menu are absent.
- [ ] Evidence type routing makes every implemented resolver reachable.
- [ ] Live/history hovercards use the same evidence record.
- [ ] Animation performance work preserves the current visual behavior.
