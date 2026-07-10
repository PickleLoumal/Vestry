import { Button } from '@/components/ui/Button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { AutomationCard } from '@/features/automations/AutomationCard'
import { AutomationFormDialog } from '@/features/automations/AutomationFormDialog'
import { AutomationReviewQueue } from '@/features/automations/AutomationReviewQueue'
import {
  useAutomations,
  useCreateAutomation,
  useDeleteAutomation,
  useMarkAutomationRunReviewed,
  usePauseAutomation,
  useResumeAutomation,
  useRunAutomationNow,
  useUnreadAutomationRuns,
  useUpdateAutomation,
} from '@/features/automations/hooks'
import type { Automation, AutomationRun, AutomationUpsertInput } from '@/features/automations/types'
import {
  Calendar03Icon,
  CheckmarkCircle02Icon,
  PlusSignIcon,
  RefreshIcon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

function shortNextRun(automations: Automation[]) {
  const next = automations
    .filter((automation) => automation.status === 'active' && automation.next_run_at)
    .map((automation) => ({ automation, date: new Date(automation.next_run_at ?? '') }))
    .filter(({ date }) => !Number.isNaN(date.getTime()))
    .sort((a, b) => a.date.getTime() - b.date.getTime())[0]
  if (!next) return { value: '—', detail: 'Nothing queued' }
  return {
    value: new Intl.DateTimeFormat('en-HK', { hour: '2-digit', minute: '2-digit' }).format(
      next.date
    ),
    detail: next.automation.name,
  }
}

function ErrorBanner({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (!error) return null
  return (
    <div
      className="mb-5 flex items-center justify-between gap-4 rounded-[12px] border border-red-200 bg-red-50 px-4 py-3 text-[12px] text-red-700"
      role="alert"
    >
      <span>{error instanceof Error ? error.message : 'Could not load automations.'}</span>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={onRetry}
        className="text-red-700 hover:bg-red-100"
      >
        Try again
      </Button>
    </div>
  )
}

export function AutomationsPage() {
  const navigate = useNavigate()
  const automations = useAutomations()
  const unreadRuns = useUnreadAutomationRuns()
  const createAutomation = useCreateAutomation()
  const updateAutomation = useUpdateAutomation()
  const runNow = useRunAutomationNow()
  const pause = usePauseAutomation()
  const resume = useResumeAutomation()
  const remove = useDeleteAutomation()
  const markReviewed = useMarkAutomationRunReviewed()

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Automation | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Automation | null>(null)
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [openingRunId, setOpeningRunId] = useState<string | null>(null)

  const items = automations.data ?? []
  const reviews = unreadRuns.data ?? []
  const activeCount = items.filter((automation) => automation.status === 'active').length
  const pausedCount = items.filter((automation) => automation.status === 'paused').length
  const nextRun = useMemo(() => shortNextRun(items), [items])

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const openCreateWithAI = () => {
    const prefill =
      'Help me create an Automation. Ask for any missing schedule or capability details.'
    navigate(`/chat?new=1&prefill=${encodeURIComponent(prefill)}`)
  }

  const openEdit = (automation: Automation) => {
    setEditing(automation)
    setFormOpen(true)
  }

  const submitAutomation = async (input: AutomationUpsertInput) => {
    try {
      if (editing) {
        await updateAutomation.mutateAsync({ id: editing.id, input })
        toast.success('Automation updated')
      } else {
        await createAutomation.mutateAsync(input)
        toast.success('Automation created')
      }
      setFormOpen(false)
      setEditing(null)
    } catch (error) {
      toast.error(editing ? 'Could not update automation' : 'Could not create automation', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    }
  }

  const performAction = async (
    automation: Automation,
    action: 'run' | 'pause' | 'resume',
    callback: (id: string) => Promise<unknown>
  ) => {
    setBusyAction(`${automation.id}:${action}`)
    try {
      await callback(automation.id)
      toast.success(
        action === 'run'
          ? 'Run queued'
          : action === 'pause'
            ? 'Automation paused'
            : 'Automation resumed'
      )
    } catch (error) {
      toast.error(`Could not ${action === 'run' ? 'queue this run' : `${action} automation`}`, {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    } finally {
      setBusyAction(null)
    }
  }

  const confirmDelete = async () => {
    if (!deleteTarget) return
    setBusyAction(`${deleteTarget.id}:delete`)
    try {
      await remove.mutateAsync(deleteTarget.id)
      toast.success('Automation deleted', {
        description: 'Its standard chat history is still available.',
      })
      setDeleteTarget(null)
    } catch (error) {
      toast.error('Could not delete automation', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    } finally {
      setBusyAction(null)
    }
  }

  const openRun = async (run: AutomationRun) => {
    const latestAttempt = run.attempts.at(-1)
    if (!latestAttempt?.session_id) {
      toast.error('This run does not have an attempt Chat yet')
      return
    }
    setOpeningRunId(run.id)
    try {
      if (run.status !== 'needs_approval') {
        await markReviewed.mutateAsync(run.id)
      }
    } catch (error) {
      toast.error('Could not mark this result reviewed', {
        description: error instanceof Error ? error.message : 'The chat will still open.',
      })
    } finally {
      setOpeningRunId(null)
      navigate(`/chat?session=${encodeURIComponent(latestAttempt.session_id)}`)
    }
  }

  const refreshing = automations.isFetching || unreadRuns.isFetching

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white text-zinc-950 antialiased">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-[1480px] flex-col px-6 py-8 md:px-10 lg:px-12">
          <header className="border-b border-zinc-200 pb-7">
            <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
              <div className="min-w-0">
                <div className="mb-3 flex items-center gap-2 text-[11px] font-medium text-stone-500">
                  <HugeiconsIcon icon={WorkflowCircle06Icon} size={14} strokeWidth={1.7} />
                  Agent operations
                </div>
                <h1 className="text-[30px] font-semibold leading-none tracking-[-0.035em] text-zinc-950">
                  Automations
                </h1>
                <p className="mt-3 max-w-2xl text-[13px] leading-5 text-zinc-500">
                  Scheduled work that runs through Vestry's standard Chat, keeps its context, and
                  returns here for review.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    void automations.refetch()
                    void unreadRuns.refetch()
                  }}
                  disabled={refreshing}
                  className="rounded-[9px] border-zinc-200 bg-white"
                  aria-label="Refresh automations"
                >
                  <HugeiconsIcon
                    icon={RefreshIcon}
                    size={13}
                    strokeWidth={1.7}
                    className={refreshing ? 'animate-spin' : ''}
                  />
                  Refresh
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={openCreate}
                  className="rounded-[9px] border-zinc-200 bg-white px-3"
                  data-testid="automation-manual-create-open"
                >
                  Manual setup
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={openCreateWithAI}
                  className="rounded-[9px] bg-zinc-950 px-3 text-white hover:bg-zinc-800"
                  data-testid="automation-create-open"
                >
                  <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} />
                  Create with AI
                </Button>
              </div>
            </div>

            <div className="mt-7 grid gap-px overflow-hidden rounded-[14px] border border-zinc-200 bg-zinc-200 sm:grid-cols-3">
              <div className="bg-white px-4 py-3.5">
                <p className="text-[10px] font-medium text-zinc-400">Active</p>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-[22px] font-semibold tracking-[-0.03em] tabular-nums text-zinc-950">
                    {activeCount}
                  </span>
                  <span className="text-[11px] text-zinc-400">{pausedCount} paused</span>
                </div>
              </div>
              <div className="bg-white px-4 py-3.5">
                <p className="text-[10px] font-medium text-zinc-400">Waiting for review</p>
                <div className="mt-1 flex items-baseline gap-2">
                  <span className="text-[22px] font-semibold tracking-[-0.03em] tabular-nums text-zinc-950">
                    {reviews.length}
                  </span>
                  <span className="text-[11px] text-zinc-400">Chat results</span>
                </div>
              </div>
              <div className="bg-white px-4 py-3.5">
                <p className="text-[10px] font-medium text-zinc-400">Next run</p>
                <div className="mt-1 flex min-w-0 items-baseline gap-2">
                  <span className="text-[22px] font-semibold tracking-[-0.03em] tabular-nums text-zinc-950">
                    {nextRun.value}
                  </span>
                  <span className="truncate text-[11px] text-zinc-400">{nextRun.detail}</span>
                </div>
              </div>
            </div>
          </header>

          <div className="mt-7 grid min-w-0 gap-7 xl:grid-cols-[minmax(0,1fr)_340px]">
            <main className="min-w-0" aria-label="Automation list">
              <ErrorBanner
                error={automations.error}
                onRetry={() => {
                  void automations.refetch()
                }}
              />
              {automations.isLoading ? (
                <div className="space-y-3">
                  {[0, 1, 2].map((item) => (
                    <div
                      key={item}
                      className="h-48 animate-pulse rounded-[16px] border border-zinc-100 bg-zinc-50"
                    />
                  ))}
                </div>
              ) : items.length === 0 ? (
                <div className="flex min-h-[420px] flex-col items-center justify-center rounded-[18px] border border-dashed border-zinc-300 bg-zinc-50/40 px-8 text-center">
                  <span className="flex size-12 items-center justify-center rounded-full bg-stone-100 text-stone-600">
                    <HugeiconsIcon icon={Calendar03Icon} size={21} strokeWidth={1.5} />
                  </span>
                  <h2 className="mt-4 text-[15px] font-semibold tracking-[-0.02em] text-zinc-900">
                    Put recurring work on Vestry's desk
                  </h2>
                  <p className="mt-2 max-w-md text-[12px] leading-5 text-zinc-500">
                    Start with a brief, choose when it should run, then confirm the exact tools it
                    may use.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    onClick={openCreateWithAI}
                    className="mt-5 rounded-[9px] bg-zinc-950 text-white hover:bg-zinc-800"
                  >
                    <HugeiconsIcon icon={PlusSignIcon} size={13} strokeWidth={1.8} />
                    Create with AI
                  </Button>
                </div>
              ) : (
                <div className="space-y-3">
                  {items.map((automation) => (
                    <AutomationCard
                      key={automation.id}
                      automation={automation}
                      busyAction={busyAction}
                      onEdit={openEdit}
                      onRunNow={(item) => void performAction(item, 'run', runNow.mutateAsync)}
                      onPause={(item) => void performAction(item, 'pause', pause.mutateAsync)}
                      onResume={(item) => void performAction(item, 'resume', resume.mutateAsync)}
                      onDelete={setDeleteTarget}
                    />
                  ))}
                </div>
              )}
            </main>

            <div className="xl:sticky xl:top-0 xl:self-start">
              {unreadRuns.error ? (
                <div
                  className="mb-3 rounded-[12px] border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700"
                  role="alert"
                >
                  Could not load the review queue.
                </div>
              ) : null}
              <AutomationReviewQueue
                runs={reviews}
                automations={items}
                loading={unreadRuns.isLoading}
                openingRunId={openingRunId}
                onOpenRun={(run) => void openRun(run)}
              />
            </div>
          </div>

          <footer className="mt-8 flex items-center gap-2 border-t border-zinc-100 pt-5 text-[10px] text-zinc-400">
            <HugeiconsIcon icon={CheckmarkCircle02Icon} size={12} strokeWidth={1.7} />
            Every Automation attempt opens a standard Chat and carries forward its local memory.md.
          </footer>
        </div>
      </div>

      <AutomationFormDialog
        open={formOpen}
        automation={editing}
        saving={createAutomation.isPending || updateAutomation.isPending}
        onOpenChange={(open) => {
          setFormOpen(open)
          if (!open) setEditing(null)
        }}
        onSubmit={submitAutomation}
      />

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle className="text-[18px] tracking-[-0.02em]">
              Delete {deleteTarget?.name}?
            </AlertDialogTitle>
            <AlertDialogDescription className="leading-5">
              The schedule and grants will be removed. Its standard Chat conversation will remain in
              history.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                type="button"
                variant="destructive"
                onClick={() => void confirmDelete()}
                disabled={remove.isPending}
              >
                {remove.isPending ? 'Deleting…' : 'Delete automation'}
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
