# Sidebar hover source and performance evidence

## Awaiting approval width correction, 2026-11-01

Source: preserved extraction
`artifacts/plugin-logo-codex-20261031/raw/extracted/webview/assets/app-initial-60f141238751.js`.
`CLs` selects `dLs` for approval indicators;
`dLs` (offset 9450661) owns the pill and its inner `min-w-0 truncate` span.
Its default inline geometry uses `max-w-[150px]`; only the explicit container
variant uses `max-w-full`. Padding is `py-0.5 ps-2 pe-2.5`, with a full radius.

Vestry's `SessionStatus` incorrectly used `max-w-[50%]` inside an intrinsic-width
status slot, prematurely truncating the approval label. Restore the source's
150px inline cap. Retain the existing Vestry status mapping, typography, color,
and row action behavior. No runtime, browser, build, or test validation was run,
as requested; this is source evidence, not rendered fidelity acceptance.

## Source recovery

Installed Codex: **26.1007.30912**. Preserved ASAR SHA-256:
`75e397e2280dde93b70a85aa926f4282c728eacc84dfeb15ba7fb6ddd84628af`.
Artifacts: `.codex-analysis/codex-26.1007.30912-mention/` (archive, selected
chunks, formatted sources, `manifest/artifact.json`). No packaged code is executed.

In `formatted/webview/assets/`:

- `app-initial-6350d04672d0.js`: task row at 289680–290255 uses `Pn`, imported
  from shared `BO`; right/start alignment, 2px offset, interactive rich variant.
  `dRo` (288857) owns independent title marquee. `LKo` (296180) and `UKo`
  (296290–296385) own title and metadata layout: 320px maximum width, 6px/8px
  padding, 4px body gap, baseline-aligned header.
- `app-shared-8bd9d0399038.js`: exported `w5 as BO` (242614), `cSi`
  (242630–242990) interaction state, `lSi` (243019–243193) single floating
  surface. Initial delay 200ms, close grace 100ms, skip-delay grace 300ms.
  Keyboard focus opens immediately; touch is ignored. Floating positioning
  uses offset/flip/shift/size with 8px viewport padding.
- `app-shared-9a94b907ed47.css`: 12px radius (15px with superellipse), half-pixel
  border ring and `0 8px 16px -4px #0000001f` shadow. Desktop theme owner at
  initial chunk 221176: dark surface `#303030`, text `#ededed`, secondary
  `#afafaf`, border `#ffffff26`; corresponding light tokens retained.

## Deliberate Vestry adaptations

- One shared Radix floating surface replaces a generic styled Popover per row.
  Radix retains viewport collision handling; 100ms close grace permits moving
  into the card. This is not a port of Codex's safe-polygon algorithm.
- User requested smaller text: title uses **13px/430**, excerpt **12px/17px**,
  without full-answer paragraph margins. One row background owns the action
  rail. The source-only microinteraction update below supersedes the historical
  hover-only width reservation from 2026-10-13.
- **Do not copy skip-delay behavior for rich history.** Each new pointer target
  must dwell for 200ms, even when a previous preview was open. Keyboard focus
  remains immediate. Traversed rows neither mount answer renderers nor fetch
  history. Pending intents are canceled on leave, scroll, context menu, blur,
  selection, and unmount. Only one shared surface can be open.
- No visible-row or pointer-enter history prefetch. A settled hover reads the
  resident answer's `plain_text`, then the existing actor/revision Query cache,
  then `/history?preview=true`. The request finishes into that cache after
  closing, with a 10-second deadline. Fast sweeps still issue no requests.
- Navigation excerpts use the existing publication-owned `answer_plain_text`
  projection, limited to 600 characters in SQL. They are not new financial
  answers and do not mount the full answer/evidence renderer. Open the chat
  for its complete formatting, citations and evidence interactions.

## Historical status/action layout recovery, 2026-10-13

The installed archive hash still matches the manifest above. Scope: the row's
status and pin/archive layout, preserving Vestry's existing action handlers.

