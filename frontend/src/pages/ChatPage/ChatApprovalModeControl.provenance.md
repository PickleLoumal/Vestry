# Composer approval mode presentation

Recovered from the user's existing local Codex extraction, version **26.928.20755**, build **12246**.
Source root: `.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/`.
Archive SHA-256: `2301fba40bd8fa237ccdb1369363e1deefaf27953da2d767d428225d5e9eedee`.
The original archive, raw extracted files and formatted reference files are unchanged.

## Source chain

| Responsibility | Reference |
| --- | --- |
| Permissions dropdown, trigger, mode rows | `permissions-mode-dropdown-351dd9b4b531.js`, `cn` / `un` / `dn` / `gn` |
| Button | `app-shared-5d8e744d1fa1.js`, `a5` → `Dci`, `composerPermissions` + `ghost` |
| Menu container | Same shared bundle, `q5` → `Tfi`, `Sdi` default surface |
| Row, title, check | Same shared bundle, `Efi` / `Q5`, `Yfi`, `O5` |
| Manual trigger icon (16 px) | Same shared bundle, `W4n` → `adr` (export `w8`), `hand-light-16` |
| Manual row icon (20 px viewBox) | `hand-9eb9905c7796.js` |
| Automatic approval icon | `shield-code-03af059391da.js` |
| Layout, sizes, typography | `app-shared-b42a855b3317.css`, Electron UI defaults and utility definitions |
| Trigger label | `app-primary-547a6c7b4fb3.css`, `ComposerDropdownLabel` |
| Default Electron theme | `app-initial-74096abaa6b3.js`, `G$i`, selected by `e1i` / `PQi` |

`ChatApprovalModeIcons.tsx` preserves the original selection check. The mode icons are
original Vestry drawings, replacing the recovered hand and shield/code paths.
`ChatApprovalModeControl.css` resolves the original presentation utilities into scoped CSS,
preventing Vestry's global font/size/popover defaults from changing those values.

## Preserved presentation values

- Trigger: 28 px height/minimum width, 6 px horizontal padding, 4 px gap, 16 px icon,
  13 px type / 18 px line height, transparent ghost surface; hover/open fill only.
- Menu: content-derived width; viewport collision bounds; 1 px offset/margin; 4 px padding;
  90% elevated surface, 8 px backdrop blur, 0.5 px outline and original soft shadow.
- Rows: 5 × 8 px padding; 6 px content gap; 16 px leading slot with an 18 px SVG;
  13 px title and 12 px description without an invented gap between lines.
- Selection: original 16 px check; selected rows do not acquire a permanent gray fill.
- Corners: 16 px menu / 12 px rows; supported superellipse(1.5) geometry uses 20 / 15 px.
- Default dark colors: text `#ededed`, description `#afafaf`, menu `#303030` at 90%,
  hover white at 10%, outline white at 15%. Light colors come from the same source version.

## Vestry boundary adaptations

The request is presentation reuse. The two supported modes, labels/descriptions, authenticated
preferences endpoint, query cache and server-confirmed state remain Vestry's. The menu remains
open while saving and displays a retryable error on failure. It does not import Codex's thread
permissions, third Full access mode or documentation link. The heading names Vestry.

Radix DropdownMenu owns focus, Escape, keyboard navigation and portals, as in the recovered
source. Placement is above Vestry's composer. The source's responsive label collapse is attached
to Vestry's composer footer container, using its Electron 475 px threshold.

Source tracing and code/test checks are separate from rendered parity. No Electron/browser
pixel comparison is implied by these files or by the phrase source-derived.

## Private CFO mode identity — 2026-10-13

The approved copy uses “Review & approve” and “Delegate to Vestry”. Delegation's
supporting text explicitly retains automatic approval/execution across all chats.
The endpoint and persisted enum values are unchanged.

Research references:
- [J.P. Morgan Wealth Partners services](https://www.jpmorgan.com/wealth-management/wealth-partners/services): client/advisor-centered service diagram.
- [Goldman Sachs Private Wealth Management](https://privatewealth.goldmansachs.com/us/en/what-we-offer): advice, planning and wealth management service framing.

These inform the service metaphor, not a claim that either firm uses these icons.
Original geometry: a folded document with an approval check for review; a shield
containing an advisor portrait for delegation. Both use a 20-unit viewBox,
1.33-unit strokes, round joins/caps, and currentColor, matching the recovered
icons' visual weight. The existing 16px trigger and 18px menu sizing remains.
No bank marks or downloaded artwork are incorporated.

## Approved generated assets — 2026-10-13

User selected the final two rounded imagegen PNGs for the live interface.
`assets/approval/review-approve-soft-v1.png` and
`assets/approval/delegate-advisor-soft-v1.png` are unmodified copies of those
transparent assets. They replace the hand-authored mode paths in both trigger
and menu. SVG image viewports retain existing sizing and account for the source
canvas padding; the original selection check is unchanged. PNG color is the
approved fixed light gray, rather than currentColor. Generated edge artifacts
remain part of the selected originals. Interaction tests do not imply rendered
visual acceptance.
