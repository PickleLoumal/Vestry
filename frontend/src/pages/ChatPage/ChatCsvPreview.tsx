import {
  WorkspaceButton,
  WorkspaceIcon,
  WorkspaceRow,
  WorkspaceSection,
  WorkspaceScrollArea,
  WorkspaceSourceGroup,
  WorkspaceSummary,
  workspaceFileIcon,
} from '@/components/chat-workspace/WorkspaceChrome'
import { WorkspaceFileTabs } from '@/components/chat-workspace/WorkspaceFileTabs'
import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { AppSidebarResizeHandle } from '@/components/layout/AppSidebarResizeHandle'
import { type csvWorkbook, decodeCsv } from '@/components/ledger-spreadsheet/csvWorkbook'
import { parseCsvWorkbook } from '@/components/ledger-spreadsheet/parseCsvWorkbook'
import { flushLedgerEditor } from '@/components/ledger-spreadsheet/pendingEdits'
import { ConversationSourceLink } from '@/components/memory/ConversationSourceLink'
import { MemorySourceLink } from '@/components/memory/MemorySourceLink'
import { proposalStatusLabel } from '@/components/tool-permission/ToolPermissionCard/shared/statusLabels'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { Button } from '@/components/ui/Button'
import { VestryDecisionPill } from '@/components/ui/VestryDecisionBar'
import { RunningSpinner } from '@/components/ui/spinner'
import { toastIcons } from '@/components/ui/toast-icons'
import { VestrySelectionMenuShell } from '@/components/ui/vestry-selection-menu'
import { customFetch, customFetchBlob } from '@/shared/api/fetcher'
import { NavigationIcon } from '@/components/icons/NavigationIcon'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import { GMAIL_PRESENTATION } from '@/lib/pluginPresentation'
import { gmailPreviewFromUrl, preferGmailPreview, type GmailAttachmentPreview } from '@/lib/gmailPreview'
import { ChatSourceLinkContext } from '@/components/chat/ChatSourceLink'
import { previewAttachmentPluginsGmailSessionsSessionIdAttachmentsPost } from '@/shared/api/generated/endpoints/gmail-connection/gmail-connection'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { useQueryClient } from '@tanstack/react-query'
import { File01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import * as Popover from '@radix-ui/react-popover'
import {
  type MotionValue,
  animate,
  motion,
  useMotionValue,
  useMotionValueEvent,
  useTransform,
} from 'framer-motion'
import {
  type ReactNode,
  Suspense,
  createContext,
  lazy,
  memo,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { toast } from 'sonner'
import { Link } from 'react-router'
import { ChatArtifactsBrowsePanel, ChatSourceDetail } from './ChatSourcesBrowsePanel'
import { WebSourcesList } from './WebSourcesList'
import type { ChatSourceBrowseEntry } from './chatSources'
import { type ChatWorkspaceFile, proposalCsv } from './chatWorkspaceFiles'

const ProposalSpreadsheet = lazy(() => import('@/components/ledger-spreadsheet/ProposalSpreadsheet'))
const LedgerWorkbook = lazy(() => import('@/components/ledger-spreadsheet/LedgerWorkbook'))
const PdfPreview = lazy(() => import('@/components/chat-workspace/PdfPreview'))
const ignoreReady = () => {}
const EMPTY_FILES: ChatWorkspaceFile[] = []
type Uploads = {
  files: ChatFileAttachment[]
  add: (files: File[]) => void
  busy: boolean
}
type WorkspaceContextValue = {
  sessionId?: string
  files: ChatWorkspaceFile[]
  open: (file: ChatWorkspaceFile) => void
  openSource: (source: ChatSourceBrowseEntry) => void
  openGmailAttachment?: (attachment: GmailAttachmentPreview) => Promise<void>
  setUploads: (uploads: Uploads | null) => void
}
const PreviewContext = createContext<WorkspaceContextValue | null>(null)

export function useChatWorkspaceSessionId() {
  return useContext(PreviewContext)?.sessionId
}

export function useChatWorkspaceFile(sourceId: string) {
  return useContext(PreviewContext)?.files.find(file =>
    file.id === sourceId || ('sourceId' in file && file.sourceId === sourceId))
}

export function useChatFilePreview() {
  return useContext(PreviewContext)?.open
}

export function useChatSourcePreview() {
  return useContext(PreviewContext)?.openSource
}

export function useGmailAttachmentPreview() {
  return useContext(PreviewContext)?.openGmailAttachment
}

export function isCsvAttachment(file: Pick<ChatFileAttachment, 'name' | 'mediaType'>) {
  return /\.csv$/i.test(file.name) || file.mediaType.split(';')[0].trim() === 'text/csv'
}
export function ChatAttachmentIcon({ file }: { file: ChatWorkspaceFile }) {
  return <WorkspaceIcon name={workspaceFileIcon(file)} className="size-6 shrink-0" />
}
export function CsvPreviewButton({ file }: { file: ChatWorkspaceFile }) {
  const workspace = useContext(PreviewContext)
  if (!workspace || (!isCsvAttachment(file) && workspaceFileIcon(file) !== 'pdf')) return null
  return (
    <button
      type="button"
      aria-label={`Preview ${file.name}`}
      title={`Preview ${file.name}`}
      className="absolute inset-0 cursor-pointer rounded-[inherit] transition-colors hover:bg-zinc-900/[0.03] dark:hover:bg-foreground/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      onClick={() => workspace.open(file)}
    />
  )
}

export function ChatSourceAttachment({ file }: { file: ChatWorkspaceFile }) {
  const workspace = useContext(PreviewContext)
  const csv = isCsvAttachment(file)
  return (
    <div className="flex h-[76px] w-full min-w-0 items-center gap-5 overflow-hidden rounded-xl border border-border bg-background px-5">
      <span
        aria-hidden="true"
        className="cw-result-file-icon mt-6 flex h-[64px] w-[60px] shrink-0 items-start justify-center rounded-t-[10px] pt-5"
      >
        <HugeiconsIcon icon={File01Icon} size={16} strokeWidth={1.4} />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="truncate text-sm font-medium text-strong" title={file.name}>
          {file.name}
        </span>
        <span className="truncate text-xs text-muted-foreground">
          {csv ? 'CSV' : file.mediaType}
        </span>
      </span>
      {'proposals' in file && (
        <fieldset className="flex shrink-0 items-center gap-2" aria-label="Approval status">
          {[...new Set(file.proposals.map(({ proposalGroup }) => proposalGroup.status))].map((status) =>
            status === 'pending' || status === 'approved' || status === 'rejected' ? (
              <VestryDecisionPill
                key={status}
                outcome={status === 'pending' ? 'pending' : status === 'approved' ? 'authorized' : 'declined'}
                authorizedLabel="Approved"
                declinedLabel="Rejected"
              />
            ) : (
              <span key={status} className="text-xs text-muted-foreground">
                {proposalStatusLabel(status)}
              </span>
            )
          )}
        </fieldset>
      )}
      {workspace && (csv || workspaceFileIcon(file) === 'pdf') && (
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
  showConversationActions = true,
  files = EMPTY_FILES,
  sourceEntries,
  sessionTokens,
}: {
  sessionId: string | undefined
  children: ReactNode
  showConversationActions?: boolean
  files?: ChatWorkspaceFile[]
  sourceEntries?: ChatSourceBrowseEntry[]
  sessionTokens?: number
}) {
  // Keying the state owner guarantees no cross-session file flashes or late reads.
  return (
    <ChatWorkspace
      key={sessionId ?? 'new'}
      {...{
        sessionId,
        children,
        files,
        showConversationActions,
        sourceEntries,
        sessionTokens,
      }}
    />
  )
}
function ChatWorkspace({
  showConversationActions,
  sessionId,
  children,
  files,
  sourceEntries,
  sessionTokens,
}: Required<
  Pick<Parameters<typeof ChatCsvPreviewProvider>[0], 'files'>
> &
  Parameters<typeof ChatCsvPreviewProvider>[0]) {
  const queryClient = useQueryClient()
  const [tabs, setTabs] = useState<WorkspaceTab[]>([])
  const tabScrollPosition = useRef(0)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [visible, setVisible] = useState(false)
  const [paneMounted, setPaneMounted] = useState(false)
  const [closingTab, setClosingTab] = useState<WorkspaceTab | null>(null)
  const [resizing, setResizing] = useState(false)
  const [full, setFull] = useState(false)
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
    if (tab.source?.gmail) {
      const latest = sourceEntries?.find(source => source.url === tab.source?.url)
      const gmail = latest?.gmail ? preferGmailPreview(tab.source.gmail, latest.gmail) : tab.source.gmail
      return [{ ...tab, source: { ...tab.source, title: gmail.subject, gmail } }]
    }
    if (!tab.file) return [tab]
    const file = sources.find((source) => source.id === tab.id)
    if (!file && 'proposals' in tab.file) return []
    return [{ ...tab, file: file ?? tab.file }]
  })
  const tabsRef = useRef(resolvedTabs)
  tabsRef.current = resolvedTabs
  const exiting = !visible && paneMounted && !resolvedTabs.length ? closingTab : null
  const displayedTabs = exiting ? [exiting] : resolvedTabs
  const active = exiting ?? resolvedTabs.find((tab) => tab.id === activeId)
  const proposalTabs = displayedTabs.filter((tab) => tab.file && 'proposals' in tab.file)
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
  const showArtifacts = () => {
    setTabs((current) =>
      current.some((tab) => tab.id === 'artifacts') ? current : [...current, { id: 'artifacts' }]
    )
    setActiveId('artifacts')
    setVisible(true)
    setSummaryOpen(false)
  }
  const openSource = useCallback((source: ChatSourceBrowseEntry) => {
    lastOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const id = `source:${source.url}`
    setTabs((current) => current.some((tab) => tab.id === id)
      ? current.map(tab => tab.id === id ? { ...tab, source: source.gmail && tab.source?.gmail
        ? { ...source, gmail: preferGmailPreview(tab.source.gmail, source.gmail) } : source } : tab)
      : [...current, { id, source }])
    setActiveId(id)
    setVisible(true)
    setSummaryOpen(false)
  }, [])
  const openGmailAttachment = useCallback(async (attachment: GmailAttachmentPreview) => {
    if (!sessionId) return
    const existing = attachment.sourceId && sources.find(file =>
      !('proposals' in file) && file.sourceId === attachment.sourceId)
    if (existing) {
      open(existing)
      return
    }
    // Tool results already carry the immutable file binding; do not fetch Gmail again.
    if (attachment.sourceId && attachment.sha256 && attachment.path && attachment.size !== undefined) {
      open({
        id: attachment.sourceId, sourceId: attachment.sourceId,
        name: attachment.name, mediaType: attachment.mediaType,
        relativePath: attachment.path.replace(/^\/data\//, ''),
        sha256: attachment.sha256, byteLength: attachment.size,
        contentHref: `/agents/sessions/${encodeURIComponent(sessionId)}/attachments/${encodeURIComponent(attachment.sourceId)}/content`,
      })
      return
    }
    const file = await previewAttachmentPluginsGmailSessionsSessionIdAttachmentsPost(sessionId, {
      message_id: attachment.messageId,
      attachment_id: attachment.attachmentId,
      filename: attachment.name,
    })
    open(file)
    void queryClient.invalidateQueries({ queryKey: ['chat-artifacts'] })
  }, [sessionId, sources, open, queryClient])
  const openSourceLink = useCallback((url: string, attachment?: ChatFileAttachment) => {
    if (attachment) {
      open(attachment)
      return true
    }
    const linkedMail = gmailPreviewFromUrl(url)
    const existing = sourceEntries?.find(entry => entry.gmail &&
      (entry.url === url || (linkedMail && entry.gmail.id === linkedMail.id)))
    const gmail = existing?.gmail ?? linkedMail
    if (!gmail) return false
    openSource({ url: gmail.url ?? `gmail:${gmail.id}`, domain: 'Gmail', kind: 'gmail', title: gmail.subject, gmail })
    return true
  }, [sourceEntries, openSource, open])
  const context = useMemo(() => ({ open, openSource, setUploads, files: sources, sessionId,
    openGmailAttachment: sessionId ? openGmailAttachment : undefined,
  }), [open, openSource, openGmailAttachment, sessionId, sources])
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
    if (!remaining.length) {
      setClosingTab(currentTabs[index] ?? null)
      hide()
    }
  }
  // Codex zL/chi → PL, rNa and ZMa/QOa: animate the clip width while
  // retaining the pane's layout width, so its contents do not squeeze on entry.
  const reducedMotion = usePrefersReducedMotion()
  // One layout snapshot owns all non-animated dimensions. Only panel ratios
  // and visibility progress belong to Motion; controls never animate their slot.
  const [layout, setLayout] = useState({ width: 0, height: 0, controlsWidth: 0 })
  // Below two minimum-width panes there is no split travel to animate.
  const immediate = reducedMotion || layout.width < 640 || resizing
  // Browsing sources and reading files have independent resize preferences.
  const sourcePaneRatio = useMotionValue<number | null>(null)
  const filePaneRatio = useMotionValue<number | null>(null)
  const paneRatio = active?.file ? filePaneRatio : sourcePaneRatio
  // Keep the existing wide file layout; source browsing starts compact.
  const defaultPaneWidth = active?.file ? Math.max(
    320,
    Math.min(layout.height * 1.6, layout.width - 500),
    Math.min(640, layout.width - 352)
  ) : 440
  const maximumPaneWidth = Math.max(320, layout.width - 320)
  // Initialize each content mode from its own default after the first measurement.
  // The observer only measures; a user-resized ratio is never overwritten.
  useLayoutEffect(() => {
    if (layout.width <= 0 || paneRatio.get() !== null) return
    const range = maximumPaneWidth - 320
    const initial = Math.min(maximumPaneWidth, defaultPaneWidth)
    paneRatio.set(range === 0 ? 0 : (initial - 320) / range)
  }, [paneRatio, layout.width, maximumPaneWidth, defaultPaneWidth])
  const splitPaneWidth = useTransform(paneRatio, (ratio) => ratio === null
    ? Math.min(maximumPaneWidth, defaultPaneWidth)
    : 320 + ratio * (maximumPaneWidth - 320))
  const openProgress = useMotionValue(0)
  const fullProgress = useMotionValue(0)
  const chatOpacity = useMotionValue(1)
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
    const finish = () => {
      if (!visible) setPaneMounted(false)
      setClosingTab(null)
    }
    if (visible) setPaneMounted(true)
    if (immediate || openProgress.get() === Number(visible)) {
      openProgress.jump(Number(visible))
      finish()
      return
    }
    const opening = animate(openProgress, Number(visible), {
      type: 'spring',
      stiffness: 1000,
      damping: 40,
      mass: 0.1,
      onComplete: finish,
    })
    return () => opening.stop()
  }, [visible, immediate, openProgress])
  useLayoutEffect(() => {
    if (immediate || !visible) {
      fullProgress.jump(Number(full))
      chatOpacity.jump(Number(!full))
      return
    }
    const resize = () => animate(fullProgress, Number(full), {
      type: 'spring', duration: 0.5, bounce: 0.1,
    })
    const fade = (opacity: number) => animate(chatOpacity, opacity, { duration: 0.08 })
    if (full) {
      if (chatOpacity.get() > 0) {
        animate(chatOpacity, 0, { duration: 0.08, onComplete: resize })
      } else resize()
    } else if (fullProgress.get() > 0.05) {
      const unsubscribe = fullProgress.on('change', progress => {
        if (progress <= 0.05) {
          unsubscribe()
          fade(1)
        }
      })
      resize()
      return () => {
        unsubscribe()
        fullProgress.stop()
        chatOpacity.stop()
      }
    } else {
      fullProgress.jump(0)
      if (chatOpacity.get() < 1) fade(1)
    }
    return () => {
      fullProgress.stop()
      chatOpacity.stop()
    }
  }, [full, visible, immediate, fullProgress, chatOpacity])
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
  const artifactRows = () =>
    sources.map((file) => (
      <WorkspaceRow
        key={file.id}
        icon={workspaceFileIcon(file)}
        className="[&_.cw-icon]:scale-125"
        onClick={() => open(file)}
        title={file.name}
      >
        {file.name}
      </WorkspaceRow>
    ))
  const summary = (
    <WorkspaceScrollArea surface className="cw-island">
      <div className="cw-island-content">
        <WorkspaceSection title="Artifacts" collapsible count={sources.length} action={
          <WorkspaceButton icon="plus" label="Add artifacts" disabled={!uploads || uploads.busy}
            onClick={() => picker.current?.click()} />
        }>
          {artifactRows()}
        </WorkspaceSection>
        <WorkspaceSection title="Sources" collapsible count={sourceEntries?.length ?? 0}>
          <WebSourcesList entries={sourceEntries ?? []} />
          <WorkspaceSourceGroup label="Gmail" icon={<PluginLogo plugin={GMAIL_PRESENTATION} size="mention" decorative />}
            count={sourceEntries?.filter(entry => entry.kind === 'gmail').length ?? 0}>
            {sourceEntries?.filter(entry => entry.kind === 'gmail').map(entry => (
              <WorkspaceRow key={entry.url} icon="gmail" onClick={() => openSource(entry)}>
                <span className="min-w-0 truncate">{entry.title || 'Email'}</span>
              </WorkspaceRow>
            ))}
          </WorkspaceSourceGroup>
          <WorkspaceSourceGroup label="Memory" icon={<WorkspaceIcon name="memory" />}
            count={sourceEntries?.filter(entry => entry.kind === 'memory').length ?? 0}>
            {sourceEntries?.filter(entry => entry.kind === 'memory').map(entry => (
              <MemorySourceLink key={entry.url} id={entry.referenceId!} note={entry.title ?? ''}
                title={entry.body ? entry.title : undefined} indented
                onOpen={title => openSource({ ...entry, title })} />
            ))}
          </WorkspaceSourceGroup>
          <WorkspaceSourceGroup label="Session" icon={<WorkspaceIcon name="conversation" />}
            count={sourceEntries?.filter(entry => entry.kind === 'conversation').length ?? 0}>
            {sourceEntries?.filter(entry => entry.kind === 'conversation').map(entry => (
              <ConversationSourceLink key={entry.url} sessionId={entry.referenceId!} indented
                onOpen={title => openSource({ ...entry, title })} />
            ))}
          </WorkspaceSourceGroup>
        </WorkspaceSection>
        <WorkspaceSection title="Usage">
          <dl
            className="m-0 flex min-h-8 items-center gap-2 text-[14px] text-foreground"
            title="Total tokens recorded for this session, updated after each turn."
          >
            <dt className="flex min-w-0 flex-1 items-center gap-2">
              <WorkspaceIcon name="usage" />
              Session usage
            </dt>
            <dd className="m-0 shrink-0 whitespace-nowrap tabular-nums">
              {sessionTokens === undefined ? '—' : `${sessionTokens.toLocaleString()} tokens`}
            </dd>
          </dl>
          <Button asChild variant="secondary" size="default"
            className="mb-1 w-full text-[14px] text-foreground hover:bg-foreground/10 dark:bg-control dark:hover:bg-control-hover">
            <Link to="/settings/plan-usage">Manage usage and credits</Link>
          </Button>
        </WorkspaceSection>
      </div>
    </WorkspaceScrollArea>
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
      tabs={displayedTabs.map((tab) => ({
        id: tab.id,
        title: tab.file?.name ?? tab.source?.title ?? 'Artifacts',
        icon: tab.file ? workspaceFileIcon(tab.file) : tab.source?.kind === 'gmail' ? 'gmail' : tab.source?.kind === 'memory' || tab.source?.kind === 'skill' ? 'memory' : 'link',
      }))}
      activeId={active?.id ?? null}
      scrollPosition={tabScrollPosition}
      onActivate={setActiveId}
      onClose={(id) => void closeTab(id)}
      onReorder={(ids) => setTabs((current) => ids.flatMap((id) => {
        const tab = current.find((tab) => tab.id === id)
        return tab ? [tab] : []
      }))}
      onDoubleClick={() => changeFull(!full)}
      afterSticky={<WorkspaceButton icon="plus" label="Browse artifacts" onClick={showArtifacts} />}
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
          else showArtifacts()
        }}
      >
        <NavigationIcon
          icon={visible ? 'ui_sidebar_collapse' : 'ui_sidebar_expand'}
          style={{ transform: 'scaleX(-1)' }}
          size={16}
          strokeWidth={1.6}
          aria-hidden
        />
      </WorkspaceButton>
    </div>
  )
  return (
    <PreviewContext.Provider value={context}>
      <ChatSourceLinkContext.Provider value={openSourceLink}>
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
          {(showConversationActions || visible || paneMounted) && (
            <header className="cw-chat-header" data-chat-workspace-toolbar>
              <div className="cw-header-context">{showConversationActions && !full && toolbar}</div>
              <motion.div
                className="cw-header-slot"
                style={{ width: full ? layout.controlsWidth : paneAnimatedWidth }}
              >
                {panelActions}
              </motion.div>
            </header>
          )}
          <motion.div className="cw-chat" style={{ opacity: chatOpacity }} inert={full && visible}>
            <motion.div className="cw-chat-frame" style={{ width: chatFrameWidth }}>
              <div className="cw-chat-content">
                {children}
                <WorkspaceSummary open={Boolean(showConversationActions && summaryOpen)} fullWidth={full}>
                  {summary}
                </WorkspaceSummary>
              </div>
            </motion.div>
          </motion.div>
          {(visible || paneMounted || resizing || proposalTabs.length > 0) && (
            <motion.aside
              style={{ width: paneAnimatedWidth, opacity: openProgress }}
              aria-hidden={!visible}
              inert={!visible && !resizing}
              className="cw-chrome cw-panel"
              data-full={full}
              aria-label={active?.file ? `CSV preview: ${active.file.name}` : active?.source ? `Source: ${active.source.title}` : 'Artifacts'}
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
                        <div key={tab.id} className="min-h-0 flex-1 flex-col" style={{ display: tab.id === active?.id ? 'flex' : 'none' }}>
                          <FilePreview file={tab.file!} active={visible && tab.id === activeId} />
                        </div>
                      ))}
                      {active?.file ? (
                        !('proposals' in active.file) && (
                          <FilePreview
                            key={`${active.file.id}:${active.file.sha256}`}
                            file={active.file}
                            active={visible}
                          />
                        )
                      ) : (
                        <div className="cw-file-content overflow-auto!">
                          {active?.source
                            ? <ChatSourceDetail key={active.id} entry={active.source} onOpenSource={openSource} />
                            : <ChatArtifactsBrowsePanel files={sources} onOpenFile={open} />}
                        </div>
                      )}
                    </div>
                  </div>
                </motion.div>
              </motion.div>
            </motion.aside>
          )}
        </div>
      </div>
      </ChatSourceLinkContext.Provider>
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

