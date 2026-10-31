import { VestryIcon } from '@/components/icons/VestryIcon'
import { useSidebarHoverPreview } from '@/components/layout/useSidebarHoverPreview'
import { SidebarHoverPreview } from '@/components/layout/SidebarHoverPreview'
import { AnimatedSidebarRow as AnimatedSessionRow, AnimatedSidebarGroup as AnimatedSessionGroup } from '@/components/layout/AnimatedSidebarEntry'
import { PinnedSessionSorting, SortablePinnedSession } from './PinnedSessionSorting'
import { moveVisiblePinned, orderPinnedIds } from './pinnedSessionOrder'
import { useOptionalChatStream } from '@/components/chat/ChatStreamProvider'
import { UnreadIndicator } from '@/components/common/UnreadIndicator'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { SidebarDisclosure } from '@/components/layout/SidebarDisclosure'
import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { handleSidebarNavigationKey } from '@/components/layout/sidebarKeyboardNavigation'
import { useSidebarPreferences } from '@/components/layout/useSidebarPreferences'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { type SessionInfo, sessionListQueryOptions } from '@/features/chat/sessionListQuery'
import { residentSessionPreview, sessionPreviewQueryOptions } from '@/features/chat/sessionMessagePreview'
import { EMPTY_SESSION_SNAPSHOT } from './chatTranscriptStore'
import { getApiBaseUrl } from '@/shared/api/runtime'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import '@/components/layout/AppSidebar.css'
import { Button } from '@/components/ui/Button'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import * as PopoverPrimitive from '@radix-ui/react-popover'
import { Skeleton } from '@/components/ui/skeleton'
import { RunningSpinner } from '@/components/ui/spinner'
import {
  VestrySelectionMenuSeparator,
  vestrySelectionMenuOptionClassName,
  vestrySelectionMenuShellClassName,
} from '@/components/ui/vestry-selection-menu'
import {
  CHAT_SESSION_LIST_INVALIDATED_EVENT,
  invalidateChatSessionList,
} from '@/features/chat/sessionListLifecycle'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { usePrefersReducedMotion } from '@/hooks/usePrefersReducedMotion'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import type { SessionOrganizationResponse, SessionTitleStatus } from '@/shared/api/generated/model'
import { getActiveProfileTimezone } from '@/shared/profileTimezone'
import {
  Alert02Icon,
  Archive03Icon,
  HashtagIcon,
  PinIcon,
  PinOffIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useIsPresent } from 'motion/react'
import type { ReactNode } from 'react'
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { toast } from 'sonner'

// Crop excess pin whitespace and match the archive's longest painted side in a 15px slot.
const SESSION_PIN_VIEW_BOX = '2.825 0.95 20.85 20.85'

const formatRelativeTime = (dateString: string | undefined): string => {
  if (!dateString) return ''

  // Ensure timestamp is treated as UTC if no timezone specified
  const hasTimezone =
    dateString.endsWith('Z') ||
    dateString.includes('+') ||
    /T\d{2}:\d{2}:\d{2}[+-]/.test(dateString)
  const normalizedDate = hasTimezone ? dateString : `${dateString}Z`

  const date = new Date(normalizedDate)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMins < 1) return 'now'
  if (diffMins < 60) return `${diffMins}m`
  if (diffHours < 24) return `${diffHours}h`
  if (diffDays < 7) return `${diffDays}d`
  if (diffDays < 35) return `${Math.max(1, Math.floor(diffDays / 7))}w`

  // Format as date for older items
  const timezone = getActiveProfileTimezone()
  const yearFormatter = new Intl.DateTimeFormat('en-US', { year: 'numeric', timeZone: timezone })
  return date.toLocaleDateString('en-US', {
    timeZone: timezone,
    month: 'short',
    day: 'numeric',
    year: yearFormatter.format(date) !== yearFormatter.format(now) ? 'numeric' : undefined,
  })
}

const EMPTY_SESSIONS: SessionInfo[] = []
const TITLE_STATUS_POLL_INTERVAL_MS = 2000
const MAX_VISIBLE_SESSIONS_PER_GROUP = 5

function parseSessionDate(dateString: string | undefined): Date | null {
  if (!dateString) return null
  const hasTimezone =
    dateString.endsWith('Z') ||
    dateString.includes('+') ||
    /T\d{2}:\d{2}:\d{2}[+-]/.test(dateString)
  const normalized = hasTimezone ? dateString : `${dateString}Z`
  const d = new Date(normalized)
  return Number.isNaN(d.getTime()) ? null : d
}

function displayLabel(session: SessionInfo): string {
  const custom = session.customTitle?.trim()
  if (custom) return custom
  return session.preview ?? ''
}

function isPendingTitleStatus(status: SessionTitleStatus | undefined): boolean {
  return status?.title_status === 'pending'
}

function isPendingTitle(session: SessionInfo): boolean {
  return !session.customTitle?.trim() && isPendingTitleStatus(session.titleStatus)
}

function getSessionDate(session: SessionInfo): Date | null {
  return parseSessionDate(session.displayAt ?? session.createdAt)
}

type SessionDateGroup = {
  key: string
  label: string
  sessions: SessionInfo[]
}

export type ChatSessionDateFilter = 'all' | 'today' | '7d' | '30d'
export type ChatSessionGroupMode = 'date' | 'tag' | 'none'

function sessionDateGroupKey(diffDays: number | undefined): string {
  if (diffDays === undefined) return 'older'
  if (diffDays < 1) return 'today'
  if (diffDays < 2) return 'yesterday'
  if (diffDays < 7) return 'previous-7-days'
  if (diffDays < 30) return 'previous-30-days'
  return 'older'
}

const SESSION_DATE_GROUP_LABELS: Record<string, string> = {
  today: 'Today',
  yesterday: 'Yesterday',
  'previous-7-days': 'Previous 7 days',
  'previous-30-days': 'Previous 30 days',
  older: 'Older',
}

export const CHAT_SESSION_TAG_FILTERS = [
  { value: 'automation', label: 'Automation', kinds: [] as string[] },
  {
    value: 'transaction',
    label: 'Transaction',
    kinds: ['transaction_batch', 'transaction_change'],
  },
  { value: 'budget', label: 'Budget', kinds: ['budget_plan'] },
  { value: 'goal', label: 'Goal', kinds: ['goal', 'goal_funds'] },
  {
    value: 'subscription',
    label: 'Subscription',
    kinds: ['subscription_change', 'create_subscription'],
  },
  { value: 'installment', label: 'Installment', kinds: ['create_installment'] },
  {
    value: 'credit-card-payment',
    label: 'Card payment',
    kinds: ['credit_card_payment'],
  },
  {
    value: 'credit-card-statement',
    label: 'Card statement',
    kinds: ['credit_card_statement_control'],
  },
] as const

const PROPOSAL_KIND_LABELS = new Map<string, string>(
  CHAT_SESSION_TAG_FILTERS.flatMap((option) => option.kinds.map((kind) => [kind, option.label]))
)

function proposalKindLabel(kind: string): string {
  return PROPOSAL_KIND_LABELS.get(kind) ?? kind.replace(/[_-]+/g, ' ')
}

