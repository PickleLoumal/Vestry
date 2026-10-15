# Workbook rendering ownership

`LedgerWorkbook` remains the only editable Univer workbook. Its commands,
formula engine, history, clipboard and proposal save/approval boundary are
unchanged. `workbookWorkerRendering` projects resolved cell display values and
styles into a read-only `Worksheet` in `workbookRender.worker`.

The worker uses Univer's own `SpreadsheetSkeleton` and `Spreadsheet` to lay out
and paint cell backgrounds, gridlines, borders and text on `OffscreenCanvas`.
It transfers `ImageBitmap` frames. The main thread composites each native pane
under the existing headers, selection, editor and Vestry Selection portals.
This is not a second spreadsheet implementation or a second writable workbook.

There is at most one paint in flight and one latest pending view. Model revisions
invalidate outdated frames; theme, sheet, canvas size and device-pixel ratio
must also match before a frame is accepted. Frozen panes are cropped and
reprojected separately while waiting for the next frame. Hidden workbooks stop
dispatching paint requests. Replaced bitmaps are closed and disposed workbooks
terminate their workers.

Selection portals derive visible cells from active native viewports, independently
of raster caches. They keep the original transaction picker components and row
IDs. Description and amount retain native inline editing. The worker returns
visible text-overflow ranges; main-thread text geometry is populated on demand
for native hover/link hit testing.

`patches/@univerjs+engine-render+0.25.1.patch` exposes the native rendering
delegate and isolates browser-only canvas/input setup from the worker painter.
The existing `postinstall` applies it. Native font rendering creates a broken
image placeholder even for text-only sheets. The DOM owner decodes that native
resource and transfers an `ImageBitmap`; the worker font extension consumes its
pixels without constructing `Image` or installing a fake DOM.

Vite includes patch contents in its optimizer identity and watches them as
configuration dependencies. Editing an existing patch therefore invalidates the
optimized engine and triggers a full renderer reload, including its workers.
Backend restarts alone do not replace Electron's renderer modules. The patch
file and the installed dependency must both contain the adapter change; normal
dependency installation uses the existing `patch-package` postinstall.

## Local reference

The source reference is the locally extracted Codex/ChatGPT ASAR, build
`26.1007.30912`: `workbook-panel-4f197d9d8ac4.js` creates the worker and composites
bitmap frames; `runtime.worker-e6675a4130c8.js` imports CSV, draws offscreen and
transfers bitmaps. The reference snapshot is under
`/tmp/codex-profile-20261011/raw/extracted/webview/assets`.

This adaptation follows that worker/compositor boundary while preserving
Vestry's existing Univer editing and selection components. It does not reuse
Codex's workbook implementation. No runtime, visual, build or test verification
was performed for this change, as requested by the user.