const FilePreview = memo(function FilePreview({ file, active }: { file: ChatWorkspaceFile; active: boolean }) {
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
  const data = loadedData
  const exportReady = 'proposals' in file || data !== null
  const csv = isCsvAttachment(file)
  const image = file.mediaType.startsWith('image/')
  const pdf = workspaceFileIcon(file) === 'pdf'
  const attachment = 'proposals' in file ? null : file
  const { contentHref, sha256, byteLength, id, name } = attachment ?? {}
  // biome-ignore lint/correctness/useExhaustiveDependencies: immutable file identity fields own reads; attempt restarts a failed read.
  useEffect(() => {
    if (!attachment) return
    const { contentHref, sha256, byteLength, id, name } = attachment
    const controller = new AbortController()
    setData(null)
    setError(false)
    void customFetchBlob(
      contentHref,
      { sha256, byteLength },
      {},
      controller.signal
    )
      .then(async (blob) => {
        if (image || pdf) {
          if (!controller.signal.aborted) setData({ blob, text: '', csv: null })
          return
        }
        const bytes = await blob.arrayBuffer()
        if (controller.signal.aborted) return
        const parsed = csv ? await parseCsvWorkbook(bytes, id, name, controller.signal) : null
        if (controller.signal.aborted) return
        setData({
          blob,
          text: parsed?.text ?? decodeCsv(new Uint8Array(bytes)),
          csv: parsed?.csv ?? null,
        })
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true)
      })
    return () => controller.abort()
  }, [contentHref, sha256, byteLength, id, name, attempt, csv, image, pdf])
  useEffect(() => {
    if (!data || !image) return
    const objectUrl = URL.createObjectURL(data.blob)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [data, image])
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
      {!pdf && <div className="cw-file-toolbar">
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
          disabled={!exportReady || image || pdf}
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
                    <WorkspaceRow icon="folder" disabled={!exportReady} onClick={() => void exportFile(true)}>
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
      </div>}
      <div className="cw-file-content">
        {'proposals' in file ? (
          <>
            <div className="h-full min-h-0 flex-col" style={{ display: source ? 'none' : 'flex' }}>
              <Suspense fallback={<PreviewLoading />}>
                <ProposalSpreadsheet {...file} active={active && !source} />
              </Suspense>
            </div>
            {source && <pre className="cw-raw">{sourceText ?? data?.text}</pre>}
          </>
        ) : error ? (
          <div role="alert" className="cw-status">
            <p>Could not preview this file.</p>
            <WorkspaceButton label="Try again" onClick={() => setAttempt((value) => value + 1)}>
              Try again
            </WorkspaceButton>
          </div>
        ) : !data ? (
          <PreviewLoading />
        ) : image ? (
          url && <img src={url} alt={file.name} className="h-full w-full object-contain p-5" />
        ) : pdf ? (
          <Suspense fallback={<PreviewLoading />}>
            <PdfPreview blob={data.blob} name={file.name} />
          </Suspense>
        ) : data.csv && !source ? (
          <Suspense fallback={<PreviewLoading />}>
            <LedgerWorkbook
              initialData={data.csv.workbook}
              sheets={[]}
              lookup={{}}
              editable={false}
              active={active}
              onReady={ignoreReady}
            />
          </Suspense>
        ) : (
          <pre className="cw-raw">{data.text}</pre>
        )}
      </div>
    </>
  )
})
function PreviewLoading() {
  return (
    <div className="cw-status">
      <RunningSpinner className="size-4" />
    </div>
  )
}
