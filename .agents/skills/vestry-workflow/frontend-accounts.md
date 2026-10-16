# Vestry frontend accounts

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

## Account Detail and Financial Tables

Account pages should share one financial table language across asset types.
Credit-card polish is not a card-only theme.

- The account-detail breadcrumb shows the saved `AccountCardThumbnail` before
  the account name and a compact `AccountFavoriteButton` immediately after it.
  Keep that favorite action outside the Electron drag region and share the
  existing favorite-account preference with the page title and sidebar.

- Clicking the selected account-detail transaction again collapses its sidebar;
  clicking another transaction switches details, and clicking a row while
  collapsed reopens it. Retain content during the collapse animation and clear
  the visible active-row highlight while closed.
- Historical Data uses the Chat `VestryDataTable` shell and table styling,
  including theme-aware surfaces and an in-table empty state with column headers.
  Preserve range filtering, selection, pagination and the transaction detail sidebar.
  Selection has a dedicated column; dates and money stay on one line, with
  horizontal scrolling when necessary. Include the requested account's native
  posted balance after each entry, supplied by the ledger before pagination;
  unavailable historical balances remain an em dash, never a client-side guess.
- Overview account-detail tables are compact and separator-free (September 5, 2026):
  statement rows use 6px vertical cell padding, 28px column headers and 32px
  group headers; remove row/header/group rules across all statement groups.
  Credit-profile rows use 8px vertical padding without dividers; the ordinary
  transaction table uses compact density without table borders. Preserve
  timeline connectors, hover states and column alignment. Original-currency
  amounts sit immediately to the left of the ledger amount in the Amount
  column, baseline-aligned with a 6px gap and muted text, without an "Original"
  prefix. Do not put them beside the account name or on a second line.

- Credit-card repayment uses the source-restored Wealthsimple payment interaction
  (September 5, 2026 user correction), not an approximate restyling. Preserve the
  original masked button-edge highlight, label transitions, digit
  springs, shared amount layout, preset-radio morph, panel-height spring,
  expanding Back/account rows, and completion sequence. The funding-account
  dropdown uses the shared `AccountIdentityMenuContent` / Vestry Selection
  (later September 5 user correction), matching the funding trigger width and
  including the shared search header (name, currency, card suffix), account
  marks, selected check and preview; do not restore the large source-demo
  radio-list menu. Keep search results stable during exit, apply the selected
  funding account after the menu closes, and restore trigger focus with
  `preventScroll` so menu positioning does not race the FX-panel height change.
  The difference-handling control sits below and visually outside the entire
  gray dialog card, matching the primary button width, without a separator.
  Reuse PaymentActionButton with the recovered Mint green/cream palettes,
  masked edges and blur: green means Treat as correction; clicking toggles to
  cream/yellow Carry to next statement (carry unpaid balance or retain extra
  card credit according to the difference sign). This toggles a draft only.
  The primary payment button itself is 40px high; retain its external spacing
  and original interaction effects.
  Reconcile uses the global Button shared with PaymentActionButton, in its
  original compact footprint (28px height, 12px text, 13px horizontal padding),
  using the global --color-primary slate blue and primary foreground tokens.
  All sizes remain borderless: do not add a transparent compact border that
  pushes the source masked inner stroke farther inward. The extra 1px padding
  replaces the old native button border width without changing the footprint.
  The editable/review amount shares ACCOUNT_BALANCE_TYPOGRAPHY with the actual
  account-detail headline (font-sans, font-normal, tracking-tight, tabular-nums),
  at the existing 32px size; preserve its per-digit motion. Do not substitute
  the generic 300-weight money role for the detail headline's typography.
  The entire repayment flow uses Vestry's sans font and typography roles, not
  the recovered Wealthsimple font: 14px/400 body, 12px/400 helper labels,
  14px/500 actions and account selection. Amounts retain detail-headline weight
  and MoneyDisplayParts fractional/currency hierarchy. Preserve source motion
  while adapting typography; do not retain isolated 700-weight labels.
  The explicit Vestry adaptations are 18px outer / 14px inner surface
  radii and the currency immediately following the amount; the amount editor
  has no full-width field outline. Native input and accessible controls own
  interaction, while the source primitives own motion. Real statement/funding
  data, currency precision, FX debit and difference decisions remain canonical;
  review cannot submit implicitly, and completion requires an accepted ledger
  response with its returned remaining balance.
  Missing/invalid required repayment fields use red field outlines and a short
  Review-button shake instead of an inline alert paragraph. Mark every invalid
  field on review, clear each outline when valid, respect reduced motion, and
  retain text alerts for server submission failures.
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
- The Accounts roster uses the local Holdings reference surface through
  `ui/holdings-table` (September 5 user correction), not the legacy roster
  styling. The later correction requires the actual KPI `MetricCard` outer
  container with `OVERVIEW_OUTER_CARD_SHADOW_CLASS`, white body/header and
  Vestry typography. Retain faint inset rules, 18px circular marks and 100ms
  row hover. Use fixed 14px body, 12px headers and 50px rows; extra workspace
  width stretches columns, never type. All amounts use canonical `MoneyParts`
  including its fraction/unit hierarchy and native currency precision.
