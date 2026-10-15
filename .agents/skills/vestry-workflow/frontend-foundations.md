# Vestry frontend foundations

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

## Design Posture

Build Vestry as a quiet, dense, desktop financial workspace:

- Prefer white space, precise alignment, and restrained neutral surfaces over decorative cards.
- Keep controls compact without making their hit areas fragile.
- Reveal editing and secondary actions contextually instead of permanently framing every editable value.
- Use color to communicate state or category identity, not to decorate large containers.
- Preserve a strong information hierarchy: page shell -> section -> row -> direct action.
- Match a reference screenshot's geometry and interaction relationship; do not copy its theme, dark mode, or incidental color literally.
- Reuse an existing Vestry or onboarding pattern when the user names it. Do not create a visually similar second implementation. “Categories 1:1” means the real Categories selection/header/gutter implementation, not a lookalike.
- Prefer inline field fixes over routing the user into a blank secondary page. File setup, dialogs, and wizards exist for file-level or multi-step work, not as a dump for every unresolved row issue.
- Avoid drive-by spacing or shell changes outside the node the user identified.

## Surfaces and Visual Hierarchy

- Use one surface per hierarchy level. Do not nest a card inside another card merely to present a label/value pair.
- Do not use colored card backgrounds for neutral status or filter chrome. Keep the container white or transparent and reserve category color for a marker.
- Prefer a single low-opacity black ring/shadow for a compact control surface. Keep dividers as dividers; do not replace structural hairlines with elevation.
- Remove outer borders and padding that duplicate an inner section's boundary.
- Reduce padding before reducing font size. Vestry should feel compact, not miniature.
- Use pills for transient, removable filter state. Use cards only when content has its own persistent hierarchy.
- Keep nested radii concentric when nested surfaces are genuinely required.
- Do not let hover create an accidental second card around an icon.

### Canonical surface primitives

Use the named system component according to content ownership; do not copy its
class list into a page-local lookalike.

| Need | Canonical primitive | Contract |
| --- | --- | --- |
| Ordinary persistent content card | `VestryCard` | Owns Vestry's quiet white surface, radius, border/ring, and elevation. Memory and Dream surfaces render through it. |
| Financial metric / KPI | `MetricCard` | Owns the metric header, value spacing, KPI variants, and loading shell. It is not a generic preview/menu card. |
| Focused picker or composer | `VestryLightDialogContent` | Soft 30% overlay + 1px blur, no zoom/slide motion, `18px` radius, no header/footer separators. |
| Multi-field labeled create/edit form | `WorkspaceFormDialog` | Owns scrollable form body and footer; use `appearance="account"` when matching Add account. |
| Selection trigger | `VestrySelectionPill` | Owns label/meta/chevron/open wash. Use `compact` in Chat/inline composer contexts and `default` in settings/workspace chrome. |
| Search field | `VestrySearchInput` | Owns the inset search icon, rounded field, focus treatment, and accessible label. |
| Compact warning/info state | `VestryStatusPill` | Owns tone, icon spacing, radius, and text density; may stretch full width for a banner while its content stays pill geometry. |

- `VestryLightDialogContent` headers follow the Timezone dialog baseline:
  `px-5 pb-3 pt-5`, a `14px` medium title, optional `13px` description, then a
  compact body (`px-5 pb-4 pt-1`) and `size="sm"` footer buttons (`px-5 py-3`).
  Do not restore a large `18px` dialog title, `h-14`/`h-16` header, explicit
  header hairline, or separate page-local close row on a focused picker.
- Fields inside a light picker use the normal compact form geometry (`h-8`,
  `rounded-[9px]`, `px-2.5`, `text-[13px]`). Large `h-11` date/text boxes are
  reserved for intentionally prominent entry, not ordinary From/To controls.
- Compact labeled workspace controls keep a safe `20px` text line box inside
  the `32px` field. Do not use `leading-none` for labels, inputs, or selection
  values when it can clip glyph ascenders or descenders.
- Trend charts treat an all-zero visible series as empty for net worth, income,
  and expenses. Synthetic zero-filled dates preserve a real series axis; they
  must not suppress the standard recovery empty state by themselves.
- Shared `Button` is the only system button renderer. Consumers choose
  semantic variant and size; they must not duplicate default/outline styling
  with local Tailwind. A pair such as Cancel / Apply uses outline + default.
- Every dialog and modal sheet close control uses the shared `DialogClose` or
  `SheetClose` primitive. Its X keeps a compact square hit target, but the
  hover/focus background is always circular (`rounded-full`); do not ship a
  page-local rounded-square X hover surface.
