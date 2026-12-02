# Vestry frontend workspaces

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

## Page Architecture

### Login page

- Linear-style centered auth on `#FBFBFC`. No split brand panel, no login-background image, no gradient overlays. The methods step has no registration or learn-more footer.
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
- Goal creation follows the routed Goals workspace contract below.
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
- Fetch one canonical `/financial/overview-period` response for the inclusive
  selected range. Every date-aware KPI, period total, comparison, and chart
  series on Overview consumes that response; do not combine independently
  scoped transaction, financial report, or browser-reconstructed values.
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
- Current-date resilience/financial report metrics may supplement the page, but their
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
  empty illustration. See [Empty states and icon dual-tone](frontend-accounts.md#empty-states-and-icon-dual-tone).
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

- The app-toolbar monthly-budget hover uses a narrow `MonthlyBudgetHoverCard`
  with one 15px inset on all four sides and matching 13px Budget/Overview headings:
  Budget heading, the same `LinearGoalHealthStatus` used by Run-out risk,
  sans-serif budget/projected amounts, then Overview and an amber/rose/green
  composition bar at 4px height. Omit the pace preview chart. Preserve the shared popover
  surface and theme tokens for light/dark mode.
  The composition partitions actual spending, projected remaining spending,
  and projected budget headroom. Daily average is a separate amount, never an
  additive segment. Show unavailable projections and over-budget states explicitly.
- The trigger and card share one explicit hover/focus disclosure owner. Keep
  the card open through a short delayed close while the pointer crosses the
  visual gap, and cancel that close when the card is entered. Do not emulate
  this interaction with transparent pseudo-element hit bridges.
- Load historical utilization through one `/budgets/plan/history` request for
  the selected month range. Do not issue one plan request per bar.
- A month without a saved plan may display real spending under an explicit
  assumed-total identity. Never present the assumption as a persisted plan or
  offer it as an editable category definition without an explicit create flow.
- Budget history uses the shared `DailyPaceChart` for the previous six months,
  current month, and next five months, without a date-range picker. Actuals use
  neutral bars; the current month uses Account detail’s shared blue gradient.
  Completed-month bars layer full-month spending behind spending through the
  same day of month. The current-month remainder uses canonical Budget pace;
  future months use the previous six completed months' median spending in pale bars.
  Category details reuse this monthly chart and the same batched history snapshot.
- Average/reference lines use completed months only; current-month pace and
  projection stay separately labeled.
- On desktop, Budget history occupies the wider left column and Monthly pace
  the narrower right column, with an AI insight area reserved below its metrics.
- Match Overview section/surface language. Pace KPIs and projected markers are
  explanatory financial signals, not decorative cards.
- Monthly pace expands its budget-relative scale to include actual and projected
  spending. Move the 100% budget marker within that scale; never clip overspend
  to 100%. Over-budget projections color the 100% pillar red while keeping a
  separate purple Projected marker at its actual position. The fill endpoint
  indicates actual spend. Leave clear gaps on both sides of vertical markers,
  with rounded ends on every resulting fill segment.
  Show actual spending above the monthly
  budget separately from the expected-pace deficit, with a deep red overrun
  segment. Critical ruler fills use deep red in dark mode, lighter red with a
  subtle edge in light mode; the overrun segment and its legend share a color.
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
- Funding detail centers the funded amount across its own full-width row in
  shared money typography; target amount and completion percentage sit below
  at the left and right edges. Keep the account-name
  management trigger and compact Deposit / Withdraw actions in one wrapping
  header, then the shared tick strip and a quiet deposit-history list. History
  rows keep date, source account, and right-aligned two-decimal amount on one line.
  Use shared Button variants with `rounded-full` for Deposit / Withdraw.
  The account menu gives every action a leading icon, keeps balance-inclusion
  copy fully visible, and labels actions as Change account, Unlink account,
  and Archive goal.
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