- Remove roster group bars, flags, Quantity and Limit. The eight columns are
  Account name (medium account identity), Account (classification in a neutral code pill),
  Currency, Utilization (including the dedicated Holdings pie mark), Last activity
  (date), Today's change (amount and percent pill), Balance, All-time change
  (amount and percent pill). Preserve the source widths excluding Quantity.
  Headers cycle ascending/descending/input order, expose `aria-sort`, and row
  links open account detail. Other financial tables are outside this change.
- Account names and Balance use medium (500), not bold (700), without changing
  their type sizes or MoneyParts fraction/unit hierarchy. The Utilization
  percentage/pie group has no native title tooltip.
- The Holdings pie uses the same actual utilization percentage as its label,
  not a fixed decorative sector. Preserve the outer ring, solid inset sector,
  clear ring-to-sector gap, 13px box and 7px label gap. Do not subtract the
  sector with evenodd. Sweep clockwise from twelve o'clock: 0% has no sector,
  100% fills the inner disk. Clamp only the drawing to 0–100%; an over-limit
  value such as 179.15% remains unchanged in the label beside a full disk.
- Balance changes come from canonical account balance views including installment
  exposure, in account currency and actor business date. All-time is relative
  to the recorded opening balance, not investment return or pre-import history.
  Percent uses the absolute baseline; zero baseline or unavailable data stays
  null rather than inventing a percentage. Reporting balances remain available
  as tooltips; the displayed balance and change amounts use account currency.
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