- Keep `VestryCard`, `MetricCard`, and selection-menu preview bodies distinct.
  A visually quiet card request does not authorize replacing a metric card or
  putting `MetricCard` inside an account L2 preview.

### KPI and metric-card variants

- KPI tiles are `MetricCard` variants, not page-local card markup. Use
  `layout="kpi"` for the fixed summary strip and `layout="compact-kpi"` when
  content determines height.
- The KPI variant owns label geometry, `p-3`, radius, shadow, and value spacing.
  Do not add an empty child row, fixed minimum height, or bottom margin beneath
  a one-line value; that creates the recurring blank gap below KPI values.
- Goals, Accounts, Overview, Subscriptions, and Installments render their KPI
  strips through the same variant. A new KPI surface should extend
  `MetricCard`, not copy its class string.
- Accounts and Overview summary rows also share the same KPI consumer rhythm:
  `gap-3` between cards, a `28px` light `MoneyParts` headline, and a persistent
  `min-h-4` footer row. Do not shrink Accounts decimals/currency with local
  font-size overrides or omit the footer slot when comparison copy is absent.
- Monetary KPI values use `MoneyParts`, including zero values and reporting
  currency precision. Do not assemble amount + ISO text by hand on one page.
- The same rule applies outside cards: workspace-spend toolbar Income/Expense,
  account/detail balances, table amounts, comparison values, and zero states all
  render through `MoneyParts`. A compact top bar is not an exception.
- Preserve vertical breathing around the value inside a metric card. Do not use
  negative margins or squeeze amount + currency against the card header/footer
  merely to make the tile shorter; adjust the shared MetricCard layout instead.
- Header primary actions that duplicate an empty-state CTA use the same
  outline-button geometry as that CTA unless the action is intentionally the
  page's sole primary action. Keep the requested semantic tone (white outline
  or dark primary) through `Button` variants rather than ad-hoc colors.

## Typography and Copy

- Use sentence case for page titles, section titles, tabs, menu items, and buttons.
- Use one title plus one short description for settings, Skills, and Memory pages.
- Remove explanatory copy that repeats obvious control behavior or exposes implementation detail.
- When the enclosing title or context already identifies a forecast, do not
  repeat `Estimated` / `Projected` in each tooltip or value row. Remove the
  redundant separator as well (for example `2026-11 · Estimated` becomes
  `2026-11`). Keep concise date/value tooltips; retain status wording only
  where it distinguishes otherwise ambiguous data. Apply the same rule to
  redundant `Actual` labels in that surface.
- Keep compact dialogs task-focused. Do not show internal entity types,
  truncated IDs, storage/version metadata, or other implementation identifiers
  as ambient title descriptions unless users need them to disambiguate the
  action.
- A warning or status pill should carry the concise consequence by itself. Do
  not add helper copy that merely restates the pill or explains backend
  mechanics; add supporting text only when it changes the user's decision or
  tells them what to do next.
- Prefer direct labels: use `View transactions`, not `View categorized transactions`.
- Represent persisted/saved state with a check icon when text such as `(saved)` adds noise.
- Use tabular numerals for changing financial values and table counts.
- Keep currency controls to `flag + ISO code` when the surrounding context already establishes currency. Do not repeat symbols such as `HK$` beside `HKD`.
- Show full category paths where ambiguity matters, for example `App 订阅 / AI`.
- Chat reading surface body copy is `15px` (`ChatPage` root, transcript,
  `StructuredDocumentRenderer` / `Markdown` paragraphs, composer `14px`). Do not
  reintroduce `16px` body text on the chat transcript without an explicit ask.

## Interaction and Editable Affordances

- Make hover feedback follow the smallest actionable region.
  - Show a name-edit surface only when the pointer is over the name input, not anywhere on the row.
  - Show description placeholder text on row hover only when that behavior helps discovery.
  - Keep row selection/hover separate from edit affordances.
- Keep editable values visually plain at rest. On direct hover or focus, reveal a white edit surface with a subtle neutral ring/shadow.
- Avoid heavy black focus outlines. Preserve keyboard visibility with a restrained focus ring rather than removing focus feedback.
- Keep visual icons small while maintaining an adequate click target. A 28-40px hit target may contain a much smaller icon without displaying a matching container.
- Treat the visible mark, semantic state, and hit target as separate layers. A
  large click target does not authorize a large icon or highlight.
- Unless an item is already selected, hover feedback remains neutral gray. A
  selected item may retain its semantic or brand-colored state while hovered.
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

## Global action buttons

