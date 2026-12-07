import { getDocument, PDFWorker, PasswordResponses, type PDFDocumentProxy, type RenderTask } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import type { EventBus, PDFViewer } from 'pdfjs-dist/web/pdf_viewer.mjs'
import { useEffect, useRef, useState } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { WorkspaceButton } from './WorkspaceChrome'
import { RunningSpinner } from '@/components/ui/spinner'
import { ChevronDown, Search } from '@/components/icons/AppIcons'
import { Download04Icon, RotateClockwiseIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { VestrySelectionMenuContent, VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import 'pdfjs-dist/web/pdf_viewer.css'
import './pdfPreview.css'

const zoomLevels = [25, 50, 100, 150, 200]
const sidebarWidth = 128
const sidebarTransition = { type: 'spring', duration: 0.24, bounce: 0 } as const

/** PDF.js owns rendering, text selection, links, search and visible-page scheduling. */
export default function PdfPreview({ blob, name }: { blob: Blob; name: string }) {
  const reducedMotion = useReducedMotion()
  const container = useRef<HTMLDivElement>(null)
  const pages = useRef<HTMLDivElement>(null)
  const runtime = useRef<{ viewer: PDFViewer; bus: EventBus } | null>(null)
  const passwordCallback = useRef<((password: string) => void) | null>(null)
  const searchInput = useRef<HTMLInputElement>(null)
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null)
  const [page, setPage] = useState(1)
  const [zoom, setZoom] = useState('page-width')
  const [zoomPercent, setZoomPercent] = useState(100)
  const [zoomOpen, setZoomOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [matches, setMatches] = useState({ current: 0, total: 0 })
  const [thumbnails, setThumbnails] = useState(false)
  const [thumbnailsMounted, setThumbnailsMounted] = useState(false)
  const [sidebarReserved, setSidebarReserved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [password, setPassword] = useState('')
  const [passwordPrompt, setPasswordPrompt] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const viewport = container.current
    const pageContainer = pages.current
    if (!viewport || !pageContainer) return
    const lifetime = new AbortController()
    let loadingTask: ReturnType<typeof getDocument> | undefined
    let worker: Worker | undefined
    let pdfWorker: PDFWorker | undefined
    let viewer: PDFViewer | undefined
    setLoading(true)
    setError(null)
    setDocument(null)
    setPage(1)
    setPasswordPrompt(null)
    const fail = (reason: unknown) => {
      if (lifetime.signal.aborted) return
      setLoading(false)
      setError(reason instanceof Error ? reason.message : 'Could not load this PDF.')
    }
    void (async () => {
      try {
        // Load the viewer only after the PDF.js core, as in Codex's document owner.
        const { EventBus, PDFViewer, PDFLinkService, PDFFindController, DownloadManager } =
          await import('pdfjs-dist/web/pdf_viewer.mjs')
        const bytes = new Uint8Array(await blob.arrayBuffer())
        if (lifetime.signal.aborted) return
        const bus = new EventBus()
        const assets = new URL(`${import.meta.env.BASE_URL}pdfjs/`, window.location.href).href
        const links = new PDFLinkService({ eventBus: bus, externalLinkTarget: 2,
          externalLinkRel: 'noopener noreferrer nofollow' })
        const find = new PDFFindController({ eventBus: bus, linkService: links })
        // abortSignal is implemented by PDF.js 5.4.296 but omitted from its public options type.
        const viewerOptions = { container: viewport, viewer: pageContainer, eventBus: bus,
          linkService: links, findController: find, downloadManager: new DownloadManager(),
          imageResourcesPath: `${assets}images/`,
          abortSignal: lifetime.signal }
        viewer = new PDFViewer(viewerOptions)
        links.setViewer(viewer)
        runtime.current = { viewer, bus }
        bus.on('pagesinit', () => {
          if (!viewer || lifetime.signal.aborted) return
          viewer.currentScaleValue = 'page-width'
          setZoom('page-width')
          setLoading(false)
        })
        bus.on('pagechanging', ({ pageNumber }: { pageNumber: number }) => setPage(pageNumber))
        bus.on('scalechanging', ({ scale, presetValue }: { scale: number; presetValue?: string }) => {
          setZoom(presetValue || String(Math.round(scale * 100)))
          setZoomPercent(Math.round(scale * 100))
        })
        bus.on('updatefindmatchescount', ({ matchesCount }: { matchesCount: typeof matches }) => setMatches(matchesCount))
        bus.on('updatefindcontrolstate', ({ matchesCount }: { matchesCount: typeof matches }) => setMatches(matchesCount))
        bus.on('pagerendered', ({ error }: { error?: unknown }) => { if (error) fail(error) })
        worker = new Worker(new URL(workerUrl, window.location.href), { type: 'module' })
        worker.addEventListener('error', fail, { signal: lifetime.signal })
        pdfWorker = PDFWorker.create({ port: worker })
        loadingTask = getDocument({ data: bytes, worker: pdfWorker,
          cMapUrl: `${assets}cmaps/`, cMapPacked: true,
          standardFontDataUrl: `${assets}standard_fonts/`,
          wasmUrl: `${assets}wasm/`, iccUrl: `${assets}iccs/`,
        })
        loadingTask.onPassword = (submit: (password: string) => void, reason: number) => {
          passwordCallback.current = submit
          setPasswordPrompt(reason === PasswordResponses.INCORRECT_PASSWORD ? 'Incorrect password. Try again.' : 'Enter the PDF password.')
          setLoading(false)
        }
        const pdf = await loadingTask.promise
        if (lifetime.signal.aborted) return
        setPasswordPrompt(null)
        setDocument(pdf)
        links.setDocument(pdf)
        viewer.setDocument(pdf)
      } catch (reason) { fail(reason) }
    })()
    // Sidebar motion keeps the viewport size fixed. Its completion commits
    // the final width once; PDF.js then refits without competing with motion.
    const resize = new ResizeObserver(() => {
      const scale = viewer?.currentScaleValue
      if (viewer?.pdfDocument && scale && ['page-width', 'page-fit', 'auto'].includes(scale))
        viewer.currentScaleValue = scale
    })
    resize.observe(viewport)
    return () => {
      lifetime.abort()
      resize.disconnect()
      runtime.current = null
      passwordCallback.current = null
      if (viewer) {
        // PDF.js accepts null to detach the document; its published type omits null.
        viewer.setDocument(null!)
      }
      void loadingTask?.destroy().catch(() => {})
      pdfWorker?.destroy()
      worker?.terminate()
      pageContainer.replaceChildren()
    }
  }, [blob, attempt])

  const find = (previous = false, again = true) => runtime.current?.bus.dispatch('find', {
    source: searchInput.current, type: again ? 'again' : '', query, findPrevious: previous,
    caseSensitive: false, entireWord: false, highlightAll: true, matchDiacritics: false,
  })
  useEffect(() => {
    const timer = window.setTimeout(() => find(false, false), 200)
    return () => window.clearTimeout(timer)
  }, [query, document])
  const go = (next: number) => {
    if (runtime.current && document && Number.isFinite(next))
      runtime.current.viewer.currentPageNumber = Math.min(document.numPages, Math.max(1, next))
  }
  const download = () => {
    const url = URL.createObjectURL(blob)
    const link = window.document.createElement('a')
    link.href = url
    link.download = name
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const sidebarOpen = thumbnails && document !== null
  return <section className="cw-pdf flex h-full min-h-0 flex-col" aria-label={name}
    onKeyDown={event => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'f') {
        event.preventDefault(); event.stopPropagation()
        searchInput.current?.focus()
        searchInput.current?.select()
      }
    }}>
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
        {document && <motion.nav aria-label="PDF pages" className="cw-pdf-thumbnails"
          aria-hidden={!thumbnails} inert={!thumbnails}
          initial={false} animate={{ x: thumbnails ? 0 : '-100%', opacity: thumbnails ? 1 : 0 }}
          style={{ width: sidebarWidth, pointerEvents: thumbnails ? 'auto' : 'none' }}
          transition={reducedMotion ? { duration: 0 } : sidebarTransition}>
            {thumbnailsMounted && Array.from({ length: document.numPages }, (_, index) => <PdfThumbnail key={index}
              document={document} page={index + 1} selected={page === index + 1} onSelect={go} />)}
        </motion.nav>}
    <motion.div className="cw-pdf-toolbar" aria-label="PDF controls" initial={false}
      animate={{ left: 12 + (sidebarOpen ? sidebarWidth : 0) }}
      transition={reducedMotion ? { duration: 0 } : sidebarTransition}>
      <div className="cw-pdf-navigation">
      <WorkspaceButton icon="rightPanel" label="Toggle thumbnails" aria-pressed={thumbnails} onClick={() => {
        setThumbnailsMounted(true)
        setThumbnails(open => !open)
      }} />
      <WorkspaceButton icon="right" className="[&_.cw-icon]:rotate-180" label="Previous page" disabled={!document || page <= 1} onClick={() => go(page - 1)} />
      <span className="cw-pdf-page-count">
      <input key={page} type="number" min={1} max={document?.numPages ?? 1} defaultValue={page}
        aria-label="Page number" className="cw-pdf-page-input" disabled={!document}
        style={{ width: `${Math.max(String(page).length, String(document?.numPages ?? 1).length) + 0.5}ch` }}
        onBlur={event => go(Number(event.target.value))}
        onKeyDown={event => { if (event.key === 'Enter') go(Number(event.currentTarget.value)) }} />
      <span className="text-subtle">/ {document?.numPages ?? '—'}</span>
      </span>
      <WorkspaceButton icon="right" label="Next page" disabled={!document || page >= document.numPages} onClick={() => go(page + 1)} />
      </div>
      <search className="cw-pdf-search">
      <Search size={16} className="shrink-0 text-subtle" aria-hidden="true" />
      <input ref={searchInput} aria-label="Search in PDF" placeholder="Find in document" value={query}
        className="min-w-0 flex-1 bg-transparent outline-none" onChange={event => setQuery(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter') find(event.shiftKey); if (event.key === 'Escape') {
          setQuery(''); runtime.current?.bus.dispatch('findbarclose', {})
        } }} />
      {query && <span className="cw-pdf-search-navigation">
        <output className="shrink-0 text-subtle">{matches.current} / {matches.total}</output>
        <span className="cw-pdf-search-arrows">
        <WorkspaceButton icon="right" className="[&_.cw-icon]:rotate-180" label="Previous match" disabled={!matches.total} onClick={() => find(true)} />
        <WorkspaceButton icon="right" label="Next match" disabled={!matches.total} onClick={() => find()} />
        </span>
      </span>}
      </search>
      <div className="cw-pdf-actions">
        <Popover open={zoomOpen} onOpenChange={setZoomOpen}>
          <PopoverTrigger asChild>
            <button type="button" className="cw-pdf-pill" aria-label="PDF zoom" disabled={!document}>
              {zoomPercent}%<ChevronDown size={14} aria-hidden="true" />
            </button>
          </PopoverTrigger>
          <VestrySelectionMenuContent align="end" sideOffset={6} className="pt-1">
            {zoomLevels.map(value => <VestrySelectionMenuOption key={value} label={`${value}%`}
              selected={zoom === String(value)} onSelect={() => {
                const viewer = runtime.current?.viewer
                if (viewer) viewer.currentScaleValue = String(value / 100)
                setZoomOpen(false)
              }} />)}
            <hr className="my-1 h-px border-0 bg-border" />
            <VestrySelectionMenuOption label="Zoom to fit" selected={zoom === 'page-width'} onSelect={() => {
              const viewer = runtime.current?.viewer
              if (viewer) viewer.currentScaleValue = 'page-width'
              setZoomOpen(false)
            }} />
          </VestrySelectionMenuContent>
        </Popover>
        <Tooltip><TooltipTrigger asChild>
          <button type="button" className="cw-pdf-pill cw-pdf-icon-button" aria-label="Rotate clockwise" disabled={!document} onClick={() => {
            const viewer = runtime.current?.viewer
            if (viewer) viewer.pagesRotation = (viewer.pagesRotation + 90) % 360
          }}><HugeiconsIcon icon={RotateClockwiseIcon} size={18} strokeWidth={1.6} /></button>
        </TooltipTrigger><TooltipContent>Rotate</TooltipContent></Tooltip>
        <Tooltip><TooltipTrigger asChild>
          <button type="button" className="cw-pdf-pill cw-pdf-icon-button" aria-label="Download PDF" onClick={download}>
            <HugeiconsIcon icon={Download04Icon} size={18} strokeWidth={1.6} />
          </button>
        </TooltipTrigger><TooltipContent>Download</TooltipContent></Tooltip>
      </div>
    </motion.div>
      <motion.div className="absolute inset-y-0 left-0 min-w-0" initial={false}
        animate={{ x: sidebarOpen ? sidebarWidth : 0 }}
        transition={reducedMotion ? { duration: 0 } : sidebarTransition}
        onAnimationComplete={() => setSidebarReserved(sidebarOpen)}
        style={{ width: sidebarReserved ? `calc(100% - ${sidebarWidth}px)` : '100%' }}>
        {/* biome-ignore lint/a11y/noNoninteractiveTabindex: PDF.js requires a DIV container, and its scrollable region needs keyboard focus. */}
        <div ref={container} role="region" aria-label="PDF pages" className="cw-pdf-viewport absolute inset-0 overflow-auto" tabIndex={0}>
          <div ref={pages} className="pdfViewer" />
        </div>
        {(loading || error || passwordPrompt) && <div className="cw-pdf-status absolute inset-0 flex flex-col items-center justify-center gap-3 bg-background p-6">
          {error ? <><p role="alert">{error}</p><WorkspaceButton label="Retry PDF" onClick={() => setAttempt(attempt + 1)}>Retry</WorkspaceButton></> : passwordPrompt ?
            <form className="flex flex-col gap-3" onSubmit={event => {
              event.preventDefault(); passwordCallback.current?.(password); setPassword(''); setLoading(true); setPasswordPrompt(null)
            }}><label htmlFor="pdf-password">{passwordPrompt}</label><input id="pdf-password" type="password" value={password}
              className="rounded border border-border bg-background px-3 py-2" onChange={event => setPassword(event.target.value)} />
              <WorkspaceButton label="Unlock PDF" type="submit">Unlock</WorkspaceButton></form> :
            <><RunningSpinner className="size-4" /><output>Loading PDF…</output></>}
        </div>}
      </motion.div>
    </div>
  </section>
}

