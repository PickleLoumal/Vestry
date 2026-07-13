import { useOptionalChatStream } from '@/components/chat/ChatStreamProvider'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Badge } from '@/components/ui/badge'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import type { SessionSummary, SessionTitleStatus } from '@/shared/api/generated/model'
import {
  Delete02Icon,
  PencilEdit01Icon,
  Tag01Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { useCallback, useEffect, useMemo, useState } from 'react'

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
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: date.getFullYear() !== now.getFullYear() ? 'numeric' : undefined,
  })
}

const TITLE_STATUS_POLL_INTERVAL_MS = 2000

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
  if (custom) {
    if (session.automationId) {
      const separatorIndex = custom.indexOf('·')
      if (separatorIndex > 0) return custom.slice(0, separatorIndex).trim()
    }
    return custom
  }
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
export type ChatSessionGroupMode = 'date' | 'none'

function sessionDateGroupKey(session: SessionInfo): string {
  const date = getSessionDate(session)
  if (!date) return 'older'
  const diffDays = Math.floor((Date.now() - date.getTime()) / 86400000)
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
  { value: 'transaction', label: 'Transaction', kinds: ['transaction_batch'] },
  { value: 'budget', label: 'Budget', kinds: ['budget_plan'] },
  { value: 'goal', label: 'Goal', kinds: ['goal'] },
  {
    value: 'subscription',
    label: 'Subscription',
    kinds: ['subscription_change', 'create_subscription'],
  },
  { value: 'installment', label: 'Installment', kinds: ['create_installment'] },
  { value: 'savings', label: 'Savings', kinds: ['savings_transfer'] },
] as const

const PROPOSAL_KIND_LABELS = new Map<string, string>(
  CHAT_SESSION_TAG_FILTERS.flatMap((option) => option.kinds.map((kind) => [kind, option.label]))
)

function proposalKindLabel(kind: string): string {
  return PROPOSAL_KIND_LABELS.get(kind) ?? kind.replace(/[_-]+/g, ' ')
}

function sessionTagLabels(session: SessionInfo): string[] {
  return [...new Set((session.proposalKinds ?? []).map(proposalKindLabel))]
}