- The canonical ui/Button default variant owns the recovered Review masked
  inner highlight, shadow, label transition and spring hover/press behavior.
  Apply it globally using primary slate blue tokens; preserve native submit,
  disabled, focus/ref and asChild link semantics and existing sizes. Secondary,
  ghost and destructive variants retain their meanings. PaymentActionButton
  supplies sizing/tone only, with no parallel implementation of visual effects.

## Shared-Component Rules

- Extract a shared component when two product surfaces must stay visually identical, not merely similar.
- Persistent content cards use `VestryCard`; metrics use `MetricCard`; focused
  pickers/composers use `VestryLightDialogContent`; labeled multi-field forms
  use `WorkspaceFormDialog`. Do not choose among them by screenshot radius
  alone—the content hierarchy decides ownership.
- Standard actions render through `Button`. Once a visual action is identified
  as a system button, remove local height/radius/padding/color replicas from
  every touched consumer (settings footers, CSV upload, Budgeting, dialog
  Cancel/Apply pairs) and express intent through `variant` + `size`.
- Selection triggers shared across AI Models, Automations, Categories, and
  other compact dropdowns use `VestrySelectionPill`; Chat/inline composer
  consumers request its `compact` size rather than forking a smaller capsule.
  The component's chevron follows the global sharp-arrow exception.
- Page/workspace search uses `VestrySearchInput`; transient warnings and compact
  errors use `VestryStatusPill`. Full-width status banners and centered card
  warnings are layout variants of the same pill, not separate error components.
- When the user says to reuse a named surface, locate the real implementation
  before editing. Extract its structural primitives and state language; do not
  reproduce the screenshot with another library and approximately matching
  radii.
- A shared selection menu should own its content surface, section label,
  separator, option-row geometry (text-only or leading `icon`), selected check
  column, hover, focus, and elevation. Consumers own only trigger context,
  option data (including icon nodes), and selection callbacks.
- Searchable selects extend VestrySelection with the shared transparent search
  header; do not preserve a parallel generic `Combobox` abstraction. A menu
  only renders labels/separators when its information architecture genuinely
  has named groups—searchability alone does not imply group titles.
- `VestrySelectionMenuOption` accepts optional `icon` (leading) and `value`
  (trailing meta). Account menu rows go through **`AccountVestrySelectionOption`**
  (transaction Account picker) — do not rebuild a custom Option +
  `AccountNetworkMark` layout in either consumer.
- Committed account identity pills render through **`VestryAccountPill`**. The
  component owns the network mark, name, masked last four, visible shell, and
  compact size variants; Chat mentions use its `inline` size instead of local
  height/font/hover overrides. `AccountCardPill` is a compatibility export for
  existing consumers, not a second implementation.
- Account identity avatars render through **`AccountNetworkMark`** with a shared
  circular diameter and no consumer-specific brand compensation. Physical-card
  artwork separately uses **`CardNetworkLogo`**; it is not a pill variant.
- `VestrySelectionMenuContent` must set `p-0` then its own `px` / `pt` / `pb`.
  Consumers that omit a section label (Model · Effort, transaction Type /
  Account / Date) tighten with matching `pt-1 pb-1`. Do not paper
  over Popover `p-4` with a lone `pt-*`.
