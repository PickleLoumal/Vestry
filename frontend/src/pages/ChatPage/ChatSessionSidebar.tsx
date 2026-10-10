import { toastIcons } from '@/components/ui/toast-icons'
import { useOptionalChatStream } from '@/components/chat/ChatStreamProvider'
import { UnreadIndicator } from '@/components/common/UnreadIndicator'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { SidebarDisclosure } from '@/components/layout/SidebarDisclosure'
import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { handleSidebarNavigationKey } from '@/components/layout/sidebarKeyboardNavigation'
import { useSidebarPreferences } from '@/components/layout/useSidebarPreferences'
import '@/components/layout/AppSidebar.css'
import { Button } from '@/components/ui/Button'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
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
import type {
  SessionOrganizationResponse,
  SessionSummary,
  SessionTitleStatus,
} from '@/shared/api/generated/model'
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
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'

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

const TITLE_STATUS_POLL_INTERVAL_MS = 2000
const MAX_VISIBLE_SESSIONS_PER_GROUP = 5
const SCROLL_HOVER_RELEASE_DELAY_MS = 120
const SESSION_HOVER_INTENT_DELAY_MS = 450
const SESSION_HOVER_SWITCH_GRACE_MS = 90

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
      groups.set(label, [...(groups.get(label) ?? []), session])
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
    groups.set(key, [...(groups.get(key) ?? []), session])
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
  renderSessionRow: (session: SessionInfo) => ReactNode
}) {
  const contentId = useId()

  if (!group.label)
    return <AnimatePresence initial={false}>{group.sessions.map(renderSessionRow)}</AnimatePresence>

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
        <AnimatePresence initial={false}>{visibleSessions.map(renderSessionRow)}</AnimatePresence>
        <SidebarDisclosure open={expanded}>
          <AnimatePresence initial={false}>{extraSessions.map(renderSessionRow)}</AnimatePresence>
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

function SessionMetadataHoverContent({ session }: { session: SessionInfo }) {
  const tagLabels = proposalTagLabels(session)
  const relativeTime = formatRelativeTime(session.displayAt ?? session.createdAt)

  return (
    <PopoverContent
      role="tooltip"
      side="right"
      align="start"
      sideOffset={8}
      className="pointer-events-none w-64 rounded-[12px] border-transparent bg-background p-3 text-foreground shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.06),0_1px_2px_-1px_rgba(0,0,0,calc(0.06*var(--shadow-strength))),0_8px_24px_rgba(0,0,0,calc(0.08*var(--shadow-strength)))] dark:shadow-[0_0_0_1px_rgba(255,255,255,0.08)]"
      onOpenAutoFocus={(event) => event.preventDefault()}
      onCloseAutoFocus={(event) => event.preventDefault()}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 flex-1 break-words text-[13px] font-normal leading-5 tracking-normal">
          {displayLabel(session)}
        </p>
        {relativeTime ? (
          <span className="shrink-0 text-[11px] leading-snug tabular-nums text-subtle">
            {relativeTime}
          </span>
        ) : null}
      </div>

      {session.automationId || tagLabels.length > 0 ? (
        <div className="mt-2.5 flex flex-col gap-2.5">
          {session.automationId ? (
            <div className="flex min-w-0 items-start gap-2.5">
              <HugeiconsIcon
                icon={WorkflowCircle06Icon}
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
            <div className="flex min-w-0 items-start gap-2.5">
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
                    className="rounded-[5px] bg-muted px-1.5 py-0.5 text-[10px] font-medium leading-4 text-secondary-text"
                  >
                    {label}
                  </span>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </PopoverContent>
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

interface SessionInfo {
  id: string
  preview?: string
  customTitle?: string
  titleStatus?: SessionTitleStatus
  messageCount?: number
  createdAt?: string
  displayAt?: string
  proposalKinds?: string[]
  needsInput?: boolean
  automationId?: string
  automationName?: string
  automationDeleted?: boolean
  isProcessing?: boolean
  isUnread?: boolean
  isPinned?: boolean
  archivedAt?: string
}

interface SessionContextMenuState {
  open: boolean
  session: SessionInfo
  x: number
  y: number
  returnFocus?: HTMLElement | null
}

function normalizeSessionSummary(session: SessionSummary): SessionInfo {
  const title = session.title?.trim() || undefined
  const titleStatus: SessionTitleStatus = {
    title_status: session.title_status ?? 'ready',
    title_source: session.title_source ?? 'fallback',
    title_error: session.title_error ?? null,
    title_updated_at: session.title_updated_at ?? null,
  }

  return {
    id: session.session_id,
    preview: `Session ${session.session_id.slice(0, 8)}`,
    customTitle: title,
    titleStatus,
    displayAt: session.last_activity_at ?? session.title_updated_at ?? undefined,
    proposalKinds: session.proposal_kinds ?? [],
    needsInput: session.needs_input ?? false,
    automationId: session.automation_id ?? undefined,
    automationName: session.automation_name ?? undefined,
    automationDeleted: session.automation_deleted ?? false,
    isProcessing: session.is_processing ?? false,
    isUnread: session.is_unread ?? false,
    isPinned: session.is_pinned ?? false,
    archivedAt: session.archived_at ?? undefined,
  }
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
      <HugeiconsIcon icon={WorkflowCircle06Icon} size={14} strokeWidth={1.6} aria-hidden />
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

function AnimatedSessionRow({ children, sessionId }: { children: ReactNode; sessionId: string }) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.div
      data-session-row={sessionId}
      aria-hidden={!isPresent || undefined}
      inert={!isPresent}
      initial={{ height: 0, opacity: 0 }}
      animate={{ height: 30, opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.18, ease: [0.2, 0, 0, 1] }}
      className="shrink-0 overflow-hidden"
    >
      {children}
    </motion.div>
  )
}

function AnimatedSessionGroup({
  children,
  className,
}: { children: ReactNode; className?: string }) {
  const isPresent = useIsPresent()
  const reduceMotion = usePrefersReducedMotion()
  return (
    <motion.div
      aria-hidden={!isPresent || undefined}
      inert={!isPresent}
      initial={{ height: 0, opacity: 0 }}
      animate={{ height: 'auto', opacity: 1 }}
      exit={{ height: 0, opacity: 0 }}
      transition={{ duration: reduceMotion ? 0 : 0.18, ease: [0.2, 0, 0, 1] }}
      className={cn('overflow-hidden', className)}
    >
      {children}
    </motion.div>
  )
}

function SessionStatus({ session, isRunning }: { session: SessionInfo; isRunning: boolean }) {
  const status = session.needsInput
    ? 'approval'
    : isRunning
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
          {session.needsInput ? (
            <output
              aria-label="Needs approval"
              title="Needs approval"
              className="flex items-center text-amber-ink"
            >
              <HugeiconsIcon icon={Alert02Icon} size={13} strokeWidth={1.6} aria-hidden />
            </output>
          ) : isRunning ? (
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
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [sessionLoadError, setSessionLoadError] = useState<string | null>(null)
  const [sessionLoadRetry, setSessionLoadRetry] = useState(0)
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const renameInputRef = useRef<HTMLInputElement>(null)
  const [hoveredSessionId, setHoveredSessionId] = useState<string | null>(null)
  const hoverIntentTimerRef = useRef<number | null>(null)
  const hoverIntentSessionIdRef = useRef<string | null>(null)
  const hoverSwitchGraceTimerRef = useRef<number | null>(null)
  const hoverPreviewEngagedRef = useRef(false)
  const scrollHoverSuppressedRef = useRef(false)
  const scrollHoverReleaseTimerRef = useRef<number | null>(null)
  const sessionMutationVersionRef = useRef(0)
  const [webContextMenu, setWebContextMenu] = useState<SessionContextMenuState | null>(null)
  const [nativeContextSessionId, setNativeContextSessionId] = useState<string | null>(null)
  const [preferences, updatePreferences] = useSidebarPreferences(preferenceScope)
  const { collapsedGroups: collapsedGroupKeys, expandedGroups: expandedGroupKeys } = preferences
  const timezone = getActiveProfileTimezone()
  const todayKey = useLocalDateKey(timezone)
  const scrollRef = useRef<HTMLDivElement>(null)
  const restoredScrollKeyRef = useRef<string | null>(null)
  const titleOverflowRef = useRef(new Map<string, boolean>())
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

  const dismissHoverForScroll = useCallback(() => {
    scrollHoverSuppressedRef.current = true
    if (scrollRef.current) scrollRef.current.dataset.scrolling = 'true'
    hoverPreviewEngagedRef.current = false
    hoverIntentSessionIdRef.current = null
    if (hoverIntentTimerRef.current !== null) {
      window.clearTimeout(hoverIntentTimerRef.current)
      hoverIntentTimerRef.current = null
    }
    if (hoverSwitchGraceTimerRef.current !== null) {
      window.clearTimeout(hoverSwitchGraceTimerRef.current)
      hoverSwitchGraceTimerRef.current = null
    }
    setHoveredSessionId(null)
    if (scrollHoverReleaseTimerRef.current !== null) {
      window.clearTimeout(scrollHoverReleaseTimerRef.current)
    }
    scrollHoverReleaseTimerRef.current = window.setTimeout(() => {
      scrollHoverSuppressedRef.current = false
      if (scrollRef.current) delete scrollRef.current.dataset.scrolling
      scrollHoverReleaseTimerRef.current = null
    }, SCROLL_HOVER_RELEASE_DELAY_MS)
  }, [])

  useEffect(
    () => () => {
      if (scrollHoverReleaseTimerRef.current !== null) {
        window.clearTimeout(scrollHoverReleaseTimerRef.current)
      }
      if (hoverIntentTimerRef.current !== null) {
        window.clearTimeout(hoverIntentTimerRef.current)
      }
      if (hoverSwitchGraceTimerRef.current !== null) {
        window.clearTimeout(hoverSwitchGraceTimerRef.current)
      }
    },
    []
  )

  useEffect(() => {
    if (!transcriptStore) return
    return transcriptStore.subscribe(() => setStoreRevision((revision) => revision + 1))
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

  useEffect(() => {
    let cancelled = false
    let requestSequence = 0
    let requestController: AbortController | null = null

    const fetchSessions = async () => {
      const requestId = ++requestSequence
      const mutationVersion = sessionMutationVersionRef.current
      requestController?.abort()
      const controller = new AbortController()
      requestController = controller
      setSessionLoadError(null)
      try {
        const sessionSummaries = await customFetch<SessionSummary[]>(
          '/agents/sessions?limit=2000',
          {},
          controller.signal
        )
        if (
          cancelled ||
          controller.signal.aborted ||
          requestId !== requestSequence ||
          mutationVersion !== sessionMutationVersionRef.current
        ) {
          return
        }

        setSessions(sessionSummaries.map(normalizeSessionSummary))
        setSessionLoadError(null)
        setIsLoading(false)
      } catch (error) {
        if (!controller.signal.aborted && requestId === requestSequence) {
          console.error('Failed to fetch sessions:', error)
          setSessionLoadError('Chat history is temporarily unavailable.')
        }
      } finally {
        if (!cancelled && !controller.signal.aborted && requestId === requestSequence) {
          setIsLoading(false)
        }
      }
    }

    void fetchSessions()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)

    return () => {
      cancelled = true
      requestController?.abort()
      window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)
    }
  }, [currentSessionId, refreshTrigger, sessionLoadRetry])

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
  }, [pendingTitleSessionKey])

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
      sessionMutationVersionRef.current += 1
      setSessions((prev) =>
        prev.map((s) => (s.id === editingSessionId ? { ...s, customTitle: next.slice(0, 200) } : s))
      )
    } catch (e) {
      console.error('Failed to rename session:', e)
    } finally {
      cancelRename()
    }
  }, [editingSessionId, renameDraft, cancelRename])

  const removeSession = useCallback(
    async (sessionId: string) => {
      if (!window.confirm('Delete this chat and its history? This cannot be undone.')) {
        return
      }
      try {
        await customFetch(`/agents/sessions/${sessionId}`, { method: 'DELETE' })
        sessionMutationVersionRef.current += 1
        setSessions((prev) => prev.filter((s) => s.id !== sessionId))
        onSessionDeleted?.(sessionId)
      } catch (e) {
        console.error('Failed to delete session:', e)
      }
    },
    [onSessionDeleted]
  )

  const updateSessionOrganization = useCallback(
    async (session: SessionInfo, change: { is_pinned: boolean } | { is_archived: boolean }) => {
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
        sessionMutationVersionRef.current += 1
        if (state.is_archived) {
          setSessions((current) => current.filter((candidate) => candidate.id !== session.id))
          onSessionArchived?.(session.id)
          let undoing = false
          const toastId = toast.success('Chat archived', {
            icon: toastIcons.archive,
            duration: 5_000,
            action: (
              <Button
                size="xs"
                onClick={() => {
                  toast.dismiss(toastId)
                  void onSessionSelect(session.id)
                }}
              >
                View
              </Button>
            ),
            cancel: (
              <Button
                size="xs"
                variant="outline"
                className="ml-auto"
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
        if ('is_archived' in change && change.is_archived) {
          toast.error('Could not archive chat', {
            description: error instanceof Error ? error.message : 'Please try again.',
          })
        }
      }
    },
    [onSessionArchived, onSessionSelect]
  )

  const openSessionContextMenu = useCallback(
    (event: React.MouseEvent<HTMLElement>, session: SessionInfo, isRunning: boolean) => {
      if (editingSessionId === session.id) return

      event.preventDefault()
      setHoveredSessionId(null)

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
    [beginRename, editingSessionId, onSessionSelect, removeSession, updateSessionOrganization]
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

  const pinnedSessions = useMemo(
    () => filteredSessions.filter((session) => session.isPinned),
    [filteredSessions]
  )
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
  const actionPadClass = embedded ? 'right-0' : 'right-4'

  const beginSessionHover = (sessionId: string, keyboard = false) => {
    if (!embedded || scrollHoverSuppressedRef.current) return

    // Pointer users read long titles in place; keyboard users retain the complete preview.
    if (titleOverflowRef.current.get(sessionId) && !keyboard) {
      endSessionHover(sessionId)
      return
    }

    if (hoverSwitchGraceTimerRef.current !== null) {
      window.clearTimeout(hoverSwitchGraceTimerRef.current)
      hoverSwitchGraceTimerRef.current = null
    }

    if (hoverPreviewEngagedRef.current) {
      if (hoverIntentTimerRef.current !== null) {
        window.clearTimeout(hoverIntentTimerRef.current)
        hoverIntentTimerRef.current = null
      }
      hoverIntentSessionIdRef.current = null
      setHoveredSessionId(sessionId)
      return
    }

    if (hoverIntentSessionIdRef.current === sessionId) return
    if (hoverIntentTimerRef.current !== null) {
      window.clearTimeout(hoverIntentTimerRef.current)
    }
    hoverIntentSessionIdRef.current = sessionId
    hoverIntentTimerRef.current = window.setTimeout(() => {
      hoverIntentTimerRef.current = null
      hoverIntentSessionIdRef.current = null
      if (scrollHoverSuppressedRef.current) return
      hoverPreviewEngagedRef.current = true
      setHoveredSessionId(sessionId)
    }, SESSION_HOVER_INTENT_DELAY_MS)
  }

  const endSessionHover = (sessionId: string) => {
    if (!embedded) return
    if (hoverIntentSessionIdRef.current === sessionId) {
      hoverIntentSessionIdRef.current = null
      if (hoverIntentTimerRef.current !== null) {
        window.clearTimeout(hoverIntentTimerRef.current)
        hoverIntentTimerRef.current = null
      }
    }
    setHoveredSessionId((current) => (current === sessionId ? null : current))
    if (hoverSwitchGraceTimerRef.current !== null) {
      window.clearTimeout(hoverSwitchGraceTimerRef.current)
    }
    hoverSwitchGraceTimerRef.current = window.setTimeout(() => {
      hoverPreviewEngagedRef.current = false
      hoverSwitchGraceTimerRef.current = null
    }, SESSION_HOVER_SWITCH_GRACE_MS)
  }

  const renderSessionRow = (session: SessionInfo) => {
    const isEditing = editingSessionId === session.id
    const isActive = session.id === currentSessionId
    const pendingTitle = isPendingTitle(session)
    const isRunning = runningSessionIds.has(session.id)

    const row = (
      <div
        className="sidebar-row group relative flex items-stretch"
        data-active={isActive}
        onContextMenu={(event) => openSessionContextMenu(event, session, isRunning)}
        onPointerEnter={() => beginSessionHover(session.id)}
        onPointerMove={() => beginSessionHover(session.id)}
        onPointerLeave={() => endSessionHover(session.id)}
        onFocus={() => beginSessionHover(session.id, true)}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) endSessionHover(session.id)
        }}
      >
        {isEditing ? (
          <div className={cn('relative z-10 flex min-w-0 flex-1 items-center', rowPadClass)}>
            <input
              ref={renameInputRef}
              type="text"
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[13px] font-[450] leading-5 tracking-normal text-foreground outline-none [font-family:inherit] focus:outline-none focus:ring-0"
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
            title={!embedded ? displayLabel(session) : undefined}
            onClick={() => {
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
                className="flex w-full items-center gap-1"
              >
                <span className="flex-1" aria-hidden>
                  <span className="block h-2.5 w-[58%] max-w-40 animate-pulse rounded-full bg-surface-pressed/70 motion-reduce:animate-none" />
                </span>
                <SessionStatus session={session} isRunning={isRunning} />
              </div>
            ) : (
              <div className="flex min-w-0 w-full items-center justify-between gap-1">
                <SidebarTitle
                  animate={hoveredSessionId !== session.id && activeContextSessionId !== session.id}
                  onOverflowChange={(overflowing) =>
                    titleOverflowRef.current.set(session.id, overflowing)
                  }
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
                <SessionStatus session={session} isRunning={isRunning} />
              </div>
            )}
          </button>
        )}
        {!isEditing && !isRunning && activeContextSessionId !== session.id ? (
          <div
            className={cn(
              'sidebar-row-actions absolute inset-y-0 z-20 flex items-center gap-0.5 rounded-r-[10px] pr-1',
              actionPadClass,
              'opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100'
            )}
          >
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-foreground active:bg-transparent dark:hover:bg-transparent"
              aria-label={session.isPinned ? 'Unpin session' : 'Pin session'}
              title={session.isPinned ? 'Unpin chat' : 'Pin chat'}
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                setHoveredSessionId(null)
                void updateSessionOrganization(session, { is_pinned: !session.isPinned })
              }}
            >
              <HugeiconsIcon
                icon={session.isPinned ? PinOffIcon : PinIcon}
                size={15}
                strokeWidth={1.5}
                className="size-[15px]"
                data-pin-state={session.isPinned ? 'pinned' : 'unpinned'}
                aria-hidden
              />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-foreground active:bg-transparent dark:hover:bg-transparent"
              aria-label="Archive session"
              title="Archive chat"
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                setHoveredSessionId(null)
                void updateSessionOrganization(session, { is_archived: true })
              }}
            >
              <HugeiconsIcon
                icon={Archive03Icon}
                size={15}
                strokeWidth={1.5}
                className="size-[15px]"
                aria-hidden
              />
            </Button>
          </div>
        ) : null}
      </div>
    )

    if (!embedded)
      return (
        <AnimatedSessionRow key={session.id} sessionId={session.id}>
          {row}
        </AnimatedSessionRow>
      )

    const hoverOpen =
      activeContextSessionId === null && hoveredSessionId === session.id && !isEditing
    return (
      <AnimatedSessionRow key={session.id} sessionId={session.id}>
        <Popover
          open={hoverOpen}
          onOpenChange={(open) => {
            if (!open) setHoveredSessionId((current) => (current === session.id ? null : current))
          }}
        >
          <PopoverAnchor asChild>{row}</PopoverAnchor>
          {hoverOpen ? <SessionMetadataHoverContent session={session} /> : null}
        </Popover>
      </AnimatedSessionRow>
    )
  }

  return (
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
              <CollapsibleSessionGroup
                group={{ key: 'pinned', label: 'Pinned', sessions: pinnedSessions }}
                index={0}
                embedded={embedded}
                collapsed={collapsedGroupKeys.includes('pinned')}
                expanded={expandedGroupKeys.includes('pinned')}
                onToggle={() => toggleSessionGroup('pinned')}
                onExpandToggle={() => toggleGroupExpansion('pinned')}
                renderSessionRow={renderSessionRow}
              />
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
                    setIsLoading(true)
                    setSessionLoadRetry((value) => value + 1)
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
              disabled={runningSessionIds.has(webContextMenu.session.id)}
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
              disabled={runningSessionIds.has(webContextMenu.session.id)}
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
    </div>
  )
}
