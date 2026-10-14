import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { SettingsPage } from '@/components/settings/SettingsPage'
import { Button } from '@/components/ui/Button'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Skeleton } from '@/components/ui/skeleton'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import {
  SESSION_STORAGE_KEY,
  scopedChatStorageKey,
  setStorageItem,
} from '@/pages/ChatPage/chatStreamUtils'
import { customFetch } from '@/shared/api'
import type { SessionOrganizationResponse, SessionSummary } from '@/shared/api/generated/model'
import { Archive03Icon, ArchiveRestoreIcon, Delete02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

function archivedChatTitle(session: SessionSummary): string {
  return session.title?.trim() || 'Untitled chat'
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
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const [query, setQuery] = useState('')
  const [reload, setReload] = useState(0)
  const [sessions, setSessions] = useState<SessionSummary[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [pendingSessionIds, setPendingSessionIds] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    const controller = new AbortController()
    setIsLoading(true)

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
  }, [reload])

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
          let undoing = false
          const toastId = toast.success('Chat restored', {
            icon: toastIcons.restore,
            duration: 5_000,
            cancel: (
              <Button
                size="xs"
                variant="secondary"
                className="ml-auto"
                onClick={() => {
                  toast.dismiss(toastId)
                  setStorageItem(
                    scopedChatStorageKey(SESSION_STORAGE_KEY, me?.id),
                    session.session_id
                  )
                  navigate('/chat')
                }}
              >
                View
              </Button>
            ),
            action: (
              <Button
                size="xs"
                onClick={async () => {
                  if (undoing) return
                  undoing = true
                  try {
                    const archived = await customFetch<SessionOrganizationResponse>(
                      `/agents/sessions/${session.session_id}/organization`,
                      { method: 'PUT', body: { is_archived: true } }
                    )
                    if (!archived.is_archived) throw new Error('Chat was not archived')
                    setSessions((current) => [
                      { ...session, archived_at: archived.archived_at },
                      ...current.filter((item) => item.session_id !== session.session_id),
                    ])
                    invalidateChatSessionList()
                    toast.dismiss(toastId)
                  } catch (undoError) {
                    undoing = false
                    console.error('Failed to undo chat restore:', undoError)
                    toast.error('Could not undo restore')
                  }
                }}
              >
                Undo
              </Button>
            ),
          })
        }
        setError(null)
      } catch (restoreError) {
        console.error('Failed to restore archived chat:', restoreError)
        toast.error('Could not restore chat')
      } finally {
        setSessionPending(session.session_id, false)
      }
    },
    [setSessionPending, me?.id, navigate]
  )

  const deleteSession = useCallback(
    (session: SessionSummary) => {
      const originalIndex = sessions.findIndex((item) => item.session_id === session.session_id)
      const putBack = () => {
        setSessions((current) => {
          if (current.some((item) => item.session_id === session.session_id)) return current
          const next = [...current]
          next.splice(Math.min(originalIndex, next.length), 0, session)
          return next
        })
      }
      setSessions((current) => current.filter((item) => item.session_id !== session.session_id))
      setError(null)
      let settled = false
      const commitDelete = () => {
        if (settled) return
        settled = true
        void customFetch(`/agents/sessions/${session.session_id}`, { method: 'DELETE' })
          .then(() => invalidateChatSessionList())
          .catch((deleteError) => {
            console.error('Failed to delete archived chat:', deleteError)
            putBack()
            toast.error('Could not delete chat')
          })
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
    [sessions]
  )

  const filtered = sessions.filter((session) =>
    archivedChatTitle(session).toLowerCase().includes(query.trim().toLowerCase())
  )
  return (
    <SettingsPage title={SETTINGS_PAGES.archived.text}>
      <VestrySearchInput
        label="Search archived chats"
        placeholder="Search archived chats"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onClear={() => setQuery('')}
      />
      {error ? (
        <p role="alert" className="mb-4 text-sm text-red-ink">
          {error}
          <Button variant="ghost" size="sm" onClick={() => setReload((value) => value + 1)}>
            Retry
          </Button>
        </p>
      ) : null}

      {isLoading ? (
        <div className="vestry-data-table-shell vestry-grouped-form-dividers divide-y divide-border-soft">
          {[0, 1, 2].map((index) => (
            <div key={index} className="flex h-[72px] items-center justify-between gap-6 px-4 py-3">
              <div className="min-w-0 flex-1 space-y-2">
                <Skeleton className="h-3 w-56" />
                <Skeleton className="h-2.5 w-24" />
              </div>
            </div>
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="vestry-data-table-shell flex min-h-48 flex-col items-center justify-center text-center">
          <HugeiconsIcon
            icon={Archive03Icon}
            size={24}
            strokeWidth={1.4}
            className="mb-3 text-disabled"
            aria-hidden
          />
          <p className="text-sm font-medium text-strong">
            {sessions.length ? 'No matching chats' : 'No archived chats'}
          </p>
        </div>
      ) : (
        <VestryDataTable aria-label="Archived chats">
          <tbody>
            {filtered.map((session) => {
              const title = archivedChatTitle(session)
              const pending = pendingSessionIds.has(session.session_id)
              return (
                <tr key={session.session_id} className="h-[72px]">
                  <td className="min-w-0">
                    <p className="truncate text-sm font-medium text-strong">{title}</p>
                    <p className="mt-1 text-xs text-subtle">
                      {formatArchivedAt(session.archived_at, profileTimezone)}
                    </p>
                  </td>
                  <td className="w-40">
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        disabled={pending}
                        aria-label={`Unarchive ${title}`}
                        onClick={() => void restoreSession(session)}
                      >
                        <HugeiconsIcon
                          icon={ArchiveRestoreIcon}
                          size={15}
                          strokeWidth={1.5}
                          aria-hidden
                        />
                        Unarchive
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={pending}
                        aria-label={`Delete ${title}`}
                        className="text-subtle hover:text-red-ink"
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
                  </td>
                </tr>
              )
            })}
          </tbody>
        </VestryDataTable>
      )}
    </SettingsPage>
  )
}