| Element/state | Bundled owner and lines | Recovered behavior |
| --- | --- | --- |
| Status | `_zo`, 289905-289940 | Inline flex slot, 20px glyph wrapper, -4px end margin; hidden on row hover or focus-visible when actions exist |
| Trailing layout | `_zo`, 289970-289973 and 290070-290100 | 3px start margin, 26px minimum with status; two actions require 56px minimum only on hover/focus |
| Action overlay | `xZo` 301211-301273 → `szo` 289596-289655; `o0` 290583 | Absolute end/top, full height, 52px width, 8px gap, 6px end padding, 2px end margin; opacity 0 → 1 |
| Action size | Shared CSS `_Button_eg66f_2[data-size="3xs"]`, 123; token at 3807 | 20px square (`--control-size-4xs`) |
| Touch | `o0`, 290583; `_zo` status visibility | Static, auto-width action rail; status hidden while actions remain available |

This describes the 2026-10-13 baseline. The 2026-10-15 source-only update below
replaces hover-dependent action width with stable reserved space and opacity
transitions; the title remains in normal flex flow. Existing Vestry icons, semantic status
mapping, navigation buttons, and backend read-cursor contract are outside this
layout port. Source comparison and component tests do not establish full
rendered one-to-one acceptance; live geometry/state comparison is outstanding.

## Mature mechanisms consulted

### Title overflow follow-up, 2026-10-13

Reference screenshots exposed an empty status slot on idle rows and the missing
marquee clip layer. Idle rows now leave the trailing rail empty; its 26px minimum
applied only when a status existed in that baseline. The current action rail
reserves 56px whenever actions are present, as specified below.

`SidebarTitle` follows `dRo → fRo/pRo/mRo` (initial JS 288857-289038) and
`_viewport/_clipViewport/_track/_content_a3okg` (initial CSS 4273-4346):
left fade .571429em, right fade 1.14286em, negative left clip margin balanced by
track padding, 2em/sec travel, 350ms initial rest, 33-sample
cubic-bezier(.49,.6,.7,1), one pass with forwards fill, and right-mask expansion
over the final quarter. Reduced motion and sidebar-scroll suppression remain.
No running application geometry comparison has been performed.

### Marquee no-motion report

The user reported no horizontal motion after the translated CSS change and
authorized code/tests only. Vite served the expected JS/CSS; compilation loss
was not established. The translated marquee rules have now been replaced by
the original CSS module excerpt in `sidebar-title-marquee.css`, including its
original selectors/keyframes. `SidebarTitle` places the three animation
variables on the clip node as `dRo` does; call sites supply the source `group`
hover boundary. Existing reduced-motion and scrolling suppression remain.
70 component tests passed, but they do not run CSS animation. The cause of the
reported live no-motion state and rendered recovery are not confirmed.

The subsequent screenshot comparison showed working marquee in the sources
panel but not in the sidebar. The sidebar-only percentage-width content wrapper
was replaced by the source's `flex min-w-0 flex-1 items-center` constraint; the
shared marquee was left unchanged. This is a source-alignment change, not a
confirmed live diagnosis under the user's code/tests-only boundary.

## Preview reveal timing

Pending requests render no summary or loading label. Only the resolved summary
fades in over 120ms, with reduced-motion support; the card, title, and metadata
retain their existing animation and visibility. Summary height is natural,
including empty-text states, with no reserved three-line space. Tests cover
pending/fast reveal without loading, error/retry, resident previews, and hover
request/cleanup behavior. Rendered animation has not been exercised.