function proposalTagLabels(session: SessionInfo): string[] {
  return [...new Set((session.proposalKinds ?? []).map(proposalKindLabel))]
}

function sessionTagLabels(session: SessionInfo): string[] {
  const labels = proposalTagLabels(session)
  return session.automationId ? ['Automation', ...labels] : labels
}

function groupSessionsByTag(sessions: SessionInfo[]): SessionDateGroup[] {
  const groups = new Map<string, SessionInfo[]>()
  for (const session of sessions) {
    const labels = sessionTagLabels(session)
    for (const label of labels.length > 0 ? labels : ['Untagged']) {
      const group = groups.get(label)
      if (group) group.push(session)
      else groups.set(label, [session])
    }
  }

  const knownLabels = CHAT_SESSION_TAG_FILTERS.map((option) => option.label)
  const knownLabelSet = new Set<string>(knownLabels)
  const extraLabels = [...groups.keys()]
    .filter((label) => label !== 'Untagged' && !knownLabelSet.has(label))
    .sort((left, right) => left.localeCompare(right))

  return [...knownLabels, ...extraLabels, 'Untagged']
    .map(
      (label): SessionDateGroup => ({
        key: `tag:${label}`,
        label,
        sessions: groups.get(label) ?? [],
      })
    )
    .filter((group) => group.sessions.length > 0)
}

function groupSessionsByDate(
  sessions: SessionInfo[],
  calendarAges: ReadonlyMap<string, number>
): SessionDateGroup[] {
  const groups = new Map<string, SessionInfo[]>()
  for (const session of sessions) {
    const key = sessionDateGroupKey(calendarAges.get(session.id))
    const group = groups.get(key)
    if (group) group.push(session)
    else groups.set(key, [session])
  }
  return Object.entries(SESSION_DATE_GROUP_LABELS)
    .map(([key, label]): SessionDateGroup => ({ key, label, sessions: groups.get(key) ?? [] }))
    .filter((group) => group.sessions.length > 0)
}

function groupSessions(
  sessions: SessionInfo[],
  groupMode: ChatSessionGroupMode,
  calendarAges: ReadonlyMap<string, number>
): SessionDateGroup[] {
  if (groupMode === 'none') {
    return sessions.length > 0 ? [{ key: 'all', label: '', sessions }] : []
  }
  return groupMode === 'tag'
    ? groupSessionsByTag(sessions)
    : groupSessionsByDate(sessions, calendarAges)
}

function CollapsibleSessionGroup({
  group,
  index,
  embedded,
  collapsed,
  expanded,
  onToggle,
  onExpandToggle,
  renderSessionRow,
}: {
  group: SessionDateGroup
  index: number
  embedded: boolean
  collapsed: boolean
  expanded: boolean
  onToggle: () => void
  onExpandToggle: () => void
  renderSessionRow: (session: SessionInfo, hidden?: boolean) => ReactNode
}) {
  const contentId = useId()

  if (!group.label)
    return <AnimatePresence initial={false}>{group.sessions.map((session) => renderSessionRow(session, false))}</AnimatePresence>

  const visibleSessions = group.sessions.slice(0, MAX_VISIBLE_SESSIONS_PER_GROUP)
  const extraSessions = group.sessions.slice(MAX_VISIBLE_SESSIONS_PER_GROUP)
  const remaining = group.sessions.length - MAX_VISIBLE_SESSIONS_PER_GROUP

  return (
    <div className="flex flex-col">
      <button
        type="button"
        aria-label={`${collapsed ? 'Expand' : 'Collapse'} ${group.label} group`}
        aria-expanded={!collapsed}
        aria-controls={contentId}
        onClick={onToggle}
        className={cn(
          'sidebar-section-title sidebar-section-toggle flex h-7 w-full items-center gap-1.5 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-subtle',
          embedded ? 'px-2.5' : 'px-6',
          index > 0 ? 'mt-2' : embedded ? 'mt-0' : 'mt-2.5'
        )}
      >
        <span className="min-w-0 flex-1 truncate">{group.label}</span>
        <HugeiconsIcon
          icon={ArrowDown01Icon}
          size={12}
          strokeWidth={1.8}
          className="sidebar-section-chevron shrink-0"
          aria-hidden
        />
      </button>
      <SidebarDisclosure id={contentId} open={!collapsed}>
        <AnimatePresence initial={false}>{visibleSessions.map((session) => renderSessionRow(session, collapsed))}</AnimatePresence>
        <SidebarDisclosure open={expanded}>
          <AnimatePresence initial={false}>{extraSessions.map((session) => renderSessionRow(session, collapsed || !expanded))}</AnimatePresence>
        </SidebarDisclosure>
        {remaining > 0 ? (
          <SessionGroupShowMore
            groupLabel={group.label}
            embedded={embedded}
            expanded={expanded}
            remaining={remaining}
            onClick={onExpandToggle}
          />
        ) : null}
      </SidebarDisclosure>
    </div>
  )
}

function SessionGroupShowMore({
  groupLabel,
  embedded,
  expanded,
  remaining,
  onClick,
}: {
  groupLabel: string
  embedded: boolean
  expanded: boolean
  remaining: number
  onClick: () => void
}) {
  return (
    <button
      type="button"
      aria-label={`Show ${expanded ? 'fewer' : 'more'} chats in ${groupLabel}`}
      onClick={onClick}
      className={cn(
        'sidebar-group-more flex h-7 w-full items-center rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-subtle',
        sessionRowPaddingClass(embedded)
      )}
    >
      {expanded ? 'Show less' : `Show ${remaining} more`}
    </button>
  )
}

function toggleGroup(current: string[], value: string): string[] {
  return current.includes(value) ? current.filter((key) => key !== value) : [...current, value]
}

function sessionRowPaddingClass(embedded: boolean): string {
  return embedded ? 'px-2.5' : 'px-6'
}

