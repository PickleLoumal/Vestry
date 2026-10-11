# Vestry frontend validation

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

## Implementation Workflow

Locate the actual component/state owner and preserve the user-named identity.
For performance, theme, or logic upgrades, retain accepted typography, geometry,
gradients, shadows, hover, motion, and interactions. Migrate semantic tokens at
the shared owner; blanket color replacement or deleting decoration cannot
substitute for adaptation. Check affected light/dark/system states without
repainting intentional artwork or fixed control colors. An intended visual
redesign follows the user's scope.

Follow SKILL.md for proportional checks and browser/desktop authorization.
Check the changed relationship in relevant states; static checks cannot
establish unobserved visual acceptance.

### Screenshot-driven refinement loop

When the user supplies successive screenshots, treat them as evidence about an
invariant rather than as requests for accumulating pixel overrides.

1. Name the relationship that is wrong: shared left edge, vertical breathing
   room, endpoint geometry, connector continuity, hit target, or state ownership.
2. Identify every surface affected. If expense, income, and transfer all drift,
   inspect the shared shell. If two calendars show the same artifact, inspect
   the shared Calendar primitive.
3. Separate layers before changing numbers:
   - container boundary versus internal section;
   - visible pill versus transparent hit target;
   - endpoint circle versus connecting band;
   - data state versus visual projection.
4. Fix the owning layer once. Do not add page-specific negative margins to
   compensate for a library background or a misaligned shared inset.
5. Recheck the immediately adjacent states after every geometry change. Making
   a connector taller must not change its horizontal endpoint; shrinking a pill
   must not shrink its hit area; expanding transfer must not compress Description.
6. Add behavior coverage when repeated feedback exposes a reproducible
   interaction/state defect; do not generate tests that merely restate classes
   or markup.
7. Stop tuning once the relationship is correct. Avoid drive-by polish on
   neighboring nodes that the screenshot did not identify.

For repeated left/right padding, alignment, or optical-balance feedback, do not
pick the midpoint between the previous values and assume convergence. Inspect
the rendered content box or supplied screenshot at its actual scale, compare
both sides against the same visible anchor, and change the owning spacing token
or shared primitive. If browser/desktop control was not authorized and no
current screenshot proves the result, report the geometry as implemented but
not visually accepted.

When the user explicitly preserves an identity—an ellipsis icon, named shared
component, source pattern, label, or interaction—keep that identity while
adjusting the requested relationship. Do not substitute a semantically similar
element and then tune around the substitution.

### Reference-image interpretation

- Copy structure, proportion, rhythm, and interaction from a reference; map
  color and typography back to Vestry tokens unless the user explicitly asks
  for the source theme.
- Cropped images often hide the owning container. Read the component tree and
  current shared primitives before deciding whether a visible boundary belongs
  to the row, card, dialog, or page.
- A reference with one apparent card does not authorize two nested cards. Count
  actual hierarchy levels, not every light region in the image.
- When the user corrects the proposed ownership—such as saying a calendar bug
  is in the bottom component—move the fix to that layer and remove compensating
  local assumptions. Do not defend a narrower patch with more exceptions.

## Validation Checklist

Select only acceptance cases affected by the change; the surface modules own
exact geometry and behavior.

- Check the intended shell, shared primitive, alignment, and content hierarchy.
- Exercise changed hover, focus, keyboard, selection, scrolling, and reduced
  motion states. Visible geometry and accessible hit targets remain distinct.
- Check loading, error, true empty, filtered empty, and saved/restored states
  when the changed logic can reach them.
- Verify money, date, category, and account identity at their canonical owner;
  a rendered label is not evidence of correct financial meaning.
- Confirm create/edit and live/history consumers agree when sharing the change.
- Check source-faithful motion or screenshot geometry in the actual target
  runtime when authorized and required by acceptance.
- Preserve user-named elements and unrelated dirty hunks.
- State what was actually observed and any material remaining acceptance gap.
