import { useTransactionsList } from '@/components/transactions/api'
import { Button } from '@/components/ui/Button'
import { Calendar } from '@/components/ui/calendar'
import { Input } from '@/components/ui/Input'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { customFetch } from '@/shared/api'
import { endOfMonth, format, startOfMonth } from 'date-fns'
import { Pencil, Trash2 } from 'lucide-react'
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

  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`

  // Format as date for older items
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: date.getFullYear() !== now.getFullYear() ? 'numeric' : undefined,
  })
}

const RECENT_WINDOW_MS = 7 * 86400000
const SESSION_PREVIEW_CONCURRENCY = 4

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

function isWithinRecentWindow(createdAt: string | undefined): boolean {
  const d = parseSessionDate(createdAt)
  if (!d) return false
  return Date.now() - d.getTime() < RECENT_WINDOW_MS
}

function displayLabel(session: SessionInfo): string {
  const custom = session.customTitle?.trim()
  if (custom) return custom
  return session.preview ?? ''
}

interface SessionInfo {
  id: string
  preview?: string
  customTitle?: string
  messageCount?: number
  createdAt?: string
}

interface SessionHistoryPreviewItem {
  query?: string
  created_at?: string
}

async function mapWithConcurrency<T, R>(
  items: T[],
  concurrency: number,
  mapper: (item: T) => Promise<R>
): Promise<R[]> {
  const results = new Array<R>(items.length)
  let nextIndex = 0
  const workerCount = Math.min(concurrency, items.length)

  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (nextIndex < items.length) {
        const currentIndex = nextIndex
        nextIndex += 1
        results[currentIndex] = await mapper(items[currentIndex])
      }
    })
  )

  return results
}

interface ChatSessionSidebarProps {
  currentSessionId: string
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onNewSession: () => void
  onSessionDeleted?: (sessionId: string) => void
  refreshTrigger?: number // Increment to force refresh
}

export function ChatSessionSidebar({
  currentSessionId,
  onSessionSelect,
  onNewSession,
  onSessionDeleted,
  refreshTrigger = 0,
}: ChatSessionSidebarProps) {
  const [sessions, setSessions] = useState<SessionInfo[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [sidebarCalendarDate, setSidebarCalendarDate] = useState<Date | undefined>(() => new Date())
  const [calendarMonth, setCalendarMonth] = useState(() => startOfMonth(new Date()))

  const monthRange = useMemo(
    () => ({
      start: format(startOfMonth(calendarMonth), 'yyyy-MM-dd'),
      end: format(endOfMonth(calendarMonth), 'yyyy-MM-dd'),
    }),
    [calendarMonth]
  )

  const { data: monthTransactions } = useTransactionsList({
    page: 1,
    limit: 500,
    startDate: monthRange.start,
    endDate: monthRange.end,
  })

  const dayBalances = useMemo(() => {
    const map: Record<string, { income: number; expense: number }> = {}
    for (const tx of monthTransactions?.transactions ?? []) {
      if (tx.type !== 'income' && tx.type !== 'expense') continue
      const key = tx.date.slice(0, 10)
      if (!map[key]) map[key] = { income: 0, expense: 0 }
      const amt = tx.amount_base ?? tx.amount
      if (tx.type === 'income') map[key].income += amt
      else map[key].expense += amt
    }
    return map
  }, [monthTransactions?.transactions])

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    const fetchSessions = async () => {
      try {
        const sessionIds = await customFetch<string[]>(
          '/agents/sessions?limit=2000',
          {},
          controller.signal
        )
        if (cancelled) {
          return
        }

        let titleMap: Record<string, string> = {}
        if (sessionIds.length > 0) {
          try {
            const titleRes = await customFetch<{ titles: Record<string, string> }>(
              '/agents/session-titles',
              {
                method: 'POST',
                body: { session_ids: sessionIds },
              },
              controller.signal
            )
            titleMap = titleRes.titles ?? {}
          } catch {
            // non-fatal
          }
        }
        if (cancelled) {
          return
        }

        const fallbackSessions = sessionIds.map((id) => ({
          id,
          preview: 'Session ' + id.slice(0, 8),
          customTitle: titleMap[id],
        }))
        setSessions(fallbackSessions)
        setIsLoading(false)

        const sessionsWithPreviews = await mapWithConcurrency(
          sessionIds,
          SESSION_PREVIEW_CONCURRENCY,
          async (id) => {
            try {
              const history = await customFetch<SessionHistoryPreviewItem[]>(
                `/agents/sessions/${id}/history?limit=1`,
                {},
                controller.signal
              )
              return {
                id,
                preview: history[0]?.query?.slice(0, 200) || 'Empty session',
                customTitle: titleMap[id],
                messageCount: history.length,
                createdAt: history[0]?.created_at,
              }
            } catch {
              // Ignore preview fetch errors
            }
            return {
              id,
              preview: 'Session ' + id.slice(0, 8),
              customTitle: titleMap[id],
            }
          }
        )
        if (cancelled) {
          return
        }

        const sortedSessions = sessionsWithPreviews.sort((a, b) => {
          if (!a.createdAt && !b.createdAt) return 0
          if (!a.createdAt) return 1
          if (!b.createdAt) return -1
          return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
        })

        setSessions(sortedSessions)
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

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [currentSessionId, refreshTrigger])

  const beginRename = useCallback((session: SessionInfo) => {
    setEditingSessionId(session.id)
    setRenameDraft(displayLabel(session))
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
    return (
      displayLabel(s).toLowerCase().includes(q) ||
      s.preview?.toLowerCase().includes(q) ||
      s.id.toLowerCase().includes(q)
    )
  })

  const { recentSessions, previousSessions } = useMemo(() => {
    const recent: SessionInfo[] = []
    const previous: SessionInfo[] = []
    for (const s of filteredSessions) {
      if (isWithinRecentWindow(s.createdAt)) recent.push(s)
      else previous.push(s)
    }
    return { recentSessions: recent, previousSessions: previous }
  }, [filteredSessions])

  const renderSessionRow = (session: SessionInfo) => {
    const isEditing = editingSessionId === session.id
    const isActive = session.id === currentSessionId

    return (
      <div key={session.id} className="group relative flex min-h-[48px] items-stretch">
        <div
          aria-hidden
          className={cn(
            'pointer-events-none absolute inset-x-4 inset-y-1.5 rounded-md transition-colors',
            isActive ? 'bg-zinc-200/50' : 'bg-transparent group-hover:bg-zinc-200/30'
          )}
        />
        {isEditing ? (
          <div className="relative z-10 flex flex-1 items-center gap-2 px-6 py-2">
            <Input
              className="h-9 rounded-sm border-zinc-200 text-[13px]"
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
          <div
            role="button"
            tabIndex={0}
            onClick={() => onSessionSelect(session.id)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                onSessionSelect(session.id)
              }
            }}
            className="relative z-10 min-w-0 flex-1 select-none px-6 py-3 text-left transition-all duration-200"
          >
            <div className="flex w-full items-baseline justify-between gap-3">
              <p
                className={cn(
                  'flex-1 truncate text-[13px] font-medium leading-snug tracking-[-0.01em] transition-colors',
                  isActive ? 'text-zinc-900' : 'text-zinc-600 group-hover:text-zinc-900'
                )}
              >
                {displayLabel(session)}
              </p>

              <span
                className={cn(
                  'shrink-0 text-[10px] tracking-tight transition-colors',
                  isActive ? 'text-zinc-400' : 'text-zinc-400 group-hover:text-zinc-500'
                )}
              >
                {formatRelativeTime(session.createdAt)}
              </span>
            </div>

            {/* Hover action overlay — absolutely positioned, wide gradient fade */}
            <div
              className={cn(
                'absolute inset-y-1.5 right-4 flex items-center gap-0.5 pl-12 pr-2 rounded-r-md',
                'opacity-0 transition-opacity duration-150 group-hover:opacity-100 focus-within:opacity-100',
                isActive
                  ? 'bg-gradient-to-l from-[#ebebeb] via-[#ebebeb]/95 via-60% to-transparent'
                  : 'bg-gradient-to-l from-[#F3F4F3] via-[#F3F4F3]/95 via-60% to-transparent group-hover:from-[#eeeeee] group-hover:via-[#eeeeee]/95'
              )}
            >
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                className="text-muted-foreground hover:text-foreground"
                aria-label="Rename session"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => {
                  e.preventDefault()
                  e.stopPropagation()
                  beginRename(session)
                }}
              >
                <Pencil className="w-3 h-3" strokeWidth={1.5} />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                className="text-muted-foreground hover:text-destructive"
                aria-label="Delete session"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => {
                  e.preventDefault()
                  e.stopPropagation()
                  void removeSession(session.id)
                }}
              >
                <Trash2 className="w-3 h-3" strokeWidth={1.5} />
              </Button>
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="h-full flex flex-col bg-white">
      {/* Header */}
      <div className="pt-8 pb-4 px-6 flex flex-col gap-6">
        <Calendar
          mode="single"
          month={calendarMonth}
          onMonthChange={setCalendarMonth}
          selected={sidebarCalendarDate}
          onSelect={(d) => {
            setSidebarCalendarDate(d)
            if (d) setCalendarMonth(startOfMonth(d))
          }}
          dayBalances={dayBalances}
          captionLayout="dropdown"
          className="rounded-sm border border-zinc-100 [--cell-size:2.75rem]"
          classNames={{ root: 'w-full' }}
        />

        <Button
          type="button"
          variant="outline"
          className="h-9 w-full text-[13px] font-normal tracking-[-0.01em]"
          aria-label="Start new chat session"
          onClick={onNewSession}
        >
          New Chat
        </Button>

        <Input
          type="search"
          placeholder="Search sessions"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="h-9 rounded-sm text-[13px] font-normal tracking-[-0.01em]"
          aria-label="Search sessions"
        />
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto scrollbar-hide">
        <div className="flex flex-col gap-0.5 pt-2">
          {isLoading ? (
            Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="mx-6 my-1 h-12 rounded-sm" />
            ))
          ) : filteredSessions.length === 0 ? (
            <div className="px-6 py-12 text-center">
              <p className="text-[12px] text-zinc-300 font-light">No sessions found</p>
            </div>
          ) : (
            <div className="flex flex-col">
              {recentSessions.length > 0 && (
                <div className="flex flex-col">
                  <div className="px-6 pt-3 pb-1 text-[10px] font-medium text-zinc-400 tracking-[-0.01em]">
                    Recent
                  </div>
                  {recentSessions.map(renderSessionRow)}
                </div>
              )}
              {previousSessions.length > 0 && (
                <div className="flex flex-col">
                  <div
                    className={cn(
                      'px-6 pb-1 text-[10px] font-medium text-zinc-400 tracking-[-0.01em]',
                      recentSessions.length > 0 ? 'pt-5' : 'pt-3'
                    )}
                  >
                    Previous
                  </div>
                  {previousSessions.map(renderSessionRow)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
