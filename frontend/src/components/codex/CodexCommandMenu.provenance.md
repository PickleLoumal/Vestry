# Composer mention / Add menu source evidence

Source: current installed Codex **26.1007.30912**, archive SHA-256
`75e397e2280dde93b70a85aa926f4282c728eacc84dfeb15ba7fb6ddd84628af`.
Preserved archive, selected raw/normalized menu-owner chunks and extraction manifest:
`.codex-analysis/codex-26.1007.30912-mention/`. The original ASAR is unchanged.
No packaged chunks execute inside Vestry; no native sidecars are required by the adapted menu.
The old 26.928.20755 archive was consulted first; the current archive was then extracted and
compared. Geometry, theme tokens, row content layout and default keyboard behavior match.
The paperclip changed to a native 16px fixed-color asset and was replaced with the current path.

Current source map (all under `formatted/webview/assets`):
- `app-primary-6f60e9ac4103.js:49419`: attachment actions; `gh` → shared `qnt`.
- `app-initial-6350d04672d0.js`: `fYc` (411293) → `TUc` (406226), `qHc`/`JHc`
  (405800/405829), `hYc` (411401), `dps` (328944), theme owner (221176).
- `app-shared-8bd9d0399038.js`: `QAi` is row layout; `rnr` (184372) → `Cvr` →
  export `qnt`: multicolor-paperclip-light-16, viewBox 0 0 16 16, fill #949494.
- `app-shared-9a94b907ed47.css`: suggestion padding (1025), Electron typography
  (39938), 320px default max-height (40082), default/selected row states and scroll fades.

The following older-symbol map records the initial trace; equivalent current owners above
were checked before finalizing. It is not an assertion that the installed app is the old version.

## Ownership

- `webview/index.html` → app-main → app-initial/app-primary.
- `app-primary-92c16ff2fe4e.js`: `bat`/`vat` provide real attachment actions;
  `uv` imports `Dd` (`Kxc`) and `oAe` imports `nn`, from app-initial.
- `app-initial-74096abaa6b3.js:394323`: `Kxc` converts domain entries to suggestion sections.
- `Pxc` (394116): selection, loading/empty states and same-level sections; disabled rows
  excluded from navigation. `QLo` (298574): stable item keys, wrap arrows, IME guard,
  mouse highlight without scroll, keyboard highlight with nearest scroll.
- `hxc` → `sxc` (393762): elevated-secondary surface, 1px border, radius-2xl, gutter 4px.
- `gxc` (393865): scrolling list; `_xc` (393894): sticky section heading matching surface.
- `yxc` → `cxc` (393786): 5px × 8px Electron row padding, radius-xl, 75% resting
  opacity, selected primary-ghost-hover at full opacity, prevent mousedown editor blur.
- `Yxc` (394421) → shared `Nme`/`Pw`: title + detail, 8px gap; detail same `text-sm`
  as title. Default title stays unshrunk when detail exists; detail truncates. Tab hint
  is present only for entries with a real submenu.
- `app-shared-b42a855b3317.css`: `_suggestionMenu_1xk2n_2` (968), desktop text-sm=13px
  and weight=430 (38900); source line-height 1.25/.875; max-height=320px (39038).
  Row opacity (20841); supported superellipse radius scaling (39087).
- `G$i` (198653): light surface #fff / dark #303030; text #0d0d0d / #ededed;
  description #8f8f8f / #afafaf; hover #0000000d / #ffffff1a;
  border #0000001a / #ffffff26.
- Old `gat` attachment path is superseded by the current `rnr` asset above.

## Vestry integration boundary

This is source-derived presentation and navigation integrated into Vestry's Lexical editor,
not a rehosted Codex runtime. Account thumbnails, plugin assets, MoneyParts, Mission icon,
account search/preview requests, mention serialization and supported actions remain Vestry's.
The local application supplies menu coordinates, available viewport height and selected IDs.
No nonfunctional Codex actions or submenu hints are introduced. Native focus/selection is
retained; outside pointer/focus, Escape and disabled state dismiss the menu.

Computed desktop geometry, OS font rendering and pixel parity have not been validated.
Unit regression and typechecking do not establish one-to-one rendered parity.

Source-derived scroll fade uses registered length properties and a scroll timeline; CSS names
are scoped to prevent collisions. Unsupported engines retain ordinary scrolling, as in source.
The app-specific trailing balance uses the source trailing-detail max-width of 50%; names
may truncate first. Menu positioning uses Vestry's composer shell and viewport rather than
Codex's titlebar height. Plugin and account matches remain native Vestry data.