function PdfThumbnail({ document, page, selected, onSelect }: {
  document: PDFDocumentProxy; page: number; selected: boolean; onSelect: (page: number) => void
}) {
  const button = useRef<HTMLButtonElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(false)
  useEffect(() => {
    if (!button.current) return
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: '160px 0px' })
    observer.observe(button.current)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const target = canvas.current
    if (!target) return
    if (!visible) { target.width = 0; target.height = 0; return }
    let cancelled = false
    let task: RenderTask | undefined
    void document.getPage(page).then(pdfPage => {
      if (cancelled) return
      const viewport = pdfPage.getViewport({ scale: 1 })
      const scaled = pdfPage.getViewport({ scale: (96 * window.devicePixelRatio) / viewport.width })
      target.style.aspectRatio = `${viewport.width} / ${viewport.height}`
      target.width = Math.ceil(scaled.width); target.height = Math.ceil(scaled.height)
      task = pdfPage.render({ canvas: target, viewport: scaled })
      return task.promise
    }).catch(() => { /* The main page owns render errors; thumbnails remain navigable. */ })
    return () => { cancelled = true; task?.cancel() }
  }, [document, page, visible])
  return <button ref={button} type="button" className="cw-pdf-thumbnail" aria-label={`Page ${page}`}
    aria-current={selected ? 'page' : undefined} onClick={() => onSelect(page)}>
    <canvas ref={canvas} className="w-full bg-white" /><span>{page}</span>
  </button>
}
