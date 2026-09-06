# Vestry frontend settings

Read only relevant sections. [Frontend routing](frontend-design.md) defines
scope and precedence; [SKILL.md](SKILL.md) owns action authority and validation.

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
  catalog defined in Connected Model · Effort Selection. Effort options cascade from the selected model;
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
- Overview expert cover images use native CSS cover sizing (`bg-cover`) inside
  the inset `p-3` + `18px` frame. Do not tune a fixed percentage background
  size: expert-card aspect ratios change with the available workspace width.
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
