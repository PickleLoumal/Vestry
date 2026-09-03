# Vestry Frontend Design

Use this module as the product-specific design baseline for Vestry frontend work. Apply it after reading the real component, shared primitives, page data flow, and any supplied screenshots. Do not infer component ownership from a cropped screenshot alone.

For Chat answer/draft rendering, Working timelines, tool activity, citations,
Evidence L1/L2, hovercards, or verification motion, also read
[chat-experience.md](chat-experience.md). Its later July 21-22, 2026 decisions
override older incidental Chat styling in this file.

The user's latest explicit instruction always wins. When a rule below conflicts with a newer request, implement the newer request and update this module if the decision is intended to persist.

## Contents

1. [Design posture](#design-posture)
2. [Page architecture](#page-architecture)
3. [Surfaces and visual hierarchy](#surfaces-and-visual-hierarchy)
4. [Typography and copy](#typography-and-copy)
5. [Interaction and editable affordances](#interaction-and-editable-affordances)
6. [Selection language](#selection-language)
7. [Connected model · effort selection](#connected-model--effort-selection)
8. [Category picker and caret-anchored selection](#category-picker-and-caret-anchored-selection)
9. [Category table geometry](#category-table-geometry)
10. [Toolbars, filters, and compact controls](#toolbars-filters-and-compact-controls)
11. [Focused transaction composer](#focused-transaction-composer)
12. [Transaction picker system](#transaction-picker-system)
13. [Transaction date selection](#transaction-date-selection)
14. [Transaction journal rows and filtering](#transaction-journal-rows-and-filtering)
15. [Compact pills and suggestion candidates](#compact-pills-and-suggestion-candidates)
16. [Prefill and add-value pills](#prefill-and-add-value-pills)
17. [CSV import review workspace](#csv-import-review-workspace)
18. [Account detail and financial tables](#account-detail-and-financial-tables)
19. [Empty states and icon dual-tone](#empty-states-and-icon-dual-tone)
20. [Beta feedback and diagnostics settings](#beta-feedback-and-diagnostics-settings)
21. [Vestry intelligence motion](#vestry-intelligence-motion)
22. [Settings and profile decisions](#settings-and-profile-decisions)
23. [AI usage activity page](#ai-usage-activity-page)
24. [Shared-component rules](#shared-component-rules)
25. [Implementation workflow](#implementation-workflow)
26. [Validation checklist](#validation-checklist)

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

## Page Architecture

### Login page

- Linear-style centered auth on `#FBFBFC`. No split brand panel, no login-background image, no gradient overlays. Methods step footer: `Don't have an account? Sign up or learn more` (`13px`, muted body + `font-medium` zinc-900 links → `/`).
- **Mark:** `VestryLogo` `shape="rounded"` — `vestry-logo-rounded.svg`: facet inset + round stroke; duo tone with cool light `#D4D4D8` facets and mid `#71717A` on the middle `right-fold` slab (do not apply CSS `muted` filter — it flattens the duo). Logo + step stack share one viewport `absolute` top anchor (`mt-3` under the mark) so every step’s heading (`Welcome to Vestry`, `What's your email?`, password) lands on the same Y; taller steps grow downward only.
- **Headings:** `20px` / `font-medium`. Pill + fields `h-10` / pill text `14px` / `font-medium`. Back link `13px` / `font-normal`, same `gap-3` as field→pill.
- **Pills / inputs:** Quiet ring `0_0_0_1px rgba(0,0,0,0.04)`. Pills add a tight lift `0_1px_2px rgba(0,0,0,0.04)` (no wide spread); fields stay ring-only. Press `scale(0.96)`. Password Continue is solid zinc-950.
- Steps: **methods** (`Welcome to Vestry` + `Continue with email` only) → **email** → **password**. Step motion matches Linear login (WAAPI-probed on linear.app/login): `AnimatePresence mode="wait"`, **no blur / no y**. Exit `opacity 1→0` + `scale(1→0.98)`; enter `opacity 0→1` + `scale(0.98→1)`; both `200ms ease-in-out`. `useReducedMotion` drops scale and shortens to ~120ms. Do not add Google/SAML/passkey until product asks.
- The root fatal-error screen reuses this same `#FBFBFC`, sans typography,
  rounded duo-tone mark, `20px` medium heading, and compact pill-button
  language. Do not add a serif error title, decorative radial backdrop, or a
  separate uppercase `VESTRY` label beneath the logo.

### Settings pages

- Use `#FFF` for the settings page and content background.
- Reuse the same shell, header position, content inset, and width language as Archived chats.
- Give each page a visible title and one short user-facing description. Keep implementation detail out of the description.
- Settings page **header subtitles are full width** within the content column. Do not clamp them with `max-w-xl` / `max-w-2xl` / similar — a short subtitle that wraps early looks unfinished next to wide setting groups.
- Prefer one sentence of product-facing copy. Drop second sentences that restate privacy architecture, storage policy, or “what is never stored here” unless the user asks for that reassurance on that page.
- Remove breadcrumb-like labels such as `Account ->` when the navigation shell already supplies context.
- Remove redundant outer cards. A page shell is not another card around the page's actual content.
- Grouped form sections shared by Settings, Goal Settings, and Automation create/detail use the neutral `GROUPED_FORM_SURFACE_CLASS`: `18px` radius, `black/[0.06]` border, white background, and no card shadow. Do not recreate this frame with page-local `rounded-[16px]`, `border-zinc-200`, or Settings-named primitives.
- Keep settings content focused rather than full-bleed unless the content is inherently tabular.
- Make the desktop settings header region draggable through the existing desktop/window pattern; keep interactive controls non-draggable.
- Apply `select-none` to settings chrome and labels while preserving text selection in inputs, textareas, code, and intentional content.
- Consolidate save behavior in one page footer. Do not reveal inline Save buttons only after a field changes.
- Match footer Save button height to the page's input height.
- Settings footer actions use the shared `Button` variants and sizes. Primary
  save/apply actions are `default`; secondary actions are `outline`; both use
  `size="sm"` unless the surrounding form deliberately uses the standard
  `h-8` control height. Do not recreate the button with page-local radius,
  padding, font, or color classes.
- Keep settings footers compact (`py-3` class of height). When a panel footer
  is only an action row beneath an already bounded surface (for example CSV
  upload), spacing owns the separation: remove a redundant separator and do
  not leave a tall blank action band.
- Compact settings rows use `h-8`, `rounded-[9px]`, `text-[13px]` controls and
  restrained `px-4 py-3` row insets. Let text inputs and selectors size to
  their content within a safe min/max width; do not force every right-side
  control to one full-width column. Reporting currency remains an intrinsic,
  compact `flag + ISO` trigger rather than expanding to match name fields.

### Data-management pages

- Allow tables and dense management views to use the available width.
- Align the page title, description, filter controls, table header, and first meaningful data column to a shared horizontal grid.
- Keep selection controls and row actions in dedicated outer gutters when they are not data columns.
- Let the hover surface include those gutters so the row remains one continuous target.

### Documentation site

- The desktop documentation sidebar is user-resizable from its right edge.
  Keep `248px` as the default, clamp the width to `216–360px`, and preserve the
  chosen width in local storage.
- Resize the Fumadocs shell through its shared sidebar-width CSS variable so
  the sidebar and content grid move together. Do not set an isolated width on
  `#nd-sidebar`.
- The resize separator has a quiet 12px hit region with no permanent dividing
  line. Reveal the 1px neutral guide only on hover, keyboard focus, or drag.
- Support pointer drag, Left/Right arrows, Home/End, and double-click reset.
  Keep the control hidden on mobile, where the existing drawer/header behavior
  remains unchanged.
- Keep the Hugeicons search glyph in the sidebar header's right slot. The real
  40px button owns hover, focus, and the accessible label; the icon has no
  additional border, fill, radius, or decorative outer container.
- The Fumadocs search popup uses the Vestry light-dialog shell: `18px` outer
  radius, no outer border, white background, and the shared soft dialog shadow.
  Keep the search header, results, and footer inside that single surface.
- Search results reuse the documentation sidebar's navigation language:
  `13px` normal text, `10px` row radius, neutral zinc hover/active wash, and no
  section dividers or hierarchy rails. Keep breadcrumbs as quiet `11px`
  context, emphasize matched text with weight instead of an underline, and
  render ESC as a borderless quiet button.

### Shared workspace shell

- The app-shell financial summary uses its intrinsic content width and stays
  aligned to the right edge of the toolbar row. Keep `max-w-full` so it can
  still contract on narrow desktop widths; do not stretch it with `flex-1` or
  restore a large fixed minimum spacer.
- The desktop app sidebar follows the recovered Codex shell contract from the
  original packaged bundle, not the simplified component-library harness.
  Docked and floating modes render one complete content slot (account header,
  primary navigation, Chats, and Help), share the persisted `275px` preferred
  width and resize primitive, and never add a modal scrim to hover peek.
- Collapsed-sidebar peek uses the Codex interaction model: a `12px` left-edge
  threshold, `100ms` titlebar-trigger hover intent, pointer-X containment while
  the cursor remains within the preferred panel width, popup hold-open, and a
  post-collapse guard. Shell widths at or below `720px` auto-collapse and
  restore only while automatic mode remains authoritative. Motion uses the
  shared spring and becomes immediate under reduced motion.
- The desktop toolbar's left side is the workspace tab strip. Ordinary sidebar,
  breadcrumb, search, and in-page navigation replace the active tab's route and
  identity; they never append a tab. The `+` control is the sole tab-creation
  action and opens a distinct New chat tab with its own canonical `session` URL.
  Each tab has a stable id; switching tabs keys the route subtree by that id while
  chat transcripts remain resident in the existing session-keyed store. Closing
  an inactive tab leaves the active route untouched; closing the active tab
  selects its right neighbor, otherwise its left; closing the last tab replaces
  it with a fresh New chat. Tabs use the route's canonical sidebar icon and
  expose arrow/Home/End navigation plus Delete. Keep the page-owned `45px`
  workspace header below the tab strip; a tab label does not replace page
  breadcrumbs or actions.
- The Electron titlebar is draggable by default across every unoccupied pixel.
  Only the exact interactive bounds of the sidebar toggle, Back/Forward,
  rendered tabs and their close controls, `+`, and toolbar descendants with
  hover, click, focus, or selection behavior are non-draggable. Display-only
  financial-toolbar values, separators, surfaces, and empty space remain
  draggable. Never mark a whole tab strip or toolbar container as
  `electron-no-drag`; an absent control contributes no hidden no-drag region.
- Ledger workspace headers use one `45px` desktop chrome. Reuse the shared
  workspace-header implementation and its `electron-drag-region`; do not tune
  page headers independently.
- Do not draw a separator under the workspace header. Header/content hierarchy
  comes from height and spacing, not a permanent hairline.
- Keep the title cluster on the compact shared left inset (`pl-3`). Header
  actions remain non-draggable and use the ordinary Vestry button variants.
- Header title icons reuse the same route icon as the corresponding sidebar
  item. A page must not substitute an unrelated glyph or omit the icon when its
  sidebar entry has one (including Budgeting and CSV imports).
- Header create/settle actions use the same compact system outline-button
  geometry as the matching in-body empty-state action unless the action is
  intentionally primary. Do not maintain separate header-only dimensions for
  New subscription, Settle installment, or New savings goal.
- The New savings goal dialog uses the compact Add account form as its visual
  baseline: the same quiet header/body/footer geometry, `h-8` controls,
  `rounded-[9px]` field radius, and Vestry selection menus. Keep those tokens
  shared; do not restore large funding-mode cards, native selects, or oversized
  money fields on the goal form. Currency and amount are separate compact
  fields: reuse the shared `CurrencyPicker` beside an ordinary amount input
  instead of compressing the combined money-field treatment into this dialog.
  Field labels and controls use the Add account `flex flex-col gap-2` rhythm.
  Account fields use the standard mention/transaction account rows through
  `AccountVestrySelectionOption`; do not restore a separate Command picker or
  balance-bearing account rows in this form. Hovering an account row opens the
  same right-hand L2 `AccountPreviewCard` used by Chat mentions; opening a menu
  must not auto-preview its initially focused first row. Keep click selection on
  L1.
- Full-width ledger pages use the semantic `vestry-page-container` hook and the
  same `p-4`, `gap-8`, `min-h-full`, and input-selection contract. Accounts,
  Goals, Subscriptions, Installments, and Overview must not add an extra inner
  page wrapper that changes the visible width or padding.
- A page-specific grid/flex layout may extend the shared container class, but
  it must not fork the outer width and inset contract.
- Workspace preparation/loading uses the centered, pale rounded Vestry mark
  from Login on the quiet app background. Keep accessible status text in
  `aria-label`; do not render visible `Preparing your workspace…` copy or a
  generic spinner.

### Overview page

- One page-level `PeriodSelector` (same presets as Transactions) owns Income /
  Expenses KPIs, the spending panel, and the net-worth trend chart. Do not add a
  second 1M/3M/6M/1Y chart-range control on Overview.
- Fetch one canonical `/quant/overview-period` response for the inclusive
  selected range. Every date-aware KPI, period total, comparison, and chart
  series on Overview consumes that response; do not combine independently
  scoped transaction, deepscan, or browser-reconstructed values.
- Recent activity is a bounded, read-only summary in `VestryCard` that reuses
  `TransactionActivityTable` and reporting-currency amounts. Its transaction
  query uses the same resolved `startDate` / `endDate` as the page-level
  `PeriodSelector`; do not leave it on an unscoped latest-N query. Keep Search
  and Filter on the full Transactions workspace. Render Recent transactions as
  an independent sibling card below Current cycle spending; do not embed its
  ledger rows inside the spending card. Overview omits Quick actions; Current
  cycle spending leads the right rail.
- The trend card offers a Net worth / Expenses / Income metric toggle in the card
  header (`headerEnd`). Metric switching changes the plotted series only — the
  date range still comes from the page `PeriodSelector`. Expense view inverts the
  above/below-baseline colors (above-baseline spend is rose) and drops the
  safety-floor baseline. Flow series come from the canonical period buckets;
  stock series come from actual position points in the same response.
- The trend card subtitle must use
  `formatPeriodRangeLabel(startDate, endDate)` — never the first/last data point.
- Net worth and liquid cash are never rebuilt from income minus expense in the
  browser. Income/Expenses heroes are exact period sums, not start→end deltas.
- Current-date resilience/deepscan metrics may supplement the page, but their
  `as_of` and availability stay explicit and they never replace selected-period
  values.
- Place that period chrome full-width above the main + aside columns so KPI cards
  and Monthly pace share one top edge. Budget pace stays anchored to today.
- When no budget is set (`pace.status === 'no_budget'` or missing plan), keep the
  Monthly pace card geometry as a muted placeholder and offer **Set budget in chat**
  → `/chat?new=1&prefill=` with `SET_MONTHLY_BUDGET_CHAT_PREFILL`. Do not collapse
  to a one-line empty message.
- Wealth trend header (`WealthTrendHeader`): when stats are missing or period
  change is ~0, show compact zinc skeletons for the hero amount and/or delta —
  never `—` plus “No change in this range”. Real non-zero deltas keep emerald /
  rose trend color.
- Trend chart empty (“No trend data” / “No points in this range”) uses
  `Chart03Icon` dual-tone (axes dark, polyline light gray) — not the filter-bar
  empty illustration. See [Empty states and icon dual-tone](#empty-states-and-icon-dual-tone).
- Expenses and Income treat an all-zero visible series as a true trend empty
  state. Date-range zero-fill may preserve axis continuity internally, but it
  must not render a synthetic zero chart, percentile baseline, or stats table.
- Upcoming payments sidebar calendar: do **not** draw a `border-t` under the
  MetricCard title / above the month header. Spacing alone separates the label
  from the calendar.
- Upcoming payments keeps the shared `MetricCard` shell and header at full
  opacity while loading. Render its loading body with the calendar and
  payment-row placeholder geometry, and mute only that body; never replace it
  with a single block skeleton or fade the card boundary, elevation, or title.
- Upcoming payment rows expose recurrence as the scheduling cue (repeat icon +
  cadence such as `Monthly`). Omit the exact due date and funding-account pill
  from the Overview summary; those details remain available in the preview.

### Global search

- The shell command palette uses one authenticated, actor-scoped
  `/search/global` request across Ledger and RAG-owned entities.
- PostgreSQL ranking is authoritative. Disable command-palette client filtering
  and do not fan out one request per domain or re-rank grouped server results.
- Keep global search state and keyboard ownership separate from sidebar peek or
  hover-preview state.
- The shell trigger uses the accepted quiet light shadow; do not turn it into a
  heavy bordered input or remove its command-palette affordance.

### Budgeting workspace

- The app-toolbar monthly-budget hover stays a compact summary: `Budget used`
  and `Savings rate` use restrained `20px` values, and the only visible
  values directly beneath those two metrics are their signed percentage
  changes. Omit explanatory sentences, saved-amount narration, the redundant
  Budget position summary, and its repeated linear strip; keep Actual /
  Expected / Projected and daily-budget detail rows. Those two primary
  percentages render through the Overview KPI
  `vestry-type-money` role at weight `400` and tracking `-0.02em`; only their
  size is locally reduced to `20px`.
- Place a compact segmented utilization ring directly to the left of the
  `Budget used` percentage. It has no decorative wrapper and shares the linear
  `KpiTickStrip` actual / expected / projected / deficit colors and progress
  ratios. Use a compact `24px`, sparse 16-segment rhythm with slightly longer,
  heavier radial ticks rather than a dense gear-like ring; align the signed
  change beneath the percentage, not beneath the ring.
- Keep the toolbar budget hover as one continuous surface with no internal
  separators. Removing a hairline also removes the margin and padding band that
  existed only to frame it; use the normal row/section gap instead of leaving
  separator-shaped blank space.
- The trigger and card share one explicit hover/focus disclosure owner. Keep
  the card open through a short delayed close while the pointer crosses the
  visual gap, and cancel that close when the card is entered. Do not emulate
  this interaction with transparent pseudo-element hit bridges.
- Load historical utilization through one `/budgets/plan/history` request for
  the selected month range. Do not issue one plan request per bar.
- A month without a saved plan may display real spending under an explicit
  assumed-total identity. Never present the assumption as a persisted plan or
  offer it as an editable category definition without an explicit create flow.
- Average/reference lines use completed months only; current-month pace and
  projection stay separately labeled.
- Match Overview section/surface language. Pace KPIs and projected markers are
  explanatory financial signals, not decorative cards.
- History bars are keyboard-selectable and expose accessible tooltips. Month
  menus must scroll, and hidden-currency labels must remain readable.

### Goals workspace

- The Goals index follows the source-traced Codex Sites library page, not a
  Linear issue list or a portfolio dashboard. It contains title, subtitle,
  search, and one source-shaped Goal library list; do not expose aggregate
  charts, factors, health details, funding details, or a selected-Goal panel on
  the index.
- Goal creation uses the independent `/goals/new` route and follows the
  Automation creation page shell, cancel behavior, submission feedback, and
  post-create navigation. Its fields and validation come from the same Goal
  Settings form used on Goal detail; do not restore a modal or maintain a
  second create-only form. Optional funding setup belongs in that page and
  uses the canonical create -> preview binding -> bind command sequence before
  navigating to Goal detail; a partial binding failure retries against the
  already-created Goal instead of creating a duplicate.
- Keep the index content at `760px` maximum width. The list owns the recovered
  three-column grid (`minmax(0,1fr)`, `minmax(120px,160px)`, `auto`); its header
  and rows span the parent grid and inherit those tracks with `subgrid`. Never
  attach `subgrid` rows to a non-grid parent or patch the resulting squeeze with
  child offsets. Rows show Goal title, updated date, and the icon-only Goal risk
  indicator. Do not repeat lifecycle status or render a metric thumbnail in the
  library row; lifecycle remains available through the index filters.
- Each Goal opens its own `/goals/:goalId` workspace. The detail shell follows
  the recovered Site detail layout: `max-w-3xl`, title/metadata and preview,
  then the compact Settings / Analytics toolbar above a bordered separator.
- Settings uses the recovered grouped form hierarchy: General, Goal definition,
  Danger zone, and an end-aligned Save action. Preserve the real Goal mutation
  and lifecycle contracts behind those controls.
- Goal funding uses the shared ordinary transfer composer, including a freely
  editable amount, but preview and submission remain Goal-owned commands. A
  funding occurrence is identified by canonical Goal ID, occurrence key, and
  transaction ID; never reconstruct Goal history from an account's generic
  transfer list.
- Deposit history renders only Goal contribution occurrences. Existing-account
  bindings may opt into counting the physical account balance toward progress
  (on by default); virtual bindings never do. Do not add attributed funding on
  top of an included account balance.
- Rebinding offers exactly three outcomes: move Goal-attributed funds to the new
  account, return them to their original source accounts, or cancel. Never move
  unrelated account balance, and never leave old attributed funds behind while
  silently routing future contributions elsewhere.
- Analytics is the only Goal surface that plots metric history. It uses the
  shared page-level `PeriodSelector`, a `h-72` time-series card, and a compact
  metric/current/baseline table. The chart consumes `/goals/{id}/metric-series`:
  current enabled factor definitions are evaluated across the complete selected
  ledger period, independently of when the Goal or revision was created. Do not
  substitute revision-relative health history, browser interpolation, or the
  former indexed all-Goal chart. Render the selected factor's healthy boundary
  as the chart baseline and label the corresponding table column `Baseline`.
- Round every displayed Goal number to two decimal places. Monetary values must
  render through the shared `MoneyParts` component, including chart tooltips and
  list values; do not hand-build currency typography.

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

## Selection Language

Treat selection as a state system, not as isolated checkbox styling.

### Current category selection tokens

| State | Token |
| --- | --- |
| Checked checkbox background and border | `#504B04` |
| Checked row background | `#504B04` at 6% opacity |
| Checked row hover | `#504B04` at 9% opacity |
| Unchecked row hover | neutral `zinc-100` near 80% opacity |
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

### Neutral hover versus committed selection

Hover communicates “this row is actionable”; color communicates “this value is
selected or semantically classified.” Do not merge those meanings.

| State | Surface | Marker / accent |
| --- | --- | --- |
| Unselected at rest | transparent / white | neutral |
| Unselected hover | neutral `zinc-100/80` | remain neutral |
| Selected at rest | `#504B04` at approximately 6% | selected semantic color may appear |
| Selected hover | `#504B04` at approximately 9% | preserve selected semantic color |

- Apply this split to category rows, picker rows, and similar selectable lists.
- Never introduce brand or category color merely because an unselected row is
  hovered.
- Keyboard focus may use a restrained ring, but focus alone must not look like
  a committed selection.

### VestrySelectionMenu shell padding

`VestrySelectionMenuContent` sits on Radix `PopoverContent`, which defaults to
`p-4` (16px). Writing only `pt-2` / `pb-2` on the menu **does not clear** that
base padding — the paddings stack, and menus without a section label (especially
the Model · Effort cascade) look vertically empty.

Accepted shell rules:

| Layer | Padding |
| --- | --- |
| `VestrySelectionMenuContent` | Explicit `p-0`, then own `px-3 pt-2 pb-1` |
| Menus with a muted section label (`Business tag`, `Group`, …) | Keep shared `pt-2` above the label; `pb-1` under the last option — do not mirror with `pb-2` or the bottom looks emptier than the top |
| Connected Model · Effort root (`ChatModelEffortPicker`) | Override to `pt-1 pb-1` — no section label, so the shell must be tighter than labeled menus |
| Transactions Filter By root (`Tag` / `Category` NavRows) | Override to `pt-1 pb-1` — label-less root (same as Model · Effort); do not use `pt-0` or the first NavRow hugs the shell |
| CSV accounts confirm (merge keep-target, account type, card network) | Override to `pt-1 pb-1` — menus ship without a section title; leaving default `pt-2` reserves empty title air above the first option |
| Cascade flyout (`VestrySelectionMenuCascade`) | Own `px-3 pt-2.5 pb-1` when a section label is present; **label-less** flyouts (e.g. CSV column-mapping field list) override to `pt-1 pb-1` so the first option is not stranded under empty title air |
| Stacked cascade columns (`stackIndex` ≥ 1) | Sibling of prior flyout (not nested — `overflow-y-auto` clips). Visible L2→L3 gap ≈ 4px to match the padded L1→L2 look; L2/L3 share `reserveColumns` so they flip together |

- Always reset with `p-0` before applying menu-owned padding. Never rely on
  `pt-*` alone to “win” over Popover defaults.
- Labeled menus intentionally use `pt-2 pb-1` (top breathes for the label;
  bottom stays tight). Label-less roots that tighten the top must still mirror
  (`pt-1` ⇒ `pb-1`) — asymmetric reserved space after a single NavRow
  (e.g. GLM 4.7 with no Effort row) is a regression.
- NavRow hover/active radius stays `rounded-[10px]` (not `rounded-[8px]`). Match
  ChatInput’s menu geometry; do not invent a second radius for settings reuse.
- Cascade panels prefer the **right** of the root, with a clear horizontal gap
  (`ml-4` / `mr-4` class of distance). Keep viewport collision clamping on both
  open and after option re-selection (reposition must not depend on a React
  state change that bails out).

## Connected Model · Effort Selection

Chat, Automations, and AI Models settings share one connected cascade — not
separate Model and Effort dropdowns, and not a shadcn `Select`.

### Ownership of the interaction

- Canonical UI: `ChatModelEffortPicker` built on `VestrySelectionMenu`
  (`NavRow` → right-hand `Cascade` for Model / Effort).
- ChatInput is the visual source of truth for the **trigger pill** (height,
  hover wash, `rounded-full`, label + optional effort badge + sharp chevron).
  Settings / Automations may restyle the trigger for density, but must not
  fork a second cascade or a second model catalog by accident.
- Open the cascade only when the user expands a NavRow. Do **not** auto-open
  Model or Effort on first popover open.
- After the user picks a model or an effort level, **keep the popover open**.
  Close only on outside click / Escape. Selecting an option is not dismiss.
- While the menu is open, preserve the ChatInput trigger’s open/hover wash
  (`data-[state=open]:bg-zinc-100`). Do not let the pill snap back to rest
  mid-selection.
- Automations must reuse this connected picker end-to-end (detail + create
  form). Do not leave a legacy pair of independent Model / Effort selects.

### Model catalogs (product surfaces)

Two catalogs, one picker component:

| Catalog | Models | Surfaces |
| --- | --- | --- |
| `CHAT_MODEL_PROVIDERS` | GLM 5.2, GLM 5.1, **DeepSeek V4 Flash Vision**, **DeepSeek V4 Pro** | ChatInput, Automations |
| `SETTINGS_MODEL_PROVIDERS` | Chat catalog plus **GLM 4.7 Flash**, **GLM 4.7 FlashX** | AI Models settings slots |

- Chat turn model is owned by **ChatInput only**. AI Models settings must **not**
  expose a `Default chat model` / `chat_default` slot. Remove it from the
  settings catalog and ignore legacy prefs for that slot when loading.
- Do **not** delete GLM 4.7 (Flash / FlashX) or their backend routing, pricing,
  or defaults when narrowing Chat/Automations to 5.1 / 5.2. Settings and
  side-tasks (skill matching, session titles, …) keep 4.7 as first-class
  options; several slots still default to `glm-4.7-flash`.
- Pass `providers={SETTINGS_MODEL_PROVIDERS}` on AI Models; leave the default
  (`CHAT_MODEL_PROVIDERS`) on Chat and Automations.
- GLM, DeepSeek, and Voyage are BYOK in the local-first desktop app. Expose
  all three on the user API keys page and resolve their encrypted actor-scoped
  credentials at request time; never package shared provider secrets.

### Effective effort modes by model

| Model | Effort UI |
| --- | --- |
| GLM 5.2 | Off / High / Max. Normalize compatibility aliases: Minimal→Off, Low/Medium→High, XHigh→Max. |
| GLM 5.1 | Off / High only (thinking on/off; no `reasoning_effort` on the wire) |
| DeepSeek V4 Flash Vision / Pro | Low / High / Max. These are the only canonical native Responses efforts; retired Off / Medium / XHigh values are storage-migration inputs, not selectable modes. |
| GLM 4.7 Flash / FlashX | **No Effort NavRow**. Mode id is the provider model string |

- Switching Model clamps Effort to what the target supports (`coerceEffortForProvider`).
- When Effort options are empty, hide the Effort row and the trigger’s effort
  badge entirely — do not show a fake “Off” / “High” for 4.7.
- Persist and display explicit effort-bearing mode ids for 5.2 (not a bare
  `glm-5.2` without a suffix) so usage tables and automations stay auditable.
- Chat sends only `model_profile_id`. Automations persist only `options.mode`;
  the backend profile catalog derives provider, model, thinking, and effort.
  Do not duplicate raw routing fields in either client payload.

### Settings row trigger

On AI Models, the right-side control is still `ChatModelEffortPicker` with a
compact settings trigger (label + optional effort + sharp chevron). Hover wash
uses the same quiet zinc pill language as ChatInput; do not reintroduce a
second bordered capsule or an 8px hover radius that diverges from Chat.

## Category Picker and Caret-Anchored Selection

Add-transaction / detail / CSV category assignment and Chat `@` account mention
use **VestrySelection** language — not shadcn `Command` / ad-hoc gray list
cards. Canonical implementations:

| Surface | Component | Shell |
| --- | --- | --- |
| Category assignment | `CategoryPicker` | `VestrySelectionMenuContent` (Popover) |
| Chat `@` account mention | `AccountMentionPlugin` | `VestrySelectionMenuShell` (caret-anchored `div`, no Popover) |
| Account row (mention + transaction form) | `AccountVestrySelectionOption` | icon Option: `AccountNetworkMark` muted · name · last4 |
| Account preview (`@` cascade + pill hover) | `AccountPreviewCard` body | Cascade or `VestrySelectionMenuShell` — not MetricCard |
| Transaction Type / Date / Tag / Account | `AccountTransactionCreateForm` pickers | `VestrySelectionMenuContent` — **not** `Command` |

Do not fork a second cascade or Command palette for these pickers. Transaction
account lists must render through `AccountVestrySelectionOption` (the same
component Chat `@` uses) — do not rebuild a lookalike row.

### Category search chrome

- Search field is **transparent** — no gray filled box (`bg-zinc-100`).
- Hairline **separator under the search**, inset with the shell padding (do
  **not** `-mx-3` full-bleed to the card edges).
- Root menu has **no** muted `Category` section title above the options. The
  cascade flyout may still show the parent name as its own label.
- Label-less root uses `pt-1 pb-1` like Model · Effort / Filter By.

### Placement and scrolling

- Prefer `side="bottom"` with `avoidCollisions` + `collisionPadding` so the
  menu opens downward when space allows and flips only on viewport collision.
- Cap height with `max-h` / `--radix-popover-content-available-height` and
  scroll the option list; hide the scrollbar (`scrollbar-hide`) while keeping
  wheel / trackpad / touch scroll.
- **Dismiss the L2 cascade on list scroll** — absolute flyouts must not stick
  over the wrong row while the L1 list moves.

### Hover wash vs `overflow-y` — hard ban

**Forbidden:** wrapping `VestrySelectionMenuOption` / `VestrySelectionMenuNavRow`
(or any consumer that keeps their default `-mx-2` / `w-[calc(100%+1rem)]` bleed)
in an ancestor with `overflow-y-auto`, `overflow: auto`, or `overflow: hidden`
in a way that **clips the horizontal hover / selected wash** against the card
sides or rounded corners. That clipped look is a product defect, not an
acceptable tradeoff for “long lists scroll.”

CSS `overflow-y-auto` forces both axes to clip. Putting the default-bleed row
inside such a scrollport **without** the remediation below is banned — including
transaction Account / Type / Date / Tag menus, CategoryPicker, Chat `@` mention
shells, and any new VestrySelection consumer.

**Required remediation when the option list must scroll** (canonical:
CategoryPicker + transaction `AccountPicker`):

1. Choose one of the two accepted scrollport/row pairs; never mix them:
   - dense/cascade pair: scrollport `-mx-3 px-1`, rows `mx-0 w-full`;
   - standard Option-bleed pair (e.g. reporting currency): scrollport
     `-mx-3 px-3`, rows keep the shared `-mx-2` / calculated width.
2. Both pairs move the horizontal clipping edge outside the visible rounded
   wash. A plain padded scrollport around default-bleed rows is forbidden.
3. Cascade leaf options keep the default Option bleed (do not force `mx-0`
   there unless that panel also scrolls with the same clip).
4. Prefer `overflow-visible` on the outer `VestrySelectionMenuContent` /
   `VestrySelectionMenuShell` when a cascade flyout is present; do not “fix”
   side clipping by stuffing `overflow-hidden` on the shell while leaving
   default-bleed rows in a clipped scroll child.

**Do not** invent a third pattern (e.g. dropping shell `px-3`, painting hover
only inside content box padding, or shrinking the wash with ad-hoc margins)
without updating this rule.

### Cascade hover-intent (performance + UX)

Fast vertical scrubbing must stay light: CSS row hover follows the pointer;
React must **not** mount / measure / unmount an L2 panel on every NavRow
crossing.

| Event | Behavior |
| --- | --- |
| Hover a parent NavRow | **Delayed open** (~90ms). Scrubbing re-schedules; only a paused hover commits `activeGroupId`. |
| Leave the shell, hover a leaf / “No category”, or scroll the list | **Immediate close**. Do not keep a 140ms leave timer that makes the flyout feel stuck. |
| Cross L1 → L2 gap (`ml-4`) | Keep an **invisible hit bridge** (`absolute left-full w-4`) as a shell child so `mouseleave` on the shell does not fire mid-crossing. |

- Align the flyout to the visible NavRow (`getBoundingClientRect` vs shell);
  skip `setState` when the computed `top` is unchanged.
- `VestrySelectionMenuCascade` repositions with `ResizeObserver` + viewport
  listeners; do **not** rebind on every `children` identity change from a
  parent re-render.
- Memoize leaf / NavRow rows and keep selection callbacks stable so opening one
  cascade does not re-render the entire list.

### Icons (category vs tag)

| Meaning | Icon |
| --- | --- |
| Category (picker trigger, headers, filter chips, settings) | `Layers01Icon` — match Settings sidebar |
| Ledger / business **tag** | `HashtagIcon` |
| Classification rows that are not tags | may keep `Tag01Icon` only when they mean taxonomy, not a ledger tag |

Do not leave `Layers02Icon` / `Tag01Icon` on tag chips after a rename — HMR
half-updates (`ReferenceError: Tag01Icon is not defined`) are a real failure
mode when import and usage drift.

### Chat `@` mention menu

- Caret-anchored: `VestrySelectionMenuShell` + shared
  `vestrySelectionMenuShellClassName` (same surface as Popover content).
- The menu is one keyboard-owned list with explicit **Plugins** and **Accounts**
  groups. Plugin rows show the catalog icon, canonical name, and short
  description. Account rows retain their account identity and balance metadata.
  Filtering and arrow-key navigation operate over the flattened visible order;
  section labels are not selectable.
- Plugin and account row content stays at full opacity in its resting state;
  never mute the icon/name with the generic command-row opacity veil. Hover and
  keyboard selection may change the row background without desaturating its
  contents.
- Account rows in this Chat menu always use the same `CreditCardIcon` glyph as
  Account Detail's **Card setup** action. Do not substitute issuer/network logos
  or wallet marks in this menu.
- Plugin identity is a first-class Chat mention (`plugin://<id>`), not styled
  text. The server re-resolves that ID through its canonical plugin-to-skill
  registry before the turn reaches `SessionActor`; unknown or unavailable
  plugins fail closed. Persisted transcript input restores the same typed
  mention rather than inferring identity from the display label.
- Committed plugin mentions use a transparent inline icon + label treatment:
  `h-5`, 16 px icon, compact gap, and exact composer font inheritance. Do not
  use a filled chip, oversized app tile, monospaced font, or inherited tabular
  numeral features. Selecting the inline mention opens its plugin detail page.
- Committed `@` pills use `AccountCardPill` `variant="account"`: white +
  border shell (not filled `bg-zinc-100`), `AccountNetworkMark` always
  (issuer logo or wallet icon). In the composer / transcript, size to
  `h-6` + `text-[13px] font-normal` and wrap with `align-middle` (not
  `align-baseline` / nested `0.92em`) so the pill centers on the text line.
- Account preview body is always the shared accounts-layer `AccountPreviewCard`
  (menu body only — **never**
  `MetricCard`). `@` cascade wraps it in `VestrySelectionMenuCascade`; pill
  hover wraps the same body in `VestrySelectionMenuShell` (`w-[280px] pt-1
  pb-1`). Do not fork a second hover chrome. Header (account name · balance)
  and recent rows use compact L1 account-Option geometry: preview header `h-7`, rows `h-8`, `text-[13px]
  font-normal tracking-[-0.01em]` — no `font-medium` / title emphasis. Put a
  `VestrySelectionMenuSeparator` between the header and the transaction
  block, locally tightened to `my-1`. Balance and txn amounts use Option trailing meta (`text-[11px]
  text-zinc-400`). Recent rows stay muted description · amount only. **No**
  “Recent transactions” title, **no** per-row date. Empty body is a centered
  `TransactionIcon` (lighter/smaller) + copy in a compact `min-h-14` body.

## Category Table Geometry

Reuse the same tree implementation shared with the finalized onboarding category form. Do not draw a second set of straight or square tree lines.

- Categories is a primary Core Ledger destination. The legacy Settings route
  redirects to it; do not maintain two editable category workspaces.
- Category order is not user-draggable. Do not restore drag handles, tree DnD,
  CSV-confirm reordering, or `@dnd-kit` ownership for this surface.

- Use a rounded tree rail with compact elbows.
- Center the vertical rail precisely under the parent group marker.
- Start the rail below the marker; do not let it touch the icon.
- End the rail at the final child connector. Never leave a tail below the last child.
- Keep child branches short and use a visually open, rounded elbow rather than a tight right angle.
- Align child markers with the start of the parent label text, not with the parent marker.
- Keep expand/collapse arrows outside the Name data column. Use a sharp, compact icon without a hover container.
- Keep checkboxes outside the Name data column while including them inside the row hover surface.
- Keep the row ellipsis in the outer action gutter rather than treating it as Created-column data.
- Remove drag-handle icons; reordering is not part of the current contract.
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

### Shared period controls and filter pills

- Overview, Transactions, and AI usage reuse `PeriodSelector`; do not clone the
  date trigger, preset row, or clock/time-zone affordance.
- Name period variants after their date-window contract (preset set, range
  semantics, custom-range behavior), never after a page such as `overview` or
  `transactions`.
- Every time/clock icon in period chrome exposes the user's Profile time zone
  on hover/focus. Tooltip copy includes both the region/city label and current
  `UTC±HH:MM` offset; do not infer it from the browser when a saved user setting
  exists.
- Count-bearing, independent outline filters use `VestryFilterPill`: one round
  outline pill per value, label plus count inside every pill. Selected state is
  a quiet neutral fill. Do not place them in a segmented track unless the
  interaction is genuinely mutually exclusive.
- Remove redundant aggregate copy at the far right when each filter pill
  already exposes its count.
- Skills-domain filters use the same `VestryFilterPill` geometry; they are not a
  settings-specific lookalike.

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
- Render primary setting-row titles at `14px` (`text-sm`) with medium weight; keep page and section titles at their own higher hierarchy.
- Keep optional AI feature switches at the compact `32×18px` setting scale with a `14px` thumb; do not enlarge them to the default form-switch size.
- Show reporting currency as `flag + ISO code`; omit duplicated currency symbols.
- Reduce card padding so the row reads as a setting, not a marketing panel.
- Settings action rows use intrinsic-width shared outline buttons. Do not force
  `Send feedback`, `Reset ID`, and `Refresh` into page-local fixed widths merely
  to make their labels equal.
- Explanatory setting copy that would otherwise create a second line on every
  compact row belongs in the title-adjacent info tooltip through
  `SettingsRowTitle`. Keep only dynamic state that must stay visible (for
  example queued counts or a validation error) below the title.
- Native `<select>` and ad-hoc dropdown triggers are not Vestry selection
  surfaces. Category type filters, Automation Create menus, model pickers, and
  comparable compact choices use `VestrySelectionPill` plus
  `VestrySelectionMenu`.
- Workspace search fields reuse `VestrySearchInput`. Do not promote a page's
  one-off rounded search `<input>` to a new parallel component.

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
- Use one shared transaction composer and one shared dialog shell for create
  and edit. Mode may change initial values, contextual title, submit copy, and
  mutation, but must not fork the field layout or reintroduce a legacy edit form.
- Keep create and edit states mutually exclusive. Opening one mode must not
  leave the other mounted behind it.
- Use a soft transaction overlay (`zinc-950` near 30% with approximately `1px`
  backdrop blur). The overlay should establish focus without turning the page
  into a dark theatrical backdrop.
- Open and close the shared transaction composer without zoom or directional
  slide motion. Its state change should feel immediate rather than theatrical.
- Treat the top `Transactions -> …` row as compact context, not as a second
  page header. Keep the close action at the top right.
- The breadcrumb title mirrors the description field live: empty create falls
  back to `New transaction`, empty edit falls back to `Edit transaction`, and
  any non-empty trimmed description becomes the heading (truncate if long).

### Information hierarchy

Order the composer as:

1. Compact breadcrumb/context header.
2. Prominent currency and amount surface.
3. Flexible description editor.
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
- Use a normal `15px` description textarea. It should read like ordinary
  authored text, not an oversized issue title or a marketing headline.
- Focus the amount input when the dialog opens. Type and picker flows must
  remain keyboard-operable.

### Description editor ownership

- The entire open region between the amount surface and `Quick suggestions`
  belongs to Description. Do not render a one-line input followed by inert
  whitespace that looks editable but is not.
- Use a transparent, borderless `<textarea>` with `flex: 1`, a practical minimum
  height near `96px`, and `resize: none`. The whole visible region must accept a
  click and place the text cursor.
- Keep the placeholder at the top-left of the editor and preserve normal Vestry
  sans typography, `15px` text, and approximately `1.5` line height.
- Let the intelligence row and formal attribute pills remain `shrink-0` at the
  bottom of the scrollable body. Reducing dialog height should reduce the
  flexible editor first, not compress the amount surface, pills, or footer.
- Conditional cross-currency settlement controls sit after the editor and before
  suggestions. On short viewports, the owning body scrolls; the submit footer
  must remain reachable.
- Surface all composer tip / blocking messages (`submitError`, accounts load
  failure, empty-account gate) in one full-width rounded-full status pill pinned
  under the scrollable body. Put a warning icon (`Alert02Icon`) on the left,
  truncate the message in the middle, and keep any Retry action inside the pill
  on the right. Do not leave loose tip text between the attribute pills.

### Accepted transaction-dialog geometry

| Property | Current baseline |
| --- | --- |
| Desktop width | up to `760px` |
| Ordinary expense/income height | `min(480px, calc(100vh - 2rem))` |
| Transfer height | `min(672px, calc(100vh - 2rem))` |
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

### Shared alignment across transaction types

Expense, income, and transfer are modes of one composer, not three unrelated
layouts. Switching type may replace the financial input surface, but it must
not move the surrounding coordinate system.

- Use the same horizontal inset for the breadcrumb header, financial surface,
  description editor, suggestions, metadata pills, and footer action. The
  accepted compact shell uses approximately `20px` (`px-5`) rather than a
  second, deeper body inset.
- Align the left edge of the top `Transactions` context pill with the left edge
  of the financial surface and description. Do not center the body inside a
  narrower invisible column.
- Keep the footer action aligned to the same right inset used by the financial
  surface. A type-specific wrapper must not push the lower content or submit
  action farther right.
- Preserve the description editor's flexible minimum height when switching
  between expense, income, and transfer. Transfer may increase the dialog's
  overall height; it must not pay for its additional fields by compressing the
  authored-text region.
- Keep `Quick suggestions` and the formal pill row on the same horizontal grid
  in every mode. Do not add a transfer-only inner inset.
- Treat screenshot alignment feedback as a shared-shell question first. Inspect
  the header, body, footer, and mode wrapper before compensating one child with
  an isolated margin.

### Transfer composition

The transfer surface is one financial object with two amounts, not two stacked
cards.

- Use one `rounded-[18px]` outer container with one border. Place `From` and
  `To` as two internal sections; do not give each section its own border,
  radius, shadow, or card background.
- Keep `From` and `To` as quiet `12px` contextual labels. Place the compact
  Account pill directly beside the label in the section header.
- The Account pill shows only the account identity or the neutral placeholder
  `Account`. Do not repeat `From account` or `To account` inside a pill when the
  adjacent section label already supplies that relationship.
- Reuse the same `26px` account-pill geometry as the composer metadata row.
  Transfer account selection does not justify a larger capsule.
- Place each amount on its own row below the section header with deliberate
  vertical breathing room. The amount is primary; account metadata remains
  compact and contextual.
- Place the small currency flag and ISO code beside the amount at the far right.
  Use the established small `CurrencyFlag`; do not introduce a second large
  currency picker inside each transfer half.
- Omit source available-balance copy and destination helper copy such as
  `Actual amount credited to …` from the default surface. Those lines compete
  with the two amounts and make the card feel like a form summary.
- Separate the two halves with a hairline interrupted by one quiet center pill.
  The pill uses a small horizontal transfer glyph, restrained zinc tone, and
  the live quote in the form `1 CNY = 1.158 HKD`.
- Keep the divider glyph horizontal, small, and low contrast. It communicates
  conversion direction; it is not a primary action button.
- When currencies differ and a market quote is available, prefill the receiving
  amount from the sending amount. Once the user edits the receiving amount,
  mark it touched and never overwrite it with a later quote or source edit
  unless the user explicitly resets the field.
- Show `Loading rate…` or `Rate unavailable` in the divider's quiet metadata
  position. Never fabricate a quote or leave a stale numeric rate looking
  authoritative.
- Give the lower `To` section enough bottom padding that the receiving amount
  does not sit on the outer border. Increase section breathing room before
  increasing label or pill size.

### Footer and submission behavior

- Keep one primary action on the transaction-details pill row (`ml-auto`):
  `Add transaction` for create and `Save changes` for edit. Do not use a
  separate submit footer.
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

## Transaction Picker System

Transaction attributes use one coherent picker language. Account, category,
date, tag, and transaction type may have different data structures, but their
popover surface, row density, icon treatment, scrolling, and state semantics
must feel related.

### Attribute menus = VestrySelection (not Command)

`AccountTransactionCreateForm` Type / Account / Tag / Date (and Category via
`CategoryPicker`) open **`VestrySelectionMenuContent`**. Do not reintroduce
shadcn `Command` / `cmdk` for these attribute menus.

| Menu | Section label | Row language |
| --- | --- | --- |
| Type | **None** — label-less `pt-1 pb-1` | Icon + short label only (no description second line) |
| Date | **None** — label-less `pt-1 pb-1` | Shortcut rows; same date shortcut set as below |
| Account | **None** — label-less `pt-1 pb-1` (same for Chat `@`) | **`AccountVestrySelectionOption`** only — mark · name · last4 |
| Tag | Optional quiet label if needed | Display via `shortBusinessTagLabel` → Fixed / Daily / Unexpected (storage may stay long form) |
| Category | Root: no “Category” title | Existing CategoryPicker cascade rules |

### Details chip row (triggers)

- Cap chip width when closed; truncate long labels (`flex-nowrap` on the row).
- When a chip’s menu is open (`data-state=open` / controlled `open`), expand that
  chip to show the full label (same idea as Chat empty-state suggestion pills).
- Chip-row Framer `layout` must be **`position` only** — never full size morph.
  Open expand uses CSS `max-width` / truncate on the chip itself; full `layout`
  stretches the pill when the menu opens. Sibling slide on mount/unmount is fine.

### Popover surface and scrolling

- Use one compact white popover surface, normally up to `22rem` wide and never
  wider than the viewport minus approximately `2rem`.
- Use a restrained `16px` radius, a subtle zinc border, and one soft elevated
  shadow. Do not add a card inside the popover.
- Search lives in a fixed top row when the surface needs search. The options
  list owns vertical scrolling and receives an explicit maximum height
  appropriate to the data set.
- Long lists must support mouse wheel, trackpad, touch, and keyboard navigation.
  Use `overflow-y-auto`, `touch-pan-y`, and `overscroll-contain` on the list —
  **only with** the
  [Hover wash vs `overflow-y` — hard ban](#hover-wash-vs-overflow-y--hard-ban)
  remediation (`-mx-3` + `px-1` scrollport, option `mx-0 w-full`). Clipping the
  Option `-mx-2` hover bleed is forbidden.
- Stop wheel and touch-move propagation at the popover content boundary so a
  transaction dialog or page behind it does not steal the gesture.
- Do not “fix” a non-scrolling picker by clipping items or increasing the whole
  dialog height. The list itself is the scroll owner.
- VestrySelection Option / NavRow density wins over legacy `40-44px` Command
  rows. A selected or keyboard-active row uses the shared neutral zinc wash;
  semantic color is reserved for committed state markers.

### Direct icon placement

- **All icons and brand marks** are direct children of their owning row, pill,
  button, link, or surface. This is a global rule, not a picker-only rule; it
  covers semantic, status, navigation, empty-state, decorative, and brand
  icons.
- Never add an intermediate `span`/`div` solely to give an icon a pale fill,
  border, radius, fixed tile, alignment box, or other decorative chrome.
- When the icon is actionable, the actual `button` or `a` owns its hit target,
  hover, focus, and accessibility state, and the icon remains a direct child of
  that control. Do not nest another icon container inside it.
- A wrapper is allowed only when it owns necessary non-redundant behavior the
  icon itself cannot provide. Layout convenience alone is insufficient, and
  the wrapper must not create visible tile chrome by default.
- Keep icon size independent from row height. A `40-44px` row normally contains
  a `14-16px` icon without displaying a matching icon container.
- Use Hugeicons for ordinary UI symbols. Card-network marks are the explicit
  brand-asset exception.

### Hierarchical category picker

- Treat category IDs as the write contract. Parent and child categories are
  both selectable transaction values; hierarchy organizes navigation and
  offers more specific choices without making them mandatory.
- Category filter navigation uses one explicit hierarchy rather than a flat
  dump of leaf labels: L1 `Category` -> L2 `Expense` / `Income` -> L3 parent
  category -> L4 parent itself plus any child categories. Keep each level in the shared right-hand
  `VestrySelectionMenuCascade`; do not flatten Expense/Income, parents, and
  leaves into one long panel.
- The primary menu lists root categories and parent groups. A parent with
  children shows one compact right arrow and opens a right-hand submenu whose
  first selectable value is the parent itself, followed by its children.
- Keep only one parent submenu active at a time. Open it on hover or focus and
  support keyboard selection that moves focus into the submenu.
- Position the submenu approximately `8px` to the right with collision padding
  so it remains visible near viewport edges.
- Submenu rows may show the child name because the visible parent already
  establishes context. Search results must show the full category path because
  the parent context is no longer spatially present.
- Search across both category name and full path. Duplicate child names under
  different parents must remain distinguishable.
- Selecting `No category` writes the explicit empty state; selecting a parent
  must never silently coerce to its first child.
- Preserve backend sort order where supplied, then use stable locale-aware path
  ordering as the fallback.

### Account identity and money presentation

Split two surfaces. Do not mix their row contracts.

**VestrySelection account menus** (transaction Account picker, Chat `@`
mention): identity-only rows via **`AccountVestrySelectionOption`** —
`AccountNetworkMark` (`muted`) · account name · masked last4 as Option
`value`. No trailing `MoneyParts` balance on these menu rows. Extracted shared
component; do not fork a second layout.

**Account tables / balance-led lists** (overview, detail ledgers, etc.): an
account row may remain an identity-and-balance record.

| Element | Accepted presentation |
| --- | --- |
| Recognized card network | Real Visa, Mastercard, American Express, UnionPay, or JCB brand mark |
| Brand mark in selection Option / pill | Canonical normalized frame; common painted-height target, intrinsic ratio preserved; muted mark in menus |
| Brand mark in selected pill | Same canonical normalized frame at the pill size's painted-height target |
| Unknown / unbranded account | Raw generic account or wallet Hugeicon |
| Selection menu identity | name + masked last four (via `AccountVestrySelectionOption`) |
| Balance-led table right value | current balance rendered with `MoneyParts` |

- Prefer canonical `card_network` metadata. Name-based inference may be a
  compatibility fallback, but a generic wallet icon is shown only when no
  supported Visa, Mastercard, or UnionPay identity can be resolved.
- Do not stretch each logo to a shared width such as `32px`; that makes wide
  Visa and UnionPay assets visually dominate. Give every mark the same square
  visual box and preserve its intrinsic ratio with `object-contain`.
- Do not wrap network marks in an icon tile. The `<img>` itself participates in
  the row layout.
- Force the identity column left-aligned. Keep the account name and masked last
  four together on the left, for example `小心心账户  •••• 4444`.
- On balance-led tables, place balance at the far right. Do not show a
  standalone `HKD`, `CNY`, or other currency code where the balance belongs.
  Render that balance with `MoneyParts`.
- The selected Account **pill** follows network mark, name, masked last
  four — compact, no balance.

### Card-network logo optical normalization

Card-network marks are a geometry system, not five unrelated image tags. The
canonical path is `CardNetworkLogo` → `AccountNetworkMark` →
`VestryAccountPill`. Storybook is the calibration and audit surface; it must
render those real components rather than visually similar local replicas.

#### Source assets and normalized frames

- Keep each source asset transparent and crop its intrinsic canvas to real
  artwork whenever the source can be corrected safely. Do not compensate for
  accidental white/transparent canvas space with consumer padding.
- Record **canvas bounds** and **painted bounds** separately. Normalize from the
  non-transparent painted bounds, then preserve the source aspect ratio. Equal
  optical height does not mean equal CSS width or a stretched square.
- A requested logo height means painted-artwork height. The normalized frame
  may be slightly taller or wider when transparent output-pixel safety bleed is
  needed for antialiasing.
- Do not place a path extremum exactly against an `overflow-hidden` crop edge.
  When a curve clips at the top, bottom, left, or right, add a symmetric
  transparent **output-pixel safety bleed** around the normalized frame. Do not
  move the artwork to transfer the clipping to the opposite edge, and do not
  silently shrink every network to hide one asset's bad bound.
- Keep antialias safety bleed distinct from the translucent red Storybook
  diagnostic bleed described below. The first belongs to renderer geometry;
  the second is a temporary visualization and must never ship in product UI.
- Do not reintroduce per-consumer `visa`, `mastercard`, `amex`, `unionpay`, or
  `jcb` height/width patches once the canonical renderer owns painted bounds.
  A new source asset is integrated by measuring its geometry once.

#### One size system, derived from SM

- Treat SM as the canonical account-pill metric set. Derive XS and Inline with
  one explicit scale factor applied to font size, line height, shell padding,
  internal gaps, logo painted height, optical offsets, and diagnostic blur.
- Size variants do not own separate font weights, logo boxes, or container
  grammars. They are proportional views of the same component.
- Keep these layers independently tunable:
  1. pill outer padding;
  2. logo painted size and artwork position;
  3. logo-to-label gap;
  4. label-to-last-four gap;
  5. trailing-action padding and hit target.
- A request to reduce a network's left optical air changes the artwork's
  horizontal optical offset, not the account label position or global pill
  padding. A request to increase one network's logo-to-label gap changes that
  gap only.
- Keep all marks on one shared vertical centerline first. Apply a small global
  baseline correction before introducing a network-specific vertical offset.
  Brand-specific scale or horizontal corrections remain explicit named tokens,
  never scattered descendant selectors across consumers.

#### Apple-style blur audit in Storybook

Use a temporary, switchable optical-audit mode to compare visual mass without
being distracted by sharp brand details:

1. Render the canonical pills in the real XS, SM, and Inline contexts, plus the
   actual downstream consumers (transaction rows, selection menus, CSV,
   Chat/Evidence). Do not use fixed-width preview cells that distort intrinsic
   pill width.
2. Apply Gaussian blur directly to the logo artwork and pill copy. Do not place
   a blur mask over the pill. Keep checks, dismiss controls, and chevrons crisp
   so interaction geometry remains inspectable.
3. Scale the blur radius from the SM baseline with the same factor as the pill.
   A fixed blur radius makes XS spill outside its safe region and invalidates
   comparison across sizes.
4. Temporarily allow the normalized logo frame to overflow while blurred so
   the Gaussian halo is visible. Clipping the halo makes a centered mark look
   top-, bottom-, or side-heavy. Product mode restores the renderer's real
   clipping/safety behavior.
5. Draw a low-opacity red inner pill, concentric with the visible outer pill,
   as a diagnostic safe-area/bleed guide. It inherits the outer radius and is
   inset from every edge. This red layer is a Storybook pseudo-element, not a
   product background.
6. Provide one `Blur + bleed` switch that disables logo blur, text blur, and
   the red diagnostic layer together. Compare blurred and crisp states without
   changing component dimensions or remounting a different implementation.

Read the blurred silhouettes in this order:

1. **Painted bounds:** remove source-canvas whitespace and curve clipping.
2. **Common painted height:** establish the shared physical baseline.
3. **Optical scale:** slightly enlarge or reduce a brand only when equal
   physical height still produces unequal perceived mass.
4. **Vertical centerline:** correct the whole logo set before adding an
   exceptional brand offset.
5. **Horizontal air:** tune artwork-to-shell and artwork-to-label relationships
   separately; preserve the label's coordinate when moving one logo.
6. **Copy rhythm:** tune label-to-last-four spacing after the mark and label are
   stable.

Blur is a diagnostic, not the final criterion. Always switch back to the crisp
state and confirm that small counters, curves, letterforms, masked digits, and
antialiasing remain intact. Stop when the relationship is correct; do not keep
stacking brand exceptions to chase subpixel differences visible only at high
zoom.

#### Promotion and validation

- Keep experimental scale/offset/gap values in one Storybook calibration token
  table. After approval, promote stable geometry to `CardNetworkLogo` and
  stable pill rhythm to `VestryAccountPill`; do not leave production consumers
  dependent on Storybook classes.
- Product UI never ships Gaussian blur, the red diagnostic inner pill, or an
  audit toggle. Storybook may retain them behind a clearly named switch.
- Targeted geometry tests should cover supported network resolution, intrinsic
  ratio, normalized painted dimensions, and transparent safety bleed. A test
  should detect artwork clipping without asserting fragile browser raster
  pixels.
- Browser/desktop visual validation still requires explicit user permission.
  Without it, use source inspection, targeted component tests, TypeScript or
  Biome where relevant, and state that final optical comparison was not run.

## Transaction Date Selection

Date selection has two layers: a fast **VestrySelection** shortcut menu for
common choices and a focused custom-date dialog for explicit entry or calendar
navigation. Do not implement the shortcut layer with `Command`.

### Shortcut menu

- Keep the menu intentionally short and ordered: `Custom…`, `Today`,
  `Yesterday`, `Tomorrow`.
- No `VestrySelectionMenuLabel` title above the shortcuts (label-less
  `pt-1 pb-1`).
- Do not add speculative shortcuts such as “in one week” or “end of cycle” to
  this transaction surface.
- Each shortcut row uses the raw calendar icon without an outer icon tile.
- Show the resolved weekday/date quietly on the right of relative shortcuts.
- Indicate the committed current value with a check; keyboard hover remains a
  neutral zinc state.

### Custom-date dialog

- Open a separate focused dialog from `Custom…` rather than embedding a large
  calendar into the compact shortcut popover.
- The field above the calendar is a free text input, not a native date input.
  It must accept and strictly validate:
  - year-first `YYYY/MM/DD`, `YYYY.MM.DD`, and `YYYY-MM-DD`;
  - day-first `DD/MM/YYYY`, `DD.MM.YYYY`, and `DD-MM-YYYY`;
  - the equivalent eight-digit `YYYYMMDD` and `DDMMYYYY` forms.
- Reject impossible dates rather than allowing JavaScript date rollover. Keep
  Save disabled while the input is invalid and show a concise inline hint.
- When valid input points outside the two visible months, navigate so the
  entered month becomes visible. Do not move the calendar unnecessarily when
  the parsed date already belongs to either visible month.
- Show two months side by side. On open, the left month is the previous month
  and the right month is the current month.
- Make the months grid, each month, and each calendar table explicitly
  full-width. Do not leave a large unused strip on the right because an inner
  table retained intrinsic width.
- Allow horizontal overflow only as a small-screen fallback. The desktop dialog
  should naturally fit both months without clipping.
- Inherit Vestry's main sans font at the portaled dialog root and calendar root;
  portal boundaries must not silently fall back to another numeric typeface.

### Calendar state geometry

Keep visual highlight size separate from the calendar cell's click target.

| Layer | Geometry / state |
| --- | --- |
| Calendar cell / button | approximately `44px`, full click and focus target |
| Number highlight | `28px` circle (`size-7`) centered inside the cell |
| Unselected hover | neutral `zinc-100` on the 28px circle |
| Today, unselected | neutral zinc fill with no persistent outline; keyboard focus still uses the shared focus ring |
| Selected date | solid `zinc-900` circle with white text |

- Never paint the selected background across the full `44px` button; the
  resulting circle visually overwhelms the date number.
- Preserve the full button as the pointer and keyboard target even though the
  visible highlight is smaller.
- Selected state wins over today state. A selected today uses the selected
  brand circle, not two competing highlights.
- Focus remains visible through a restrained ring around the small highlight.
- Shared balance calendars may retain their specialized underline and balance
  rows; do not force the compact transaction-date circle onto that variant.

### Journal date-range controls

The transaction journal uses a light toolbar: resolved date-range trigger,
flat presets, business-tag filter, and CSV export. It does not reuse the
stock-style segmented Tabs (`1D`…`MAX`) or the single-date shortcut menu as
toolbar chrome.

- The full Transactions workspace uses one centered `max-w-6xl` content rail
  from toolbar through KPI cards and journal. Do not constrain the section back
  to the legacy `max-w-4xl`, and do not widen only the KPI row.
- Lead with a date-range button that shows the active bounds as
  `Mon DD - Mon DD` (e.g. `Jun 01 - Jun 30`) plus a chevron. Clicking it opens
  the custom-range dialog; accessible name includes `Custom date range`.
- Beside a quiet clock glyph, offer flat text presets in this order: `3M`,
  `6M`, `30d`, `MTD`, `Last month`, `YTD`. The active preset is a light gray pill
  (`rounded-full`, `bg-zinc-100`); inactive presets are plain text with no
  segmented track or elevated white chip.
- Interpret presets as calendar windows: trailing `3M` / `6M` / `30d` ending
  today, `MTD` from the 1st of the current month through today,
  `Last month` as the previous calendar month, and `YTD` from Jan 1 through
  today. Default the journal to `Last month`.
- A custom range opens the same focused, two-month Calendar language used by
  the transaction editor. Reuse the shared Calendar primitive and dialog
  typography rather than introducing a native date input or a second calendar
  theme.
- The range picker itself is a `VestryLightDialogContent` consumer. Match the
  Timezone light-dialog header/body/footer rhythm: `14px` title, no header or
  footer separators, standard outline Cancel + primary Apply buttons, and
  compact `h-8 rounded-[9px]` From/To inputs. Its visible month captions use
  the same `14px` / `font-medium` title treatment as the dialog title rather
  than introducing a larger calendar heading. Keep the `44px` date hit target,
  separate the From/To grid from the calendar with `mt-5`,
  but use compact calendar rhythm (`gap-4` between caption and table, `mt-1`
  between week rows) instead of shrinking the interactive day. Calendar width
  may expand the light shell, but must not restore the old heavy dialog header
  or oversized inputs.
- The custom-range dialog owns two explicit `From` and `To` values. Save only a
  valid ordered pair; reject impossible dates and an end date before the start.
- Applying a range commits both values atomically and marks the range button
  active (presets clear). Dismissing the dialog must not leave a half-selected
  range active.
- Keep the right cluster as a circular Filter icon trigger (cascade Tag /
  Category) plus optional `Export CSV`. Do not reintroduce a second free-text
  “narrow filter” field unless the list API gains a real search param.
- The Expense / Income / Balance / Entries summary reuses the exact AI Usage
  `OVERVIEW_KPI_GRID_CLASS_NAME` + `OverviewKpiCard` +
  `OverviewKpiValueRow` system: four 18 px rounded white cards with the shared
  outline/shadow, small title icon, 22 px value, and reserved comparison row.
  Do not restore the border-y KPI strip or maintain transaction-only card
  geometry. Preserve the journal's existing reporting-currency values, prior
  comparison percentage/color logic, and negative-balance tone inside the
  shared component, but omit the redundant `vs prior` suffix.
- Active Tag / Category filters render as one Linear-style segmented chip per
  dimension above the journal (`h-6`, `text-[11px]`, field · operator · value ·
  clear). One selected value uses `is` + its label; two or three use `is any of`
  + comma-separated labels; four or more use `is any of` + the count (`4 tags`,
  `4 categories`). Clearing a chip clears that entire dimension without
  disturbing the other filter or unrelated URL state.
- The chip operator segment is an interactive menu. It offers `is any of` and
  `is not`; changing it updates the URL-owned operator and applies the same
  include/exclude semantics to the journal list and Summary KPIs. A one-value
  inclusive chip may abbreviate `is any of` to `is` while retaining the same
  operator menu.
- Operator segment typography matches adjacent chip segments: `font-medium` and
  `text-zinc-700` (not a lighter `font-normal` / `text-zinc-400` treatment that
  reads as a different size).
- When the last active chip row unmounts, animate the row out so the journal
  below does not jump: `height → 0` + `opacity` + subtle `y: -4` + `blur(3px)`,
  ~180–220ms, Emil ease-out / ease-in. Respect `prefers-reduced-motion` (short
  fade, no blur / translate). Enter uses the inverse. See
  [Vestry intelligence motion](#vestry-intelligence-motion).
- Tag / Category cascade options are multi-toggle selections: keep selected
  checkmarks and the popover open while toggling. `All` clears only that
  dimension. Root NavRows show the single selected label or `N selected`.
- When filters are active and the journal returns zero rows, use
  `FilteredTransactionsEmpty` (`FilterMailIcon` dual-tone, `size={20}`, normal
  weight `text-zinc-500` copy: “No transactions matching the filters”) — not
  the period empty state with Add transaction. Center the empty block in the
  journal content column below the KPI strip (`flex-1` + `justify-center` with
  a light upward bias such as `pb-[18vh]`).

### Range selection geometry

A selected range has three independently owned layers: the full calendar hit
target, the endpoint circles, and one continuous connecting band.

| Layer | Geometry / state |
| --- | --- |
| Cell / button | approximately `44px`; owns pointer and keyboard interaction |
| Start/end highlight | `28px` solid `zinc-900` circle with white text |
| Connecting band | `32px` high, opaque `zinc-100`, vertically centered |
| Unselected date text | plain text; no full-cell selected fill |

- The band begins at the start circle's left edge and ends at the end circle's
  right edge. It must never protrude beyond the two endpoint circles.
- Adjacent band segments overlap the calendar's internal cell seam by roughly
  `1px` on each side so the range reads as one continuous strip. Do not leave a
  white vertical crack between selected dates.
- Keep the band color opaque. Semi-transparent segments darken where their
  anti-seam overlap meets and create vertical gray stripes.
- Normal date buttons fill the full distributed calendar cell width. Do not let
  `react-day-picker`'s fixed button width constrain the custom range band and
  recreate empty gutters between adjacent dates.
- Clear `react-day-picker`'s transparent day-button border on the custom range
  button. A transparent border still consumes interior geometry and produces a
  visible seam even when adjacent band spans overlap.
- At a visual week boundary, end the current row with a rounded cap and begin
  the next row with a matching rounded cap. A range may be continuous in time
  while still forming separate row segments in the calendar grid.
- If a single date is both range start and end, render one endpoint-sized
  circle/band; do not stretch the light fill across the whole cell.
- Only endpoints receive solid circles. Middle dates remain plain text over the
  light band.
- Disable or replace the date library's built-in `range_start`, `range_middle`,
  and `range_end` backgrounds at the shared Calendar layer. Never stack the
  library's full-cell gradient under a custom band; duplicate layers create
  dark frames, oversized caps, and unexplained protrusions.
- Compute range geometry inside the shared Calendar primitive with knowledge of
  `weekStartsOn`. Do not patch individual pages with special margins for Monday,
  Sunday, the first visible row, or a cropped screenshot.
- Keep the endpoint circle and connector as siblings inside the same relative
  day button so z-order is explicit: band behind, number highlight above.
- A request to make the band slightly taller changes only its vertical height.
  It must not change the horizontal endpoint math.

## Transaction Journal Rows and Filtering

The journal is a dense activity stream. Filtering, transaction identity, and
amount hierarchy must remain legible without turning every row into a card.

- Category-led transaction rows reuse `SubscriptionBrandMark size="sm"` outer
  geometry exactly: a `24×24px` 1:1 rounded square (`rounded-md`) with a cool
  gray-blue surface (`#EEF3F6`) and the resolved category glyph at `12px` in
  muted steel blue (`#4B6F86`). This deliberately adapts the
  reference's colored icon disc to Vestry's light theme without using a generic
  saturated SaaS blue; do not copy its dark canvas or orange palette.
  Subscription brands use native artwork when a canonical App Store source is
  known; do not substitute a generic vendor glyph when that artwork is
  available. Their presentation is deterministic identity metadata, never a
  runtime inspection of SVG paths or colors: `app_store` and explicitly
  registered native artwork render full bleed; brand logos and favicons use
  fixed optical padding. The brand-mark wrapper owns only size, radius, clipping,
  and alignment—no white tile, border, ring, or shadow. Do not restore
  per-vendor full-bleed URL markers or caller-level chrome overrides.
  Transfers/FX, installments, and reconciliation use the same
  `24×24px` rounded-square geometry and `12px` glyph scale as categories, with
  distinct muted semantic surfaces rather than bare gray icons. Current pairs:
  transfer `#EEF2F8`/`#506B95`, installment `#F3EFF7`/`#766887`, and
  reconciliation `#F3F1EA`/`#7A6E4F`.

### Business-tag filtering

- Business tags are one dropdown selection, not a row of tabs competing with
  the primary date-range control.
- Put the date-range Tabs in the main toolbar position and keep the selected
  business tag in a compact secondary trigger.
- Use the Chat session list selection-menu language exactly: `14px` outer
  radius, restrained zinc border, white surface, soft two-layer shadow, muted
  section label, `28px` option rows, a fixed check column, and neutral hover.
- If another surface must match the Chat session menu, extract the content,
  label, separator, and selected-option row as shared components. Do not copy a
  Tailwind class string into a new Select implementation and call it reuse.
- Let the trigger adapt to toolbar context, but keep it quiet: selected label,
  small Hugeicons chevron, neutral hover, and restrained focus ring. Do not add
  a heavy bordered capsule merely because the menu is a dropdown.
- Preserve the backend `__untagged__` sentinel as a value only. The visible
  option remains `未分类`; internal sentinel text must never leak into UI.

### Installment rows

- Keep the installment title as ordinary transaction description text, for
  example `Installment: Kyoto/2026`.
- Move progress out of parentheses. Render a small neutral circular progress
  ring followed by a compact tabular fraction such as `5/6`.
- The accepted relationship is `title  [ring]  5/6`, never
  `Installment: Kyoto/2026 (5/6)`.
- Keep the progress group non-wrapping and shrink-resistant while allowing the
  title to truncate first.
- The ring is a quiet identity cue, not a status badge. Use a neutral track and
  restrained zinc progress stroke; do not introduce a colored tile or a large
  percentage label.
- Parse legacy generated descriptions only for installment entry kinds. If the
  expected fraction cannot be parsed safely, preserve the original description
  instead of hiding content or guessing progress.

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
- The transaction footer Account selector keeps the formal `26px` shell. Derive
  its account mark from both `VestryAccountPill` `size="inline"` icon-size and
  painted-height tokens, applying one shared proportional scale to both values.
  Keep the mark, name, and last four as direct flex children on the trigger's
  shared vertical centerline; do not add a nested alignment wrapper or separate
  width/height scaling constants.
- Apply the same lightweight shell language to the top `Transactions`
  breadcrumb pill when requested. This does not imply changing the amount
  currency pill.

### Chat empty-state launch pills

Empty Chat session suggestions are **pills**, not tall cards:

| Property | Baseline |
| --- | --- |
| Shell | `h-8`, `rounded-full`, white, quiet ring/shadow |
| Layout | icon left (`14px` Hugeicons) + title right; **one row** (`flex-nowrap`), centered |
| Row width | match welcome composer (`max-w-[760px]`); four chips share that width (`shrink` + truncate) |
| Title | `13px` / `16px` line-height (`text-[13px]/[16px]`), `font-medium`, `truncate` when space is tight |
| Accent | icon may use the rotating suggestion accent colors; title stays `zinc-900` |

- Do not use `leading-none` inside the pill — it clips glyph tops/bottoms under
  `truncate`’s `overflow: hidden`. Fix line-height, not pill height.
- Prefer widening the row over wrapping to a second line. Pills may `shrink` +
  truncate titles rather than wrap under each other.
- Empty-session vertical order: logo → greeting → **welcome composer centered
  in the page** → suggestion pills (+ Shuffle) directly under the composer.
  Do not pin the composer to the bottom while pills float above it.
- When a launchpad pill is applied, keep selection on that pill (`bg-zinc-100`)
  and show a quiet × on its **right inside the pill shell**. Clear selection
  (and composer text) when the user hits ×, toggles the same pill off, edits
  away from the applied prompt, or empties the composer. Do not mirror the
  applied pill into the composer toolbar.
- Selected-pill width change (× slot) uses a short bridge only: `200ms`
  `cubic-bezier(0.23, 1, 0.32, 1)` via `grid-template-columns: 0fr → 1fr` +
  opacity, with Framer `layout` on sibling pills so the row reflows without a
  hard jump. `prefers-reduced-motion` drops layout/duration to near-instant.
- The applied pill is `shrink-0` with a full, non-truncated title; siblings
  absorb the squeeze (`shrink` + `truncate`) so the selected title stays complete.
- Greeting stays quieter than a hero: about `22px` / `md:26px`, light weight —
  not `30px` / `36px`.
- Shuffle remains a separate quiet text control under the pill row.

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
- Constrain suggested accounts, categories, and tags to canonical ledger
  values before rendering them. UI polish does not make invented model values
  safe to write.
- Ledger-tag controls expose only the three user budget classifications. Backend
  workflow identity such as subscription, installment, card repayment, auto-post,
  settlement, or reconciliation belongs to `entry_kind` and
  `source_type/source_id`; never render those operational markers as Ledger-tag
  options or suggestion candidates.

## Prefill and Add-Value Pills

Use one shared dashed-pill language whenever a value is suggested but not yet
committed, or when a required value is still missing. Do not invent a second
“soft suggestion” chrome.

Solid filled meta pills (CSV sidebar Properties, CurrencyPicker solid, and any
status pill that must match them) use the shared token in
`review-detail/metaPills.tsx`:

```text
META_PILL_FILLED = border-[0.5px] border-black/[0.08]
```

When a new surface must match that outline depth, **read and reuse this token**
(or copy those exact classes). Do not approximate with `border-zinc-200`,
`border-black/[0.06]`, or a full `1px` zinc border.

### Prefill pill (suggested, unconfirmed)

| Property | Baseline |
| --- | --- |
| Shell | `h-6`, white background, `border border-dashed border-zinc-300` |
| Content | existing value (flag + ISO, account name, amount, …) at normal size |
| Trailing actions | confirm (`Tick02Icon`) then dismiss (`Cancel01Icon`) |
| After confirm | becomes the committed control (solid/ring language of that field) |
| After dismiss | becomes an empty dashed selector for the same field |

- Confirm commits the suggested value. Dismiss clears the suggestion and leaves
  the user in an explicit choose/add state.
- The whole pill remains the selector surface after dismiss; keep the dashed
  outline. Do not swap to a solid grey chip.
- Lower shell height by changing outer padding only. Do not shrink flag, text,
  or trailing icons just to make the pill look shorter.

### Add-value pill (missing value)

| Property | Baseline |
| --- | --- |
| Shell | `h-6`, white background, dashed zinc border (same as prefill) |
| Label | short action copy such as `Add currency`, `Add account`, `Add category`, `Add received amount` |
| Leading mark | when the field is currency, always show `CurrencyFlag` (empty code = grey placeholder circle) |

- Never use a solid grey fill for these empty states.
- Reuse one shared `AddValuePill` / `PrefillPill` primitive across CSV review,
  transfer settlement, and any future meta editors. Do not restyle each call
  site independently.

### Currency pill selector

- Prefer the shared `CurrencyPicker` `pill` variant with optional `dashed`.
- Empty state copy is `Add currency`, not `CCY` or a bare ISO placeholder.
- Always render the flag slot, even when no currency is selected.

## CSV Import Review Workspace

CSV import is a dense management surface that reuses Categories selection
geometry and Linear-style detail chrome. When the user says “use the category
page 1:1”, read the real Categories table implementation and reuse its
selection/header/gutter language; do not approximate with a similar-looking
table.

### Journey and chrome

- Shell breadcrumb owns session context: `CSV imports > filename` and, when
  open, `> Mapping`. Do not add a second in-workspace title header that
  repeats filename, row count, or status badge.
- Session stats (`To review` / `Included` / `Excluded` / `Duplicates`) live in
  the workspace header’s right slot, not in the review overview body.
- Account matching overview is a single horizontal pill row, not a vertical
  source→target list.
- Guided setup order (product invariant): **Accounts confirm → Categories
  confirm → Transaction review**. Do not send the user into transaction editing
  before accounts and categories are confirmed.
- Step eyebrow copy (`Step N of N · …`) is `text-[11px] font-normal
  text-zinc-500` on every confirm step (Accounts and Categories). Do not keep
  the older `text-[10px] font-medium` stack.
- Section group titles inside Accounts confirm (`Asset` / `Credit card`) are
  `text-xs font-normal text-zinc-500` (one step larger and one weight lighter
  than the previous `text-[11px] font-medium`).
- Accounts confirm selection menus (merge keep-target, account type, card
  network) are **label-less**: override shell to `pt-1 pb-1`. Do not leave the
  default `pt-2` title air after removing a section label.
- Accounts confirm cards support **click-drag paint select** across the Asset /
  Credit grids (pointerdown sets add/remove mode from the first card; drag
  paints that mode onto entered cards). Nested controls stay exempt via the
  interactive-target guard. While paint is active: mute card surface /
  selected hover shadows, and set `[&>*]:pointer-events-none` so nested
  controls never enter hover chrome. Clicking empty space outside cards, the
  merge toolbar, and portaled menus clears the selection.
- Account name inputs do **not** use a trailing mask/fade gradient; let long
  names hard-clip. Do not reintroduce `mask-image` fades on that field.
- Card hover is shadow-only (deeper elevation, no lift / no gray fill).
  Validation issues use a compact red `InformationCircleIcon` + tooltip
  (`side="right"`, tight padding) beside the field — not amber alert pills.
- Categories without a CSV category column offer named strategy trees with
  expandable previews. Categories present in the CSV open a confirm/edit tree
  step. Do not revive long keyword/character-extraction auto-categorization as
  a silent path.
- Categories confirm CTA aligns with the `CategoryTypeSection` bleed outer
  right edge (`max-w-4xl` + `-mr-16`), matching the tree scrollport — not the
  narrow content column alone.

### Review queue

- Reuse Categories checkbox geometry: hover-reveal checkbox gutter,
  checkbox-only multi-select, select-all, and bulk floating action bar. The
  row body opens its detail sidebar but must not toggle bulk selection; only
  the row checkbox hit region or the Select all checkbox changes selection.
- CSV review checkbox gutter is tighter than Categories: outer
  `pl-6 pr-6 lg:pr-8` (right edge aligns with the filter-bar collapse
  button), table `pl-10`, checkbox at `-left-8`, hover `-left-11 right-0`
  so the highlight covers the checkbox gutter but stops at the Include
  column (does not bleed into the right page margin). Bottom uses `pb-28`
  so the last rows clear the floating pills.
- Column order for the review queue: **Row → Confidence (bars only, no %) →
  Transaction → Account → Amount → Status → Include**. Account cells reuse
  `AccountCardPill` (`variant="account"`, `size="xs"`); transfers show source →
  destination pills.
- **Status** is readiness: a small progress ring plus `done/total` for checklist
  items satisfied vs remaining (date, amount, currency, account, type,
  **category for non-transfers**, transfer destination / FX when applicable,
  open review issues). WeChat-style files often have no category column — Status
  must still count missing category as incomplete. It is not the include/exclude
  gate.
- **Include** is the yes/no import gate only: `include` → check, `exclude` →
  minus, unset → blank (no amber dot / no Status semantics).
- **To review** tab + header count = Status incomplete and not excluded
  (`attention=incomplete` / `counts.to_review`). It is not `decision=pending`.
- Keep review status and transaction type as two combinable filter dimensions.
  `Expense` / `Income` use compact, cancellable pills beside the status tabs;
  filtering is server-side so totals and pagination remain truthful. Each type
  pill shows its count within the active status filter; facet counts ignore the
  active type selection so neither pill collapses itself to zero.
- AI resolution pills are a third combinable dimension:
  `Unprocessed` / `Resolved` / `Needs you` / `Failed`.
  `failed` must not bucket into `Needs you` — that filter is only
  `needs_user` + `stale`. Failed tab and queue row AI status both use red
  `Alert02Icon`; unprocessed keeps the hollow circle.
- Transient review request failures use the global Sonner toast. Do not insert
  error rows above the queue or shift the table when an action fails.
- Hide the queue/detail scrollbars visually (`scrollbar-hide`); keep scroll.
- The whole row is the click target for opening detail. Do not require clicking
  only the transaction name.
- Let the queue table fill the available column width (`w-full`, no
  `max-w-[1500px]` cap). Constrain individual column tracks so the full queue
  remains readable; allow horizontal scroll when needed rather than blowing out
  a single column.

### Persistent detail sidebar

- The row detail panel is a **persistent right sidebar**, not a floating
  overlay card. No in-panel close control. Collapse/expand via the toolbar
  sidebar button on the right of the row filters; place `Mapping` immediately
  to its left. Animate width like the app sidebar (`duration-300 ease-in-out`);
  keep the panel mounted while collapsed (`w-0` + `aria-hidden`) so the queue
  can grow full-width. Selecting a queue row while collapsed re-opens the
  sidebar. Empty state: `No row selected`. When collapsed, keep the
  approve/continue pill on the queue column.
- Prefer Linear-style property chrome: small section titles, icon + label/value
  rows, no bordered property table, full-width primary actions.
- Recurring series review reuses the same shell as CSV transaction edit
  (`TransactionReviewDetailShell` + `DetailPropertyRow` + meta/pill fields).
  No uppercase eyebrow, no bordered form grid, no separate footer chrome —
  Properties / Actions sections and pill selects/inputs only.
- Do not show the CSV row number in Properties; the queue Row column already
  owns that identity. Keep the detail header as confidence bars (no %, left of
  title) + title + readiness ring; do not also list Confidence as a Properties
  row.
- Status beside the title is the same readiness ring as the queue Status column;
  do not also list it as a Properties row. Include/exclude stays in the decision
  actions, not as a title glyph.
- Transfer accounts render as one Properties row labeled `Accounts`, with source
  and destination on one line separated by a sharp arrow icon. Resolved accounts
  use `AccountCardPill` (same as the queue Account column). Do not stack
  `From account` / `To account` as two heavy rows.
- Category is its own section below Properties for non-transfers. Render the
  selected path with `CategoryTreeMarker` / `CategoryTreeChildConnector` when
  it has multiple levels. A directly assigned parent is already complete and
  must not render a required-child placeholder.
- Keep the assigned path in the same filled pill language. The selected
  category pill owns edits whether it points to a parent or a child.
- Related / duplicate matches get their own bottom `Related` section, only when
  relevant. Each item must name the concrete match (CSV row number and/or
  ledger transaction summary). Do not stop at “Possible match”.

### Review section is display-only

- Every fixable issue’s action entry lives on the field itself in Properties /
  Category / settlement meta (dashed add/prefill pills, currency picker,
  account/category assign).
- The Review list shows unresolved issue text only. **No buttons on the right
  of Review rows.**
- AI required-input warnings are rows in the same Review list as backend issue
  flags. They reuse the list's full width, icon/text columns, row height, and
  vertical rhythm; a dashed outline may distinguish the AI state but must not
  create an intrinsic-width nested card or a separately spaced warning stack.
- After the owning field is fixed, that review item disappears automatically.
- Do not redirect row-level fixes (set currency, map received amount, change
  account/category) into a blank or generic File setup page. File setup is for
  file-level mapping only.

### Floating action pills

Pagination, bulk actions, and stage confirm/continue are floating pills
(`CsvImportConfirmPill` / review approve pill) — **not** sticky footers with a
top border. Mapping / Accounts / Categories / Review all share this chrome:

- Outer shell: `absolute bottom-6 right-6`, soft layered shadow +
  `bg-white/95 backdrop-blur-xl`, no heavy `border-zinc-200` frame. Shell
  `gap-1` only between count and CTA — do not add extra `mr-*` on the count
  `<p>`.
- Left slot: stage count / status. Right slot: primary CTA (`h-7`
  `rounded-full`) with sharp `ArrowRight01Icon`.
- Count copy by step:
  - Mapping → `N map(s)` (currently assigned roles / mapped columns)
  - Accounts → `N account(s)` (survivor ledger accounts after merges)
  - Categories → `N categor(y|ies)` (nodes in the confirm tree)
  - Review → remaining / ready status copy (unchanged)
- Count icon by step:
  - Mapping / Accounts / Categories → green `CheckmarkCircle01Icon`
    (`text-emerald-500`)
  - Review → keep its own status icons inside the count label (amber alert /
    emerald ready tick / etc.); do not double-stack `countIcon`
- Optional secondary action (e.g. Mapping `Back to row review`) sits left of
  the count as an outline `h-7 rounded-full` control inside the same shell.
- Scrollports on confirm steps use bottom padding (`pb-24`) so content clears
  the floating pill. Selection bulk bars (merge / category / review) sit
  above the confirm pill at `bottom-20`.
- Inner controls on bulk menus: thin `0.5px border-black/[0.08]` edges — the
  same solid depth as CSV sidebar filled meta pills (`META_PILL_FILLED`). Do
  not invent lighter guesses (`border-zinc-200`, `border-black/[0.06]`, or a
  full `1px` zinc outline) when matching that language.
- Bulk Actions icon stays small (`~10px`). Bulk menu covers: edit category,
  edit account, bulk include/exclude. Empty option lists should guide the
  user to add accounts/categories, and CSV create proposals appear as
  selectable options (with a quiet `New` badge) when the ledger is empty.

### Committed receipt

- After commit, center the receipt block in the scrollport (`min-h-full` flex
  column + `justify-center`), same centering posture as Mapping.
- Render Excluded / Duplicates as two compact `MetricCard` tiles (default
  layout, tight padding — not `layout="kpi"`’s fixed 82px height), not a
  hairline `dl` strip.

### Mapping canvas

- Column mapping is the page-centered hero of Mapping: large title, short
  supporting line, and the mapping grid vertically/horizontally centered in the
  scrollport (`min-h-full` flex column + `flex-1 justify-center`). Do not nest
  it inside the secondary `max-w-3xl`/`max-w-4xl` questions strip.
- Center of the canvas: editable Vestry field pills (one per source column).
- Below: uploaded file preview of the first five rows, fading out toward the
  bottom.
- When preview rows are unavailable, show a centered **status pill** under the
  canvas — not bare muted paragraph text: left yellow `AlertCircleIcon`
  (`text-amber-500`), transparent background, solid outline matching CSV
  sidebar filled meta pills exactly (`border-[0.5px] border-black/[0.08]` from
  `META_PILL_FILLED`). Do not guess a different border opacity or thickness.
- Each source column has a quiet vertical hairline connecting preview → Vestry
  field (line only, no arrowhead).
- The preview header underline is one continuous rule across the canvas, not a
  per-column border segment. Horizontal overflow uses soft **left/right white
  fades** (not a hard clip edge), matching the preview’s bottom fade.
- Users remap by changing the Vestry field pill above a column. The pill menu is
  a Vestry selection **cascade** (`ColumnMappingPicker`): root is only NavRows
  per role group — **Details · Money · FX · Account · Category type** (no
  standalone `Not imported` row). Unchecked = not imported; the trigger label
  still shows `Not imported` when empty. Re-clicking the active (checked) field
  clears the mapping. Selecting a field does **not** dismiss the menu — only
  an outside click does, so users can map several columns without reopening.
  L1 labels must not collide with a child field name
  (`Amount` is a Money child, not a group). Account holds ledger account +
  transaction type. **Category type** is a three-level branch (same sibling
  `VestrySelectionMenuCascade` + `stackIndex` pattern as transaction
  main-filter): L2 = **Multiple category** (NavRow) + **Single category**
  (maps `category`); L3 under Multiple = **Parent category** + **Leaf**
  (`category_parent` / `category_child`). Other groups keep a flat L2 field
  list with **no** section title and label-less cascade padding (`pt-1`). Roles
  already mapped on another column stay disabled with muted label + a **faded**
  check (`text-zinc-300`); the current column’s selection keeps the normal dark
  check. L1 NavRows show a right-side summary like the transaction main-filter
  category rows: blank when none mapped in that group, the field label when one,
  otherwise `N selected`. Do not restore a tall flat scroll list of every role.
  Keep required questions / FX settlement controls in a quiet strip above the
  canvas.
- Do not repeat a second in-body `Mapping` title when the breadcrumb already
  shows Mapping; the hero heading is `Column mapping`. The approve-pill entry
  and breadcrumb label are `Mapping` (not `File setup`). Confirm CTA is the
  shared floating pill (`Save mapping`, not `Save mapping and reanalyze`);
  count shows how many columns are currently mapped.

### Assignment options

- Account and category pickers in review/bulk must include CSV-derived create
  proposals (`proposal_key`) as first-class options when the ledger has no
  matching entities. Do not leave the menu empty on a fresh ledger.

## Account Detail and Financial Tables

Account pages should share one financial table language across asset types.
Credit-card polish is not a card-only theme.

- Recent Transactions on Account detail reuses the CSV import review **queue +
  persistent right sidebar** interaction 1:1. Shared chrome lives in
  `components/transactions/review-detail/` (`TransactionReviewDetailShell`,
  `DetailPropertyRow`, meta pills, `CategoryPathPreview`). CSV `RowDetail` and
  `AccountTransactionDetailSidebar` both compose that shell — do not fork a
  second property panel. Row click opens the sidebar; do not use a modal Dialog
  for review. Collapse via the toolbar sidebar control only.
- Account detail and Overview activity share one semantic HTML table: column
  headers and rows must live in the same `<table>` / `<thead>` / `<tbody>`, not
  parallel CSS grids or ARIA table fragments. Header rows scroll with the
  activity and must not be sticky; use `text-xs` header labels. Do not insert an
  intermediate overflow container between the table and its owning scrollport.
- On Account detail, hover, active, and selection backgrounds retain the queue
  gutter bleed (`32px` left, `24px` right). The bleed ends at the list pane when
  the persistent detail sidebar opens; it must not be clipped to the table
  columns or extend underneath the sidebar.
- Use the polished credit-card activity table as the baseline for ordinary
  asset-account tables: the same header density, row height, divider weight,
  hover tone, numeric alignment, empty state, and action placement.
- Let account type change the fields and semantics, not the surrounding table
  craftsmanship. Cash, bank, investment, and card pages must not look like
  separate generations of the product.
- Use `MoneyParts` for account balances, transaction amounts, statement totals,
  limits, and summary values. Do not hand-build a second currency/decimal
  treatment in Account detail.
- Balance reconciliation opens with one New balance input prefilled from the
  account's current balance at the currency's native precision. Render that
  untouched original value in muted text, then use normal input text after the
  user edits it; do not place a second Current balance number beside it.
- In the reconciliation header breadcrumb, keep the Reconcile context pill and
  render the current account as the trailing `VestryAccountPill`; the dialog
  title remains accessible-only rather than a second visible breadcrumb label.
- Keep amount columns right-aligned and tabular. Currency flags and ISO codes
  remain subordinate to the amount rather than becoming standalone columns
  without a financial value.
- Preserve consistent table-side padding and the first meaningful data-column
  alignment between account overview and detail pages.
- The Accounts roster remains one semantic `<table>` with interactive column
  headers. Account, Last activity, Currency, Balance, and Limit all support
  ascending/descending sorting within each account-type group and expose the
  active direction through `aria-sort`.
- Avoid decorative emerald/rose strips for assets versus liabilities. Semantic
  color belongs to trend or exception signals, not to permanent table chrome.
- Credit-card statement lifecycle pills remain neutral. `open`, `finalized`,
  manually closed, paid, or other lifecycle states use label/icon hierarchy,
  not permanent emerald/rose fills; reserve those colors for financial trend
  direction and real exceptions.
- Statement details open through the shared breakdown dialog. Do not reintroduce
  a hover-only statement inspector for material balances or settlement detail.
- When a page contains account summary and activity, do not wrap the activity
  table in another redundant card merely because the summary uses a bounded
  surface.

### Accounts page summary KPI row

`AccountsSummaryKpiRow` is four compact `layout="kpi"` cards, left to right:

| # | Label | Value | Footnote |
| --- | --- | --- | --- |
| 1 | Net worth | `metrics.net_worth` | MoM % when present (trend color) |
| 2 | Cash | liquid assets | `% of net worth` when computable |
| 3 | Liabilities | `total_liabilities` (abs magnitude) | `% of assets`, or `No liabilities` |
| 4 | Accounts | `accounts.length` | `N assets · M liabilities` |

- Do **not** put Burn or Runway in this row. Those belong to denser analytics
  surfaces (e.g. category matrix), not the Accounts overview strip.
- Keep money values on `MoneyParts` with reporting-currency precision.

## Empty States and Icon Dual-Tone

Empty states share one quiet icon language: Hugeicons at `size={20}`, short
normal-weight `text-zinc-500` copy, optically centered in the content column
(`flex-1` + `justify-center`, slight upward bias such as `pb-[18vh]` when the
column is tall).

First distinguish **true empty**, **filtered empty**, **loading**, and **error**.
They are different product states and must not share one fallback paragraph:

- True empty explains the first useful action and may render one compact CTA.
- Filtered empty explains that the current filters have no matches; it never
  offers a create/add CTA that changes the underlying dataset.
- Loading preserves the real card/header geometry and replaces only data-owned
  content with skeletons or muted placeholders. Do not fade an entire card or
  show true-empty copy before loading settles.
- Error uses `VestryStatusPill` with an alert icon; use a full-width warning
  pill for page errors and a centered compact pill inside a card for local
  errors. Do not leave bare red `API Error 500` text floating in a card.

| Surface | Icon | Dual-tone |
| --- | --- | --- |
| Transactions filtered empty | `FilterMailIcon` via `EmptyFilterIllustration` | top + bottom bars `#D4D4D8`; middle `#3F3F46` |
| Transactions period empty | `TransactionIcon` | single tone `text-zinc-500` |
| Overview / net-worth trend empty | `Chart03Icon` | axes `#3F3F46`; polyline `#D4D4D8` |
| Installments true empty | `CreditCardIcon` | single tone `text-zinc-500` |
| Installments filtered empty | `EmptyFilterIllustration` | same as transactions filtered |
| Subscriptions true empty | `Calendar03Icon` | single tone `text-zinc-500` |
| Subscriptions filtered empty | `EmptyFilterIllustration` | same as transactions filtered |
| Subscriptions calendar day empty | `Calendar03Icon` | single tone `text-zinc-500` |
| Goals true empty | `Target02Icon` | single tone `text-zinc-500` |
| Memory true empty | `BookOpen02Icon` | single tone `text-zinc-500` |
| Memory filtered empty | `EmptyFilterIllustration` | same as transactions filtered |

- Installments, Goals, and Subscriptions with zero domain rows render the true
  empty state as the page's primary body. Skip KPI strips, filter pills,
  calendars, rosters, and other data-only chrome until the first row exists;
  leaving a dashboard of zeros above the CTA weakens the empty journey. Keep
  the workspace header and its create action, then center the empty stack in
  the remaining pane (`min-h-full`, `flex-1`, `justify-center`, light upward
  bias such as `pb-[18vh]`).
- Automations true empty keeps more vertical breathing room than a compact list
  message and includes `Create automation`. Its filtered/search empty uses the
  filter illustration and omits that CTA.
- Accounts cash-flow-by-category true empty centers `TransactionIcon`, short
  copy, and `Add transaction` inside the entire chart/content region below its
  section label—not at the top edge. Overview trend true empty follows the same
  add-transaction journey with `Chart03Icon`.
- Memory true/filtered empty remains inside `VestryCard`, uses the icon table
  above, and centers its content. True empty includes `New memory`; filtered
  empty does not.

- Hugeicons only tints paths that carry `opacity` as `secondaryColor`. Mark the
  secondary stroke(s) with `opacity: 1`, then set `primaryColor` /
  `secondaryColor` and `disableSecondaryOpacity`. Do not rely on a raw `stroke`
  override — `HugeiconsIcon` overwrites it with `currentColor`.
- Do not ship large custom SVG empty art for these surfaces unless product
  explicitly asks. Prefer the matching Hugeicons glyph.
- Filtered empty copy stays normal weight (`font-medium` is reserved for denser
  chrome). Period empty may keep Add transaction; filtered empty must not.
- True-empty stacks with a CTA reuse the transaction / installment grammar:
  `size={20}` icon · title `text-[13px] tracking-[-0.01em] text-zinc-500` ·
  optional support line `text-zinc-400` · `h-7` outline button
  (`rounded-[8px]`, `text-[12px]`, `PlusSignIcon` at `14px`). Do not use
  `text-sm font-medium text-foreground` titles or the shared `Button`
  outline for these empties.
- Compact picker/list empty copy is centered and vertically tight. Use the
  equivalent of `text-center py-1.5` for a one-line result such as
  `No accounts found.`; do not leave `py-3` above and below a single line.

## Beta Feedback and Diagnostics Settings

Beta settings explain a user choice; they are not an observability vendor
configuration screen.

### Copy and privacy explanation

- Lead with one short benefit sentence such as `Help us improve Vestry by
  sharing anonymous usage and crash diagnostics.`
- Write option descriptions in user language: what is shared, why it helps,
  and what is excluded. Do not expose vendor names or implementation labels
  such as `allowlisted events`, `scrubbed stacks`, or `session recording` in
  the default UI.
- State meaningful exclusions directly: financial data, conversations, screen
  contents, and local files are not included.
- Remove legal/process filler that does not help the immediate decision, such
  as generic cross-border beta-service processing copy, when the user has
  explicitly chosen not to show it on this surface. Required policy detail
  belongs in the linked privacy notice, not as ambient settings prose.
- Privacy / diagnostics page subtitle must **not** name hosting regions
  (EU, Germany, etc.) or vendor geography. Keep the choice local and
  product-facing: what may leave the device, what stays local.
- Keep each option description to one or two plain-language sentences. Do not
  make users decode telemetry architecture before enabling a toggle.

### Layout and controls

- Use the same bounded settings-group language as Profile: one calm rounded
  container, consistent left label/description alignment, and right controls.
- On this compact settings surface, explanatory option/action copy is supplied
  by the info icon immediately beside the title (`SettingsRowTitle`) and shown
  in its tooltip. Do not also render the same explanation as a persistent
  paragraph below every title. Dynamic queue counts may remain visible.
- Do not add redundant outer cards around a settings group.
- Analytics and crash-report options may read as two clean rows without extra
  top and bottom separators when the container boundary already groups them.
- Keep switches visually light. Remove thick black selected/focus frames while
  preserving a restrained keyboard-visible ring.
- A switch's solid track communicates the committed on state. Do not add a
  second selection outline around the entire switch.
- Keep option rows tall enough for readable descriptions, but do not inflate
  the switches or give them a separate control column card.
- Feedback submission, anonymous installation ID, and queued-feedback status
  should use the same setting-row grammar and compact right-side buttons.
- Those right-side actions use intrinsic-width `Button variant="outline"
  size="sm"`; do not keep separate local width/radius styles for Send feedback,
  Reset ID, and Refresh.

## Vestry Intelligence Motion

Use Vestry brand motion to communicate active intelligence without adding a
generic spinner. Prefer restraint: animate only when it prevents a jarring
layout jump or confirms a rare/occasional state change (Emil Kowalski gate —
frequency, purpose, speed under 300ms for UI, function over decoration).

### Active filter chip enter / exit

When `TransactionActiveFilterChips` mounts or the last chip clears:

| Phase | Motion |
| --- | --- |
| Enter | `height: auto`, `opacity: 1`, `y: 0`, `blur(0)` — ~200ms ease-out `[0.23, 1, 0.32, 1]` |
| Exit | `height: 0`, `opacity: 0`, `y: -4`, `blur(3px)` — ~180–200ms ease-in `[0.4, 0, 1, 1]` |
| Reduced motion | Short fade only; no blur / translate |

- Animate the chip row wrapper (`overflow-hidden`) so the journal below slides
  up with the collapsing height instead of teleporting.
- Purpose: **preventing a jarring change**. Do not add decorative bounce.

### Idle state

- Label the row `Quick suggestions`; do not use `Details` or `Vestry
  Intelligence` for this transaction-composer surface.
- Use `BulbChargingIcon` in a `16px` visual box beside the label, with a compact
  `6px` gap between icon and text. At rest, keep the full bulb in the restrained
  zinc-gray tone.
- Keep `Quick suggestions` at `13px`, normal weight, and a restrained zinc
  tone.

### Active matching state

- Keep the bulb outline static. Pulse only the charging filament and the two
  base strokes between the idle gray and a deeper zinc tone; do not pulse,
  rotate, or redraw the outer bulb silhouette.
- Shimmer `Quick suggestions` only while the matching request is actually in
  flight. Reuse the ChatPage `Shimmer` component and keep text width stable
  between idle and active states.
- Stop both the bulb pulse and shimmer immediately when matching settles,
  becomes ineligible, or errors. Candidate pills may then appear beside the
  stable label.
- Respect `prefers-reduced-motion`: show the static muted bulb and stable text
  rather than substituting another continuous animation.

## Settings and Profile Decisions

Treat these as the accepted baseline from the July 2026 settings pass:

- Place Personal details first on Profile.
- Remove the redundant outer Profile card; keep only the avatar and the name/username field group.
- Show avatar editing through hover blur plus centered edit icon.
- Remove the black focus frame from Profile name fields; retain a restrained accessible focus state.
- Move AI provider keys to their own settings page.
- Keep AI model selection on a separate `/settings/ai-models` page — never mix model pickers into the API-key page.
- AI models page is catalog-driven: group by product surface, one row per
  **settings** ModelSlot, right-side control is `ChatModelEffortPicker` with
  `SETTINGS_MODEL_PROVIDERS` (GLM 5.2 / 5.1 / 4.7 Flash / 4.7 FlashX plus
  DeepSeek V4 Flash Vision / Pro — same cascade as ChatInput, not shadcn `Select`),
  optional enable switch when the slot supports it, single footer Save.
- Do **not** show Default chat model / `chat_default` on AI Models. Chat turn
  model lives only in ChatInput. Backend may keep the enum as a legacy id that
  load/save ignore.
- Keep GLM 4.7 Flash / FlashX in settings + routing defaults for side tasks;
  narrowing Chat to 5.1/5.2 must not delete those options or their config.
- Settings header subtitles are full-width (no `max-w-xl` / `max-w-2xl`).
- Remove per-key helper descriptions, `Configured`, and `Remove` copy from the default key list.
- Represent a persisted key with a check icon rather than `(saved)` text.
- Consolidate provider-key saving into the page footer, matching Profile.
- Use the same title, short description, and shell for Skills and Memory.
- Keep internal Dream-profile consolidation skills out of the user-facing Skills list.
- Keep settings backgrounds white and avoid unnecessary colored shells.
- Successful Profile saves use the global Sonner toast. Do not insert
  `Profile updated.` as an inline row that changes page geometry.

### Profile field geometry

- Personal-detail rows are compact (`px-4 py-3`) and their controls use the
  shared `h-8`, `rounded-[9px]`, `text-[13px]` form language. Do not restore
  the earlier tall rows or `h-10`/`h-11` fields.
- Display name, username, and time zone are content-adaptive on desktop with a
  safe minimum and `max-w-full`; do not hard-code one broad shared width. The
  full row remains responsive on small screens.
- Time zone displays offset + visible location on one safe-line-height row.
  Reporting currency keeps its earlier compact intrinsic width and remains
  `flag + ISO`; changing the outer row radius/spacing must not stretch its
  selection trigger across the control column.
- Remove ambient helper paragraphs under Time zone and Reporting currency when
  the labels are self-explanatory. Keep only actionable availability or
  validation errors.

### Memory and Dream profile

- Place the Dream profile preview immediately below the Memory page intro and
  above memory-type filters. The whole `VestryCard` is the link to Dream detail;
  do not add a separate `Open profile` label/action inside it.
- The preview title comes from the Dream profile response. Do not hard-code a
  second `Dream` title; preserve the compact `text-sm` title size even when the
  returned title is longer.
- Use `BookOpen02Icon` for Dream in the preview, Chat account menu, and other
  Dream entry points. Memory workspace header icons must match the Memory
  sidebar route icon under the shared workspace-header rule.
- Cap the Dream preview height (`max-h-44` class of limit). When real markdown
  exceeds the preview, crop the bottom with a white gradient so the card reads
  as a preview rather than an arbitrary truncation.
- Dream-unavailable and memory-load errors render as centered
  `VestryStatusPill` content inside `VestryCard`, with deliberate vertical
  breathing room. Do not leave warning copy naked or left-aligned in the card.
- Dream document typography is the app scale, not a private editorial scale.
  The profile title uses `vestry-type-display` (26 / 450 / −0.02em), the same
  role as a Goal name. Body, lists, and `h1`–`h3` use `answerPresentation`
  (`vestry-type-normal` / `vestry-type-title`). Do not keep a 16/20/24 +
  `font-semibold` / `tracking-tight` Dream-only voice.
- Put the compact refresh icon immediately left of `New memory`. The visual
  glyph is smaller and lighter than the button hit target; it must not compete
  with the primary action.

### Reporting-currency selection

- Reporting currency uses the shared `CurrencyPicker` +
  `VestrySelectionMenuContent`; the old generic `Combobox` / `Command` surface
  is not a second supported system.
- The searchable currency menu is a single priority-ordered flat list. It
  has no `Your currency`, `Popular currencies`, or `All currencies` titles and
  no group separators.
- Rows use the shared leading-icon Option variant: circular flag, ISO code,
  muted currency name, and the standard trailing check column. Do not fork row
  height, radius, or selected wash inside `CurrencyPicker`.
- Search stays fixed above the scrolling options. Apply the accepted
  `-mx-3 px-3` + default Option-bleed pair so left/right hover radii are never
  clipped by `overflow-y-auto`.

### Time-zone field and map dialog

- The Profile time-zone field opens `TimezoneMapSelectDialog`, which keeps the
  open-source `react-timezone-map-select` map implementation. Customize it at
  the Vestry integration shell; do not fork or rewrite the library map.
- The city selector is the searchable Vestry selection variant. Sort its
  options A-Z by the visible `Country / City` label; the UTC offset does not
  determine ordering.
- In each option, `UTC±HH:MM` follows the city name inline. Do not push the
  offset into `VestrySelectionMenuOption.value` as a far-right column. The
  right edge belongs to the selected check.
- The selected trigger keeps offset and city in one `flex items-center` line
  with a safe text line-height (currently `leading-4`). Never use
  `leading-none` inside a clipped/truncated label; it cuts glyph tops and
  bottoms.
- Keep the selector compact (`h-8`, approximately `320px` maximum width) and
  make its popover match that width.
- The map package ships `viewBox="0 0 800 320"` with intrinsic side air. In
  Vestry, crop it at the integration layer by centering an approximately
  `112%`-wide SVG (`-6%` left offset) inside `overflow-hidden`; soften both
  crop edges with narrow, pointer-transparent white fades. Do not modify
  `node_modules`.
- Dialog hierarchy is intentionally quiet: `14px` medium title, compact
  description-to-field spacing, no separator below the header, and no
  separator above the footer.
- Footer actions use system buttons at `size="sm"`: Cancel is white
  `variant="outline"`; Use time zone remains dark primary. Neither needs an
  icon.

### Automations model + memory chrome

- Navigating from the Automations roster into a detail, or between detail IDs,
  must keep the two-pane shell mounted. Seed the detail query from the matching
  cached roster item and refresh in the background; do not replace the page
  with a full-width `Loading automation…` state when target list data exists.
- Automations create/detail reuse `ChatModelEffortPicker` with the **chat**
  catalog (GLM 5.1 / 5.2 only). Effort options cascade from the selected model;
  do not offer xAI / Gemini / 4.7 on this surface unless product expands Chat.
- Do not split Model and Effort into two independent menus after the connected
  cascade exists.
- Optional Memory section on automation forms is **collapsible**: chevron right
  when collapsed, chevron down when expanded. Default collapsed is acceptable
  when memory is secondary to schedule / model.
- Manual automation setup lives in routed workspace create/edit pages, not a
  modal editor or client-side grant-review step. The server owns capabilities,
  grants, and expert identity.
- Persist verifier-approved result `title`, `summary`, full text, and document
  identity as the Automation run result. Overview expert cards render that
  stored result, never a session-history preview or transient answer draft.
- Sort result-bearing experts by latest run `updated_at` and preserve stable
  card identity across refresh. Verification failure or no-result state must
  not display stale content as the latest verified result.

## AI Usage Activity Page

AI usage is a settings-adjacent activity surface: period filter, chart, and a
paginated request table. Treat filters as one query contract for every widget
on the page.

### Copy and chrome

- Page subtitle: one product sentence about token activity across surfaces.
  Do **not** add a second sentence about prompts/responses never being stored
  unless the user restores that reassurance.
- Drop marketing blurbs above the request table (e.g. “Recent requests”
  helper paragraphs). The table heading and filters are enough.
- Header subtitle uses the shared full-width settings subtitle rule.

### Period filter ownership

- One `PeriodSelector` (same language as Transactions / Overview) owns the
  date window for **totals, daily chart, and the requests table**.
- Changing the period must refetch / filter the request list with the same
  `start_date` / `end_date` as the summary — never leave the table on an
  unfiltered “latest N” while the chart respects the period.
- Summary KPI comparisons come from `/ai/usage` for the immediately preceding
  equal-length period. The browser does not rebuild prior totals or calculate
  percentages; it renders only the returned percentage and direction arrow.
- Prefer stale-while-revalidate on period change so the chart/table do not
  flash empty. Chart domain bounds come from the loaded response, not from a
  cleared local placeholder.

### Pagination and rows-per-page

- Do not default the table to a large dump (e.g. 50 rows) without a pager.
  Page size is an explicit control (Vestry selection menu — same language as
  session Group / tag filter, not a one-off Select).
- Table footer outside the bottom-right of the grid: **Previous · Page X of Y ·
  Next**. Disable Previous on page 1 and Next on the last page.
- Row count on the current page follows the selected page size; further rows
  require paging, not infinite scroll on this surface.
- Model column should surface effort-bearing labels where relevant
  (`glm-5.2-max`, `glm-5.2-none`, …) so the table matches the composer’s
  explicit mode ids.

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
  (Chat `@` + transaction Account picker) — do not rebuild a custom Option +
  `AccountNetworkMark` layout in either consumer.
- Committed account identity pills render through **`VestryAccountPill`**. The
  component owns the network mark, name, masked last four, visible shell, and
  compact size variants; Chat mentions use its `inline` size instead of local
  height/font/hover overrides. `AccountCardPill` is a compatibility export for
  existing consumers, not a second implementation.
- Card-network assets render through **`CardNetworkLogo`**. It owns transparent
  source geometry, painted bounds, intrinsic ratio, and antialias safety bleed;
  consumers request a painted height and never add per-network width/height
  patches. Use the Storybook blur/bleed audit in
  [Card-network logo optical normalization](#card-network-logo-optical-normalization)
  before promoting optical offsets into the shared renderer or pill metrics.
- `VestrySelectionMenuContent` must set `p-0` then its own `px` / `pt` / `pb`.
  Consumers that omit a section label (Model · Effort, transaction Type /
  Account / Date, Chat `@`) tighten with matching `pt-1 pb-1`. Do not paper
  over Popover `p-4` with a lone `pt-*`.
- Caret-anchored menus (Chat `@` mention) use `VestrySelectionMenuShell` + the
  shared `vestrySelectionMenuShellClassName` — same surface tokens as Content,
  without Radix Popover. Do not invent a third card chrome for mentions.
- Category assignment is `CategoryPicker` on VestrySelection (search +
  separator + NavRow cascade). Transaction Type / Account / Tag / Date menus
  are also VestrySelection — not `Command`. See
  [Category picker and caret-anchored selection](#category-picker-and-caret-anchored-selection)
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

## Implementation Workflow

1. Read the actual page, row, shared primitive, and state owner before proposing classes.
2. Inspect the screenshot for relationships: alignment, containment, hit region, and state. Do not infer exact CSS from pixels alone.
3. Identify the owning layer: shell, toolbar, table grid, tree primitive, row, direct control, or state controller.
4. State the invariant before editing, for example: “the 44px calendar cell owns
   interaction, while the 28px inner circle owns selection color.”
5. Reuse the named source pattern or extract a shared component before tuning offsets.
6. Implement the smallest coherent change. Avoid unrelated spacing changes in dirty files.
7. Model non-binary interaction states explicitly. Use checked/indeterminate/unchecked rather than styling partial selection as checked.
8. Add or update a targeted test when changing state, URL behavior, shared geometry, accessibility, or a repeatedly regressed visual invariant.
9. Run the smallest relevant Biome/Vitest checks plus `git diff --check`.
10. Do not run browser or desktop automation without explicit authorization. If not authorized, state that visual verification was not performed.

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
6. Convert repeated visual feedback into a regression assertion when the DOM
   exposes a stable invariant, such as one shared menu primitive, no native
   range background class, endpoint-only solid highlights, or a connector that
   overlaps cell seams.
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

Before closing a Vestry frontend design task, check the relevant items:

- [ ] The page uses the correct settings shell or full-width data shell.
- [ ] Ledger workspace headers are `45px`, have no bottom separator, and reuse the shared left inset / drag-region contract.
- [ ] Header title icons match their sidebar routes; header actions reuse system button geometry rather than page-local sizing.
- [ ] Accounts, Goals, Subscriptions, Installments, and Overview use `vestry-page-container` without an extra width/padding wrapper.
- [ ] Title, description, toolbar, header, and data columns share intended alignment.
- [ ] No redundant outer card or card-inside-card hierarchy was introduced.
- [ ] Surface ownership is explicit: `VestryCard` for soft content cards, `MetricCard` for metrics, `VestryLightDialogContent` for lightweight pickers, and `WorkspaceFormDialog` for dense create/edit forms.
- [ ] Primary, secondary, and footer actions use the shared `Button` variants and sizes; no consumer recreates button height, radius, border, or disabled styling locally.
- [ ] Selection triggers, search fields, and warning/info pills use `VestrySelectionPill`, `VestrySearchInput`, and `VestryStatusPill` instead of page-local lookalikes.
- [ ] Neutral containers stay white/transparent; color communicates real state or category identity.
- [ ] Unselected hover remains neutral gray; semantic color appears only for a committed selected state.
- [ ] Hover surfaces correspond to the actual actionable region.
- [ ] Moving across gutters does not create hover dead zones.
- [ ] Focus remains keyboard-visible without a heavy black frame.
- [ ] Small visible icons retain adequate hit areas.
- [ ] Every icon and brand mark is free of redundant outer containers; an actionable icon is a direct child of its real button/link, with no nested decorative tile.
- [ ] Expand arrows, category markers, and ellipsis actions do not gain unwanted outer hover containers.
- [ ] Adjacent selected rows merge without seams or repeated radii.
- [ ] Partial parent selection renders a neutral minus and `aria-checked="mixed"`.
- [ ] Parent selection uses the complete ID-based subtree.
- [ ] Tree rails are centered, compact, rounded, and end exactly at the last child.
- [ ] Editable row controls do not change row height.
- [ ] Search/select widths and custom arrow offsets match the accepted toolbar geometry.
- [ ] Settings rows use compact `h-8` controls and intrinsic action widths; explanatory copy lives in the title-adjacent info tooltip unless it is dynamic state.
- [ ] Profile display name, username, and time zone are content-adaptive and responsive; reporting currency remains an intrinsic compact picker rather than stretching across the row.
- [ ] Active filters name the real category and can be cleared without losing unrelated URL state.
- [ ] Manual transaction creation opens as a focused modal and does not restore a persistent page-level quick-add form.
- [ ] Transaction create and edit render the same composer and dialog shell; edit only changes prefilled state, contextual copy, and mutation.
- [ ] Expense and income use the accepted `480px` dialog height; transfer may expand to `672px` without compressing Description.
- [ ] The shared transaction dialog has no zoom or directional slide animation.
- [ ] Header, financial surface, Description, suggestions, pills, and footer share the same horizontal inset in every transaction type.
- [ ] Description is a flexible textarea occupying the whole region between amount and suggestions; there is no inert editor-like whitespace.
- [ ] Transfer uses one outer financial container with two internal sections; it does not render two stacked cards or nested card shells.
- [ ] Transfer account pills sit beside small `From`/`To` labels, use the shared compact account identity, and do not repeat `From account`/`To account` inside.
- [ ] Transfer omits available-balance and `Actual amount credited to …` helper rows from the default surface.
- [ ] Cross-currency transfer shows a real live quote in the divider and prefills the untouched receiving amount without overwriting manual edits.
- [ ] The amount currency pill remains isolated from breadcrumb and metadata-pill tuning.
- [ ] Compact metadata pills use a `26px` visible shell while preserving internal content size and an approximately `40px` hit region.
- [ ] Selected accounts use the network-logo, account-name, and masked-last-four pill language.
- [ ] Card-network marks render through `CardNetworkLogo` with transparent
      assets, measured painted bounds, preserved intrinsic ratio, and no
      per-consumer network size patches.
- [ ] XS / SM / Inline account pills derive typography, padding, gaps, logo
      painted height, and approved optical corrections from one SM metric set.
- [ ] Logo optical review distinguishes transparent renderer safety bleed from
      the red Storybook diagnostic bleed; neither Gaussian blur nor the red
      layer ships in product UI.
- [ ] Storybook optical audit blurs artwork/copy directly, scales blur by pill
      size, exposes the complete halo without frame clipping, and provides a
      crisp-state toggle before approval.
- [ ] Transaction Account / Chat `@` menus use `AccountVestrySelectionOption` (mark · name · last4); no trailing `MoneyParts` on those menu rows. Balance-led tables may still put `MoneyParts` on the right.
- [ ] Long transaction pickers retain wheel, trackpad, touch, and keyboard scrolling without moving the dialog behind them — and **never** clip Option `-mx-2` hover wash (scrollport `-mx-3` + `px-1`, rows `mx-0 w-full`).
- [ ] Every scrolling Vestry selection uses one complete accepted pair: `-mx-3 px-1` + `mx-0 w-full`, or `-mx-3 px-3` + default Option bleed.
- [ ] Category parents open right-hand submenus; parent and child IDs are both writable, and search results show full paths.
- [ ] Transaction Type / Account / Tag / Date + `CategoryPicker` / Chat `@` use VestrySelection (not Command); category search is transparent + inset separator; Type / Account / Date / category root / Chat `@` have no section title.
- [ ] Type options are icon + short label only (no description line). Tag UI uses `shortBusinessTagLabel` (Fixed / Daily / Unexpected).
- [ ] Details chips truncate when closed and expand to full label when open; empty mention preview is centered, not title + body.
- [ ] Category menu prefers `side="bottom"` with collision flip; list scrolls with `scrollbar-hide`; L2 dismisses on L1 scroll.
- [ ] Cascade open is ~90ms hover-intent, close is immediate (gap bridge `w-4`).
- [ ] Category icons are `Layers01Icon`; ledger tags are `HashtagIcon`; account
      chips / nav use `WalletCardsIcon` (not `Wallet01Icon`).
- [ ] Date shortcuts contain only Custom, Today, Yesterday, and Tomorrow (VestrySelection, label-less).
- [ ] Custom date entry validates supported year-first/day-first separator and eight-digit formats, and opens previous/current months.
- [ ] The portaled date dialog and calendar inherit the Vestry sans font and fill their available width without a dead strip on the right.
- [ ] Calendar cells preserve an approximately `44px` hit target while hover/today/selected highlights remain `28px` circles.
- [ ] Date ranges use endpoint-only solid circles plus one approximately `30px` light connector; native full-cell range backgrounds are disabled.
- [ ] The range connector begins/ends at endpoint-circle edges, overlaps internal cell seams, and caps cleanly at week-row boundaries.
- [ ] Journal date chrome is a range button (`Mon DD - Mon DD`) plus flat presets `3M`, `6M`, `30d`, `MTD`, `Last month`, `YTD` (pill active); custom opens the shared two-month Calendar.
- [ ] Custom range uses the Timezone-style light dialog rhythm: dialog and month titles are `14px` / `font-medium`, there are no header/footer separators, date fields are compact `h-8`, and Cancel/Apply use shared outline/default buttons.
- [ ] Active Tag/Category chips use Linear segments; operator text matches adjacent `font-medium` / `text-zinc-700`; last-chip exit uses height + blur, not a hard jump.
- [ ] Filtered journal empty uses `FilterMailIcon` dual-tone at `20px`; period empty uses `TransactionIcon`; both sit optically mid-column (not flush under the KPI strip).
- [ ] Overview trend empty uses `Chart03Icon` dual-tone; trend header uses skeletons instead of “No change in this range”.
- [ ] Overview date-aware KPIs, totals, comparisons, and trend series consume one `/quant/overview-period` response; stock values are not rebuilt from flows.
- [ ] Overview omits Quick actions; Current cycle spending leads the right rail, and the independent Recent transactions card uses the selected period.
- [ ] True empty, filtered empty, loading, and error are rendered as distinct states: true empty may include the first-action CTA, filtered empty does not, loading preserves the real card/header shell, and errors use `VestryStatusPill` rather than bare text.
- [ ] Zero-row Goals, Subscriptions, and Installments omit KPI/filter/calendar/data chrome; Accounts, Overview, Memory, and Automations center their applicable empty content and CTA inside the remaining content region.
- [ ] Global search uses one server-ranked actor-scoped request with client filtering disabled and no per-domain fanout.
- [ ] Docked and floating desktop sidebars render the same complete content slot; peek is non-modal, resizable, hover-intent driven, responsive at `720px`, and reduced-motion safe.
- [ ] Desktop workspace tabs sit above the page header; only `+` creates a tab, ordinary navigation replaces the active tab, chat tabs retain distinct session ids, and active/inactive/last-tab close semantics remain deterministic.
- [ ] Electron titlebar and toolbar display-only surfaces remain draggable; only exact hover, click, focus, or selection targets opt out with `electron-no-drag`.
- [ ] Categories is primary Core Ledger navigation; Settings redirects and no category/CSV tree DnD or drag handle remains.
- [ ] Budget history uses one batched request, explicit assumed-plan identity, completed-month averages, keyboard-selectable bars, and scrollable month menus.
- [ ] The app-toolbar budget hover uses compact `20px` Budget used / Savings rate values with the Overview KPI `vestry-type-money` weight/tracking, places an unwrapped segmented ring with matching budget-strip semantics to the left of Budget used, shows only signed percentage changes directly beneath the values, omits the redundant Budget position + repeated linear strip, preserves Actual / Expected / Projected and Daily budget, has no internal separators or separator-reserved spacing, and owns pointer/focus disclosure state with delayed close instead of a transparent hit-bridge patch.
- [ ] Accounts KPI row is Net worth · Cash · Liabilities · Accounts (not Burn / Runway).
- [ ] KPI strips use the shared `MetricCard` KPI variant, have no empty bottom gap, and render money through `MoneyParts`.
- [ ] Money outside metric cards—top bars, account balances, table cells, comparisons, and zero values—also renders through `MoneyParts`.
- [ ] Chat empty suggestions are `h-8` icon+title pills with `13px/16px` line-height (no `leading-none` clip); greeting ~`22/26px`.
- [ ] Business-tag filtering uses the shared Chat selection-menu primitives rather than copied Select styling.
- [ ] `VestrySelectionMenuContent` resets Popover padding with `p-0` before its own `px/pt/pb`; Model · Effort uses symmetric `pt-1 pb-1`.
- [ ] Model · Effort is one connected `ChatModelEffortPicker` cascade; it does not auto-open a submenu or dismiss on option select.
- [ ] Chat/Automations catalogs offer GLM 5.1/5.2 and DeepSeek V4 Flash Vision/Pro; AI Models settings also offer GLM 4.7 Flash/FlashX and never show Default chat model.
- [ ] GLM 4.7 hides the Effort row; GLM 5.2 uses canonical Off / High / Max ids (`glm-5.2-effort-none`, `glm-5.2-effort-high`, `glm-5.2-effort-max`).
- [ ] DeepSeek V4 uses only the native Responses effort ids Low / High / Max; retired Off / Medium / XHigh values are removed by the one-time storage migration, and tool/search continuation is preserved as typed Responses items rather than Chat-Completions `reasoning_content`.
- [ ] Settings header subtitles are full-width; Privacy copy does not name EU/Germany hosting.
- [ ] AI usage PeriodSelector filters chart **and** request table; pager is Previous / Page X of Y / Next with Vestry selection for page size.
- [ ] Period variants are named by time-window semantics; every period clock tooltip shows the saved region/city plus current UTC offset.
- [ ] Independent count filters use `VestryFilterPill`; each pill owns its count and no redundant aggregate remains at the row edge.
- [ ] Installment rows display `[progress ring] 5/6` outside the title parentheses and preserve malformed legacy descriptions safely.
- [ ] Formal transaction pills reflect only committed draft state; unaccepted suggestions appear as separate dashed candidates beside `Quick suggestions`.
- [ ] Clicking a suggestion accepts only the intended field, while touched fields are never overwritten by later matching results.
- [ ] Matching uses the Vestry fragment animation and text shimmer only during the real request; no generic rotating logo was introduced.
- [ ] Submit lives on the transaction-details pill row (`ml-auto` pill); no separate footer, Cancel, separator, or persistent required-fields helper copy.
- [ ] Prefill values use dashed white pills with confirm/dismiss; dismissed or missing values use the shared add-value dashed pill (`h-6`, no solid grey fill).
- [ ] Currency pill empty state shows `CurrencyFlag` placeholder + `Add currency`.
- [ ] Reporting-currency menu is one flat searchable VestrySelection list (no group titles/separators) with unclipped leading-icon rows.
- [ ] Time-zone dialog uses the open-source map inside the Vestry shell, A-Z visible labels, inline UTC offsets, soft map-edge fades, no header/footer separators, and outline Cancel.
- [ ] Dream preview is one navigable `VestryCard`: title comes from the profile response, `BookOpen02Icon` is reused at every Dream entry point, no separate “Open profile” label remains, overflow is capped/faded, and unavailable/error copy is a centered status pill.
- [ ] Dream title uses `vestry-type-display`; Dream body/headings use `answerPresentation` rather than a private 16/20/24 + semibold/tracking-tight scale.
- [ ] Workspace preparation shows the centered pale Login-page Vestry mark with an accessible label and no visible loading sentence or spinner.
- [ ] Profile success feedback uses Sonner toast rather than inline status copy.
- [ ] Compact picker empty copy is centered with tight vertical padding.
- [ ] CSV review reuses Categories selection/gutter language 1:1; queue columns stay Row → Confidence (bars) → Transaction → Account (`AccountCardPill`) → Amount → Status → Include.
- [ ] CSV review row clicks only open detail; bulk selection changes only from the row checkbox hit region or Select all.
- [ ] CSV detail is a persistent right sidebar (toolbar collapse only; no floating overlay/in-panel close); Review is display-only; field pills own the fixes.
- [ ] Transfer accounts share one Properties row with a sharp arrow; Category uses the curved tree; Related names the concrete match.
- [ ] Stage confirm CTAs are `CsvImportConfirmPill` (bottom-right floating, not sticky footers): green `CheckmarkCircle01Icon` + `N accounts|categories|maps` on Mapping/Accounts/Categories; Review keeps its status icons; CTA has sharp arrow.
- [ ] Solid meta / status pill outlines reuse `META_PILL_FILLED` (`border-[0.5px] border-black/[0.08]`) — including Mapping “preview unavailable” warning pill (amber icon, transparent fill).
- [ ] Accounts confirm: paint-select mutes card/inner hover; click empty clears selection; step/group titles use the lighter stack; no name-input trailing mask fade.
- [ ] File setup uses preview-below / Vestry-fields-above mapping canvas.
- [ ] Account/category pickers include CSV create proposals when the ledger is empty.
- [ ] Directional arrows use `sharpArrowIcons`, not rounded Hugeicons arrows.
- [ ] Ordinary asset tables follow the polished credit-card table language and render financial values through `MoneyParts`.
- [ ] Beta feedback/diagnostics copy is user-facing, vendor-free, concise, and explicit about excluded private content.
- [ ] Beta setting switches have no heavy black outer frame and are not separated by redundant top/bottom rules.
- [ ] AI Models right control reuses `ChatModelEffortPicker` + settings catalog; Automations memory block is collapsible when present.
- [ ] Automation setup uses routed workspace pages; Overview expert cards consume persisted verifier-approved run results, not session previews.
- [ ] Credit-card statement lifecycle pills are neutral and details use the breakdown dialog.
- [ ] Copy is short, sentence-cased, and user-facing.
- [ ] New or touched icons use Hugeicons (arrows via `sharpArrowIcons`).
- [ ] Targeted tests cover state and behavior; presentational-only changes receive proportionate validation.
- [ ] Repeated padding/alignment feedback was resolved from rendered geometry
      or a current screenshot, not by averaging another arbitrary pixel nudge;
      unobserved visual acceptance remains disclosed.
- [ ] Any user-preserved icon, component, label, or interaction retained its
      exact identity through the refinement.
