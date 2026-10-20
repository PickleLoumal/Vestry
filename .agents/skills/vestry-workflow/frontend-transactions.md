# Vestry frontend transactions

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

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
7. Submit action on the same attribute row (no separate footer).

- Amount and description are the primary act of entry. Attributes must remain
  available but visually subordinate.
- The header transaction type trigger uses the shared recovered action Button surface:
  Income green, Expense red, Transfer dark. Keep the existing 26px height,
  12px label, icon size and horizontal padding; retain the Vestry selection menu.
- The transaction form header begins with the Expense / Income / Transfer
  TypePicker, replacing the static Transactions breadcrumb pill. Keep a single
  type control in the header, not a duplicate in the footer; preserve type
  locks and the existing selectType state transitions.
- CurrencyAmountInput owns only amount entry and the ISO suffix. Place currency
  selection in each form's bottom attribute row using CurrencyPicker pill;
  the pill shares AttributeChip (26px, 12px type, shared shadow, no chevron).
  Preserve fixed account/reporting currencies, read-only and disabled behavior.
- All amount entry uses the shared AnimatedAmountInput recovered digit/caret/
  separator/clear motion and account-detail typography. Default form amounts
  are centered as a group with 16px top/bottom spacing and without an outer
  field border or shadow; the clear
  control sits independently on the right. Budget's compact settings input
  retains its small field size. Keep raw editing, signs, precision and refs.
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
| Submit placement | End of the transaction-details pill row |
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

Use the shared `TransferMoneyPanel`: two stacked centered AnimatedAmountInput
sections on a white surface, without an outer border or visible From/To labels.
Each amount and ISO suffix form one centered group; sections use 24px vertical
padding and 56px amount inputs. Preserve Description space and account locks.

The middle row holds source account, a centered swap/rate button, and destination
account. Keep accessible From account / To account labels, account exclusion,
and a quiet live FX quote or Loading rate / Rate unavailable state. Same-currency
transfers use the same layout. Do not restore section-header account pills,
flags at the far edge, a hairline divider, or a non-actionable swap glyph.

Omit available-balance and received-amount helper copy from the default surface.
A market quote may prefill an untouched receiving amount; once edited, preserve
that value until explicit reset. Never fabricate a quote or submit an estimated
settlement as an explicitly user-approved amount.

### Footer and submission behavior