function SessionMetadataHoverContent({ session }: { session: SessionInfo }) {
  const tagLabels = sessionTagLabels(session)
  const relativeTime = formatRelativeTime(session.displayAt ?? session.createdAt)

  return (
    <PopoverContent
      role="tooltip"
      side="right"
      align="start"
      sideOffset={8}
      className="pointer-events-none w-64 rounded-[12px] border-transparent bg-white p-3 text-zinc-900 shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_8px_24px_rgba(0,0,0,0.08)] dark:shadow-[0_0_0_1px_rgba(255,255,255,0.08)]"
      onOpenAutoFocus={(event) => event.preventDefault()}
      onCloseAutoFocus={(event) => event.preventDefault()}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 flex-1 truncate text-[13px] font-medium leading-snug tracking-[-0.01em]">
          {displayLabel(session)}
        </p>
        {relativeTime ? (
          <span className="shrink-0 text-[11px] leading-snug tabular-nums text-zinc-400">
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
                className="mt-0.5 shrink-0 text-zinc-400"
                aria-hidden
              />
              <div className="min-w-0">
                <p className="text-[10px] font-medium leading-4 text-zinc-400">Automation</p>
                <p className="truncate text-[12px] leading-4 text-zinc-700">
                  {session.automationName ?? 'Automation'}
                  {session.automationDeleted ? ' · Source deleted' : ''}
                </p>
              </div>
            </div>
          ) : null}

          {tagLabels.length > 0 ? (
            <div className="flex min-w-0 items-start gap-2.5">
              <HugeiconsIcon
                icon={Tag01Icon}
                size={16}
                strokeWidth={1.5}
                className="mt-0.5 shrink-0 text-zinc-400"
                aria-hidden
              />
              <div className="flex min-w-0 flex-1 flex-wrap gap-1">
                {tagLabels.map((label) => (
                  <span
                    key={label}
                    className="rounded-[5px] bg-zinc-100 px-1.5 py-0.5 text-[10px] font-medium leading-4 text-zinc-600"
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

function sessionMatchesDateFilter(session: SessionInfo, filter: ChatSessionDateFilter): boolean {
  if (filter === 'all') return true
  const date = getSessionDate(session)
  if (!date) return false
  const diffDays = Math.floor((Date.now() - date.getTime()) / 86400000)
  if (filter === 'today') return diffDays < 1
  if (filter === '7d') return diffDays < 7
  return diffDays < 30
}

function sessionMatchesTagFilter(session: SessionInfo, tagFilter: string): boolean {
  if (tagFilter === 'all') return true
  const option = CHAT_SESSION_TAG_FILTERS.find((entry) => entry.value === tagFilter)
  if (!option) return false
  return (session.proposalKinds ?? []).some((kind) =>
    option.kinds.some((candidate) => candidate === kind)
  )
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
}

function normalizeSessionSummary(session: SessionSummary): SessionInfo {
  const source = session as SessionSummary & {
    automation_id?: string | null
    automation_name?: string | null
  }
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
    automationId: source.automation_id ?? undefined,
    automationName: source.automation_name ?? undefined,
    automationDeleted: source.automation_deleted ?? false,
    isProcessing: session.is_processing ?? false,
  }
}

interface ChatSessionSidebarProps {
  currentSessionId: string
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onNewSession: () => void
  onSessionDeleted?: (sessionId: string) => void
  onAutomationSelect?: (automationId: string) => void
  refreshTrigger?: number // Increment to force refresh
  searchQuery?: string
  dateFilter?: ChatSessionDateFilter
  tagFilter?: string
  /** Date → Today/Yesterday groups; None → flat list. Default date. */
  groupMode?: ChatSessionGroupMode
  /** panel = white secondary chrome; embedded = main app sidebar. */
  variant?: 'panel' | 'embedded'
  header?: ReactNode
  headerClassName?: string
  /** Test/story override; production derives running sessions from the resident transcript store. */
  runningSessionIds?: ReadonlySet<string>
}

const EMPTY_RUNNING_SESSION_IDS: ReadonlySet<string> = new Set()

function sameStringSet(left: ReadonlySet<string>, right: ReadonlySet<string>): boolean {
  if (left.size !== right.size) return false
  for (const value of left) {
    if (!right.has(value)) return false
  }
  return true
}

export function ChatSessionSidebar({
  currentSessionId,
  onSessionSelect,
  onNewSession,
  onSessionDeleted,
  onAutomationSelect,
  refreshTrigger = 0,
  searchQuery = '',
  dateFilter = 'all',
  tagFilter = 'all',
  groupMode = 'date',
  variant = 'panel',
  header,
  headerClassName,
  runningSessionIds: runningSessionIdsOverride,
}: ChatSessionSidebarProps) {
  const chatStream = useOptionalChatStream()
  const transcriptStore = chatStream?.store
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [hoveredSessionId, setHoveredSessionId] = useState<string | null>(null)
  const [storeRunningSessionIds, setStoreRunningSessionIds] =
    useState<ReadonlySet<string>>(EMPTY_RUNNING_SESSION_IDS)

  useEffect(() => {
    if (!transcriptStore) {
      setStoreRunningSessionIds(EMPTY_RUNNING_SESSION_IDS)
      return
    }

    const syncRunningSessions = () => {
      const next = new Set(
        sessions
          .filter((session) => transcriptStore.getSnapshot(session.id).isProcessing)
          .map((session) => session.id)
      )
      setStoreRunningSessionIds((current) => (sameStringSet(current, next) ? current : next))
    }

    syncRunningSessions()
    return transcriptStore.subscribe(syncRunningSessions)
  }, [sessions, transcriptStore])

  const runningSessionIds = useMemo(() => {
    if (runningSessionIdsOverride) return runningSessionIdsOverride
    const next = new Set(storeRunningSessionIds)
    for (const session of sessions) {
      if (session.isProcessing) next.add(session.id)
    }
    return next
  }, [runningSessionIdsOverride, sessions, storeRunningSessionIds])

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    const fetchSessions = async () => {
      try {
        const sessionSummaries = await customFetch<SessionSummary[]>(
          '/agents/sessions?limit=2000',
          {},
          controller.signal
        )
        if (cancelled) {
          return
        }

        setSessions(sessionSummaries.map(normalizeSessionSummary))
        setIsLoading(false)
      } catch (error) {
        if (!controller.signal.aborted) {
          console.error('Failed to fetch sessions:', error)
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false)
        }
      }
    }

    fetchSessions()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)

    return () => {
      cancelled = true
      controller.abort()
      window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, fetchSessions)
    }
  }, [currentSessionId, refreshTrigger])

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
        setSessions((prev) => prev.filter((s) => s.id !== sessionId))
        onSessionDeleted?.(sessionId)
      } catch (e) {
        console.error('Failed to delete session:', e)
      }
    },
    [onSessionDeleted]
  )

  const filteredSessions = sessions.filter((s) => {
    const q = searchQuery.toLowerCase()
    const matchesQuery =
      s.customTitle?.toLowerCase().includes(q) ||
      s.preview?.toLowerCase().includes(q) ||
      s.id.toLowerCase().includes(q)
    return (
      matchesQuery &&
      sessionMatchesDateFilter(s, dateFilter) &&
      sessionMatchesTagFilter(s, tagFilter)
    )
  })

  const sessionDateGroups = useMemo(() => {
    if (groupMode === 'none') {
      return filteredSessions.length > 0
        ? [{ key: 'all', label: '', sessions: filteredSessions }]
        : []
    }
    const groups = new Map<string, SessionInfo[]>()
    for (const s of filteredSessions) {
      const key = sessionDateGroupKey(s)
      groups.set(key, [...(groups.get(key) ?? []), s])
    }
    return Object.entries(SESSION_DATE_GROUP_LABELS)
      .map(([key, label]): SessionDateGroup => ({ key, label, sessions: groups.get(key) ?? [] }))
      .filter((group) => group.sessions.length > 0)
  }, [filteredSessions, groupMode])

  const embedded = variant === 'embedded'
  // The embedded list already sits inside the app sidebar's horizontal gutter.
  // Match primary navigation rows instead of adding a second horizontal inset.
  const rowInsetClass = embedded ? '-left-0.5 right-0' : 'inset-x-4'
  const rowPadClass = embedded ? 'px-2.5' : 'px-6'
  const actionPadClass = embedded ? 'right-0' : 'right-4'
  const hoverFromActive = embedded
    ? 'bg-gradient-to-l from-[#ebebeb] via-[#ebebeb]/95 via-60% to-transparent'
    : 'bg-gradient-to-l from-[#ebebeb] via-[#ebebeb]/95 via-60% to-transparent'
  const hoverFromIdle = embedded
    ? 'bg-gradient-to-l from-[#F3F3F4] via-[#F3F3F4]/95 via-60% to-transparent group-hover:from-[#eeeeee] group-hover:via-[#eeeeee]/95'
    : 'bg-gradient-to-l from-[#F3F3F4] via-[#F3F3F4]/95 via-60% to-transparent group-hover:from-[#eeeeee] group-hover:via-[#eeeeee]/95'

  const renderSessionRow = (session: SessionInfo) => {
    const isEditing = editingSessionId === session.id
    const isActive = session.id === currentSessionId
    const pendingTitle = isPendingTitle(session)
    const isRunning = runningSessionIds.has(session.id)

    const row = (
      <div
        className="group relative flex h-8 items-stretch"
        onPointerEnter={() => {
          if (embedded) setHoveredSessionId(session.id)
        }}
        onPointerLeave={() => {
          if (embedded) setHoveredSessionId((current) => (current === session.id ? null : current))
        }}
      >
        <div
          aria-hidden
          className={cn(
            'pointer-events-none absolute inset-y-0 rounded-[10px] transition-colors',
            rowInsetClass,
            pendingTitle
              ? 'bg-transparent'
              : isActive
                ? 'bg-zinc-200/50'
                : 'bg-transparent group-hover:bg-zinc-200/30'
          )}
        />
        {isEditing ? (
          <div className={cn('relative z-10 flex flex-1 items-center gap-2 py-1', rowPadClass)}>
            <Input
              className="h-8 rounded-sm border-zinc-200 text-[13px]"
              value={renameDraft}
              autoFocus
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
            onClick={() => onSessionSelect(session.id)}
            className={cn(
              'relative z-10 flex min-w-0 flex-1 select-none items-center text-left transition-colors duration-200',
              rowPadClass
            )}
          >
            {pendingTitle ? (
              <div
                aria-hidden
                data-testid={`session-title-shimmer-${session.id}`}
                className="flex w-full items-center"
              >
                <span className="h-2.5 w-[58%] max-w-40 animate-pulse rounded-full bg-zinc-200/70 motion-reduce:animate-none" />
              </div>
            ) : (
              <div className="flex w-full items-center justify-between gap-2">
                <p
                  className={cn(
                    'min-w-0 flex-1 truncate text-[13px] font-medium leading-snug tracking-[-0.01em] transition-colors',
                    isActive ? 'text-zinc-900' : 'text-zinc-600 group-hover:text-zinc-900'
                  )}
                >
                  {displayLabel(session)}
                </p>

                {isRunning ? (
                  <span
                    role="status"
                    aria-label="Session running"
                    className="size-3 shrink-0 animate-spin rounded-full border-[1.5px] border-zinc-300 border-t-zinc-600 motion-reduce:animate-none"
                  />
                ) : null}

                {session.needsInput ? (
                  <Badge
                    variant="warning"
                    size="sm"
                    className="shrink-0 border-0 bg-orange-50 px-1.5 py-px text-[10px] font-medium text-orange-700 hover:bg-orange-50/90"
                  >
                    Needs approve
                  </Badge>
                ) : null}

                {!embedded
                  ? (session.proposalKinds ?? []).slice(0, 2).map((kind) => (
                      <span
                        key={kind}
                        className="shrink-0 rounded-[5px] bg-zinc-100 px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-[-0.01em] text-zinc-500"
                      >
                        {proposalKindLabel(kind)}
                      </span>
                    ))
                  : null}

                {!embedded && session.automationId ? (
                  <span
                    className="shrink-0 rounded-[5px] bg-stone-100 px-1.5 py-0.5 text-[9px] font-medium leading-none text-stone-600"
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
              </div>
            )}
          </button>
        )}
        {!isEditing && !isRunning ? (
          <div
            className={cn(
              'absolute inset-y-0 z-20 flex items-center gap-0.5 rounded-r-[10px] pl-12 pr-1',
              actionPadClass,
              'opacity-0 transition-opacity duration-150 group-hover:opacity-100 focus-within:opacity-100',
              isActive ? hoverFromActive : hoverFromIdle
            )}
          >
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-foreground active:bg-transparent dark:hover:bg-transparent"
              aria-label="Rename session"
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                beginRename(session)
              }}
            >
              <HugeiconsIcon
                icon={PencilEdit01Icon}
                size={15}
                strokeWidth={1.5}
                className="size-[15px]"
                aria-hidden
              />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="text-muted-foreground hover:bg-transparent hover:text-destructive active:bg-transparent dark:hover:bg-transparent"
              aria-label="Delete session"
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                void removeSession(session.id)
              }}
            >
              <HugeiconsIcon
                icon={Delete02Icon}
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

    if (!embedded) return <div key={session.id}>{row}</div>

    const hoverOpen = hoveredSessionId === session.id && !isEditing
    return (
      <Popover
        key={session.id}
        open={hoverOpen}
        onOpenChange={(open) => {
          if (!open) setHoveredSessionId((current) => (current === session.id ? null : current))
        }}
      >
        <PopoverAnchor asChild>{row}</PopoverAnchor>
        {hoverOpen ? <SessionMetadataHoverContent session={session} /> : null}
      </Popover>
    )
  }

  return (
    <div
      className={cn(
        'flex min-h-0 flex-col',
        embedded ? 'flex-1 bg-transparent' : 'h-full bg-white'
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

      <div className="min-h-0 flex-1 overflow-y-auto scrollbar-hide">
        <div className="flex flex-col gap-0 pt-1">
          {isLoading ? (
            ['w-[68%]', 'w-[52%]', 'w-[61%]', 'w-[44%]', 'w-[57%]'].map((width) => (
              <div
                key={width}
                className={cn('flex h-8 items-center', embedded ? 'mx-2.5' : 'mx-6')}
              >
                <Skeleton className={cn('h-2.5 rounded-full bg-zinc-200/60', width)} />
              </div>
            ))
          ) : filteredSessions.length === 0 ? (
            <div className={cn('py-8 text-center', embedded ? 'px-2.5' : 'px-6 py-12')}>
              <p className="text-[12px] font-light text-zinc-300">No sessions found</p>
            </div>
          ) : (
            <div className="flex flex-col">
              {sessionDateGroups.map((group, index) => (
                <div key={group.key} className="flex flex-col">
                  {group.label ? (
                    <div
                      className={cn(
                        'pb-1 text-[11px] font-medium tracking-[-0.01em] text-zinc-400',
                        embedded ? 'px-2.5' : 'px-6',
                        index > 0 ? 'pt-4' : embedded ? 'pt-1' : 'pt-2.5'
                      )}
                    >
                      {group.label}
                    </div>
                  ) : null}
                  {group.sessions.map(renderSessionRow)}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
