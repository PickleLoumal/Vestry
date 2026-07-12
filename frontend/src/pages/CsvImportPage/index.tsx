import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import {
  CsvImportCard,
  CsvImportWorkspace,
  getCsvImport,
  retryCsvImport,
  uploadCsvImport,
} from '@/features/csv-import'
import type { CsvImportSession } from '@/features/csv-import'
import { Upload02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'

const POLLING_STATUSES = new Set(['queued', 'parsing', 'analyzing', 'committing'])

export function CsvImportPage() {
  const [file, setFile] = useState<File | null>(null)
  const [session, setSession] = useState<CsvImportSession | null>(null)
  const [workspaceOpen, setWorkspaceOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!session || !POLLING_STATUSES.has(session.status)) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      getCsvImport(session.id, controller.signal)
        .then(setSession)
        .catch(() => undefined)
    }, 1500)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [session])

  const handleUpload = async () => {
    if (!file || pending) return
    setPending(true)
    setError(null)
    try {
      setSession(await uploadCsvImport(file))
      setFile(null)
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Unable to upload this CSV')
    } finally {
      setPending(false)
    }
  }

  const handleRetry = async () => {
    if (!session || pending) return
    setPending(true)
    setError(null)
    try {
      setSession(await retryCsvImport(session.id))
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Unable to retry this import')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'CSV imports' }]} />
      <main className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6">
          <section className="rounded-[20px] border border-stone-200 bg-[#fbfaf8] p-5 sm:p-6">
            <div className="flex items-start gap-3">
              <span className="flex size-10 items-center justify-center rounded-[12px] bg-white text-stone-700">
                <HugeiconsIcon icon={Upload02Icon} size={18} strokeWidth={1.7} aria-hidden />
              </span>
              <div>
                <h1 className="text-[16px] font-semibold tracking-[-0.015em] text-zinc-950">
                  Import transactions from CSV
                </h1>
                <p className="mt-1 text-[11px] leading-5 text-stone-500">
                  Upload a bank export, inspect its ledger mapping, then approve the rows to post.
                  When AI mapping is enabled, its filename, headers, statistics and all transaction
                  rows are sent in chunks to your configured model provider.
                </p>
              </div>
            </div>
            <div className="mt-5 flex flex-wrap items-center gap-2">
              <input
                aria-label="CSV file"
                type="file"
                accept=".csv,text/csv"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                className="min-w-0 flex-1 rounded-[10px] border border-stone-200 bg-white px-3 py-2 text-[11px] text-zinc-700 file:mr-3 file:border-0 file:bg-transparent file:text-[11px] file:font-medium"
              />
              <Button type="button" size="sm" disabled={!file || pending} onClick={handleUpload}>
                {pending ? 'Uploading…' : 'Upload and analyze'}
              </Button>
            </div>
            {error ? (
              <p className="mt-3 rounded-[10px] border border-red-100 bg-red-50 px-3 py-2 text-[11px] text-red-700">
                {error}
              </p>
            ) : null}
          </section>

          {session ? (
            <CsvImportCard
              className="mt-5"
              session={session}
              onOpenWorkspace={() => setWorkspaceOpen(true)}
              onRetry={session.status === 'failed' ? handleRetry : undefined}
              actionPending={pending}
            />
          ) : null}
        </div>
      </main>
      {session ? (
        <CsvImportWorkspace
          open={workspaceOpen}
          session={session}
          onOpenChange={setWorkspaceOpen}
          onSessionChange={setSession}
        />
      ) : null}
    </div>
  )
}