function SessionMetadataHoverContent({ session, loadData }: { session: SessionInfo; loadData: boolean }) {
  const reduceMotion = usePrefersReducedMotion()
  const { me } = useUserAuth()
  const store = useOptionalChatStream()?.store
  const snapshot = useSyncExternalStore(
    useCallback((notify: () => void) => store?.subscribeSession(session.id, notify) ?? (() => {}), [store, session.id]),
    useCallback(() => store?.getSnapshot(session.id) ?? EMPTY_SESSION_SNAPSHOT, [store, session.id])
  )
  const resident = useMemo(() => residentSessionPreview(snapshot.messages), [snapshot.messages])
  const options = sessionPreviewQueryOptions(me?.id ?? null, getApiBaseUrl(), session)
  const hasResidentHistory = snapshot.historyReady || snapshot.isProcessing || resident !== null
  const previewQuery = useQuery({ ...options, enabled: options.enabled && !hasResidentHistory && loadData })
  const waitingForPreview = !hasResidentHistory && previewQuery.isPending
  const messagePreview = hasResidentHistory ? resident : previewQuery.data
  const hasTextPreview = Boolean(messagePreview?.text.trim())
  const tagLabels = proposalTagLabels(session)
  const relativeTime = formatRelativeTime(session.displayAt ?? session.createdAt)

  return (
    <div className="codex-session-hover-body">
      <div className="flex items-baseline justify-between gap-3">
        <p className="codex-session-hover-title">
          {displayLabel(session)}
        </p>
        {relativeTime ? (
          <span className="codex-session-hover-time">
            {relativeTime}
          </span>
        ) : null}
      </div>

      {/* open-claude-ui/ThinkingAccordion.tsx: 200ms height + opacity reveal. */}
      {!waitingForPreview && (
        <motion.div
          key="summary"
          className="session-preview-summary overflow-hidden"
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: 'auto', opacity: 1 }}
          transition={{ duration: reduceMotion ? 0 : 0.2, ease: [0.16, 1, 0.3, 1] }}
        >
          {messagePreview && hasTextPreview ? (
            <p className="session-message-preview">{messagePreview.text}</p>
          ) : messagePreview ? (
            <p className="session-message-preview">No text preview available.</p>
          ) : !hasResidentHistory && previewQuery.isError ? (
            <div className="session-message-preview">
              Could not load preview.{' '}
              <button type="button" className="underline underline-offset-2" onClick={() => void previewQuery.refetch()}>
                Retry
              </button>
            </div>
          ) : (
            <p className="session-message-preview">
              {snapshot.isProcessing ? 'Reply in progress…' : 'No answer to preview yet.'}
            </p>
          )}
        </motion.div>
      )}

      {session.automationId || tagLabels.length > 0 ? (
        <div className="mt-1.5 flex flex-col gap-1">
          {session.automationId ? (
            <div className="flex min-w-0 items-start gap-1.5">
              <VestryIcon
                name="ui_clock"
                classicIcon={WorkflowCircle06Icon}
                size={16}
                strokeWidth={1.5}
                className="mt-0.5 shrink-0 text-subtle"
                aria-hidden
              />
              <div className="min-w-0">
                <p className="text-[10px] font-medium leading-4 text-subtle">Automation</p>
                <p className="truncate text-[12px] leading-4 text-strong">
                  {session.automationName ?? 'Automation'}
                  {session.automationDeleted ? ' · Source deleted' : ''}
                </p>
              </div>
            </div>
          ) : null}

          {tagLabels.length > 0 ? (
            <div className="flex min-w-0 items-start gap-1.5">
              <HugeiconsIcon
                icon={HashtagIcon}
                size={16}
                strokeWidth={1.5}
                className="mt-0.5 shrink-0 text-subtle"
                aria-hidden
              />
              <div className="flex min-w-0 flex-1 flex-wrap gap-1">
                {tagLabels.map((label) => (
                  <span
                    key={label}
                    className="rounded-[5px] bg-muted dark:bg-foreground/5 px-1.5 py-0.5 text-[10px] font-medium leading-4 text-secondary-text"
                  >
                    {label}
                  </span>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function sessionMatchesDateFilter(
  diffDays: number | undefined,
  filter: ChatSessionDateFilter
): boolean {
  if (filter === 'all') return true
  if (diffDays === undefined) return false
  if (filter === 'today') return diffDays <= 0
  if (filter === '7d') return diffDays < 7
  return diffDays < 30
}

function sessionMatchesTagFilter(session: SessionInfo, tagFilter: string): boolean {
  if (tagFilter === 'all') return true
  if (tagFilter === 'automation') return Boolean(session.automationId)
  const option = CHAT_SESSION_TAG_FILTERS.find((entry) => entry.value === tagFilter)
  if (!option) return false
  const kinds: readonly string[] = option.kinds
  return (session.proposalKinds ?? []).some((kind) => kinds.includes(kind))
}

interface SessionContextMenuState {
  open: boolean
  session: SessionInfo
  x: number
  y: number
  returnFocus?: HTMLElement | null
}

function AutomationSessionIndicator({
  session,
  embedded,
}: {
  session: SessionInfo
  embedded: boolean
}) {
  if (!embedded || !session.automationId) return null

  const title = session.automationDeleted
    ? `Source deleted: ${session.automationName ?? 'Automation'}`
    : `From Automation: ${session.automationName ?? 'Automation'}`

  return (
    <span
      role="img"
      aria-label="Automation session"
      title={title}
      className="flex size-4 shrink-0 items-center justify-center text-subtle"
    >
      <VestryIcon name="ui_clock" classicIcon={WorkflowCircle06Icon} size={14} strokeWidth={1.6} aria-hidden />
    </span>
  )
}

function SessionStatusGlyph({ children }: { children: ReactNode }) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.span
      aria-hidden={!isPresent || undefined}
      className="absolute inset-0 flex items-center justify-center"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.1 }}
    >
      {children}
    </motion.span>
  )
}

function SessionStatus({ session, isRunning }: { session: SessionInfo; isRunning: boolean }) {
  if (session.needsInput) {
    return (
      <output
        aria-label="Needs approval"
        title="Awaiting approval"
        className="inline-flex min-w-0 max-w-[150px] shrink-0 items-center overflow-hidden rounded-full bg-[#16a34a]/12 py-0.5 ps-2 pe-2.5 text-[12px] leading-4 text-[#16a34a] dark:bg-green-ink/20 dark:text-green-ink"
      >
        <span className="min-w-0 truncate">Awaiting approval</span>
      </output>
    )
  }
  const status = isRunning
    ? 'running'
    : session.isUnread
      ? 'unread'
      : session.automationId
        ? 'automation'
        : 'idle'
  return (
    <span className="relative flex size-5 shrink-0 items-center justify-center">
      <AnimatePresence initial={false}>
        <SessionStatusGlyph key={status}>
          {isRunning ? (
            <RunningSpinner aria-label="Session running" title="Session running" />
          ) : session.isUnread ? (
            <UnreadIndicator isUnread label="Unread session" />
          ) : (
            <AutomationSessionIndicator session={session} embedded />
          )}
        </SessionStatusGlyph>
      </AnimatePresence>
    </span>
  )
}

interface ChatSessionSidebarProps {
  currentSessionId: string
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onNewSession: () => void
  onSessionDeleted?: (sessionId: string) => void
  onSessionArchived?: (sessionId: string) => void
  onSessionTitleChange?: (sessionId: string, title: string) => void
  onAutomationSelect?: (automationId: string) => void
  refreshTrigger?: number // Increment to force refresh
  searchQuery?: string
  dateFilter?: ChatSessionDateFilter
  tagFilter?: string
  /** Date → Today/Yesterday; Tag → proposal tag groups; None → flat list. Default date. */
  groupMode?: ChatSessionGroupMode
  /** panel = white secondary chrome; embedded = main app sidebar. */
  variant?: 'panel' | 'embedded'
  header?: ReactNode
  headerClassName?: string
  ordinaryHeader?: ReactNode
  ordinaryListCollapsed?: boolean
  preferenceScope?: string
  onPopupOpenChange?: (open: boolean) => void
  /** Test/story override; production derives running sessions from the resident transcript store. */
  runningSessionIds?: ReadonlySet<string>
}

export function ChatSessionSidebar({
  currentSessionId,
  onSessionSelect,
  onNewSession,
  onSessionDeleted,
  onSessionArchived,
  onSessionTitleChange,
  onAutomationSelect,
  refreshTrigger = 0,
  searchQuery = '',
  dateFilter = 'all',
  tagFilter = 'all',
  groupMode = 'date',
  variant = 'panel',
  header,
  headerClassName,
  ordinaryHeader,
  ordinaryListCollapsed = false,
  preferenceScope,
  onPopupOpenChange,
  runningSessionIds: runningSessionIdsOverride,
}: ChatSessionSidebarProps) {
  const chatStream = useOptionalChatStream()
  const transcriptStore = chatStream?.store
  const { me } = useUserAuth()
  const queryClient = useQueryClient()
  const apiBaseUrl = getApiBaseUrl()
  const listOptions = useMemo(
    () => sessionListQueryOptions(me?.id ?? null, apiBaseUrl),
    [me?.id, apiBaseUrl]
  )
  const activeListScope = useRef<typeof listOptions | null>(listOptions)
  useLayoutEffect(() => {
    activeListScope.current = listOptions
    return () => {
      activeListScope.current = null
    }
  }, [listOptions])
  const sessionQuery = useQuery(listOptions)
  const sessions = sessionQuery.data ?? EMPTY_SESSIONS
  const [isRetrying, setIsRetrying] = useState(false)
  const isLoading = isRetrying || (sessionQuery.isPending && !sessionQuery.isFetchedAfterMount)
  const sessionLoadError =
    sessionQuery.isError && !sessionQuery.isFetching
      ? 'Chat history is temporarily unavailable.'
      : null
  const { refetch } = sessionQuery
  const setSessions = useCallback(
    (update: (current: SessionInfo[]) => SessionInfo[]) => {
      if (activeListScope.current !== listOptions) return
      queryClient.setQueryData(listOptions.queryKey, (current) => update(current ?? EMPTY_SESSIONS))
    },
    [listOptions, queryClient]
  )
  // open-claude-ui/CdsButton.tsx: isLoading drives spinner + disabled UI.
  const [pendingOrganization, setPendingOrganization] = useState<Record<string, 'pin' | 'unpin' | 'archive'>>({})
  const [sortingPinned, setSortingPinned] = useState(false)
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null)
  const hoverPreview = useSidebarHoverPreview()
  const { hoveredId: hoveredSessionId, endHover: endSessionHover,
    dismissHover: dismissSessionHover, dismissHoverForScroll,
    hoverContentRef, hoverContentId } = hoverPreview
  const [renameDraft, setRenameDraft] = useState('')
  const renameInputRef = useRef<HTMLInputElement>(null)
  const [webContextMenu, setWebContextMenu] = useState<SessionContextMenuState | null>(null)
  const [nativeContextSessionId, setNativeContextSessionId] = useState<string | null>(null)
  const [preferences, updatePreferences] = useSidebarPreferences(preferenceScope ?? me?.id)
  const { collapsedGroups: collapsedGroupKeys, expandedGroups: expandedGroupKeys } = preferences
  const timezone = getActiveProfileTimezone()
  const todayKey = useLocalDateKey(timezone)
  const scrollRef = useRef<HTMLDivElement>(null)
  const restoredScrollKeyRef = useRef<string | null>(null)
  const focusAfterMutationRef = useRef<{ sessionId: string; neighborId?: string } | null>(null)
  const scrollStorageKey =
    preferenceScope && !searchQuery
      ? `vestry_sidebar_scroll:${preferenceScope}:${variant}:${groupMode}:${dateFilter}:${tagFilter}`
      : null
  const [storeRevision, setStoreRevision] = useState(0)

  const calendarAges = useMemo(() => {
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
    })
    const [year, month, day] = todayKey.split('-').map(Number)
    const todayOrdinal = Date.UTC(year, month - 1, day) / 86400000
    const ages = new Map<string, number>()
    for (const session of sessions) {
      const date = getSessionDate(session)
      if (!date) continue
      const parts = formatter.formatToParts(date)
      const value = (type: Intl.DateTimeFormatPartTypes) =>
        Number(parts.find((part) => part.type === type)?.value)
      ages.set(
        session.id,
        todayOrdinal - Date.UTC(value('year'), value('month') - 1, value('day')) / 86400000
      )
    }
    return ages
  }, [sessions, timezone, todayKey])

  useLayoutEffect(() => {
    if (isLoading || !scrollStorageKey || restoredScrollKeyRef.current === scrollStorageKey) return
    restoredScrollKeyRef.current = scrollStorageKey
    try {
      const saved = Number(window.sessionStorage.getItem(scrollStorageKey) ?? '0')
      if (scrollRef.current && Number.isFinite(saved))
        scrollRef.current.scrollTop = Math.max(0, saved)
    } catch {
      /* Scroll restoration is optional when storage is blocked. */
    }
  }, [isLoading, scrollStorageKey])

  useLayoutEffect(() => {
    const pending = focusAfterMutationRef.current
    if (!pending) return
    focusAfterMutationRef.current = null
    const buttons = Array.from(
      scrollRef.current?.querySelectorAll<HTMLButtonElement>('[data-sidebar-destination]') ?? []
    ).filter((button) => !button.closest('[inert], [aria-hidden="true"]'))
    const button =
      buttons.find(
        (candidate) =>
          candidate.closest<HTMLElement>('[data-session-row]')?.dataset.sessionRow ===
          pending.sessionId
      ) ??
      buttons.find(
        (candidate) =>
          candidate.closest<HTMLElement>('[data-session-row]')?.dataset.sessionRow ===
          pending.neighborId
      ) ??
      buttons[0]
    button?.focus()
  }, [sessions])

  useEffect(() => {
    onPopupOpenChange?.(Boolean(webContextMenu?.open || nativeContextSessionId))
    return () => onPopupOpenChange?.(false)
  }, [webContextMenu, nativeContextSessionId, onPopupOpenChange])

  useEffect(() => {
    if (!transcriptStore) return
    return transcriptStore.subscribeSessionActivity(() =>
      setStoreRevision((revision) => revision + 1)
    )
  }, [transcriptStore])

  const runningSessionIds = useMemo(() => {
    if (runningSessionIdsOverride) return runningSessionIdsOverride
    const next = new Set<string>()
    for (const session of sessions) {
      const resident = transcriptStore?.getSnapshot(session.id)
      const isRunning = resident?.historyReady ? resident.isProcessing : session.isProcessing
      if (isRunning) next.add(session.id)
    }
    return next
  }, [runningSessionIdsOverride, sessions, storeRevision, transcriptStore])

  useEffect(() => {
    if (!onSessionTitleChange) return
    for (const session of sessions) {
      const title = session.customTitle?.trim()
      if (title) onSessionTitleChange(session.id, title)
    }
  }, [onSessionTitleChange, sessions])

  const previousListInputs = useRef({ listOptions, currentSessionId, refreshTrigger })
  useEffect(() => {
    let cancelled = false
    const fetchSessions = async () => {
      // Explicit invalidation still supersedes an older request, including a
      // cold load. Query cancellation also protects cached rows from late data.
      await queryClient.cancelQueries({ queryKey: listOptions.queryKey, exact: true })
      if (!cancelled) await refetch()
    }
    const previous = previousListInputs.current
    previousListInputs.current = { listOptions, currentSessionId, refreshTrigger }
    // useQuery owns the mount/key-change read and shares its in-flight request.
    // Preserve the existing selected-session and explicit-refresh triggers.
    if (
      previous.listOptions === listOptions &&
      (previous.currentSessionId !== currentSessionId || previous.refreshTrigger !== refreshTrigger)
    ) {
      void fetchSessions()
    }
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)
    return () => {
      cancelled = true
      window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)
    }
  }, [currentSessionId, refreshTrigger, listOptions, queryClient, refetch])

  const pendingTitleSessionIds = useMemo(
    () => sessions.filter(isPendingTitle).map((session) => session.id),
    [sessions]
  )
  const pendingTitleSessionKey = pendingTitleSessionIds.join('\u0000')

  useEffect(() => {
    if (!pendingTitleSessionKey) {
      return
    }

    const sessionIds = pendingTitleSessionKey.split('\u0000')
    const controller = new AbortController()
    let cancelled = false

    const refreshPendingTitles = async () => {
      try {
        const titleRes = await customFetch<{
          titles?: Record<string, string>
          statuses?: Record<string, SessionTitleStatus | undefined>
        }>(
          '/agents/session-titles',
          {
            method: 'POST',
            body: { session_ids: sessionIds },
          },
          controller.signal
        )
        if (cancelled) {
          return
        }
        const titleMap = titleRes.titles ?? {}
        const statusMap = titleRes.statuses ?? {}
        setSessions((prev) =>
          prev.map((session) => {
            const nextTitle = titleMap[session.id]
            const nextStatus = statusMap[session.id]
            if (nextTitle === undefined && nextStatus === undefined) {
              return session
            }
            return {
              ...session,
              customTitle: nextTitle ?? session.customTitle,
              titleStatus: nextStatus ?? session.titleStatus,
              displayAt: nextStatus?.title_updated_at ?? session.displayAt,
            }
          })
        )
      } catch {
        // Non-fatal: the next interval or page reload can catch up.
      }
    }

    void refreshPendingTitles()

    const intervalId = window.setInterval(() => {
      void refreshPendingTitles()
    }, TITLE_STATUS_POLL_INTERVAL_MS)

    return () => {
      cancelled = true
      controller.abort()
      window.clearInterval(intervalId)
    }
  }, [pendingTitleSessionKey, setSessions])

  const beginRename = useCallback((session: SessionInfo) => {
    setEditingSessionId(session.id)
    setRenameDraft(session.customTitle?.trim() || session.preview || '')
  }, [])

  const cancelRename = useCallback(() => {
    setEditingSessionId(null)
    setRenameDraft('')
  }, [])

  useEffect(() => {
    if (!editingSessionId) return

    const input = renameInputRef.current
    input?.focus()
    input?.select()

    const cancelOnOutsidePointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && input?.contains(event.target)) return
      cancelRename()
    }
    document.addEventListener('pointerdown', cancelOnOutsidePointerDown, true)
    return () => document.removeEventListener('pointerdown', cancelOnOutsidePointerDown, true)
  }, [cancelRename, editingSessionId])

  const commitRename = useCallback(async () => {
    if (!editingSessionId) return
    const next = renameDraft.trim()
    if (!next) {
      cancelRename()
      return
    }
    try {
      await customFetch(`/agents/sessions/${editingSessionId}`, {
        method: 'PATCH',
        body: { title: next.slice(0, 200) },
      })
      if (activeListScope.current === listOptions) {
        void queryClient.cancelQueries({ queryKey: listOptions.queryKey, exact: true })
      }
      setSessions((prev) =>
        prev.map((s) => (s.id === editingSessionId ? { ...s, customTitle: next.slice(0, 200) } : s))
      )
    } catch (e) {
      console.error('Failed to rename session:', e)
    } finally {
      cancelRename()
    }
  }, [editingSessionId, renameDraft, cancelRename, listOptions, queryClient, setSessions])

  const removeSession = useCallback(
    async (sessionId: string) => {
      if (!window.confirm('Delete this chat and its history? This cannot be undone.')) {
        return
      }
      try {
        await customFetch(`/agents/sessions/${sessionId}`, { method: 'DELETE' })
        if (activeListScope.current === listOptions) {
          void queryClient.cancelQueries({ queryKey: listOptions.queryKey, exact: true })
        }
        setSessions((prev) => prev.filter((s) => s.id !== sessionId))
        onSessionDeleted?.(sessionId)
      } catch (e) {
        console.error('Failed to delete session:', e)
      }
    },
    [onSessionDeleted, listOptions, queryClient, setSessions]
  )

  const updateSessionOrganization = useCallback(
    async (session: SessionInfo, change: { is_pinned: boolean } | { is_archived: boolean }) => {
      setPendingOrganization((current) => ({
        ...current,
        [session.id]: 'is_pinned' in change ? (change.is_pinned ? 'pin' : 'unpin') : 'archive',
      }))
      try {
        const state = await customFetch<SessionOrganizationResponse>(
          `/agents/sessions/${session.id}/organization`,
          {
            method: 'PUT',
            body: change,
          }
        )
        const rows = Array.from(
          scrollRef.current?.querySelectorAll<HTMLElement>('[data-session-row]') ?? []
        ).filter((row) => !row.closest('[inert], [aria-hidden="true"]'))
        const index = rows.findIndex((row) => row.dataset.sessionRow === session.id)
        if (index >= 0 && rows[index].contains(document.activeElement)) {
          focusAfterMutationRef.current = {
            sessionId: session.id,
            neighborId: (rows[index + 1] ?? rows[index - 1])?.dataset.sessionRow,
          }
        }
        if (activeListScope.current === listOptions) {
          void queryClient.cancelQueries({ queryKey: listOptions.queryKey, exact: true })
        }
        if (state.is_archived) {
          setSessions((current) => current.filter((candidate) => candidate.id !== session.id))
          onSessionArchived?.(session.id)
          let undoing = false
          const toastId = toast.success('Chat archived', {
            icon: toastIcons.archive,
            duration: 5_000,
            cancel: (
              <Button
                size="xs"
                variant="secondary"
                className="ml-auto"
                onClick={() => {
                  toast.dismiss(toastId)
                  void onSessionSelect(session.id)
                }}
              >
                View
              </Button>
            ),
            action: (
              <Button
                size="xs"
                onClick={() => {
                  if (undoing) return
                  undoing = true
                  void customFetch<SessionOrganizationResponse>(
                    `/agents/sessions/${session.id}/organization`,
                    { method: 'PUT', body: { is_archived: false } }
                  )
                    .then((restored) => {
                      if (restored.is_archived) throw new Error('The chat is still archived.')
                      toast.dismiss(toastId)
                      invalidateChatSessionList()
                      toast.success('Chat restored', { icon: toastIcons.restore })
                    })
                    .catch((error) => {
                      toast.dismiss(toastId)
                      toast.error('Could not restore chat', {
                        description: error instanceof Error ? error.message : 'Please try again.',
                      })
                    })
                }}
              >
                Undo
              </Button>
            ),
          })
          return
        }
        setSessions((current) =>
          current.map((candidate) =>
            candidate.id === session.id
              ? {
                  ...candidate,
                  isPinned: state.is_pinned,
                  archivedAt: state.archived_at ?? undefined,
                }
              : candidate
          )
        )
      } catch (error) {
        console.error('Failed to update session organization:', error)
        toast.error('is_pinned' in change ? 'Could not update pinned chat' : 'Could not archive chat', {
          description: error instanceof Error ? error.message : 'Please try again.',
        })
      } finally {
        setPendingOrganization((current) => {
          const next = { ...current }
          delete next[session.id]
          return next
        })
      }
    },
    [onSessionArchived, onSessionSelect, listOptions, queryClient, setSessions]
  )

  const openSessionContextMenu = useCallback(
    (event: React.MouseEvent<HTMLElement>, session: SessionInfo, isRunning: boolean) => {
      if (editingSessionId === session.id) return

      event.preventDefault()
      dismissSessionHover()

      const showNativeMenu = window.vestryDesktop?.showSessionContextMenu
      if (!showNativeMenu) {
        setWebContextMenu({
          open: true,
          session,
          x: event.clientX,
          y: event.clientY,
          returnFocus: event.currentTarget.querySelector('button'),
        })
        return
      }

      setWebContextMenu(null)
      setNativeContextSessionId(session.id)
      void showNativeMenu({ canModify: !isRunning, isPinned: Boolean(session.isPinned) })
        .then((action) => {
          if (action === 'open') return onSessionSelect(session.id)
          if (action === 'rename') return beginRename(session)
          if (action === 'pin') {
            return updateSessionOrganization(session, { is_pinned: true })
          }
          if (action === 'unpin') {
            return updateSessionOrganization(session, { is_pinned: false })
          }
          if (action === 'archive') {
            return updateSessionOrganization(session, { is_archived: true })
          }
          if (action === 'delete') return removeSession(session.id)
          return undefined
        })
        .catch((error) => {
          console.error('Failed to handle native session menu action:', error)
        })
        .finally(() => setNativeContextSessionId(null))
    },
    [beginRename, dismissSessionHover, editingSessionId, onSessionSelect, removeSession, updateSessionOrganization]
  )

  const filteredSessions = useMemo(
    () =>
      sessions.filter((s) => {
        const q = searchQuery.toLowerCase()
        const matchesQuery =
          s.customTitle?.toLowerCase().includes(q) ||
          s.preview?.toLowerCase().includes(q) ||
          s.id.toLowerCase().includes(q)
        return (
          matchesQuery &&
          sessionMatchesDateFilter(calendarAges.get(s.id), dateFilter) &&
          sessionMatchesTagFilter(s, tagFilter)
        )
      }),
    [sessions, searchQuery, calendarAges, dateFilter, tagFilter]
  )

  const pinnedSessions = useMemo(() => {
    const rows = new Map(filteredSessions.filter((session) => session.isPinned).map((session) => [session.id, session]))
    return orderPinnedIds([...rows.keys()], preferences.pinnedSessionOrder).map((id) => rows.get(id)!)
  }, [filteredSessions, preferences.pinnedSessionOrder])
  const movePinnedSession = (active: string, over: string, position?: 'before' | 'after') => {
    updatePreferences((current) => ({
      pinnedSessionOrder: moveVisiblePinned(
        orderPinnedIds(sessions.filter((session) => session.isPinned).map((session) => session.id), current.pinnedSessionOrder),
        pinnedSessions.map((session) => session.id), active, over, position
      ),
    }))
  }
  const ordinarySessions = useMemo(
    () => filteredSessions.filter((session) => !session.isPinned),
    [filteredSessions]
  )
  const sessionGroups = useMemo(
    () => groupSessions(ordinarySessions, groupMode, calendarAges),
    [ordinarySessions, groupMode, calendarAges]
  )

  const toggleSessionGroup = useCallback(
    (groupKey: string) => {
      updatePreferences((current) => ({
        collapsedGroups: toggleGroup(current.collapsedGroups, groupKey),
      }))
    },
    [updatePreferences]
  )

  const toggleGroupExpansion = (groupKey: string) =>
    updatePreferences((current) => ({
      expandedGroups: toggleGroup(current.expandedGroups, groupKey),
    }))

  const embedded = variant === 'embedded'

  const activeContextSessionId =
    nativeContextSessionId ?? (webContextMenu?.open ? webContextMenu.session.id : null)
  // The embedded list already sits inside the app sidebar's horizontal gutter.
  // Match primary navigation rows instead of adding a second horizontal inset.
  const rowPadClass = sessionRowPaddingClass(embedded)

  const beginSessionHover = (sessionId: string, anchor: HTMLElement, immediate = false) => {
    if (!embedded || sortingPinned || activeContextSessionId || editingSessionId) return
    hoverPreview.beginHover(sessionId, anchor, immediate)
  }

  const renderSessionRow = (session: SessionInfo) => {
    const isEditing = editingSessionId === session.id
    const isActive = session.id === currentSessionId
    const pendingTitle = isPendingTitle(session)
    const isRunning = runningSessionIds.has(session.id)
    const pendingAction = pendingOrganization[session.id]
    const hasStatus = session.needsInput || isRunning || session.isUnread || session.automationId

    const row = (
      <div
        className="sidebar-row group relative flex items-stretch"
        data-active={isActive}
        data-organizing={Boolean(pendingAction) || undefined}
        aria-busy={Boolean(pendingAction) || undefined}
        onContextMenu={(event) => openSessionContextMenu(event, session, isRunning)}
        onPointerEnter={(event) => {
          if (event.pointerType !== 'touch') beginSessionHover(session.id, event.currentTarget)
        }}
        onPointerMove={(event) => {
          if (event.pointerType !== 'touch') beginSessionHover(session.id, event.currentTarget)
        }}
        onPointerLeave={() => endSessionHover(session.id)}
        onFocus={(event) => {
          if (event.target.matches(':focus-visible')) beginSessionHover(session.id, event.currentTarget, true)
        }}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget) && !hoverContentRef.current?.contains(event.relatedTarget)) endSessionHover(session.id)
        }}
        onKeyDown={(event) => {
          if (event.key === 'Escape') dismissSessionHover()
        }}
      >
        {isEditing ? (
          <div className={cn('relative z-10 flex min-w-0 flex-1 items-center', rowPadClass)}>
            <input
              ref={renameInputRef}
              type="text"
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[13px] font-[calc(450+var(--vestry-font-weight-offset,0))] leading-5 tracking-normal text-foreground outline-none [font-family:inherit] focus:outline-none focus:ring-0"
              value={renameDraft}
              maxLength={200}
              aria-label="Session name"
              onChange={(e) => setRenameDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  void commitRename()
                }
                if (e.key === 'Escape') {
                  e.preventDefault()
                  cancelRename()
                }
              }}
            />
          </div>
        ) : (
          <button
            type="button"
            aria-label={pendingTitle ? 'Chat title is being generated' : displayLabel(session)}
            aria-current={isActive ? 'page' : undefined}
            data-sidebar-destination
            aria-describedby={hoveredSessionId === session.id ? hoverContentId : undefined}
            title={!embedded ? displayLabel(session) : undefined}
            onClick={() => {
              dismissSessionHover()
              void onSessionSelect(session.id)
            }}
            className={cn(
              'relative z-10 flex min-w-0 flex-1 select-none items-center rounded-[10px] text-left outline-none',
              rowPadClass
            )}
          >
            {pendingTitle ? (
              <div
                data-testid={`session-title-shimmer-${session.id}`}
                className="flex min-w-0 flex-1 items-center gap-1"
              >
                <span className="flex-1" aria-hidden>
                  <span className="block h-2.5 w-[58%] max-w-40 animate-pulse rounded-full bg-surface-pressed/70 motion-reduce:animate-none" />
                </span>
                <div className="sidebar-session-trailing">
                  {hasStatus && <span className="sidebar-session-status">
                    <SessionStatus session={session} isRunning={isRunning} />
                  </span>}
                </div>
              </div>
            ) : (
              <div className="flex min-w-0 flex-1 items-center">
                <SidebarTitle
                  animate={activeContextSessionId !== session.id}
                >
                  {displayLabel(session)}
                </SidebarTitle>

                {!embedded
                  ? (session.proposalKinds ?? []).slice(0, 2).map((kind) => (
                      <span
                        key={kind}
                        className="shrink-0 rounded-[5px] bg-muted px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-[-0.01em] text-muted-foreground"
                      >
                        {proposalKindLabel(kind)}
                      </span>
                    ))
                  : null}

                {!embedded && session.automationId ? (
                  <span
                    className="shrink-0 rounded-[5px] bg-warm-100 px-1.5 py-0.5 text-[9px] font-medium leading-none text-warm-600"
                    title={
                      session.automationDeleted
                        ? `Source deleted: ${session.automationName ?? 'Automation'}`
                        : `From Automation: ${session.automationName ?? 'Automation'}`
                    }
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={(event) => {
                      if (session.automationDeleted) return
                      event.preventDefault()
                      event.stopPropagation()
                      onAutomationSelect?.(session.automationId as string)
                    }}
                    onKeyDown={(event) => {
                      if (
                        session.automationDeleted ||
                        (event.key !== 'Enter' && event.key !== ' ')
                      ) {
                        return
                      }
                      event.preventDefault()
                      event.stopPropagation()
                      onAutomationSelect?.(session.automationId as string)
                    }}
                    role={session.automationDeleted ? undefined : 'link'}
                    tabIndex={session.automationDeleted ? undefined : 0}
                  >
                    {session.automationDeleted ? 'Source deleted' : 'Automation'}
                  </span>
                ) : null}
                <div className="sidebar-session-trailing">
                  {hasStatus && <span className="sidebar-session-status">
                    <SessionStatus session={session} isRunning={isRunning} />
                  </span>}
                </div>
              </div>
            )}
          </button>
        )}
        {!isEditing && !isRunning && activeContextSessionId !== session.id ? (
          <div
            className={cn(
              'sidebar-row-actions',
              !embedded && 'mr-4'
            )}
          >
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-foreground active:bg-transparent dark:hover:bg-transparent"
              disabled={Boolean(pendingAction)}
              aria-busy={pendingAction === 'pin' || pendingAction === 'unpin' || undefined}
              aria-label={session.isPinned ? 'Unpin session' : 'Pin session'}
              title={embedded ? undefined : session.isPinned ? 'Unpin chat' : 'Pin chat'}
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                dismissSessionHover()
                void updateSessionOrganization(session, { is_pinned: !session.isPinned })
              }}
            >
              {pendingAction === 'pin' || pendingAction === 'unpin' ? (
                <RunningSpinner aria-label="Updating pinned chat" className="size-3.5" />
              ) : (
                <VestryIcon
                  name="ui_pinned"
                  viewBox={SESSION_PIN_VIEW_BOX}
                  classicIcon={session.isPinned ? PinOffIcon : PinIcon}
                  size={15}
                  strokeWidth={1.5}
                  className={cn('size-[15px]', session.isPinned && '[&_[data-role=primary]]:fill-current')}
                  data-pin-state={session.isPinned ? 'pinned' : 'unpinned'}
                  aria-hidden
                />
              )}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-foreground active:bg-transparent dark:hover:bg-transparent"
              disabled={Boolean(pendingAction)}
              aria-busy={pendingAction === 'archive' || undefined}
              aria-label="Archive session"
              title={embedded ? undefined : 'Archive chat'}
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                dismissSessionHover()
                void updateSessionOrganization(session, { is_archived: true })
              }}
            >
              {pendingAction === 'archive' ? <RunningSpinner aria-label="Archiving chat" className="size-3.5" /> : (
                <VestryIcon
                  name="archive_box"
                  classicIcon={Archive03Icon}
                  size={15}
                  strokeWidth={1.5}
                  className="size-[15px]"
                  aria-hidden
                />
              )}
            </Button>
          </div>
        ) : null}
      </div>
    )

    return (
      <AnimatedSessionRow key={session.id} sessionId={session.id}>
        {row}
      </AnimatedSessionRow>
    )
  }

  const hoverSession = embedded && activeContextSessionId === null && !editingSessionId
    ? sessions.find((session) => session.id === hoveredSessionId)
    : undefined

  return (
    <PopoverPrimitive.Root open={Boolean(hoverSession)} onOpenChange={(open) => {
      if (!open) dismissSessionHover()
    }}>
    <div
      onKeyDown={embedded ? undefined : handleSidebarNavigationKey}
      className={cn(
        'vestry-sidebar flex min-h-0 flex-col',
        embedded ? 'flex-1 bg-transparent' : 'h-full bg-background'
      )}
    >
      {!embedded || header ? (
        <div className={cn(embedded ? 'px-2.5 pb-2 pt-0' : 'px-6 pt-8 pb-4', headerClassName)}>
          {header ?? (
            <Button
              type="button"
              variant="outline"
              className="h-9 w-full text-[13px] font-normal tracking-[-0.01em]"
              aria-label="Start new chat session"
              onClick={onNewSession}
            >
              New Chat
            </Button>
          )}
        </div>
      ) : null}

      <div
        ref={scrollRef}
        data-sidebar-chat-scroll
        className="min-h-0 flex-1 overflow-y-auto scrollbar-hide"
        onWheelCapture={dismissHoverForScroll}
        onScroll={(event) => {
          dismissHoverForScroll()
          if (!scrollStorageKey) return
          try {
            window.sessionStorage.setItem(scrollStorageKey, String(event.currentTarget.scrollTop))
          } catch {
            /* Optional scroll restoration. */
          }
        }}
      >
        <AnimatePresence initial={false}>
          {!isLoading && pinnedSessions.length > 0 ? (
            <AnimatedSessionGroup key="pinned" className="pt-1">
              <PinnedSessionSorting ids={pinnedSessions.map((session) => session.id)} onMove={movePinnedSession} onStart={() => { setSortingPinned(true); dismissSessionHover() }} onFinish={() => setSortingPinned(false)}>
              <CollapsibleSessionGroup
                group={{ key: 'pinned', label: 'Pinned', sessions: pinnedSessions }}
                index={0}
                embedded={embedded}
                collapsed={collapsedGroupKeys.includes('pinned')}
                expanded={expandedGroupKeys.includes('pinned')}
                onToggle={() => toggleSessionGroup('pinned')}
                onExpandToggle={() => toggleGroupExpansion('pinned')}
                renderSessionRow={(session, hidden) => <SortablePinnedSession key={session.id} id={session.id} label={displayLabel(session)} disabled={hidden || editingSessionId === session.id}>{renderSessionRow(session)}</SortablePinnedSession>}
              />
              </PinnedSessionSorting>
            </AnimatedSessionGroup>
          ) : null}
        </AnimatePresence>
        {ordinaryHeader ? (
          <div className={cn('shrink-0', pinnedSessions.length > 0 ? 'mt-3' : 'pt-2')}>
            {ordinaryHeader}
          </div>
        ) : null}
        <div
          className={cn(
            'flex flex-col gap-0',
            !ordinaryHeader && pinnedSessions.length === 0 && 'pt-1'
          )}
        >
          <SidebarDisclosure
            id={ordinaryHeader ? 'app-sidebar-chat-list' : undefined}
            open={!ordinaryListCollapsed}
          >
            {isLoading ? (
              ['w-[68%]', 'w-[52%]', 'w-[61%]', 'w-[44%]', 'w-[57%]'].map((width) => (
                <div
                  key={width}
                  className={cn('flex h-8 items-center', embedded ? 'mx-2.5' : 'mx-6')}
                >
                  <Skeleton className={cn('h-2.5 rounded-full bg-surface-pressed/60', width)} />
                </div>
              ))
            ) : sessionLoadError && sessions.length === 0 ? (
              <div
                className={cn(
                  'flex flex-col items-center justify-center gap-3 text-center',
                  embedded ? 'px-2.5 py-8' : 'px-6 py-12'
                )}
                role="alert"
              >
                <VestryStatusPill
                  tone="warning"
                  icon={
                    <HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />
                  }
                >
                  {sessionLoadError}
                </VestryStatusPill>
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  aria-label="Retry loading chat history"
                  onClick={() => {
                    setIsRetrying(true)
                    void refetch().finally(() => setIsRetrying(false))
                  }}
                >
                  Retry
                </Button>
              </div>
            ) : filteredSessions.length === 0 ? (
              <div className={cn('py-8 text-center', embedded ? 'px-2.5' : 'px-6 py-12')}>
                <p className="text-[12px] font-normal text-muted-foreground">
                  {searchQuery || dateFilter !== 'all' || tagFilter !== 'all'
                    ? 'No chats match these filters'
                    : 'No sessions found'}
                </p>
              </div>
            ) : null}
            <div className="flex flex-col">
              <AnimatePresence initial={false}>
                {(!isLoading ? sessionGroups : []).map((group, index) => (
                  <AnimatedSessionGroup key={group.key}>
                    <CollapsibleSessionGroup
                      group={group}
                      index={index}
                      embedded={embedded}
                      collapsed={collapsedGroupKeys.includes(group.key)}
                      expanded={expandedGroupKeys.includes(group.key)}
                      onToggle={() => toggleSessionGroup(group.key)}
                      onExpandToggle={() => toggleGroupExpansion(group.key)}
                      renderSessionRow={(session) => renderSessionRow(session)}
                    />
                  </AnimatedSessionGroup>
                ))}
              </AnimatePresence>
            </div>
          </SidebarDisclosure>
        </div>
      </div>

      {webContextMenu ? (
        <DropdownMenu
          open={webContextMenu.open}
          modal={false}
          onOpenChange={(open) => {
            setWebContextMenu((current) => (current ? { ...current, open } : null))
          }}
        >
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label="Session actions anchor"
              className="pointer-events-none fixed size-px opacity-0"
              style={{ left: webContextMenu.x, top: webContextMenu.y }}
            />
          </DropdownMenuTrigger>
          <DropdownMenuContent
            className={cn(
              'sidebar-context-menu w-[174px] p-0 data-[state=open]:animate-none data-[state=closed]:animate-none',
              vestrySelectionMenuShellClassName,
              'pt-1 pb-1'
            )}
            aria-label="Session actions"
            aria-hidden={!webContextMenu.open || undefined}
            inert={!webContextMenu.open}
            side="right"
            align="start"
            sideOffset={3}
            collisionPadding={8}
            onCloseAutoFocus={(event) => {
              event.preventDefault()
              if (editingSessionId === webContextMenu.session.id) return
              const rows = Array.from(
                scrollRef.current?.querySelectorAll<HTMLElement>('[data-session-row]') ?? []
              )
              const row = rows.find(
                (candidate) =>
                  candidate.dataset.sessionRow === webContextMenu.session.id &&
                  !candidate.closest('[inert], [aria-hidden="true"]')
              )
              const target =
                row?.querySelector<HTMLButtonElement>('[data-sidebar-destination]') ??
                webContextMenu.returnFocus
              if (target?.isConnected && !target.closest('[inert], [aria-hidden="true"]'))
                target.focus()
            }}
          >
            <DropdownMenuItem
              className={cn(vestrySelectionMenuOptionClassName, 'py-0 focus:bg-muted/90')}
              onSelect={() => void onSessionSelect(webContextMenu.session.id)}
            >
              Open chat
            </DropdownMenuItem>
            <DropdownMenuItem
              className={cn(vestrySelectionMenuOptionClassName, 'py-0 focus:bg-muted/90')}
              disabled={runningSessionIds.has(webContextMenu.session.id)}
              onSelect={() => beginRename(webContextMenu.session)}
            >
              Rename
            </DropdownMenuItem>
            <VestrySelectionMenuSeparator />
            <DropdownMenuItem
              className={cn(vestrySelectionMenuOptionClassName, 'py-0 focus:bg-muted/90')}
              disabled={runningSessionIds.has(webContextMenu.session.id) || Boolean(pendingOrganization[webContextMenu.session.id])}
              onSelect={() =>
                void updateSessionOrganization(webContextMenu.session, {
                  is_pinned: !webContextMenu.session.isPinned,
                })
              }
            >
              {webContextMenu.session.isPinned ? 'Unpin' : 'Pin'}
            </DropdownMenuItem>
            <DropdownMenuItem
              className={cn(vestrySelectionMenuOptionClassName, 'py-0 focus:bg-muted/90')}
              disabled={runningSessionIds.has(webContextMenu.session.id) || Boolean(pendingOrganization[webContextMenu.session.id])}
              onSelect={() =>
                void updateSessionOrganization(webContextMenu.session, { is_archived: true })
              }
            >
              Archive
            </DropdownMenuItem>
            <VestrySelectionMenuSeparator />
            <DropdownMenuItem
              className={cn(vestrySelectionMenuOptionClassName, 'py-0 focus:bg-muted/90')}
              disabled={runningSessionIds.has(webContextMenu.session.id)}
              onSelect={() => void removeSession(webContextMenu.session.id)}
            >
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
      {hoverSession ? (
        <SidebarHoverPreview controller={hoverPreview} itemId={hoverSession.id}>
          <SessionMetadataHoverContent session={hoverSession} loadData={hoverPreview.dataReadyId === hoverSession.id} />
        </SidebarHoverPreview>
      ) : null}
    </div>
    </PopoverPrimitive.Root>
  )
}
