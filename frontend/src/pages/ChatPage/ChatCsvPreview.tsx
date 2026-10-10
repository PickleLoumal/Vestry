import { toastIcons } from '@/components/ui/toast-icons'
import { WorkspaceFileTabs } from '@/components/chat-workspace/WorkspaceFileTabs'
import {
  WorkspaceButton,
  WorkspaceIcon,
  WorkspaceRow,
  WorkspaceSection,
  WorkspaceSummary,
} from '@/components/chat-workspace/WorkspaceChrome'
import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { AppSidebarResizeHandle } from '@/components/layout/AppSidebarResizeHandle'
import { csvWorkbook, decodeCsv } from '@/components/ledger-spreadsheet/csvWorkbook'
import { Button } from '@/components/ui/Button'
import { RunningSpinner } from '@/components/ui/spinner'
import { VestryDecisionPill } from '@/components/ui/VestryDecisionBar'
import { VestrySelectionMenuShell } from '@/components/ui/vestry-selection-menu'
import { customFetch, customFetchBlob } from '@/shared/api/fetcher'
import { LayoutAlignLeftIcon, LayoutAlignRightIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import * as Popover from '@radix-ui/react-popover'
import {
  type MotionValue,
  animate,
  motion,
  useMotionValue,
  useMotionValueEvent,
  useReducedMotion,
  useTransform,
} from 'framer-motion'
import {
  type ReactNode,
  Suspense,
  createContext,
  lazy,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { ChatSourceDetail, ChatSourcesBrowsePanel } from './ChatSourcesBrowsePanel'
import type { ChatSourceBrowseEntry } from './chatSources'
import { MemorySourceLink } from '@/components/memory/MemorySourceLink'
import { ConversationSourceLink } from '@/components/memory/ConversationSourceLink'
import { type ChatWorkspaceFile, proposalCsv } from './chatWorkspaceFiles'
import { flushLedgerEditor } from '@/components/ledger-spreadsheet/pendingEdits'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { proposalStatusLabel } from '@/components/tool-permission/ToolPermissionCard/shared/statusLabels'

const ProposalSpreadsheet = lazy(() => import('@/components/ledger-spreadsheet/ProposalSpreadsheet'))
const LedgerWorkbook = lazy(() => import('@/components/ledger-spreadsheet/LedgerWorkbook'))
const ignoreReady = () => {}
const EMPTY_FILES: ChatWorkspaceFile[] = []
type Uploads = {
  files: ChatFileAttachment[]
  add: (files: File[]) => void
  busy: boolean
}
type WorkspaceContextValue = {
  open: (file: ChatWorkspaceFile) => void
  setUploads: (uploads: Uploads | null) => void
}
const PreviewContext = createContext<WorkspaceContextValue | null>(null)

export function isCsvAttachment(file: Pick<ChatFileAttachment, 'name' | 'mediaType'>) {
  return /\.csv$/i.test(file.name) || file.mediaType.split(';')[0].trim() === 'text/csv'
}
export function ChatAttachmentIcon({ file }: { file: ChatWorkspaceFile }) {
  return <WorkspaceIcon name={isCsvAttachment(file) ? 'spreadsheet' : 'document'} className="!size-6 shrink-0" />
}
export function CsvPreviewButton({ file }: { file: ChatWorkspaceFile }) {
  const workspace = useContext(PreviewContext)
  if (!workspace || !isCsvAttachment(file)) return null
  return (
    <button
      type="button"
      aria-label={`Preview ${file.name}`}
      title={`Preview ${file.name}`}
      className="absolute inset-0 cursor-pointer rounded-[inherit] transition-colors hover:bg-zinc-900/[0.03] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      onClick={() => workspace.open(file)}
    />
  )
}

export function ChatSourceAttachment({ file }: { file: ChatWorkspaceFile }) {
  const workspace = useContext(PreviewContext)
  const csv = isCsvAttachment(file)
  return (
    <div className="flex w-full min-w-0 items-center gap-3 rounded-xl border border-border bg-background p-3">
      <ChatAttachmentIcon file={file} />
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="truncate text-sm font-medium text-strong" title={file.name}>
          {file.name}
        </span>
        <span className="truncate text-xs text-muted-foreground">
          {csv ? 'Spreadsheet · CSV' : file.mediaType}
        </span>
      </span>
      {'proposals' in file && (
        <div className="flex shrink-0 items-center gap-2" role="group" aria-label="Approval status">
          {[...new Set(file.proposals.map(({ proposalGroup }) => proposalGroup.status))].map((status) =>
            status === 'approved' || status === 'rejected' ? (
              <VestryDecisionPill
                key={status}
                outcome={status === 'approved' ? 'authorized' : 'declined'}
                authorizedLabel="Approved"
                declinedLabel="Rejected"
              />
            ) : (
              <span key={status} className="text-xs text-muted-foreground">
                {proposalStatusLabel(status)}
              </span>
            )
          )}
        </div>
      )}
      {workspace && csv && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-label={`Open ${file.name}`}
          onClick={() => workspace.open(file)}
        >
          Open
        </Button>
      )}
    </div>
  )
}

/** Register the existing composer's upload operation; no second upload pipeline. */
export function useWorkspaceUploads(
  files: ChatFileAttachment[],
  images: ChatFileAttachment[],
  add: (files: File[]) => void,
  busy: boolean
) {
  const setUploads = useContext(PreviewContext)?.setUploads
  useEffect(() => {
    setUploads?.({ files: [...files, ...images], add, busy })
    return () => setUploads?.(null)
  }, [setUploads, files, images, add, busy])
}

type WorkspaceTab = { id: string; file?: ChatWorkspaceFile; source?: ChatSourceBrowseEntry }
export function ChatCsvPreviewProvider({
  sessionId,
  children,
  files = EMPTY_FILES,
  running = false,
  sourceEntries,
}: {
  sessionId: string | undefined
  children: ReactNode
  files?: ChatWorkspaceFile[]
  running?: boolean
  sourceEntries?: ChatSourceBrowseEntry[]
}) {
  // Keying the state owner guarantees no cross-session file flashes or late reads.
  return (
    <ChatWorkspace
      key={sessionId ?? 'new'}
      {...{
        sessionId,
        children,
        files,
        running,
        sourceEntries,
      }}
    />
  )
}
function ChatWorkspace({
  sessionId,
  children,
  files,
  running,
  sourceEntries,
}: Required<
  Pick<Parameters<typeof ChatCsvPreviewProvider>[0], 'files' | 'running'>
> &
  Parameters<typeof ChatCsvPreviewProvider>[0]) {
  const [tabs, setTabs] = useState<WorkspaceTab[]>([])
  const tabScrollPosition = useRef(0)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [visible, setVisible] = useState(false)
  const [paneMounted, setPaneMounted] = useState(false)
  const [resizing, setResizing] = useState(false)
  const [full, setFull] = useState(false)
  const [details, setDetails] = useState(false)
  const [summaryOpen, setSummaryOpen] = useState(false)
  const [uploads, setUploads] = useState<Uploads | null>(null)
  const root = useRef<HTMLDivElement>(null)
  const headerActionsRef = useRef<HTMLDivElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const lastOpener = useRef<HTMLElement | null>(null)
  const sources = useMemo(
    () =>
      Array.from(
        new Map([...files, ...(uploads?.files ?? [])].map((file) => [file.id, file])).values()
      ),
    [files, uploads]
  )
  const resolvedTabs = tabs.flatMap((tab) => {
    if (!tab.file) return [tab]
    const file = sources.find((source) => source.id === tab.id)
    if (!file && 'proposals' in tab.file) return []
    return [{ ...tab, file: file ?? tab.file }]
  })
  const tabsRef = useRef(resolvedTabs)
  tabsRef.current = resolvedTabs
  const active = resolvedTabs.find((tab) => tab.id === activeId)
  const proposalTabs = resolvedTabs.filter((tab) => tab.file && 'proposals' in tab.file)
  const open = useCallback((file: ChatWorkspaceFile) => {
    lastOpener.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    setTabs((current) => {
      const existing = current.find((tab) => tab.id === file.id)
      return existing
        ? current.map((tab) => (tab.id === file.id ? { id: file.id, file } : tab))
        : [...current, { id: file.id, file }]
    })
    setActiveId(file.id)
    setVisible(true)
    setSummaryOpen(false)
  }, [])
  const context = useMemo(() => ({ open, setUploads }), [open])
  const showSources = () => {
    setTabs((current) =>
      current.some((tab) => tab.id === 'sources') ? current : [...current, { id: 'sources' }]
    )
    setActiveId('sources')
    setVisible(true)
    setSummaryOpen(false)
  }
  const openSource = (source: ChatSourceBrowseEntry) => {
    const id = `source:${source.url}`
    setTabs((current) => current.some((tab) => tab.id === id)
      ? current : [...current, { id, source }])
    setActiveId(id)
    setVisible(true)
    setSummaryOpen(false)
  }
  const closeTab = async (id: string) => {
    const tab = resolvedTabs.find((tab) => tab.id === id)
    if (tab?.file && 'proposals' in tab.file) {
      try {
        for (const { proposalGroup: group } of tab.file.proposals) {
          await flushLedgerEditor(group.group_id, group.version)
        }
      } catch {
        setActiveId(id)
        setVisible(true)
        return
      }
    }
    const currentTabs = tabsRef.current
    const index = currentTabs.findIndex((tab) => tab.id === id)
    const remaining = currentTabs.filter((tab) => tab.id !== id)
    setTabs((current) => current.filter((tab) => tab.id !== id))
    setActiveId((current) =>
      current === id ? (remaining[Math.min(index, remaining.length - 1)]?.id ?? null) : current
    )
    if (!remaining.length) hide()
  }
  // Codex zL/chi → PL, rNa and ZMa/QOa: animate the clip width while
  // retaining the pane's layout width, so its contents do not squeeze on entry.
  const reducedMotion = useReducedMotion()
  // One layout snapshot owns all non-animated dimensions. Only panel ratios
  // and visibility progress belong to Motion; controls never animate their slot.
  const [layout, setLayout] = useState({ width: 0, height: 0, controlsWidth: 0 })
  const paneRatio = useMotionValue<number | null>(null)
  // ASAR ypi / wpi: unified workspace panes have a 320px floor.
  const defaultPaneWidth = Math.max(
    320,
    Math.min(layout.height * 1.6, layout.width - 500),
    Math.min(640, layout.width - 352)
  )
  const maximumPaneWidth = Math.max(320, layout.width - 320)
  const splitPaneWidth = useTransform(paneRatio, (ratio) => ratio === null
    ? Math.min(maximumPaneWidth, defaultPaneWidth)
    : 320 + ratio * (maximumPaneWidth - 320))
  const openProgress = useMotionValue(0)
  const fullProgress = useMotionValue(0)
  // rNa: explicit inputs, shared by pane layout, clip, and divider. No second
  // size calculation in pointer handlers or a CSS compensation layer.
  const paneWidth = useTransform([splitPaneWidth, fullProgress], ([split, progress]: number[]) =>
    split + (layout.width - split) * Math.max(0, Math.min(1, progress)))
  const paneAnimatedWidth = useTransform([openProgress, paneWidth], ([progress, width]: number[]) =>
    Math.max(0, Math.min(1, progress)) * width)
  const chatFrameWidth = useTransform([splitPaneWidth, paneAnimatedWidth], ([split, occupied]: number[]) =>
    `${Math.max(0, layout.width - Math.min(split, occupied))}px`)
  const paneLayoutWidth = useTransform(paneWidth, (width) => (full ? '100%' : `${width}px`))
  // ZMa: a single polygon clips the retained tab row and body. It excludes
  // the measured controlsWidth used by the tab spacer; no painted cover.
  const paneClipPath = useTransform(paneAnimatedWidth, (width) => {
    if (full) return 'none'
    const end = Math.max(0, width - layout.controlsWidth)
    return `polygon(0 0, ${end}px 0, ${end}px var(--cw-toolbar-height), 100% var(--cw-toolbar-height), 100% 100%, 0 100%)`
  })
  // iAa -> RV/LV: consume observer layout boxes, not transformed DOM rects.
  // The static tab spacer and clip share the same observer measurement.
  const [layoutObserver] = useState(
    () =>
      new ResizeObserver((entries) => {
        const measured: Partial<typeof layout> = {}
        for (const entry of entries) {
          const box = Array.isArray(entry.borderBoxSize)
            ? entry.borderBoxSize[0]
            : entry.borderBoxSize
          const width = box ? box.inlineSize : entry.contentRect.width
          const height = box ? box.blockSize : entry.contentRect.height
          if (entry.target === headerActionsRef.current) measured.controlsWidth = width
          else if (entry.target === root.current) {
            measured.width = width
            measured.height = height
            // lNa initializes once, so resizing the window preserves the ratio.
            if (paneRatio.get() === null && width > 0) {
              const maximum = Math.max(320, width - 320)
              const initial = Math.max(
                320,
                Math.min(height * 1.6, width - 500),
                Math.min(640, width - 352)
              )
              paneRatio.set(maximum === 320 ? 0 : Math.min(1, (initial - 320) / (maximum - 320)))
            }
          }
        }
        setLayout((current) => {
          const next = { ...current, ...measured }
          return current.width === next.width &&
            current.height === next.height &&
            current.controlsWidth === next.controlsWidth
            ? current
            : next
        })
      })
  )
  // RV/rQi/iQi: observation belongs to the actual node's attach/detach cycle.
  // A replaced node must not keep using an effect's captured predecessor.
  const attachWorkspace = useCallback((node: HTMLDivElement | null) => {
    if (root.current) layoutObserver.unobserve(root.current)
    root.current = node
    if (node) layoutObserver.observe(node)
  }, [layoutObserver])
  const attachHeaderActions = useCallback((node: HTMLDivElement | null) => {
    if (headerActionsRef.current) layoutObserver.unobserve(headerActionsRef.current)
    headerActionsRef.current = node
    if (node) layoutObserver.observe(node)
  }, [layoutObserver])
  useLayoutEffect(() => {
    openProgress.stop()
    if (visible) setPaneMounted(true)
    if (reducedMotion) {
      openProgress.jump(Number(visible))
      if (!visible) setPaneMounted(false)
      return
    }
    const transition = { type: 'spring', duration: 0.5, bounce: 0.1 } as const
    const opening = animate(openProgress, Number(visible), {
      ...transition,
      onComplete: () => {
        if (!visible) setPaneMounted(false)
      },
    })
    return () => opening.stop()
  }, [visible, reducedMotion, openProgress])
  useLayoutEffect(() => {
    fullProgress.stop()
    if (reducedMotion) {
      fullProgress.jump(Number(full))
      return
    }
    const expanding = animate(fullProgress, Number(full), {
      type: 'spring',
      duration: 0.5,
      bounce: 0.1,
    })
    return () => expanding.stop()
  }, [full, reducedMotion, fullProgress])
  // bRi completes visibility before changing split/full layout. Letting both
  // springs run together multiplies their widths and produces a different path.
  const changeFull = useCallback((next: boolean) => {
    if (next === full) return
    openProgress.stop()
    openProgress.set(1)
    setFull(next)
  }, [full, openProgress])
  const hide = useCallback(() => {
    // Source BL skips the close animation when leaving full-width mode.
    if (full) {
      openProgress.jump(0)
      fullProgress.jump(0)
      setPaneMounted(false)
    }
    setVisible(false)
    setFull(false)
    lastOpener.current?.isConnected && lastOpener.current.focus()
  }, [full, openProgress, fullProgress])
  // ZMa + QMa: pointer motion may cross the split bounds. 160px is
  // NL(320), the source threshold for collapsing either workspace pane.
  const resizePane = useCallback((size: number) => {
    const width = layout.width
    const maximum = Math.max(320, width - 320)
    const open = size >= 160
    const expanded = size > maximum && width - size < 160
    setVisible(open)
    changeFull(open && expanded)
    if (open && !expanded) {
      const range = maximum - 320
      paneRatio.set(range === 0 ? 0 : Math.min(1, Math.max(0, (size - 320) / range)))
    }
  }, [changeFull, paneRatio, layout.width])
  useEffect(() => {
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      if (summaryOpen) setSummaryOpen(false)
      else if (visible) hide()
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [hide, summaryOpen, visible])
  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      toast.success('Copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Could not copy. Try again.')
    }
  }
  const sourceRows = (limit?: number) =>
    sources.slice(0, limit).map((file) => (
      <WorkspaceRow
        key={file.id}
        icon={isCsvAttachment(file) ? 'spreadsheet' : 'document'}
        onClick={() => open(file)}
        title={file.name}
      >
        {file.name}
      </WorkspaceRow>
    ))
  const summary = (
    <VestrySelectionMenuShell className="cw-island">
      <div className="cw-island-content">
        <WorkspaceSection title="Environment">
          <WorkspaceRow
            icon="runtime"
            onClick={() => {
              showSources()
              setDetails(true)
            }}
            trailing={<span className="cw-row-meta">{running ? 'Running' : 'Idle'}</span>}
          >
            Vestry Runtime
          </WorkspaceRow>
          <WorkspaceRow
            icon="document"
            onClick={() => void copy(sessionId ?? '')}
            title={sessionId}
          >
            Current session
            <span className="cw-row-meta"> · {sessionId?.slice(0, 8) ?? 'New conversation'}</span>
          </WorkspaceRow>
          <WorkspaceRow
            icon="folder"
            onClick={showSources}
            trailing={<span className="cw-row-meta">{sources.length}</span>}
          >
            Attachments
          </WorkspaceRow>
        </WorkspaceSection>
        <WorkspaceSection
          title="Sources"
          action={
            <WorkspaceButton
              icon="plus"
              label="Add attachments"
              disabled={!uploads || uploads.busy}
              onClick={() => picker.current?.click()}
            />
          }
        >
          {sourceRows(3)}
          {!!sourceEntries?.length && (
            <>
              {sourceEntries
                .filter((entry) => entry.kind)
                .slice(0, 3)
                .map((entry) => entry.kind === 'memory' ? (
                  <MemorySourceLink key={entry.url} id={entry.referenceId!} note={entry.title ?? ''} title={entry.body ? entry.title : undefined} onOpen={(title) => openSource({ ...entry, title })} />
                ) : (
                  <ConversationSourceLink key={entry.url} sessionId={entry.referenceId!} onOpen={(title) => openSource({ ...entry, title })} />
                ))}
              {sourceEntries.some((entry) => !entry.kind) && (
                <WorkspaceRow icon="link" onClick={showSources}>
                  Web sources
                  <span className="cw-row-meta">
                    {' '}
                    · {sourceEntries.filter((entry) => !entry.kind).length}
                  </span>
                </WorkspaceRow>
              )}
            </>
          )}
          {(sources.length > 0 || !!sourceEntries?.length) && (
            <WorkspaceRow icon="link" onClick={showSources}>
              View all
            </WorkspaceRow>
          )}
        </WorkspaceSection>
      </div>
    </VestrySelectionMenuShell>
  )
  const toolbar = (
    <div className="cw-chrome cw-header-actions">
      <WorkspaceButton
        icon="summary"
        label="Environment and sources"
        color={summaryOpen ? 'secondary' : 'ghost'}
        aria-pressed={summaryOpen}
        aria-expanded={summaryOpen}
        aria-controls="chat-workspace-summary"
        onClick={() => setSummaryOpen((open) => !open)}
      />
    </div>
  )
  const tabStrip = (visible || paneMounted) && (
    <WorkspaceFileTabs
      tabs={resolvedTabs.map((tab) => ({
        id: tab.id,
        title: tab.file?.name ?? tab.source?.title ?? 'Sources',
        icon: tab.file ? (isCsvAttachment(tab.file) ? 'spreadsheet' : 'document') : tab.source?.kind === 'memory' ? 'memory' : 'link',
      }))}
      activeId={activeId}
      scrollPosition={tabScrollPosition}
      onActivate={setActiveId}
      onClose={(id) => void closeTab(id)}
      onReorder={(ids) => setTabs((current) => ids.flatMap((id) => {
        const tab = current.find((tab) => tab.id === id)
        return tab ? [tab] : []
      }))}
      onDoubleClick={() => changeFull(!full)}
      afterSticky={<WorkspaceButton icon="plus" label="Browse files" onClick={showSources} />}
      after={<>
        <WorkspaceButton icon={full ? 'collapse' : 'expand'}
          label={full ? 'Restore split' : 'Expand panel'} aria-pressed={full}
          onClick={() => changeFull(!full)} />
        <div className="cw-header-spacer" style={{ width: layout.controlsWidth }} aria-hidden />
      </>}
    />
  )
  const panelActions = (
    <div ref={attachHeaderActions} className="cw-chrome cw-panel-actions">
      <WorkspaceButton
        className="cw-button-uniform"
        label={visible ? 'Close CSV preview' : 'Open side panel'}
        color={visible ? 'secondary' : 'ghost'}
        aria-pressed={visible}
        onClick={() => {
          if (visible) hide()
          else if (tabs.length) setVisible(true)
          else showSources()
        }}
      >
        <HugeiconsIcon
          icon={visible ? LayoutAlignLeftIcon : LayoutAlignRightIcon}
          size={16}
          strokeWidth={1.6}
          aria-hidden
        />
      </WorkspaceButton>
    </div>
  )
  return (
    <PreviewContext.Provider value={context}>
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        aria-label="Add conversation attachments"
        onChange={(event) => {
          uploads?.add(Array.from(event.target.files ?? []))
          event.target.value = ''
        }}
      />
      <div className="cw-workspace" data-chat-workspace>
        <div ref={attachWorkspace} className="cw-split" data-open={visible}>
          <header className="cw-chat-header" data-chat-workspace-toolbar>
            <div className="cw-header-context">{!full && toolbar}</div>
            <motion.div
              className="cw-header-slot"
              style={{ width: full ? layout.controlsWidth : paneAnimatedWidth }}
            >
              {panelActions}
            </motion.div>
          </header>
          <div className="cw-chat" inert={full && visible}>
            <motion.div className="cw-chat-frame" style={{ width: chatFrameWidth }}>
              <div className="cw-chat-content">
                {children}
                <WorkspaceSummary open={summaryOpen} fullWidth={full}>
                  {summary}
                </WorkspaceSummary>
              </div>
            </motion.div>
          </div>
          {(visible || paneMounted || resizing || proposalTabs.length > 0) && (
            <motion.aside
              style={{ width: paneAnimatedWidth }}
              aria-hidden={!visible}
              inert={!visible && !resizing}
              className="cw-chrome cw-panel"
              data-full={full}
              aria-label={active?.file ? `CSV preview: ${active.file.name}` : active?.source ? `Source: ${active.source.title}` : 'Sources'}
            >
              <div className="cw-pane-resize">
                {((visible && !full) || resizing) && (
                  <WorkspaceResizeHandle
                    paneWidth={paneWidth}
                    workspaceWidth={layout.width}
                    defaultPaneWidth={defaultPaneWidth}
                    setSize={resizePane}
                    onResizingChange={setResizing}
                  />
                )}
              </div>
              <motion.div className="cw-pane-clip" style={{ clipPath: paneClipPath }}>
                <motion.div
                  className="cw-pane-frame"
                  style={{ width: paneLayoutWidth, minWidth: paneLayoutWidth }}
                >
                  <div className="cw-pane-content">
                    {tabStrip}
                    <div
                      id="chat-file-panel"
                      role="tabpanel"
                      className="flex min-h-0 flex-1 flex-col overflow-hidden"
                    >
                      {proposalTabs.map((tab) => (
                        <div key={tab.id} className="min-h-0 flex-1 flex-col" style={{ display: tab.id === activeId ? 'flex' : 'none' }}>
                          <FilePreview file={tab.file!} />
                        </div>
                      ))}
                      {active?.file ? (
                        !('proposals' in active.file) && (
                          <FilePreview
                            key={`${active.file.id}:${active.file.sha256}`}
                            file={active.file}
                          />
                        )
                      ) : (
                        <div className="cw-file-content overflow-auto!">
                          {active?.source
                            ? <ChatSourceDetail key={active.id} entry={active.source} onOpenSource={openSource} />
                            : <ChatSourcesBrowsePanel entries={sourceEntries ?? []} files={sources} onOpenFile={open} onOpenSource={openSource} />}
                        </div>
                      )}
                    </div>
                    {details && (
                      <section className="cw-detail" aria-label="File information">
                        <div className="cw-file-toolbar">
                          <span className="cw-breadcrumb">
                            {active?.file ? 'File information' : 'Session information'}
                          </span>
                          <WorkspaceButton
                            icon="close"
                            label="Close file information"
                            onClick={() => setDetails(false)}
                          />
                        </div>
                        <dl>
                          <dt>Session</dt>
                          <dd>{sessionId ?? 'New conversation'}</dd>
                          <dt>Runtime status</dt>
                          <dd>{running ? 'Running' : 'Idle'}</dd>
                          {active?.file && (
                            <>
                              <dt>Path</dt>
                              <dd>{active.file.relativePath}</dd>
                              {'proposals' in active.file ? (
                                <>
                                  <dt>Source</dt>
                                  <dd>Chat reply</dd>
                                  <dt>Proposals</dt>
                                  <dd>{active.file.proposals.length}</dd>
                                </>
                              ) : (
                                <>
                                  <dt>File size</dt>
                                  <dd>{active.file.byteLength.toLocaleString()} bytes</dd>
                                  <dt>SHA-256</dt>
                                  <dd>{active.file.sha256}</dd>
                                </>
                              )}
                            </>
                          )}
                        </dl>
                      </section>
                    )}
                  </div>
                </motion.div>
              </motion.div>
            </motion.aside>
          )}
        </div>
      </div>
    </PreviewContext.Provider>
  )
}