- Keep the Accounts shell/header width unchanged; constrain the existing main
  content owner to 1600px maximum, centered and fluid on narrower windows.
  KPI, carousel, roster and cash-flow matrix share this width; preserve type
  sizes and existing padding rather than shrinking individual components.
  Between the KPI row and roster,
  show a horizontal `MostUsedCardsCarousel` reusing `AccountCardFace` from
  account detail, with real names, masked last4 and MoneyParts balances.
  Pick at most five active non-system card accounts (credit cards or accounts
  with a payment network), by canonical `purchase_count_90d`, then latest
  activity and stable name/id. Count posted expenses over the last 90 inclusive
  actor business dates; exclude transfers/repayments, void/superseded entries.
  Missing usage does not mean zero. No fake cards, autoplay or duplicate card
  artwork. Preserve horizontal touch/trackpad/keyboard scrolling, scroll-snap,
  reduced-motion support and bounded previous/next controls when overflowing.
  Lay cards out in one non-wrapping flex row, each 350px wide and non-shrinking,
  with 16px gaps. Overflow scrolls naturally; do not squeeze five grid columns
  below the face's 220px minimum height × 1.586 aspect ratio or overlap cards.
  Carousel and popup faces use a shared 24px outer radius and no ornamental
  border, double highlight stroke or external shadow. The user removed the
  `AccountCardEdge` decoration only; preserve hover reflections and flip motion.
  No whole-card blur, permanent will-change promotion, or duplicate clipping
  on the 3D side wrapper.
  Pass an ordinary `useMotionValue('auto')` as the card layers' willChange;
  Motion otherwise adds its own persistent transform hint after animation.
  Apply a 145-degree Oklab gradient across all three palettes. Separate fixed
  endpoints (light: 10% silver-gray #dbe1e8; dark: 90% black; both 94% alpha)
  from the transition curve. Sample smoothstep 3t²−2t³ at eighth intervals
  across -4–80% of the gradient (slightly less bright-area coverage), then hold
  the near-black endpoint over 80–100%.
  This keeps a substantial dark region while easing the light/shadow transition;
  do not brighten the middle to simulate softness. No silver peak or narrow diagonal
  highlight band: the reference back PNG uses diffuse low-luminance shading.
  Preserve the source's broad hover reflections (front 10%, back 5% white)
  and fine grain for the restrained metallic finish. This is a palette-adapted
  treatment, not pixel-identical reproduction of the baked reference PNG.
  Add static fine-grain card texture (16% alpha, soft-light blend) to the shared
  face background on both sides; no animated noise or texture over the text.
  Account names use 14px/500 and a white-to-translucent lower-half text gradient;
  add static fine-grain SVG noise clipped to the title glyphs and keep title
  opacity at 72%. Card-number opacity is 65%. Shift the complete balance/privacy
  group up 6px without changing its digit animation or moving the header/footer.
  MoneyParts balance weight is 500 using the local typography token. Payment
  networks use the canonical mono (grayscale) tone, preserving artwork detail,
  top-right in the same row; table/picker brand logos stay unchanged. Show balance and masked
  last4 below. When last4 is missing, render four groups of four dots on both
  card sides (`•••• •••• •••• ••••`), not an unavailable-number sentence.
  Remove holder/expiry labels and placeholders entirely.
  Balance visibility uses a real button outside navigation links.
  Clicking a carousel face/name, account mention or account-result toast View
  navigates directly to `/accounts/:id`. The quick card dialog is removed;
  do not reintroduce a preview fetch or popup before navigation. Keep privacy
  controls independent of navigation, and keep flip/settings/frost on detail.
  Below the flip card show three compact color-dot buttons: Vestry blue,
  graphite, and deep pine, with a selected ring and accessible pressed labels.
  Keep a 32px hit target around each 16px visible swatch. Persist this local
  appearance preference by account ID and synchronize carousel/front/back faces.
  The shared palette owns the face gradient;
  never recolor the payment-network artwork, money, or the whole app theme.
  Both detail card sides reuse `AccountCardFace`: same measured carousel width,
  aspect/min-height, 24px radius, padding, typography and undecorated edge.
  No separate 240px miniature, 11/17px clipping radius, metal
  font or duplicate card-surface CSS. Reflection overlays belong inside the
  canonical rounded face. Reference motion remains: hover spring 150/20,
  5/4-degree tilt, 9-degree click impulse (50ms), release spring 520/22,
  flip springs 260/24 opening and 260/30 closing; content spring 240/30 with
  opacity mapped to expansion progress 0.72–0.96. Card dimensions stay those
  of the Accounts face in both states, per the user's correction.
  The back keeps a black magnetic stripe at calc(10% - 3px) from the top,
  19% of card height. The stripe and its microprint move together, preserving
  their 4px gap.
  Stripe opacity is 65%, allowing the underlying blue/frosted face to show through.
  Above it show only small “VESTRY · PERSONAL FINANCE · CARD DETAILS” copy,
  at 6px with zero letter spacing, bottom-aligned 4px above the stripe without
  moving the stripe. Do not show the account name/network logo in this line.
  Reuse the contactless mark below the stripe;
  the bottom row contains masked card number and unavailable Exp/CVC markers.
  Exp/CVC placeholders use short en dashes at 50% local opacity; their labels
  and placement remain unchanged.
  Use real account data and safe last4 only. Full PAN, expiry, CVC, deposit/wire
  instructions and bank locking are not connected; never substitute demo values
  or simulate a successful bank lock. No popup/card shadows.
  Archiving must not block account detail, activity, reconciliation history or
  mention previews. Detail resolves by ID independently of the active list.
  `AccountArchiveStateProvider` shares the canonical archived-list query across
  full cards and thumbnails (including ID-only mentions and transaction pills);
  archive/restore actions use `useAccountArchiveMutation` for cache publication
  and refresh. Preserve owner/auth boundaries and active-only creation pickers.
  Replace the disabled bank-lock control with a real Archive account switch:
  Start the switch and frost animation immediately from local presentation
  state, then POST the explicit target action to the archive/restore endpoint
  in the background. Do not invent an optimistic archived_at timestamp or
  delay the animation until the server responds. Reconcile the returned state
  on success; roll the switch and frost back to confirmed state on failure.
  Disable repeat submission during mutation and invalidate
  account/ledger-derived reads on success. Stay on account detail after archiving
  and allow restoring there. This is Vestry archiving, never a bank-card lock.
  Reuse the extracted LockSwitch's 40×22 track, 18px thumb/travel, #409652 on
  color and gray off/hover outlines. Translation lasts 240ms; thumb scale uses
  current→1.5→0.9→1 over 690ms with the source elastic easing; hover stretches
  to 1.12 in 150ms. Cancel animation on rollback/unmount; reduced motion snaps.
  Omit the explanatory paragraph below these controls; retain actual mutation
  errors only, without leaving the removed paragraph's spacing or animation.
  Freeze uses the imagegen-created `assets/textures/vestry-card-frost.png` on
  both sides. The user rejected the original PNGs' baked Wealthsimple branding:
  no foreign logo, text, magnetic stripe or fake account data in the new texture.
  It is silver frost on black, screen-blended inside an isolated card surface
  so the live Vestry colors, text and stripe remain visible beneath the frost.
  Do not confuse a baked checkerboard with actual transparency. Stretch the
  texture to the face and inherit its 24px radius; preserve card dimensions.
  Retain the source's six spatial masks and 1.8s freeze / 0.9s thaw timings.
  Copy success is icon-only: use the reference two-stroke check drawing
  (spring 800/30, second stroke delayed 60ms), 100ms blur/scale icon transition,
  then reset after 1500ms. Keep success text screen-reader-only, with no layout
  shift or visible “Copied” label; report actual clipboard failure honestly.
  The balance uses MoneyParts privacy rendering: source-restored 0.42s
  digit/dot transition, 22ms stagger, 8px travel and 3px blur; on leaving a
  hidden amount, compact to at most six integer-digit dots after 240ms with the recovered
  layout springs. Hover/focus reveals the right-side eye; touch keeps it
  available. Only keyboard-visible focus may keep the eye shown after hover
  ends; pointer-initiated focus must not pin it or block private compaction.
  No today-change row or unavailable-change message on the card
  (the table keeps its changes). Preserve
  MoneyParts minor-unit typography and reduced-motion/accessible hidden state.
  Fractional digits disappear when hidden, without generating privacy dots.
  Visible decimals keep MoneyParts' normal baseline (no vertical offset); all
  hidden dots inherit integer typography so their sizes and baselines agree.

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
