# Vestry Collaboration Contract

Use this module for every Vestry task. It turns the user's recurring working
habits into one collaboration loop that applies before the domain-specific
engineering, frontend, tool, Chat, or release rules.

## Contents

1. [Interpret the request at intent level](#interpret-the-request-at-intent-level)
2. [Frame a bounded outcome](#frame-a-bounded-outcome)
3. [Keep moving inside the agreed scope](#keep-moving-inside-the-agreed-scope)
4. [Make evidence and ownership visible](#make-evidence-and-ownership-visible)
5. [Consolidate iterative feedback](#consolidate-iterative-feedback)
6. [Communicate outcome first](#communicate-outcome-first)
7. [Report validation truthfully](#report-validation-truthfully)
8. [Close the loop](#close-the-loop)
9. [Review checklist](#review-checklist)

## Interpret The Request At Intent Level

The user often writes fast, compact instructions that mix Chinese with stable
English product, code, and workflow terms. Treat obvious phonetic input,
capitalization drift, or minor spelling errors as surface noise when the
surrounding project context makes the intent clear.

- Preserve exact identifiers such as `VES-123`, component names, routes, API
  fields, provider/model names, commands, and named UI controls.
- Resolve shorthand against the current screen, active task, actual diff, and
  repository vocabulary before asking a question.
- A short correction such as “keep the three dots”, “remove the placeholder”,
  or “this is the bottom component” is a contract change for the named element,
  not an invitation to reinterpret adjacent design.
- Ask only when the unresolved choice changes product behavior, data meaning,
  external mutation, destructive scope, or ownership of existing dirty work.
  Do not turn typing imperfections into a confirmation round.
- When the user says `review` / `审视`, inspect and report findings first. When
  they say `fix`, `修改`, `整合`, or equivalent, continue through safe in-scope
  implementation and proportional verification.

## Frame A Bounded Outcome

Before substantial work, establish a compact working brief:

```text
Outcome: the user-visible capability or decision that should be true
Boundary: the owning surface, runtime, contract, and task-owned files/hunks
Acceptance: the observable behavior and smallest meaningful verification
Authority: which local and external mutations the user authorized
Non-goals: adjacent work and pre-existing dirty state that must remain untouched
```

Keep this brief proportional. It may be one internal paragraph for a narrow
fix. Use it to prevent two recurring failures: starting from a convenient file
instead of the outcome, and allowing a precise request to absorb adjacent
cleanup.

Do not estimate implementation effort, issue size, or release risk from the
prompt, title, file count, or a screenshot alone. Inspect the actual owner,
current diff, execution boundary, migration/compatibility surface, and required
validation first; then state the estimate together with those assumptions.

## Keep Moving Inside The Agreed Scope

Once the outcome and authority are clear, proceed through inspection,
implementation, review, and proportional validation without repeatedly asking
the user to reconfirm ordinary in-scope steps.

- Do not pause after diagnosis when the user asked for a fix and a safe,
  bounded implementation remains.
- Do not stop after file generation when the requested result includes review,
  correction, rendering, or closeout.
- Do not broaden authority while continuing. Local implementation does not
  authorize Linear, Git, PR, browser/desktop control, build, release, or
  publication mutations.
- A new user correction supersedes the earlier interpretation only for the
  affected decision. Preserve the rest of the accepted scope and continue.
- If a material choice genuinely remains, report the evidence and exact fork;
  ask one focused question rather than reopening the whole task.

## Make Evidence And Ownership Visible

Use evidence in this order when available:

1. actual current source and its tests;
2. the runtime, data source, event path, or rendered surface the user is using;
3. focused logs, payloads, database/service output, or screenshots;
4. official provider/library documentation or primary references;
5. analogy and inference, explicitly labeled as such.

- Do not replace unavailable source or runtime evidence with a generic
  architecture story.
- State the invariant and first divergent owner before proposing a fix.
- Treat screenshots as evidence about geometry, state, and interaction, not as
  proof of the backend owner or exact CSS.
- Treat tests as evidence for their seam only. A repository unit test does not
  prove WebSocket projection, Electron behavior, or visual acceptance.
- When evidence is incomplete, preserve the uncertainty in the implementation
  and closeout instead of upgrading an inference into a fact.

## Consolidate Iterative Feedback

The user's refinement loop is cumulative but the implementation should become
simpler, not accumulate compensating patches.

1. Translate each correction into an invariant or ownership decision.
2. Re-read the current implementation and diff, including the previous
   attempt, before editing again.
3. Remove or revise the earlier task-owned assumption that the correction
   supersedes.
4. Fix the shared owner when multiple states or surfaces exhibit the same
   drift.
5. Recheck adjacent states that share the changed geometry or contract.
6. Record a durable regression only when the invariant is stable and
   mechanically testable.

Do not average repeated visual complaints into another arbitrary pixel nudge.
Do not retain both the rejected and corrected approaches behind wrappers,
fallbacks, duplicated copy, or parallel components. Preserve user-owned dirty
hunks while removing only superseded work owned by the current task.

## Communicate Outcome First

Progress, reviews, closeouts, Linear issues, PRs, and status updates should
start with the product capability, root cause, decision, or current state that
matters to the user.

- Lead with what now works, what was learned, or what remains blocked.
- Put commands, file paths, edit mechanics, commit counts, and test counts
  afterward as evidence.
- Distinguish user-visible functionality from internal contracts and from
  release/validation metadata.
- Prefer precise, natural Chinese when the user writes in Chinese. Preserve
  English identifiers and technical terms when translating them would reduce
  accuracy.
- Avoid narrating every tool call or file-writing action. Intermediate updates
  should identify the current conclusion, changed hypothesis, or next material
  boundary.
- Keep evidence strength exact: `inspected`, `implemented`, `committed`,
  `tested`, `rendered`, `released`, and `verified in the active desktop app`
  are different states.

## Report Validation Truthfully

Choose the smallest check that can falsify the changed contract, then state its
boundary precisely.

- Separate `Verified`, `Not verified`, and `Blocked` rather than allowing an
  unrun check to disappear from the summary.
- Do not claim a build, browser/desktop visual check, provider replay, push,
  PR, Linear update, release, or installed-app result unless that exact action
  completed and its result was inspected.
- A successful command does not close a UI complaint when the rendered
  relationship was not checked. Conversely, pure copy or spacing work does not
  need a ceremonial broad test suite.
- When a broad suite contains unrelated failures, report the focused result
  and the pre-existing boundary separately; do not absorb those failures into
  the current slice or conceal them.
- If a user-run restart or visual acceptance is still required, give the exact
  action and keep the task state explicit.

## Close The Loop

Substantial closeout follows this order:

```markdown
Outcome:
- User-visible capability, root cause, or decision now established.

Changed:
- The owning contracts or surfaces changed, grouped by product layer.

Verified:
- Exact checks and what each proves.

Not verified / blocked:
- Runtime, visual, provider, build, release, or external state not checked.

Preserved:
- Known unrelated dirty files/hunks or deliberately untouched scope.

Next user action:
- Only when a restart, visual acceptance, external approval, or new authority is required.
```

For external mutations, read the resulting canonical object back before
claiming success. If an earlier write was interrupted or its result is
uncertain, inspect existing remote state before retrying so the retry is
idempotent and does not create duplicate issues, comments, updates, PR text, or
release metadata.

## Review Checklist

- [ ] The request was interpreted from project context without treating minor
      input noise as ambiguity.
- [ ] Outcome, boundary, acceptance, authority, and non-goals are clear.
- [ ] Work continued through the full authorized scope without redundant
      confirmation rounds.
- [ ] Current source and the real runtime/data/render owner were inspected
      before root-cause or parity claims.
- [ ] The latest correction replaced the superseded task-owned assumption
      instead of adding another compensating patch.
- [ ] Progress and closeout lead with capability, conclusion, or current state
      rather than an activity log.
- [ ] Verification claims name the exact seam checked and preserve every
      unverified boundary.
- [ ] Unrelated dirty work remains untouched.
- [ ] External writes were separately authorized, read back, and checked for
      duplicates before retry.