// ASAR ZMa/QMa: subscribe at the divider boundary, not in the transcript
// owner. Microtasks commit only the latest width after Motion's derivations.
function WorkspaceResizeHandle({
  paneWidth,
  workspaceWidth,
  defaultPaneWidth,
  setSize,
  onResizingChange,
}: {
  paneWidth: MotionValue<number>
  workspaceWidth: number
  defaultPaneWidth: number
  setSize: (size: number) => void
  onResizingChange: (resizing: boolean) => void
}) {
  const [size, setCurrentSize] = useState(() => paneWidth.get())
  useMotionValueEvent(paneWidth, 'change', (next) => {
    queueMicrotask(() => {
      if (paneWidth.get() === next) setCurrentSize(next)
    })
  })
  return (
    <AppSidebarResizeHandle
      edge="left"
      ariaLabel="Resize workspace panes"
      minimumSize={320}
      maximumSize={Math.max(320, workspaceWidth - 320)}
      defaultSize={defaultPaneWidth}
      getCurrentSize={() => size}
      setSize={setSize}
      onResizingChange={onResizingChange}
    />
  )
}

function FilePreview({ file }: { file: ChatWorkspaceFile }) {
  const [loadedData, setData] = useState<{
    blob: Blob
    text: string
    csv: ReturnType<typeof csvWorkbook> | null
  } | null>(null)
  const [error, setError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [source, setSource] = useState(false)
  const [url, setUrl] = useState<string | null>(null)
  const [sourceText, setSourceText] = useState<string | null>(null)
  const generatedData = useMemo(() => {
    if (!('proposals' in file)) return null
    const text = proposalCsv(file.proposals.map((proposal) => proposal.proposalGroup))
    return { text, blob: new Blob([text], { type: 'text/csv;charset=utf-8' }), csv: null }
  }, [file])
  const data = generatedData ?? loadedData
  const csv = isCsvAttachment(file)
  const image = file.mediaType.startsWith('image/')
  const pdf = file.mediaType === 'application/pdf'
  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt deliberately restarts the same authenticated read on retry.
  useEffect(() => {
    if ('proposals' in file) return
    const controller = new AbortController()
    setData(null)
    setError(false)
    void customFetchBlob(
      file.contentHref,
      { sha256: file.sha256, byteLength: file.byteLength },
      {},
      controller.signal
    )
      .then(async (blob) => {
        const bytes = new Uint8Array(await blob.arrayBuffer())
        if (controller.signal.aborted) return
        const text = image || pdf ? '' : decodeCsv(bytes)
        setData({
          blob,
          text,
          csv: csv ? csvWorkbook(text, file.id, file.name) : null,
        })
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true)
      })
    return () => controller.abort()
  }, [file, attempt, csv, image, pdf])
  useEffect(() => {
    if (!data || (!image && !pdf)) return
    const objectUrl = URL.createObjectURL(data.blob)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [data, image, pdf])
  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      toast.success('Copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Could not copy. Try again.')
    }
  }
  const exportData = async () => {
    if (!('proposals' in file)) return data
    try {
      for (const { proposalGroup: group } of file.proposals) {
        await flushLedgerEditor(group.group_id, group.version)
      }
    } catch {
      // The editor owns the persistent error toast and its retry/discard actions.
      return null
    }
    const current = await Promise.all(file.proposals.map(async ({ proposalGroup: group }) =>
      (await customFetch<{ proposal_group: ProposalGroupView }>(
        `/agents/proposal-groups/${encodeURIComponent(group.group_id)}`
      )).proposal_group
    ))
    const text = proposalCsv(current)
    return { text, blob: new Blob([text], { type: 'text/csv;charset=utf-8' }) }
  }
  const exportFile = async (download: boolean) => {
    try {
      const current = await exportData()
      if (!current) return
      if (!download) {
        await copy(current.text)
        return
      }
      const objectUrl = URL.createObjectURL(current.blob)
      const anchor = document.createElement('a')
      anchor.href = objectUrl
      anchor.download = file.name
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not export the file.')
    }
  }
  const toggleSource = () => {
    if (source || !('proposals' in file)) {
      setSource(!source)
      return
    }
    void exportData()
      .then((current) => {
        if (!current) return
        setSourceText(current.text)
        setSource(true)
      })
      .catch((error) =>
        toast.error(error instanceof Error ? error.message : 'Could not read the source.')
      )
  }

  return (
    <>
      <div className="cw-file-toolbar">
        <nav className="cw-breadcrumb" aria-label="File path">
          <span>Chat</span>
          <WorkspaceIcon name="right" />
          <span>{'proposals' in file ? 'proposals' : 'attachments'}</span>
          <WorkspaceIcon name="right" />
          <span title={file.relativePath}>{file.name}</span>
        </nav>
        {csv && (
          <WorkspaceButton
            label={source ? 'View table' : 'View source'}
            aria-pressed={source}
            onClick={toggleSource}
          >
            {source ? 'View table' : 'View source'}
          </WorkspaceButton>
        )}
        <WorkspaceButton
          icon="copy"
          label="Copy file contents"
          disabled={!data || image || pdf}
          onClick={() => void exportFile(false)}
        />
        <Popover.Root>
          <Popover.Trigger asChild>
            <WorkspaceButton
              icon="folder"
              label="File actions"
              className="border! border-border!"
            >
              Download
              <WorkspaceIcon name="down" />
            </WorkspaceButton>
          </Popover.Trigger>
          <Popover.Portal>
            <Popover.Content align="end" sideOffset={6} className="cw-chrome cw-popover">
              <VestrySelectionMenuShell className="cw-island">
                <div className="cw-island-content">
                  <WorkspaceSection title={file.name}>
                    <WorkspaceRow icon="folder" disabled={!data} onClick={() => void exportFile(true)}>
                      {'proposals' in file ? 'Download CSV' : 'Download original'}
                    </WorkspaceRow>
                    <WorkspaceRow icon="copy" onClick={() => void copy(file.relativePath)}>
                      Copy path
                    </WorkspaceRow>
                  </WorkspaceSection>
                </div>
              </VestrySelectionMenuShell>
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      </div>
      <div className="cw-file-content">
        {'proposals' in file ? (
          <>
            <div className="h-full min-h-0 flex-col" style={{ display: source ? 'none' : 'flex' }}>
              <Suspense fallback={<PreviewLoading />}>
                <ProposalSpreadsheet {...file} />
              </Suspense>
            </div>
            {source && <pre className="cw-raw">{sourceText ?? data?.text}</pre>}
          </>
        ) : error ? (
          <div role="alert" className="cw-status">
            <p>Could not preview this CSV.</p>
            <WorkspaceButton label="Try again" onClick={() => setAttempt((value) => value + 1)}>
              Try again
            </WorkspaceButton>
          </div>
        ) : !data ? (
          <PreviewLoading />
        ) : image ? (
          url && <img src={url} alt={file.name} className="h-full w-full object-contain p-5" />
        ) : pdf ? (
          url && <iframe src={url} title={file.name} className="h-full w-full border-0" />
        ) : data.csv && !source ? (
          <Suspense fallback={<PreviewLoading />}>
            <LedgerWorkbook
              initialData={data.csv.workbook}
              sheets={[]}
              lookup={{}}
              editable={false}
              onReady={ignoreReady}
            />
          </Suspense>
        ) : (
          <pre className="cw-raw">{data.text}</pre>
        )}
      </div>
    </>
  )
}
function PreviewLoading() {
  return (
    <div className="cw-status">
      <RunningSpinner className="size-4" />
    </div>
  )
}
