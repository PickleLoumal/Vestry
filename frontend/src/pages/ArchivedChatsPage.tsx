import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { Skeleton } from '@/components/ui/skeleton'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { customFetch } from '@/shared/api'
import type { SessionOrganizationResponse, SessionSummary } from '@/shared/api/generated/model'
import { Archive03Icon, ArchiveRestoreIcon, Delete02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useState } from 'react'

function archivedChatTitle(session: SessionSummary): string {
  return session.title?.trim() || `Session ${session.session_id.slice(0, 8)}`
}

function formatArchivedAt(value: string | null | undefined, timezone: string): string {
  if (!value) return 'Archived'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Archived'
  return `Archived ${date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: timezone,
  })}`
}

export function ArchivedChatsPage() {
  const profileTimezone = useProfileTimezone()
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pendingSessionIds, setPendingSessionIds] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    const controller = new AbortController()

    const loadArchivedChats = async () => {
      try {
        const rows = await customFetch<SessionSummary[]>(
          '/agents/sessions?limit=2000&archived=true',
          {},
          controller.signal
        )
        setSessions(rows)
        setError(null)
      } catch (loadError) {
        if (!controller.signal.aborted) {
          console.error('Failed to load archived chats:', loadError)
          setError('Archived chats could not be loaded.')
        }
      } finally {
        if (!controller.signal.aborted) setIsLoading(false)
      }
    }

    void loadArchivedChats()
    return () => controller.abort()
  }, [])

  const setSessionPending = useCallback((sessionId: string, pending: boolean) => {
    setPendingSessionIds((current) => {
      const next = new Set(current)
      if (pending) next.add(sessionId)
      else next.delete(sessionId)
      return next
    })
  }, [])

  const restoreSession = useCallback(
    async (session: SessionSummary) => {
      setSessionPending(session.session_id, true)
      try {
        const state = await customFetch<SessionOrganizationResponse>(
          `/agents/sessions/${session.session_id}/organization`,
          {
            method: 'PUT',
            body: { is_archived: false },
          }
        )
        if (!state.is_archived) {
          setSessions((current) =>
            current.filter((candidate) => candidate.session_id !== session.session_id)
          )
          invalidateChatSessionList()
        }
        setError(null)
      } catch (restoreError) {
        console.error('Failed to restore archived chat:', restoreError)
        setError('The chat could not be restored. Please try again.')
      } finally {
        setSessionPending(session.session_id, false)
      }
    },
    [setSessionPending]
  )

  const deleteSession = useCallback(
    async (session: SessionSummary) => {
      const title = archivedChatTitle(session)
      if (!window.confirm(`Permanently delete “${title}” and its history?`)) return

      setSessionPending(session.session_id, true)
      try {
        await customFetch(`/agents/sessions/${session.session_id}`, { method: 'DELETE' })
        setSessions((current) =>
          current.filter((candidate) => candidate.session_id !== session.session_id)
        )
        setError(null)
      } catch (deleteError) {
        console.error('Failed to delete archived chat:', deleteError)
        setError('The chat could not be deleted. Please try again.')
      } finally {
        setSessionPending(session.session_id, false)
      }
      const toastId = toast.success('Chat deleted', {
        icon: toastIcons.delete,
        duration: 5_000,
        onAutoClose: commitDelete,
        onDismiss: commitDelete,
        cancel: (
          <Button
            size="xs"
            variant="outline"
            className="ml-auto"
            onClick={() => {
              if (settled) return
              settled = true
              putBack()
              toast.dismiss(toastId)
            }}
          >
            Undo
          </Button>
        ),
      })
    },
    [setSessionPending]
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Archived chats', icon: Archive03Icon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto max-w-4xl">
          <header className="mb-8">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Archived chats</h1>
          </header>

          {error ? (
            <p role="alert" className="mb-4 text-sm text-red-600">
              {error}
            </p>
          ) : null}

          {isLoading ? (
            <div className="divide-y divide-zinc-100 border-y border-zinc-100">
              {[0, 1, 2].map((index) => (
                <div key={index} className="flex h-[72px] items-center justify-between gap-6 py-3">
                  <div className="min-w-0 flex-1 space-y-2">
                    <Skeleton className="h-3 w-56" />
                    <Skeleton className="h-2.5 w-24" />
                  </div>
                </div>
              ))}
            </div>
          ) : sessions.length === 0 ? (
            <div className="flex min-h-48 flex-col items-center justify-center border-y border-zinc-100 text-center">
              <HugeiconsIcon
                icon={Archive03Icon}
                size={24}
                strokeWidth={1.4}
                className="mb-3 text-zinc-300"
                aria-hidden
              />
              <p className="text-sm font-medium text-zinc-700">No archived chats</p>
              <p className="mt-1 text-xs text-zinc-400">Chats you archive will appear here.</p>
            </div>
          ) : (
            <ul className="divide-y divide-zinc-100 border-y border-zinc-100">
              {sessions.map((session) => {
                const title = archivedChatTitle(session)
                const pending = pendingSessionIds.has(session.session_id)
                return (
                  <li
                    key={session.session_id}
                    className="flex min-h-[72px] items-center justify-between gap-6 py-3"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium tracking-[-0.01em] text-zinc-800">
                        {title}
                      </p>
                      <p className="mt-1 text-xs text-zinc-400">
                        {formatArchivedAt(session.archived_at, profileTimezone)}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        disabled={pending}
                        aria-label={`Restore ${title}`}
                        onClick={() => void restoreSession(session)}
                      >
                        <HugeiconsIcon
                          icon={ArchiveRestoreIcon}
                          size={15}
                          strokeWidth={1.5}
                          aria-hidden
                        />
                        Restore
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={pending}
                        aria-label={`Delete ${title}`}
                        className="text-zinc-400 hover:text-red-600"
                        onClick={() => void deleteSession(session)}
                      >
                        <HugeiconsIcon
                          icon={Delete02Icon}
                          size={15}
                          strokeWidth={1.5}
                          aria-hidden
                        />
                      </Button>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </main>
    </div>
  )
}
