import { Button } from '@/components/ui/Button'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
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
import {
  AutomationCreateMenu,
  automationCreateAiPrefill,
} from '@/features/automations/AutomationCreateMenu'
import { AutomationFormDialog } from '@/features/automations/AutomationFormDialog'
import { AutomationRoster } from '@/features/automations/AutomationRoster'
import {
  useAutomations,
  useCreateAutomation,
  useDeleteAutomation,
  usePauseAutomation,
  useResumeAutomation,
  useRunAutomationNow,
  useUpdateAutomation,
} from '@/features/automations/hooks'
import type { Automation, AutomationUpsertInput } from '@/features/automations/types'
import {
  Alert02Icon,
  Calendar03Icon,
  MessageNotification02Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

function ErrorBanner({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (!error) return null
  const message = error instanceof Error ? error.message : 'Could not load automations.'

  return (
    <div className="mb-5 flex">
      <VestryStatusPill
        tone="warning"
        role="alert"
        className="h-7 w-full justify-start pr-1.5 text-amber-950"
        icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
      >
        <span>{message}</span>
        <button
          type="button"
          onClick={onRetry}
          className="ml-auto rounded-full px-2 py-0.5 font-medium text-amber-900 transition-colors hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-300"
        >
          Try again
        </button>
      </VestryStatusPill>
    </div>
  )
}

const SUGGESTIONS = [
  {
    name: 'Daily brief',
    schedule: 'Weekdays at 8:00 AM',
    description: 'Start each weekday with a summary of your accounts, calendar, and priorities',
    icon: MessageNotification02Icon,
    color: 'text-blue-600',
  },
  {
    name: 'Weekly review',
    schedule: 'Fridays at 4:00 PM',
    description: 'Turn your recent financial activity into a concise status update every Friday',
    icon: WorkflowCircle06Icon,
    color: 'text-violet-600',
  },
  {
    name: 'Follow-up monitor',
    schedule: 'Weekdays at 9:00 AM',
    description: 'Review recent activity and flag anything that needs your attention',
    icon: Calendar03Icon,
    color: 'text-emerald-600',
  },
] as const

export function AutomationsPage() {
  const navigate = useNavigate()
  const automations = useAutomations()
  const createAutomation = useCreateAutomation()
  const updateAutomation = useUpdateAutomation()
  const runNow = useRunAutomationNow()
  const pause = usePauseAutomation()
  const resume = useResumeAutomation()
  const remove = useDeleteAutomation()

  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Automation | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Automation | null>(null)
  const [busyAction, setBusyAction] = useState<string | null>(null)

  const items = automations.data ?? []

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  const openCreateWithAI = (prefill?: string) => {
    navigate(`/chat?new=1&prefill=${encodeURIComponent(automationCreateAiPrefill(prefill))}`)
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
      toast.success('Automation deleted')
      setDeleteTarget(null)
    } catch (error) {
      toast.error('Could not delete automation', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    } finally {
      setBusyAction(null)
    }
  }

  return (
    <div className="relative min-h-0 flex-1 overflow-y-auto bg-white text-zinc-950 antialiased">
      <main className="mx-auto w-full max-w-[800px] px-6 pb-20 pt-10 md:px-8 md:pt-12">
        <header>
          <h1 className="text-[28px] font-medium leading-tight tracking-[-0.035em] text-zinc-950">
            Scheduled tasks
          </h1>
          <p className="mt-2 text-[14px] text-zinc-500">
            Ask Vestry to schedule tasks, set reminders, or monitor for updates
          </p>
        </header>

        <div className="mt-6">
          <ErrorBanner
            error={automations.error}
            onRetry={() => {
              void automations.refetch()
            }}
          />
          <AutomationRoster
            automations={items}
            loading={automations.isLoading}
            onSelect={(automation) => navigate(`/automations/${encodeURIComponent(automation.id)}`)}
            onEdit={(automation) => {
              setEditing(automation)
              setFormOpen(true)
            }}
            onRunNow={(automation) => void performAction(automation, 'run', runNow.mutateAsync)}
            onPause={(automation) => void performAction(automation, 'pause', pause.mutateAsync)}
            onResume={(automation) => void performAction(automation, 'resume', resume.mutateAsync)}
            onDelete={setDeleteTarget}
            onCreateAutomation={openCreate}
            busyAction={busyAction}
            headerAction={
              <AutomationCreateMenu
                onCreateWithAI={() => openCreateWithAI()}
                onManualSetup={openCreate}
              />
            }
          />
        </div>

        <section className="mt-5 border-t border-zinc-200 pt-4" aria-labelledby="suggestions-title">
          <h2 id="suggestions-title" className="px-2 text-[15px] font-normal text-zinc-500">
            Suggestions
          </h2>
          <div className="mt-3 space-y-1">
            {SUGGESTIONS.map((suggestion) => (
              <button
                key={suggestion.name}
                type="button"
                onClick={() =>
                  openCreateWithAI(
                    `Create a ${suggestion.name.toLowerCase()} automation. ${suggestion.description}. Schedule it for ${suggestion.schedule}.`
                  )
                }
                className="group flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400"
              >
                <HugeiconsIcon
                  icon={suggestion.icon}
                  size={16}
                  strokeWidth={1.8}
                  className={`mt-0.5 shrink-0 ${suggestion.color}`}
                />
                <span className="min-w-0">
                  <span className="flex flex-wrap items-baseline gap-x-2">
                    <span className="text-[13px] font-medium text-zinc-900">{suggestion.name}</span>
                    <span className="text-[12px] text-zinc-400">{suggestion.schedule}</span>
                  </span>
                  <span className="mt-0.5 block text-[12px] leading-4 text-zinc-400">
                    {suggestion.description}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </section>
      </main>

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
            <AlertDialogDescription>
              The schedule and grants will be removed. Its Chat conversation will remain in history.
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
