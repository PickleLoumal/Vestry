# Vestry frontend csv

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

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