- [Floating UI useHover](https://floating-ui.com/docs/usehover): opening delay,
  pointer rest, and short close delay for interactive handoff.
- [React memo](https://react.dev/reference/react/memo): local state and measured
  render boundaries before adding memoization indiscriminately.
- [React Profiler](https://react.dev/reference/react/Profiler): commit measurement.
- [TanStack Query cancellation](https://tanstack.com/query/v4/docs/react/guides/query-cancellation):
  leaving the signal unconsumed lets a confirmed read populate the cache after
  its hover observer unmounts; an independent deadline bounds the request.

## Controlled regression, 2026-10-13

Vitest/jsdom, React Profiler, 51 sidebar rows. Open the first preview, then cross
50 different rows at 10ms per row; history requests remain pending to isolate
interaction-induced work from server timing. Clear measurements after first open.

| Measurement during sweep | Prior warm-switch implementation | Repaired |
| --- | ---: | ---: |
| New history requests | 50 | 0 |
| React subtree commits | 150 | 2 |

After stopping for 200ms, exactly one new history request is made. Cold sweeps
also make zero requests. Regression covers resident canonical previews as well,
so the render-work bound does not depend on an empty cache. Existing tests cover
cached reuse, actor/revision isolation, completion after closing, scroll dismissal, touch,
context menus, pointer handoff and intentional omission of proposal cards.

The bound is at most two sweep commits, not one commit per row. These are
deterministic component measurements, **not Electron FPS or paint latency**.
No browser/desktop automation or package build was used for this verification;
source recovery and component tests do not prove rendered pixel parity.

## History loading failure, 2026-10-13

The active desktop sidecar log showed `/history` failing while deserializing
`AttributionGraphSnapshot`: persisted `schema_version=2` was rejected by the
live v3 model. Hover timing was independent of this failure. The preview also
rendered pending/error/no-data identically as no message body.

- `vestry/attribution/history.py` now verifies v2's original sorted-JSON proof
  before a read-time upcast. It reuses `rekey_persisted_attribution_payload`,
  derives source origin only from unambiguous persisted evidence references,
  and validates the resulting v3 graph. The live v3 contract remains strict.
- Original database rows, exact evidence values, document references and old
  verification receipts are not rewritten. A receipt for an old graph hash
  is not presented as verification of the converted graph.
- This is the established [upcasting pattern](https://docs.axoniq.io/axon-framework-reference/4.12/events/event-versioning/).
  UI states follow [TanStack's query state contract](https://tanstack.com/query/latest/docs/framework/react/guides/queries):
  loading, failed with retry, successful text, and successful without text.
- The sidebar no longer restores proposal/attachment blocks. Replies containing
  only cards show an explicit no-text state. The retired renderer excerpt mode
  and its sidebar-specific CSS were removed.

Read-only validation against the active embedded PostgreSQL database:
**208 v2 + 101 v3 = 309 documents/graphs passed** in 35.29 seconds. Five sampled
sessions then passed the real history service and output normalization (4–322ms
per sampled read); four had readable text and one legitimately contained only a
proposal card. Samples were subsequently exercised through the frontend parser
and renderer in jsdom. Private samples stayed outside the repository.

These are database/service/component checks; no Electron visual acceptance is
claimed. The existing rapid-hover request/commit bounds remain regression tests.


## Final root-cause simplification, 2026-10-13

The screenshot's last interaction expanded to about 37 MB through full history:
30 MB of runtime events plus a 5 MB attribution graph. A 93,151-byte execution
receipt appeared in 55 evidence items; answer-document and completion events
also embedded complete graphs. This remains audit/replay data, not navigation
input. Reducing `LIMIT` did not limit the size of one interaction.

All 386 stored rows were checked: every non-null document already had the
matching `answer_plain_text`. Reuse that existing projection. No new preview
table, column, write-time projection, lazy migration, receipt rewriting,
semaphore, per-session lock or second cache is retained. A trial cache column
was removed; original document/graph/audit signatures were unchanged.

Final validation used the actual current actor's 271 sessions under PostgreSQL
`transaction_read_only=on`, through `AnalysisService` and the real store. All
matched the original document's text prefix; cross-owner reads returned empty.
Each request executes one SELECT, no full-history hydration or follow-up reads.

- Screenshot session: 1,306 bytes; 0.268 ms service read (previously ~6 seconds).
- All sessions: median 0.097 ms, P95 0.351 ms; maximum response 1,764 bytes.
- 34 focused backend tests, 61 sidebar/query tests, and 47 full-answer renderer
  tests passed; desktop TypeScript check passed. These figures measure local service/component behavior, not
  browser network latency or Electron frame rate.

PostgreSQL's scalar projection and TanStack's existing cache suffice. No
original financial records or audit payloads were deleted or reformatted.

## Scroll suppression and observer correction, 2026-10-13

Re-read `dRo` at app-initial-6350d04672d0.js:288857–289038 and
its imported `Qm` (`z7`, exported as `rT`) in app-shared-8bd9d0399038.js.
The source observes viewport, track, and content separately, ignores measurements
when checkVisibility reports hidden content, and drives the marquee from group
hover. Restore track observation and the visibility guard. Remove the local
`data-scrolling` animation override, which forcibly cancelled both scroll and
mask animations on wheel/scroll events. Preview hover suppression remains in
its existing timer/ref path. No changes to the source marquee CSS or timings.
Code tests cover resize, hidden/revealed rows, and observer cleanup; the actual
reported rendered failure is not confirmed resolved without visual validation.


## Source-only microinteractions, 2026-10-15

Authorized scope: reuse actual open-claude-ui implementation, with only the
Vestry integration needed for its existing data and controls. No new lock,
validation layer, request policy, or safety gate is introduced.

Upstream: Caho1/open-claude-ui, revision
`2834bc158a4849f21c97cbb2e0b10525f6e646f1` (MIT, copyright 2026 Caho1).
License: `frontend/public/third-party/open-claude-ui.LICENSE`.

| Actual source | Vestry adaptation |
| --- | --- |
| `code-examples/DraggableSessionList.tsx`, opacity-based hover actions in normal flow | Preserve 56px for Vestry's existing two-action overlay; fade actions and status over 150ms rather than changing title width on hover |
| `code-examples/CdsButton.tsx`, `isLoading`, spinner, `disabled` | Expose real pin/archive request loading on those existing controls; use the existing error toast path for pin failures too |
| `code-examples/DraggableSessionList.tsx`, dragged-row opacity 0.4, scale 0.98 and dashed border | Use native HTML5 dragging, source-row feedback, target-row midpoint before/after placement, and Alt + arrow reordering; keep Vestry preference persistence and filtered slots. The dashed outline follows the row content, excluding the handle gutter. |
| `code-examples/ThinkingAccordion.tsx`, height/opacity transition, 200ms and `[0.16, 1, 0.3, 1]` | Use the same transition for session/group reveal and the loaded hover-preview summary |

The source does not implement a cross-group FLIP engine or an independent drag
overlay; neither is added. The image-specific shared-element hook is not
repurposed for sidebar rows. The app-shell spring, peek interaction, existing
server/cache ownership, hover intent and reduced-motion behavior are retained.

### Composer and drag correction

Removed the custom expanded editor button, `/expand`, expanded editor sizing and
presentation preference. Neither upstream composer implements these controls.
File drag retains Vestry's existing panel overlay and UploadCardIllustration
animation, per the user's explicit correction. Its existing event owner is unchanged.
No custom sidebar ghost, FLIP animation or new defensive layer is introduced.

### Attachment entry correction

The composer uses native content height, as ChatComposer.tsx does. Removed the
measured composer-body height hook/CSS transition, card position projection,
vertical entry/exit motion, presence exits and animated attachment-strip height.
Attachment entry uses only AttachmentCard.tsx / cds-theme.css's actual
`file-thumbnail-grow-in` (0.85 to 1, opacity 0 to 1, 250ms,
`cubic-bezier(.165, .84, .44, 1)`) and its 200ms tile transition. The existing
reduced-motion rule remains. Upload/preview updates keep the same card node and
do not replay entry. The user-preserved file-drag overlay is unchanged.
