import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/Button'
import { Switch } from '@/components/ui/switch'
import {
  CsvFileDropzone,
  CsvImportReviewWorkspace,
  CsvImportSessionStats,
  CsvImportStatusBadge,
  deleteCsvImport,
  listCsvImports,
  uploadCsvImport,
} from '@/features/csv-import'
import type { CsvImportSession } from '@/features/csv-import'
import { useCallback, useEffect, useState } from 'react'

const POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])
const UPDATED_AT_FORMATTER = new Intl.DateTimeFormat('en-HK', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

function mergeSessionHistory(
  primary: CsvImportSession[],
  secondary: CsvImportSession[]
): CsvImportSession[] {
  const sessions = new Map<string, CsvImportSession>()
  for (const session of [...primary, ...secondary]) {
    const current = sessions.get(session.id)
    if (
      !current ||
      session.version > current.version ||
      (session.version === current.version && session.updated_at > current.updated_at)
    ) {
      sessions.set(session.id, session)
    }
  }
  return [...sessions.values()].sort(
    (left, right) =>
      right.updated_at.localeCompare(left.updated_at) ||
      right.created_at.localeCompare(left.created_at) ||
      right.id.localeCompare(left.id)
  )
}

function formatRowCount(session: CsvImportSession): string {
  const count = session.row_count ?? session.counts.total
  return `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : UPDATED_AT_FORMATTER.format(date)
}

function historyActionLabel(status: CsvImportSession['status']): string {
  return status === 'ready' || status === 'needs_input' ? 'Review' : 'View details'
}

interface CsvImportHistoryProps {
  sessions: CsvImportSession[]
  loading: boolean
  error: string | null
  actionPending: boolean
  deletingSessionId: string | null
  onOpenSession: (session: CsvImportSession) => void
  onDeleteSession: (session: CsvImportSession) => void
  onRetry: () => void
}

function CsvImportHistory({
  sessions,
  loading,
  error,
  actionPending,
  deletingSessionId,
  onOpenSession,
  onDeleteSession,
  onRetry,
}: CsvImportHistoryProps) {
  return (
    <section aria-labelledby="csv-history-heading" className="mt-10">
      <div className="flex min-h-8 items-center justify-between gap-4">
        <h2
          id="csv-history-heading"
          className="text-sm font-medium tracking-[-0.02em] text-zinc-950"
        >
          Import history
        </h2>
        {loading ? <output className="text-xs text-zinc-400">Loading history…</output> : null}
      </div>

      {error ? (
        <div role="alert" className="mt-3 flex items-center gap-2 text-xs text-zinc-600">
          <span>{error}</span>
          <Button type="button" variant="ghost" size="sm" disabled={loading} onClick={onRetry}>
            Retry
          </Button>
        </div>
      ) : null}

      {sessions.length > 0 ? (
        <div className="mt-4 divide-y divide-zinc-100 border-y border-zinc-100">
          {sessions.map((session) => {
            const rowBusy = actionPending || deletingSessionId === session.id
            return (
              <article
                key={session.id}
                aria-label={`CSV import ${session.filename}`}
                className="grid gap-4 py-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center"
              >
                <div className="min-w-0">
                  <h3 className="truncate text-[13px] font-medium tracking-[-0.01em] text-zinc-950">
                    {session.filename}
                  </h3>
                  <p className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-zinc-500">
                    <CsvImportStatusBadge status={session.status} />
                    <span className="tabular-nums">{formatRowCount(session)}</span>
                    <span>Updated {formatUpdatedAt(session.updated_at)}</span>
                  </p>
                </div>
                <div className="flex items-center justify-end gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={rowBusy}
                    className="text-zinc-500 hover:text-zinc-900"
                    onClick={() => onDeleteSession(session)}
                  >
                    {deletingSessionId === session.id ? 'Deleting…' : 'Delete'}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={rowBusy}
                    onClick={() => onOpenSession(session)}
                  >
                    {historyActionLabel(session.status)}
                  </Button>
                </div>
              </article>
            )
          })}
        </div>
      ) : !loading && !error ? (
        <p className="mt-4 border-y border-zinc-100 py-5 text-xs text-zinc-500">
          No CSV imports yet.
        </p>
      ) : null}
    </section>
  )
}

export function CsvImportPage() {
  const [file, setFile] = useState<File | null>(null)
  const [sessions, setSessions] = useState<CsvImportSession[]>([])
  const [activeSession, setActiveSession] = useState<CsvImportSession | null>(null)
  const [pending, setPending] = useState(false)
  const [aiEnabled, setAiEnabled] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [historyLoading, setHistoryLoading] = useState(true)
  const [sessionPendingDelete, setSessionPendingDelete] = useState<CsvImportSession | null>(null)
  const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [workspaceSetupOpen, setWorkspaceSetupOpen] = useState(false)

  const loadHistory = useCallback((signal?: AbortSignal) => {
    setHistoryLoading(true)
    return listCsvImports(signal)
      .then((restoredSessions) => {
        setSessions((current) => mergeSessionHistory(current, restoredSessions))
        setHistoryError(null)
      })
      .catch(() => {
        if (!signal?.aborted) {
          setHistoryError('Unable to load import history. You can still upload a CSV.')
        }
      })
      .finally(() => {
        if (!signal?.aborted) setHistoryLoading(false)
      })
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void loadHistory(controller.signal)
    return () => controller.abort()
  }, [loadHistory])

  const shouldPollHistory =
    activeSession === null && sessions.some((session) => POLLING_STATUSES.has(session.status))

  useEffect(() => {
    if (!shouldPollHistory) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      listCsvImports(controller.signal)
        .then((updatedSessions) => {
          setSessions((current) => mergeSessionHistory(updatedSessions, current))
          setHistoryError(null)
        })
        .catch(() => undefined)
    }, 1500)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [shouldPollHistory])

  const handleSessionChange = (nextSession: CsvImportSession) => {
    setSessions((current) => mergeSessionHistory([nextSession], current))
    setActiveSession((current) => {
      if (!current || current.id !== nextSession.id) return current
      return mergeSessionHistory([nextSession], [current])[0] ?? nextSession
    })
  }

  const handleUpload = async () => {
    if (!file || pending) return
    setPending(true)
    setUploadError(null)
    try {
      const uploadedSession = await uploadCsvImport(file, aiEnabled)
      setSessions((current) => mergeSessionHistory([uploadedSession], current))
      setActiveSession(uploadedSession)
      setFile(null)
    } catch (caught: unknown) {
      setUploadError(caught instanceof Error ? caught.message : 'Unable to upload this CSV')
    } finally {
      setPending(false)
    }
  }

  const handleConfirmDelete = async () => {
    if (!sessionPendingDelete || deletingSessionId) return
    const sessionId = sessionPendingDelete.id
    setDeletingSessionId(sessionId)
    setDeleteError(null)
    try {
      await deleteCsvImport(sessionId)
      setSessions((current) => current.filter((session) => session.id !== sessionId))
      setActiveSession((current) => (current?.id === sessionId ? null : current))
      setSessionPendingDelete(null)
    } catch (caught: unknown) {
      setDeleteError(
        caught instanceof Error ? caught.message : 'Unable to delete this import from history'
      )
    } finally {
      setDeletingSessionId(null)
    }
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white">
      <AccountsWorkspaceHeader
        breadcrumbs={
          activeSession
            ? [
                {
                  label: 'CSV imports',
                  onClick: () => {
                    setWorkspaceSetupOpen(false)
                    setActiveSession(null)
                  },
                },
                {
                  label: activeSession.filename,
                  onClick: workspaceSetupOpen ? () => setWorkspaceSetupOpen(false) : undefined,
                },
                ...(workspaceSetupOpen ? [{ label: 'File setup' }] : []),
              ]
            : [{ label: 'CSV imports' }]
        }
        actions={activeSession ? <CsvImportSessionStats session={activeSession} /> : undefined}
      />
      {activeSession ? (
        <main className="flex min-h-0 flex-1 overflow-hidden">
          <CsvImportReviewWorkspace
            session={activeSession}
            setupOpen={workspaceSetupOpen}
            onSetupOpenChange={setWorkspaceSetupOpen}
            onSessionChange={handleSessionChange}
          />
        </main>
      ) : (
        <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12">
          <div className="mx-auto w-full max-w-4xl">
            <header className="mb-8">
              <h1 className="text-2xl font-medium tracking-[-0.03em] text-zinc-900">CSV imports</h1>
            </header>

            <section
              aria-labelledby="csv-upload-heading"
              className="divide-y divide-zinc-100 border-y border-zinc-100"
            >
              <div className="py-6">
                <h2
                  id="csv-upload-heading"
                  className="mb-4 text-sm font-medium tracking-[-0.02em] text-zinc-950"
                >
                  Statement file
                </h2>
                <CsvFileDropzone
                  file={file}
                  disabled={pending}
                  onFileChange={(nextFile) => {
                    setFile(nextFile)
                    setUploadError(null)
                  }}
                />
              </div>

              <div className="grid min-h-20 gap-4 py-5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8">
                <div>
                  <h2 className="text-sm font-medium tracking-[-0.02em] text-zinc-950">
                    Use AI for uncertain rows
                  </h2>
                  <p className="mt-1 max-w-2xl text-xs leading-5 text-zinc-500">
                    Off keeps this import deterministic. When enabled, relevant CSV data may be sent
                    to your configured model provider for unresolved mapping or transaction meaning.
                  </p>
                </div>
                <Switch
                  checked={aiEnabled}
                  onCheckedChange={setAiEnabled}
                  disabled={pending}
                  aria-label="Use AI for uncertain rows"
                  className="focus-visible:ring-1 focus-visible:ring-zinc-300 focus-visible:ring-offset-1"
                />
              </div>

              <div className="flex items-center justify-end py-4">
                <Button type="button" size="sm" disabled={!file || pending} onClick={handleUpload}>
                  {pending ? 'Uploading…' : 'Upload and analyze'}
                </Button>
              </div>
            </section>

            {uploadError ? (
              <p role="alert" className="mt-3 text-xs text-red-600">
                {uploadError}
              </p>
            ) : null}

            {deleteError ? (
              <p role="alert" className="mt-3 text-xs text-red-600">
                {deleteError}
              </p>
            ) : null}

            <CsvImportHistory
              sessions={sessions}
              loading={historyLoading}
              error={historyError}
              actionPending={pending || deletingSessionId !== null}
              deletingSessionId={deletingSessionId}
              onOpenSession={(session) => {
                setWorkspaceSetupOpen(false)
                setActiveSession(session)
              }}
              onDeleteSession={(session) => {
                setDeleteError(null)
                setSessionPendingDelete(session)
              }}
              onRetry={() => void loadHistory()}
            />
          </div>
        </main>
      )}

      <AlertDialog
        open={sessionPendingDelete !== null}
        onOpenChange={(open) => {
          if (!open && !deletingSessionId) {
            setSessionPendingDelete(null)
          }
        }}
      >
        <AlertDialogContent className="max-w-md border-0 shadow-xl sm:max-w-md">
          <div className="flex flex-col gap-3">
            <h2 className="text-xl font-semibold tracking-tight">Delete import from history?</h2>
            <AlertDialogDescription>
              <span className="font-medium text-foreground">
                {sessionPendingDelete?.filename ?? 'This import'}
              </span>{' '}
              will be removed from Import history, including its review session and staging rows.
              Transactions already posted to your ledger stay.
            </AlertDialogDescription>
            <p className="text-xs text-muted-foreground">This action cannot be undone.</p>
          </div>
          <div className="flex justify-end gap-2">
            <AlertDialogCancel asChild>
              <Button variant="ghost" size="sm" disabled={deletingSessionId !== null}>
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                variant="destructive"
                size="sm"
                disabled={deletingSessionId !== null}
                onClick={(event) => {
                  event.preventDefault()
                  void handleConfirmDelete()
                }}
              >
                {deletingSessionId ? 'Deleting…' : 'Delete'}
              </Button>
            </AlertDialogAction>
          </div>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
