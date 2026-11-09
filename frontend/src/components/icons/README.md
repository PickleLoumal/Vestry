# Vestry icon library

The active catalog is Edition59 plus Edition62 additions and the supplied interface controls and Plugins artwork (270 symbols); see EDITION62.md and EDITION59.md. Edition52 sources and the original import record below are retained.

The complete supplied archive is preserved in `public/icons/vestry/edition52`, including its manifest, source, export script, HTML catalog and PDF. All 2,360 SVGs were SHA256-checked against the manifest on import. Original stable IDs and the historical `transport` entry are retained.

Use `<VestryIcon name="housing" />`. Modes: automatic, monochrome, hierarchical, palette and multicolor. `appearance` optionally overrides the app theme. Default: multicolor, 24px. `label` gives a standalone icon an accessible name; otherwise icons are decorative. Original fixed 600 weight is preserved. All icons render as inline React SVG nodes; gradients, masks and clip paths get instance-local IDs via useId. Monochrome inherits currentColor while preserving mask luminance. No background images or SVG image references are used.

`vestryIconCatalog.ts` provides all 270 typed IDs and metadata. Settings → Category icons searches and previews the complete active catalog. The original interactive catalog is available at `/icons/vestry/edition52/html/Vestry-Icons-Edition52.html`.

`NavigationIcon` is a temporary migration boundary accepting either a Vestry ID or existing Hugeicons data. Navigation uses the supplied multicolor gradient SVGs (the approved source configuration selects Tertiary; authored layer colors are retained), follows the app theme and preserves original layout slots, colors and interaction styling. Edition52 navigation artwork is scaled 1.2x around its center to compensate for internal whitespace (a 15px slot renders an 18px canvas). New mappings should use Vestry IDs; remove the fallback after remaining consumers migrate.

First migration: new chat, notifications, memory, overview, transactions, accounts, categories, budgeting, goals, subscriptions and installments; matching workspace tabs; settings, usage gauge, docs, more actions, sidebar expand/collapse, mobile menu, back/forward, tab add/close. Automations, Apple/mobile, help, contact, privacy, logout, upgrade and sharp directional arrows keep existing icons.

Navigation metadata from legacy Hugeicons is resolved through `navigationIconMigration.ts` in the shared breadcrumb header, global search, settings layout, as well as sidebar and tabs.

Settings navigation uses explicit Vestry IDs, including Profile, Keys, Skills
and Data controls from Edition62. Search results share those IDs; Back and
the settings search/clear controls also use Vestry. All retain their Classic
counterparts. Notification category avatars and Sources / Web use the shared
navigation renderer; subscription brand logos remain separate.

Chat pin actions use `ui_pinned`, with a filled head for pinned state. Their
local viewBox removes excess whitespace and matches Archive's longest painted
side in the existing 15px slot. Unarchive uses `ui_restore`. The response footer
uses `copy`, `ui_thumb_up`, `ui_thumb_down` and `ui_regenerate`; feedback animation
and active-state filling remain in their existing owners.

Sonner operation and default status artwork is owned by `ui/toast-icons.tsx`,
including loading and close controls. The workbook notification adapter selects
the same status artwork. The Toaster portals to a no-drag layer after app chrome
and isolates action pointer-down events from Sonner's swipe capture; nested
button labels remain interactive without a pointer-events CSS workaround.

KPI title icons use `kpiIconMigration.ts` through `OverviewKpiCard`, covering Overview, accounts, transactions, budgeting, subscriptions, installments and AI usage. The original multicolor gradient resources follow the app theme and use the same 1.2x artwork scale. KPI calendar/recurrence/invoice mappings are separate from navigation. Financial data, trends and layout are unchanged.

Categories support icon selection through `CategoryIconPicker`, storing `vestry:<original-id>` in the existing `icon_key` field. Both group and leaf categories, creation and reset are supported. Historical artwork is excluded from new selection; optional variants are available. Existing legacy keys resolve through static migration aliases, and stored category colors are preserved. CSV import draft color controls retain their existing contract.

Navigation pencil artwork uses a 1.5x optical scale (other navigation icons remain 1.2x) to compensate for its narrower painted footprint. New chat, chat tabs and mapped pencil controls share this adjustment. Navigation pencil strokes are scaled by 1.2 / 1.5 to preserve the peer stroke weight across all modes and themes.

Titlebar sidebar expand/collapse and back/forward icons use native 1x scale; their button hit areas and layout are unchanged.

Regenerate the deduplicated inline node registry after artwork changes with `python3 frontend/scripts/generate-vestry-inline-icons.py` from the repo root. The trusted source compiler validates SVG element types and rejects duplicate variant keys. Edition59, the Edition62 additions, the interface controls, Plugins artwork and two corrected navigation pencils compile into 2,702 inline variants.

The lifestyle silhouette has stroked vertical bounds 4.54–16.675 within its 24px canvas. Its inline artwork is translated down 1.3925 SVG units to center the visible geometry; size and original library files remain unchanged.

## Runtime style switch

Settings / Appearance / Icon style selects Vestry or Classic. The choice
persists on this device and updates mounted consumers and other windows.
Navigation and KPI migration maps retain their original Hugeicons data. Contextual
call sites (account property fields and transaction marks) pass exact classic
artwork when a Vestry ID has several meanings. No Lucide dependency is restored.
Category previews use the previous category resolver in Classic mode; saved
Vestry icon keys stay intact and the picker catalog always previews the actual
Vestry artwork. Newly introduced icons without a classic counterpart retain
their Vestry rendering.

Geometry corrections are centralized in vestryOpticalOffsets.json. See
geometry-audit/README.md for the 236-symbol audit and retained compositions.

The supplied expand/collapse controls use `ui_expand_diagonal` and `ui_collapse_diagonal`. `public/icons/vestry/interface-controls/source` preserves both original SVGs; the adjacent manifest records archive/source hashes and the derived mode/theme variants. Geometry and stroke weight remain unchanged. Budget insights use these through `VestryIcon` with the shared interface color contract.

## Plugins

`ui_plugins` is the approved four-module symbol: three aligned blue-gray frames
and a sand-gold frame tilted 20 degrees. The vector sources and hash manifest
live in `public/icons/vestry/plugins`. Existing Edition62 artwork is unchanged.

Storybook → **Icons / Plugins** includes the selected multicolor artwork,
16–96px sizes, all five modes in both appearances, the standard monochrome
interface rendering, and an Edition62 peer comparison. Artwork stories use
`usage="category"` and `respectPreference={false}` to show the authored colors
without changing the app's interface style or saved preferences.

Use `<VestryIcon name="ui_plugins" />` for normal interface rendering. For the
selected full-color artwork, use `<VestryIcon name="ui_plugins" usage="category"
mode="multicolor" respectPreference={false} />`. The sidebar Plugins entry uses
`ui_plugins` through `NavigationIcon`, following the shared interface color,
weight, and optical sizing rules.

Regenerate this artwork with `python3 frontend/scripts/generate-vestry-plugin-icon.py`,
then regenerate the shared registry with `python3 frontend/scripts/generate-vestry-inline-icons.py`.
Standalone monochrome exports retain the library's neutral gradient; the inline
component inherits `currentColor` in monochrome mode, as it does for other icons.