Manual expense/income entry requires account, category, and Ledger tag. On
submit, mark all missing pickers with the shared faint red outline, clear each
as it becomes valid, and keep submission blocked until complete. Omit empty
category/tag choices in this form. Transfers require both accounts and valid
FX amounts instead. Generic ledger ingestion may remain uncategorized/untagged;
this form requirement is not an API-wide restriction.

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
| Account | **None** — label-less `pt-1 pb-1` (transaction picker only) | **`AccountVestrySelectionOption`** only — mark · name · last4 |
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
  [Hover wash vs `overflow-y` — hard ban](frontend-selection.md#hover-wash-vs-overflow-y--hard-ban)
  remediation (either complete accepted scrollport/row pair). Clipping the
  Option `-mx-2` hover bleed is forbidden.
- Stop wheel and touch-move propagation at the popover content boundary so a
  transaction dialog or page behind it does not steal the gesture.
- Do not “fix” a non-scrolling picker by clipping items or increasing the whole
  dialog height. The list itself is the scroll owner.
- VestrySelection Option / NavRow density wins over legacy `40-44px` Command
  rows. A selected or keyboard-active row uses the shared neutral zinc wash;
  semantic color is reserved for committed state markers.

### Direct icon placement

- Ordinary icons and brand marks are direct children of their owning row, pill,
  button, link, or surface. This is a global rule, not a picker-only rule; it
  covers semantic, status, navigation, empty-state, decorative, and brand
  icons.
- Reuse explicitly specified journal identity primitives for semantic marks.
  Otherwise, never add an intermediate `span`/`div` solely to give an icon a pale fill,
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

**VestrySelection account menus** (transaction Account picker): identity-only rows via **`AccountVestrySelectionOption`** —
`AccountNetworkMark` (`muted`) · account name · masked last4 as Option
`value`. No trailing `MoneyParts` balance on these menu rows. Extracted shared
component; do not fork a second layout.

**Account tables / balance-led lists** (overview, detail ledgers, etc.): an
account row may remain an identity-and-balance record.

| Element | Accepted presentation |
| --- | --- |
| Recognized card network | Real Visa, Mastercard, American Express, UnionPay, or JCB brand mark |
| Brand mark in selection Option / pill | Circular AccountNetworkMark; complete centered artwork on its brand fill |
| Brand mark in selected pill | Same circular avatar at the pill size's shared icon diameter |
| Unknown / unbranded account | Raw CreditCardIcon via AccountNetworkMark, not a wallet |
| Selection menu identity | name + masked last four (via `AccountVestrySelectionOption`) |
| Balance-led table right value | current balance rendered with `MoneyParts` |

- Prefer canonical `card_network` metadata. Name-based inference may be a
  compatibility fallback. CreditCardIcon is shown only when no supported
  network identity can be resolved (September 5 correction; not a wallet).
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

**Superseded by the September 5, 2026 circular-account-identity decision.**

- Account pills and VestrySelection dropdown entries use one canonical
  `AccountNetworkMark`. Both masked and account-name `VestryAccountPill`
  variants delegate to it. CSV card-network triggers/options do too.
- Unbranded accounts use the Hugeicons CreditCardIcon, retaining muted menu
  color and existing icon size. Unselected Account trigger icons are separate.
- Visa, Mastercard and Amex use the square artwork accepted in the local
  Wealthsimple holdings reference. The image itself owns a circular border
  radius; its width and height are equal. Do not add a decorative wrapper.
- UnionPay retains its complete, centered mark with a 1/6-diameter inset and
  #E5E5E5 gray circle. Never use cover/cropping, black or dark blue for its
  backplate. JCB uses its real mark inside the same circular presentation.
- `iconSize` is the circle diameter, not a painted-bounds target. The existing
  pill size map supplies XS / SM / Inline diameters; text, tail, shell and
  selection behavior remain unchanged.
- Inline account mentions shrink proportionally, not by independently changing
  text/icon/padding ratios. Keep the original 13px type, 17⅓px content line,
  15px icon and 4px block padding, then apply one layout-aware CSS zoom factor
  24 / (17⅓ + 8 + 2), approximately 0.8780, following the request to enlarge
  it slightly. This scales borders and shadow too. The account Lexical decorator
  reserves one inherited line (`height:1lh`, inline-flex/items-center/align-bottom)
  so the chip is centered on the body text line rather than the font x-height.
  Give the account decorator 0.25em inline margins to separate the native caret
  from its border/shadow; do not insert whitespace or caret spacer text nodes.
  Plugin decorators (including Goal and Budget) use the same 1lh centered
  line box as accounts; do not retain a plugin-only -top-px offset. Mixed
  mentions must share one vertical center without changing pill dimensions.
  In sent user-message bubbles only, move the account mention trigger up 1px;
  this transcript adjustment must not affect composer mentions or plugin pills.
  Four mask dots use SVG circles (r=2, cy=10, viewBox 0 0 31 20) in a
  1.55em by 1em viewport with preserved aspect ratio, not bullet glyphs or
  independently sized CSS dots. Add 0.2em before the mask and use only 0.25em
  between mask and digits; do not retain a visible leading space in last4.
  Keep the mask text and separator sr-only for copying/accessibility. Dots and last4 share
  an inline-flex items-center row with leading-none. XS/SM and dropdown rows
  remain unchanged.
- Inline account pills have a subtle two-layer shadow: 0 1px 2px at 4% black
  plus 0 2px 6px at 5% black. This adds no size, border or content changes.
- Remove legacy painted-bounds normalization, safety-bleed frames, per-brand
  optical offsets and sizes, and Storybook blur/bleed calibration. Old
  wordmarks are not an alternative account-pill mode.
- Physical card faces are a distinct surface: they keep raw `CardNetworkLogo`
  wordmarks and source assets. Do not delete still-used physical-card assets.
- Storybook renders the shipped avatars, both pill variants and interactive
  selection examples; it must not recreate an adjusted copy.
- Test asset mapping, circle/inset geometry, sizes, both variants, dropdown
  entries, labels/tails and generic card fallback. Browser/desktop verification
  needs explicit authorization.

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

- Category-led transaction rows and their category pills share the current
  category record selected by `category_id`. `resolveTransactionCategory` owns
  name/path, icon and color resolution; both render through `CategoryIconPreview`,
  as Categories does. Keep the existing row geometry. Do not discard stored
  colors in an icon-only lookup, rederive them from transaction labels, or let
  old transaction icon snapshots override a current record or explicit reset.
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

- Business tags use the journal cascade and multi-toggle filter contract,
  not a competing row of tabs or an older single-select dropdown.
- Use the shared PeriodSelector and Tag/Category cascade described in Journal
  date-range controls; do not restore the old date-range Tabs.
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
- The transaction Account selector keeps the formal `26px` shell. Reuse
  the canonical circular AccountNetworkMark diameter from the shared pill;
  retired painted-height normalization is not a second size contract.
  Keep the mark, name, and last four as direct flex children on the trigger's
  shared vertical centerline; do not add a nested alignment wrapper or separate
  width/height scaling constants.
- Apply the same lightweight shell language to the top `Transactions`
  breadcrumb pill when requested. Currency joins the footer using the shared
  AttributeChip shell, not a separate embedded amount control.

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
