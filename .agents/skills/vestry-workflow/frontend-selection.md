# Vestry frontend selection

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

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

## Category Picker and Caret-Anchored Selection

Add-transaction / detail / CSV category assignment use VestrySelection.
Chat `@` uses its source-restored grouped command menu; account preview and
committed account pills retain their own shared primitives. Canonical owners:

| Surface | Component | Shell |
| --- | --- | --- |
| Category assignment | `CategoryPicker` | `VestrySelectionMenuContent` (Popover) |
| Chat `@` mentions | `AccountMentionPlugin` | grouped `CodexCommandMenu` / `CodexCommandMenuItem` |
| Account row (transaction form) | `AccountVestrySelectionOption` | icon Option: `AccountNetworkMark` muted · name · last4 |
| Account preview (`@` cascade + pill hover) | `AccountPreviewCard` body | Cascade or `VestrySelectionMenuShell` — not MetricCard |
| Transaction Type / Date / Tag / Account | `AccountTransactionCreateForm` pickers | `VestrySelectionMenuContent` — **not** `Command` |

Reuse the named owner for each surface. Transaction
account lists must render through `AccountVestrySelectionOption`; the grouped
Chat mention menu is a separate, explicitly specified surface.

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
transaction Account / Type / Date / Tag menus, CategoryPicker, and other
VestrySelection consumers. Grouped Chat command-menu rows own their geometry.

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

- Caret-anchored grouped `CodexCommandMenu` with `CodexCommandMenuItem` rows;
  preserve its keyboard and grouped plugin/account behavior.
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
- Committed account mentions use the shared account pill, circular network
  mark, and CreditCardIcon fallback. Inline sizing, line-box alignment, and
  transcript adjustment follow [account identity](frontend-transactions.md#card-network-logo-optical-normalization);
  do not retain the older wallet fallback or local h-6 alignment overrides.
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
