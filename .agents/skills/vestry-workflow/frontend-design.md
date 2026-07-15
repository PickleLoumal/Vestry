# Vestry Frontend Design

Use this module as the product-specific design baseline for Vestry frontend work. Apply it after reading the real component, shared primitives, page data flow, and any supplied screenshots. Do not infer component ownership from a cropped screenshot alone.

The user's latest explicit instruction always wins. When a rule below conflicts with a newer request, implement the newer request and update this module if the decision is intended to persist.

## Contents

1. [Design posture](#design-posture)
2. [Page architecture](#page-architecture)
3. [Surfaces and visual hierarchy](#surfaces-and-visual-hierarchy)
4. [Typography and copy](#typography-and-copy)
5. [Interaction and editable affordances](#interaction-and-editable-affordances)
6. [Selection language](#selection-language)
7. [Category table geometry](#category-table-geometry)
8. [Toolbars, filters, and compact controls](#toolbars-filters-and-compact-controls)
9. [Focused transaction composer](#focused-transaction-composer)
10. [Compact pills and suggestion candidates](#compact-pills-and-suggestion-candidates)
11. [Vestry intelligence motion](#vestry-intelligence-motion)
12. [Settings and profile decisions](#settings-and-profile-decisions)
13. [Shared-component rules](#shared-component-rules)
14. [Implementation workflow](#implementation-workflow)
15. [Validation checklist](#validation-checklist)

## Design Posture

Build Vestry as a quiet, dense, desktop financial workspace:

- Prefer white space, precise alignment, and restrained neutral surfaces over decorative cards.
- Keep controls compact without making their hit areas fragile.
- Reveal editing and secondary actions contextually instead of permanently framing every editable value.
- Use color to communicate state or category identity, not to decorate large containers.
- Preserve a strong information hierarchy: page shell -> section -> row -> direct action.
- Match a reference screenshot's geometry and interaction relationship; do not copy its theme, dark mode, or incidental color literally.
- Reuse an existing Vestry or onboarding pattern when the user names it. Do not create a visually similar second implementation.
- Avoid drive-by spacing or shell changes outside the node the user identified.

## Page Architecture

### Settings pages

- Use `#FFF` for the settings page and content background.
- Reuse the same shell, header position, content inset, and width language as Archived chats.
- Give each page a visible title and one short user-facing description. Keep implementation detail out of the description.
- Remove breadcrumb-like labels such as `Account ->` when the navigation shell already supplies context.
- Remove redundant outer cards. A page shell is not another card around the page's actual content.
- Keep settings content focused rather than full-bleed unless the content is inherently tabular.
- Make the desktop settings header region draggable through the existing desktop/window pattern; keep interactive controls non-draggable.
- Apply `select-none` to settings chrome and labels while preserving text selection in inputs, textareas, code, and intentional content.
- Consolidate save behavior in one page footer. Do not reveal inline Save buttons only after a field changes.
- Match footer Save button height to the page's input height.

### Data-management pages

- Allow tables and dense management views to use the available width.
- Align the page title, description, filter controls, table header, and first meaningful data column to a shared horizontal grid.
- Keep selection controls and row actions in dedicated outer gutters when they are not data columns.
- Let the hover surface include those gutters so the row remains one continuous target.

## Surfaces and Visual Hierarchy

- Use one surface per hierarchy level. Do not nest a card inside another card merely to present a label/value pair.
- Do not use colored card backgrounds for neutral status or filter chrome. Keep the container white or transparent and reserve category color for a marker.
- Prefer a single low-opacity black ring/shadow for a compact control surface. Keep dividers as dividers; do not replace structural hairlines with elevation.
- Remove outer borders and padding that duplicate an inner section's boundary.
- Reduce padding before reducing font size. Vestry should feel compact, not miniature.
- Use pills for transient, removable filter state. Use cards only when content has its own persistent hierarchy.
- Keep nested radii concentric when nested surfaces are genuinely required.
- Do not let hover create an accidental second card around an icon.

## Typography and Copy

- Use sentence case for page titles, section titles, tabs, menu items, and buttons.
- Use one title plus one short description for settings, Skills, and Memory pages.
- Remove explanatory copy that repeats obvious control behavior or exposes implementation detail.
- Prefer direct labels: use `View transactions`, not `View categorized transactions`.
- Represent persisted/saved state with a check icon when text such as `(saved)` adds noise.
- Use tabular numerals for changing financial values and table counts.
- Keep currency controls to `flag + ISO code` when the surrounding context already establishes currency. Do not repeat symbols such as `HK$` beside `HKD`.
- Show full category paths where ambiguity matters, for example `App 订阅 / AI`.

## Interaction and Editable Affordances

- Make hover feedback follow the smallest actionable region.
  - Show a name-edit surface only when the pointer is over the name input, not anywhere on the row.
  - Show description placeholder text on row hover only when that behavior helps discovery.
  - Keep row selection/hover separate from edit affordances.
- Keep editable values visually plain at rest. On direct hover or focus, reveal a white edit surface with a subtle neutral ring/shadow.
- Avoid heavy black focus outlines. Preserve keyboard visibility with a restrained focus ring rather than removing focus feedback.
- Keep visual icons small while maintaining an adequate click target. A 28-40px hit target may contain a much smaller icon without displaying a matching container.
- Do not add an outer hover background around tree expand arrows, category markers, or ellipsis actions unless the user explicitly requests one.
- Change the ellipsis icon color on hover/open; keep its surrounding background transparent.
- Keep category markers free of row-selection state. Show marker editing feedback only on direct marker hover/focus.
- Use exact-property CSS transitions. Never use `transition-all`.
- Use interruptible hover/focus transitions. Use `scale(0.96)` for press feedback when tactile feedback is useful.
- Avoid hover dead zones across a row. Moving from content into a checkbox/action gutter must not drop the row hover state.
- For avatar editing, blur/dim the avatar on hover and place the edit icon in the center. Do not leave a permanently detached edit badge around the avatar.

### Current category name edit geometry

Use these values until the design is intentionally revised:

| Property | Value |
| --- | --- |
| Width | `128px` |
| Height | `24px` |
| Line height | `20px` |
| Radius | `6px` |
| Trigger | Direct input hover or focus |

Apply the same geometry to parent and child rows. Do not derive the width from character count.

## Selection Language

Treat selection as a state system, not as isolated checkbox styling.

### Current category selection tokens

| State | Token |
| --- | --- |
| Checked checkbox background and border | `#504B04` |
| Checked row background | `#504B04` at 6% opacity |
| Checked row hover | `#504B04` at 9% opacity |
| Unchecked row hover | `#504B04` at 5% opacity |
| Indeterminate checkbox | neutral `zinc-400` with a white minus |
| Checkbox visual size | `14px`, `4px` radius |
| Check/minus icon size | approximately `11px`, restrained stroke |

- Merge adjacent selected rows into one continuous rounded selection block. Round only the first selected row's top and the last selected row's bottom.
- Derive adjacency from rendered row order so sorting, filtering, and expansion do not create broken selection blocks.
- Keep each row's checkbox state independent from its category marker state.
- Use a three-state checkbox for parents and Select all:
  - none selected -> unchecked;
  - some selected -> neutral minus / `aria-checked="mixed"`;
  - all selected -> `#504B04` check.
- Selecting a parent selects all descendants in the complete category tree, even when children are filtered or collapsed.
- Clearing a fully selected parent clears the whole subtree without disturbing unrelated selections.
- Use category IDs and paths for selection and mutation. Do not key hierarchical behavior by display name.
- Replace a top bulk-action banner with a compact floating bottom action pill when selection actions would otherwise shift the table.

## Category Table Geometry

Reuse the same tree implementation shared with the finalized onboarding category form. Do not draw a second set of straight or square tree lines.

- Use a rounded tree rail with compact elbows.
- Center the vertical rail precisely under the parent group marker.
- Start the rail below the marker; do not let it touch the icon.
- End the rail at the final child connector. Never leave a tail below the last child.
- Keep child branches short and use a visually open, rounded elbow rather than a tight right angle.
- Align child markers with the start of the parent label text, not with the parent marker.
- Keep expand/collapse arrows outside the Name data column. Use a sharp, compact icon without a hover container.
- Keep checkboxes outside the Name data column while including them inside the row hover surface.
- Keep the row ellipsis in the outer action gutter rather than treating it as Created-column data.
- Remove drag-handle icons when reordering is not explicitly being exposed.
- Keep the Name header aligned with names, not with the outer selection checkbox.
- Remove unnecessary top/bottom header rules when the table already has sufficient spacing hierarchy.
- Show `Add label description...` only on row hover/focus; do not fill every empty description cell with persistent placeholder text.
- Keep row height uniform. Editing a row must not make it appear taller than adjacent rows.
- Preserve a full-width table and slightly restrained page side gutters; do not force the table into the narrow settings content width.

### Row actions

- Use grouped menu sections with dividers for rename/change group, view, and destructive actions.
- Use `View transactions` for the category transaction action.
- Keep the ellipsis trigger background transparent on hover, open, and `aria-expanded`; change only icon tone.
- Keep menu actions at least 36-40px high and use Hugeicons.

## Toolbars, Filters, and Compact Controls

### Category toolbar

Use the accepted compact geometry:

| Control | Geometry |
| --- | --- |
| Search | `320px` wide; allow small-screen shrink |
| Category type select | `112px` wide |
| Select arrow | custom Hugeicons arrow, `10px` from the right, optically centered |
| Create actions | align to the far right |

- Do not let the search field consume the full toolbar row.
- Hide the native select arrow and reserve sufficient right padding for the custom arrow.
- Keep the search and select adjacent; let the create actions use `margin-left: auto`.

### Transaction category filter

- Render active category filtering as one neutral, full-width `40px` pill.
- Show only the category marker, full category path, and clear action.
- Do not show visible helper text such as `Filtered category`.
- Do not nest an inner white card inside a colored outer card.
- Keep the container white/neutral. Let the category marker carry semantic color.
- Preserve a 40px clear-button target and remove only the `category` URL parameter.

### Setting rows and currency controls

- Use left-side title/short description and a compact right-side control.
- Show reporting currency as `flag + ISO code`; omit duplicated currency symbols.
- Reduce card padding so the row reads as a setting, not a marketing panel.

## Focused Transaction Composer

Use the accepted July 2026 manual-transaction flow as the baseline for compact,
multi-attribute creation surfaces. It borrows Linear's new-issue relationship
model—one focused composer, primary text first, attributes near the action—but
uses Vestry's financial hierarchy and brand language rather than copying
Linear's theme.

### Entry point and ownership

- Open manual transaction creation from the Transactions page header. Do not
  restore a persistent `QuickAddForm`, sidebar form, or inline panel that
  permanently consumes ledger page space.
- Keep create and edit dialogs mutually exclusive. Opening one mode must not
  leave the other mounted behind it.
- Scope create-dialog visual changes to the create path. Do not restyle the
  existing edit dialog merely because both use `DialogContent`.
- Use a soft create overlay (`zinc-950` near 30% with approximately `1px`
  backdrop blur). The overlay should establish focus without turning the page
  into a dark theatrical backdrop.
- Treat the top `Transactions -> New transaction` row as compact context, not
  as a second page header. Keep the close action at the top right.

### Information hierarchy

Order the composer as:

1. Compact breadcrumb/context header.
2. Prominent currency and amount surface.
3. Plain description input.
4. Conditional transfer settlement fields when required.
5. `Quick suggestions` intelligence row.
6. Formal transaction attribute pills.
7. Minimal submit footer.

- Amount and description are the primary act of entry. Attributes must remain
  available but visually subordinate.
- Keep the amount currency pill as its own established control. A request to
  tune breadcrumb or metadata pills does not authorize changing the HKD amount
  pill, its logo, or its internal geometry.
- Use the same sans typography language as ChatPage. Keep the form at normal
  weight; do not introduce a special display typeface or bold description.
- Use a normal `15px` description input. It should read like ordinary authored
  text, not an oversized issue title or a marketing headline.
- Focus the amount input when the dialog opens. Type and picker flows must
  remain keyboard-operable.

### Accepted create-dialog geometry

| Property | Current baseline |
| --- | --- |
| Desktop width | up to `760px` |
| Overall height | `min(540px, calc(100vh - 2rem))` |
| Header height | `56px` |
| Amount surface height | `72px` |
| Footer minimum height | `64px` |
| Content bottom padding | `12px`; `16px` at `sm` |

- Reduce large empty vertical regions by adjusting the dialog height and
  content spacing before shrinking meaningful controls.
- Keep the body scrollable with `min-h-0` so cross-currency fields, software
  keyboards, and short viewports do not clip the footer.
- Keep the formal pills close to the footer. Do not reintroduce a large blank
  band after the metadata row.

### Footer and submission behavior

- Keep one primary `Add transaction` action in the footer.
- Do not add a footer `Cancel` button; the top-right close control is enough.
- Do not add a footer separator when spacing already separates content from the
  action.
- Do not show persistent helper copy such as `Amount, description, and account
  are required.` The interface should remain quiet until there is an actionable
  validation or loading failure.
- On invalid submit, retain the draft and report the first actionable error.
  A displayed suggestion is not a selected value and must not satisfy required
  account validation.
- During an in-flight create mutation, block duplicate submits, Escape close,
  overlay dismissal, and the top close action. Re-enable dismissal only after
  the mutation settles.
- Distinguish account-loading failure from a valid empty-account state. A
  failure gets a compact retry action; an empty ledger explains that an account
  must be added.
- Preserve an explicitly selected currency when an account is selected later.
  Account defaults may initialize untouched currency, but must not overwrite a
  user's deliberate currency choice.

## Compact Pills and Suggestion Candidates

Treat a pill's visible shell, internal content, hit region, and state meaning as
four independent layers. Do not shrink everything together.

### Formal attribute pills

| Property | Current baseline |
| --- | --- |
| Visible height | `26px` |
| Effective hit height | approximately `40px` |
| Hit-area expansion | transparent pseudo-element, `7px` above and below |
| Horizontal padding | `10px` |
| Internal gap | `6px` |
| Default icon | `14px`, approximately `1.7` stroke |
| Text | `12px`, normal until selected |
| Border language | no hard border; low-alpha layered ring/shadow |

- Lower visible height by changing shell geometry only. Keep icon, network
  logo, text, account name, and masked last four at their established sizes.
- Preserve the larger transparent hit region when the visible shell becomes
  thinner. Compact appearance must not create a fragile target.
- Do not add dropdown chevrons to every pill. The pill shape, hover/open state,
  and popover behavior already communicate interactivity.
- Use a subtle low-alpha black ring/shadow instead of a thick zinc outline.
  Increase the ring slightly on hover/open; do not turn the control into a
  bordered capsule.
- Keep hover and open feedback on the shell, with `scale(0.96)` press feedback
  and a restrained keyboard focus ring.
- When an account is selected, render the canonical `AccountCardPill` language:
  network logo, account name, and masked last four. Do not fall back to a plain
  account-name string when card identity is available.
- Apply the same lightweight shell language to the top `Transactions`
  breadcrumb pill when requested. This does not imply changing the amount
  currency pill.

### Quick-suggestion candidates

- Keep formal Account, Category, and Ledger tag pills bound only to committed
  draft state. Never place an unaccepted model result directly into those
  positions.
- Render model results as separate, thin dashed candidate pills immediately to
  the right of `Quick suggestions`, following Linear's quick-suggestion
  relationship.
- Use a `26px` dashed shell with the same internal content sizes as formal
  pills. The dashed outline is an explicit candidate exception to the normal
  no-hard-border rule.
- Account candidates use the real network logo, account name, and masked last
  four. Category candidates use the unambiguous leaf path. Tag candidates show
  the canonical ledger tag.
- Clicking a candidate explicitly accepts only that field. After acceptance,
  remove that candidate and update the corresponding formal pill.
- Keep the ordinary picker available for alternatives. A user must be able to
  ignore every candidate and choose another canonical value.
- Suppress a field's candidate after the user has touched that field, including
  when they deliberately choose an empty/no-category/no-tag value.
- Never clear or replace a touched value when a later request returns, fails,
  or becomes ineligible.
- Type and Today are ordinary current draft values, not AI candidates. Do not
  visually imply the model selected them.

### Suggestion request states

- Begin matching only after amount is positive and trimmed description contains
  at least two characters. Debounce the eligible input by approximately
  `400ms`.
- Base matching motion on the real request state (`isFetching` after the
  debounced input is ready), not on typing, focus, or an arbitrary timer.
- Keep stale user choices stable while the next eligible request is in flight.
- Constrain suggested accounts, leaf categories, and tags to canonical ledger
  values before rendering them. UI polish does not make invented model values
  safe to write.

## Vestry Intelligence Motion

Use Vestry brand motion to communicate active intelligence without adding a
generic spinner.

### Idle state

- Label the row `Quick suggestions`; do not use `Details` or `Vestry
  Intelligence` for this transaction-composer surface.
- Use the muted Vestry mark in a `14px` visual box beside the label.
- The source SVG has a `348 x 417` viewBox while the mark occupies only about
  65% of that canvas. Compensate optically in this small variant by scaling the
  image near `1.42` and shifting it approximately `3%` left; do not enlarge the
  row or add padding to solve intrinsic SVG whitespace.
- Keep `Quick suggestions` at `13px`, normal weight, and a restrained zinc
  tone.

### Active matching state

- Do not rotate the Vestry logo. Generic `animate-spin` is not the accepted
  intelligence language.
- Reuse the ChatPage Vestry thinking animation: five mark fragments begin
  slightly offset and translucent, then converge into the complete mark over
  an approximately `1800ms` loop.
- Preserve ChatPage's stagger, easing, subtle presence pulse, and reduced-motion
  fallback. If the animation must appear on another surface, extract or reuse a
  shared brand component rather than approximating it independently.
- Because the animated SVG retains intrinsic canvas whitespace, a `20px`
  animated SVG inside the `14px` visual slot produces optical parity with the
  cropped static mark without changing row geometry.
- Shimmer `Quick suggestions` only while the matching request is actually in
  flight. Reuse the ChatPage `Shimmer` component and keep text width stable
  between idle and active states.
- Stop both fragment motion and shimmer immediately when matching settles,
  becomes ineligible, or errors. Candidate pills may then appear beside the
  stable label.
- Respect `prefers-reduced-motion`: show the assembled muted mark and stable
  text rather than substituting another continuous animation.

## Settings and Profile Decisions

Treat these as the accepted baseline from the July 2026 settings pass:

- Place Personal details first on Profile.
- Remove the redundant outer Profile card; keep only the avatar and the name/username field group.
- Show avatar editing through hover blur plus centered edit icon.
- Remove the black focus frame from Profile name fields; retain a restrained accessible focus state.
- Move AI provider keys to their own settings page.
- Remove per-key helper descriptions, `Configured`, and `Remove` copy from the default key list.
- Represent a persisted key with a check icon rather than `(saved)` text.
- Consolidate provider-key saving into the page footer, matching Profile.
- Use the same title, short description, and shell for Skills and Memory.
- Keep internal Dream-profile consolidation skills out of the user-facing Skills list.
- Keep settings backgrounds white and avoid unnecessary colored shells.

## Shared-Component Rules

- Extract a shared component when two product surfaces must stay visually identical, not merely similar.
- Reuse `CategoryTreeBranch` primitives between onboarding and category management.
- Reuse shared currency flag/picker primitives across Profile, onboarding, and financial settings.
- Keep shared settings shell/header/footer behavior centralized when pages use the Archived chats language.
- Place state behavior in the owning layer:
  - page or tree controller owns category selection cascades;
  - row owns direct edit affordances;
  - checkbox owns checked/indeterminate rendering;
  - shell owns footer save and desktop drag regions.
- Do not solve a data/state requirement with CSS alone.

## Implementation Workflow

1. Read the actual page, row, shared primitive, and state owner before proposing classes.
2. Inspect the screenshot for relationships: alignment, containment, hit region, and state. Do not infer exact CSS from pixels alone.
3. Identify the owning layer: shell, toolbar, table grid, tree primitive, row, direct control, or state controller.
4. State the invariant before editing, for example: “checkboxes sit outside the Name column, but remain inside the continuous row hover surface.”
5. Reuse the named source pattern or extract a shared component before tuning offsets.
6. Implement the smallest coherent change. Avoid unrelated spacing changes in dirty files.
7. Model non-binary interaction states explicitly. Use checked/indeterminate/unchecked rather than styling partial selection as checked.
8. Add or update a targeted test when changing state, URL behavior, shared geometry, accessibility, or a repeatedly regressed visual invariant.
9. Run the smallest relevant Biome/Vitest checks plus `git diff --check`.
10. Do not run browser or desktop automation without explicit authorization. If not authorized, state that visual verification was not performed.

## Validation Checklist

Before closing a Vestry frontend design task, check the relevant items:

- [ ] The page uses the correct settings shell or full-width data shell.
- [ ] Title, description, toolbar, header, and data columns share intended alignment.
- [ ] No redundant outer card or card-inside-card hierarchy was introduced.
- [ ] Neutral containers stay white/transparent; color communicates real state or category identity.
- [ ] Hover surfaces correspond to the actual actionable region.
- [ ] Moving across gutters does not create hover dead zones.
- [ ] Focus remains keyboard-visible without a heavy black frame.
- [ ] Small visible icons retain adequate hit areas.
- [ ] Expand arrows, category markers, and ellipsis actions do not gain unwanted outer hover containers.
- [ ] Adjacent selected rows merge without seams or repeated radii.
- [ ] Partial parent selection renders a neutral minus and `aria-checked="mixed"`.
- [ ] Parent selection uses the complete ID-based subtree.
- [ ] Tree rails are centered, compact, rounded, and end exactly at the last child.
- [ ] Editable row controls do not change row height.
- [ ] Search/select widths and custom arrow offsets match the accepted toolbar geometry.
- [ ] Active filters name the real category and can be cleared without losing unrelated URL state.
- [ ] Manual transaction creation opens as a focused modal and does not restore a persistent page-level quick-add form.
- [ ] The amount currency pill remains isolated from breadcrumb and metadata-pill tuning.
- [ ] Compact metadata pills use a `26px` visible shell while preserving internal content size and an approximately `40px` hit region.
- [ ] Selected accounts use the network-logo, account-name, and masked-last-four pill language.
- [ ] Formal transaction pills reflect only committed draft state; unaccepted suggestions appear as separate dashed candidates beside `Quick suggestions`.
- [ ] Clicking a suggestion accepts only the intended field, while touched fields are never overwritten by later matching results.
- [ ] Matching uses the Vestry fragment animation and text shimmer only during the real request; no generic rotating logo was introduced.
- [ ] The transaction footer has no redundant Cancel action, separator, or persistent required-fields helper copy.
- [ ] Copy is short, sentence-cased, and user-facing.
- [ ] New or touched icons use Hugeicons.
- [ ] Targeted tests cover state and behavior; presentational-only changes receive proportionate validation.