- Chat `@` uses the grouped command-menu owner in
  [Chat mention menu](frontend-selection.md#chat--mention-menu). Account preview
  flyouts retain their shared VestrySelection shell.
- Category assignment is `CategoryPicker` on VestrySelection (search +
  separator + NavRow cascade). Transaction Type / Account / Tag / Date menus
  are also VestrySelection — not `Command`. See
  [Category picker and caret-anchored selection](frontend-selection.md#category-picker-and-caret-anchored-selection)
  for hover-intent, the overflow hover-wash hard ban, and icon rules.
- Connected Model · Effort belongs in `ChatModelEffortPicker`. ChatInput,
  Automations, and AI Models are consumers with different `providers` catalogs
  and optional trigger slots — not forked menus.
- Preserve the original source surface while extracting. The first consumer and
  the new consumer must render through the same shared component after the
  change; leaving the original on copied local markup defeats the extraction.
- Reuse `CategoryTreeBranch` primitives between onboarding, category management,
  and CSV import category previews. Parent/leaf separation must use the curved
  connector language, not a flat path string alone.
- Directional arrows across the product import from
  `frontend/src/components/common/sharpArrowIcons.ts`. Do not use rounded
  Hugeicons arrow icons for chevrons, transfer connectors, mapping arrows, or
  breadcrumb/select affordances.
- Reuse shared currency flag/picker primitives across Profile, onboarding,
  financial settings, and CSV review. The `CurrencyPicker` `pill` + `dashed`
  variants own empty-state `Add currency` copy and the flag placeholder.
- Keep shared settings shell/header/footer behavior centralized when pages use the Archived chats language.
- Centralize transaction popover event containment so every long picker keeps
  wheel and touch scrolling inside the open surface.
- Shared calendars may serve materially different contexts. Gate transaction
  date-circle styling from balance-calendar styling through an explicit variant
  or context rather than broad descendant CSS.
- Shared Calendar range geometry belongs in the Calendar day primitive, not in
  a transaction-page descendant selector. The primitive must neutralize native
  library range fills before drawing Vestry's endpoint circles and connector.
- When content renders through a portal, apply the intended typography at the
  portaled root. Do not assume page-level font inheritance crosses the portal.
- Place state behavior in the owning layer:
  - page or tree controller owns category selection cascades;
  - row owns direct edit affordances;
  - checkbox owns checked/indeterminate rendering;
  - shell owns footer save and desktop drag regions.
- Do not solve a data/state requirement with CSS alone.

## Frontend Icon Policy

For new frontend UI icons, use Hugeicons:

```tsx
import { SomeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
```

Do not introduce new `lucide-react` icon imports. If a touched component already uses lucide icons, migrate the icons touched by the current change to Hugeicons unless the user explicitly asks to preserve a specific existing icon. Existing legacy lucide usage can remain outside the current slice, but do not expand it.

Frontend icons and brand marks render without redundant outer containers.
Specific source-restored identity primitives (for example journal semantic
marks) may own clipping and identity surfaces required by their surface contract;
reuse that primitive rather than adding a decorative wrapper in the consumer. This applies to semantic, status, navigation, picker, empty-state,
decorative, and brand icons. Do not wrap an icon in an extra `span`/`div` merely
to add a pale fill, border, radius, fixed tile, or layout convenience. When an
icon is actionable, the real `button` or `a` may own the accessible hit target
and hover/focus state, but the icon must be its direct child; do not insert a
second decorative icon container inside that control. A wrapper is acceptable
only when it owns necessary non-redundant behavior that the icon itself cannot
provide, and it must not create visible tile chrome by default.

**Sharp arrows exception:** directional arrows (chevron left/right/up/down,
left-right, reload, up-right, down-left) must use the sharp-cornered icons in
`frontend/src/components/common/sharpArrowIcons.ts` instead of the rounded
Hugeicons arrow set. Keep the same export names and `HugeiconsIcon` wrapper;
only the SVG geometry changes. Do not reintroduce rounded Hugeicons arrows for
navigation, transfer connectors, mapping canvas arrows, or select chevrons.


## Frontend Form Copy and Scrolling

In create/edit forms, do not add helper copy that merely restates a field label,
describes an implementation detail, narrates what the backend derives, or
repeats behavior already evident from the control. Keep helper or status text
only when it communicates a blocking prerequisite, validation error, destructive
consequence, materially ambiguous accounting meaning, or live loading/error
state. Prefer a quiet label-and-control row for self-explanatory switches. Do
not add generic section headings such as `Contract`, `Schedule and fee`, or
`Posting` when the adjacent field labels already provide the hierarchy; match
the Add account form and use compact spacing to group those fields.

Scrollable workspace forms and dialogs must keep wheel, trackpad, touch, and
keyboard scrolling functional while hiding the visual scrollbar by default.
Use the shared `scrollbar-hide` utility on the actual overflow container; do not
disable overflow or clip reachable form content.


## Frontend Inline Underlines

For inline numeric or fact-like values that need a subtle underline affordance, reuse the `FactSpan` underline language:

```tsx
className="inline rounded-sm underline decoration-zinc-300 underline-offset-2 transition-colors hover:decoration-zinc-700 focus-visible:decoration-zinc-900"
```

Keep the underline on the value itself, not the label text. Do not simulate this with `border-b`; it sits too low and diverges from chat/fact styling.


## Landing Product Copy

For landing pages, product marketing copy, and UI polish used as a selling surface, do not present review, approval, confirmation, user choice, read-only behavior, "ready/prepared for you", or "will not write/post without you" as product benefits. Avoid phrases such as `review`, `for your review`, `proposal`, `proposed for your review`, `confirm`, `choose`, `prepared`, `ready`, and equivalent wording when the point is "the user can decide before writing" or "the system is waiting to show the user."

Lead with Vestry's actual capability instead: history matching, professional statistics, ledger mapping, evidence-backed calculation, citation, reconciliation, subscription cadence detection, budget modeling, and traceable outputs. Functional labels may still use the domain terms required by the real workflow or component API, but marketing copy should not sell the holdback/review step.
