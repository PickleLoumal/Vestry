import { VestryIcon } from '@/components/icons/VestryIcon'
import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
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
import { AutomationRoster } from '@/features/automations/AutomationRoster'
import {
  useAutomations,
  useDeleteAutomation,
  usePauseAutomation,
  useResumeAutomation,
  useRunAutomationNow,
  useUnreadAutomationRunCount,
} from '@/features/automations/hooks'
import type { Automation } from '@/features/automations/types'
import {
  Alert02Icon,
  Calendar03Icon,
  MessageNotification02Icon,
  WorkflowCircle06Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

function ErrorBanner({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (!error) return null
  const message = error instanceof Error ? error.message : 'Could not load automations.'

  return (
    <div className="mb-5 flex">
      <VestryStatusPill
        tone="warning"
        role="alert"
        className="h-7 w-full justify-start pr-1.5 text-amber-ink"
        icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
      >
        <span>{message}</span>
        <button
          type="button"
          onClick={onRetry}
          className="ml-auto rounded-full px-2 py-0.5 font-medium text-amber-ink transition-colors hover:bg-amber-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-edge"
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
    vestryIcon: 'sunrise',
    color: 'text-blue-ink',
  },
  {
    name: 'Weekly review',
    schedule: 'Fridays at 4:00 PM',
    description: 'Turn your recent financial activity into a concise status update every Friday',
    icon: WorkflowCircle06Icon,
    vestryIcon: 'ui_calendar_repeat',
    color: 'text-violet-ink',
  },
  {
    name: 'Follow-up monitor',
    schedule: 'Weekdays at 9:00 AM',
    description: 'Review recent activity and flag anything that needs your attention',
    icon: Calendar03Icon,
    vestryIcon: 'ui_calendar_confirm',
    color: 'text-emerald-ink',
  },
] as const

export function AutomationsPage() {
  const navigate = useNavigate()
  const automations = useAutomations()
  const unreadCounts = useUnreadAutomationRunCount()
  const runNow = useRunAutomationNow()
  const pause = usePauseAutomation()
  const resume = useResumeAutomation()
  const remove = useDeleteAutomation()

  const [deleteTarget, setDeleteTarget] = useState<Automation | null>(null)
  const [busyAction, setBusyAction] = useState<string | null>(null)

  const [pendingDeleteIds, setPendingDeleteIds] = useState<Set<string>>(() => new Set())
  const items = (automations.data ?? []).filter((item) => !pendingDeleteIds.has(item.id))

  const openCreate = () => navigate('/automations/new')

  const openCreateWithAI = (prefill?: string) => {
    navigate(`/chat?new=1&prefill=${encodeURIComponent(automationCreateAiPrefill(prefill))}`)
  }

  const performAction = async (
    automation: Automation,
    action: 'run' | 'pause' | 'resume',
    callback: (id: string) => Promise<unknown>
  ) => {
    setBusyAction(`${automation.id}:${action}`)
    try {
      await callback(automation.id)
      const message =
        action === 'run'
          ? 'Run queued'
          : action === 'pause'
            ? 'Automation paused'
            : 'Automation resumed'
      const icon =
        action === 'run'
          ? toastIcons.queue
          : action === 'pause'
            ? toastIcons.pause
            : toastIcons.resume
      if (action === 'run' && !navigator.onLine) {
        toast.info(message, {
          icon,
          description: 'It will run when Vestry is open and online.',
        })
      } else {
        toast.success(message, { icon })
      }
    } catch (error) {
      toast.error(`Could not ${action === 'run' ? 'queue this run' : `${action} automation`}`, {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    } finally {
      setBusyAction(null)
    }
  }

  const confirmDelete = () => {
    if (!deleteTarget) return
    const automation = deleteTarget
    setDeleteTarget(null)
    setPendingDeleteIds((current) => new Set(current).add(automation.id))
    const clearPending = () => {
      setPendingDeleteIds((current) => {
        const next = new Set(current)
        next.delete(automation.id)
        return next
      })
    }
    let settled = false
    const commitDelete = () => {
      if (settled) return
      settled = true
      void remove
        .mutateAsync(automation.id)
        .catch((error) => {
          toast.error('Could not delete automation', {
            description: error instanceof Error ? error.message : 'Try again in a moment.',
          })
        })
        .finally(clearPending)
    }
    const toastId = toast.success('Automation deleted', {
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
            clearPending()
            toast.dismiss(toastId)
          }}
        >
          Undo
        </Button>
      ),
    })
  }

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground antialiased">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Automations', icon: WorkflowCircle06Icon }]}
        actions={
          <AutomationCreateMenu
            onCreateWithAI={() => openCreateWithAI()}
            onManualSetup={openCreate}
          />
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col overflow-x-hidden p-4 select-none"
          aria-label="Automations"
        >
          <h1 className="sr-only">Automations</h1>

          <div className="mx-auto w-full max-w-[800px]">
            <ErrorBanner
              error={automations.error}
              onRetry={() => {
                void automations.refetch()
              }}
            />
            <AutomationRoster
              automations={items}
              unreadCounts={unreadCounts.data?.by_automation}
              loading={automations.isLoading}
              onSelect={(automation) =>
                navigate(`/automations/${encodeURIComponent(automation.id)}`)
              }
              onEdit={(automation) =>
                navigate(`/automations/${encodeURIComponent(automation.id)}/edit`)
              }
              onRunNow={(automation) => void performAction(automation, 'run', runNow.mutateAsync)}
              onPause={(automation) => void performAction(automation, 'pause', pause.mutateAsync)}
              onResume={(automation) =>
                void performAction(automation, 'resume', resume.mutateAsync)
              }
              onDelete={setDeleteTarget}
              onCreateAutomation={openCreate}
              busyAction={busyAction}
            />

            <section
              className="mt-5 border-t border-border pt-4"
              aria-labelledby="suggestions-title"
            >
              <h2 id="suggestions-title" className="px-2 text-[15px] font-normal text-muted-foreground">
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
                    className="group flex w-full items-start gap-3 rounded-xl px-3 py-3 text-left transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-subtle"
                  >
                    <VestryIcon
                      name={suggestion.vestryIcon}
                      classicIcon={suggestion.icon}
                      size={16}
                      strokeWidth={1.8}
                      className={`mt-0.5 shrink-0 scale-125 ${suggestion.color}`}
                    />
                    <span className="min-w-0">
                      <span className="flex flex-wrap items-baseline gap-x-2">
                        <span className="text-[13px] font-medium text-foreground">
                          {suggestion.name}
                        </span>
                        <span className="text-[12px] text-subtle">{suggestion.schedule}</span>
                      </span>
                      <span className="mt-0.5 block text-[12px] leading-4 text-subtle">
                        {suggestion.description}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          </div>
        </main>
      </div>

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
                Delete automation
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
