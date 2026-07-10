import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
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
import { Badge } from '@/components/ui/badge'
import { automationScheduleLabel } from '@/features/automations/AutomationCard'
import {
  useAutomation,
  useAutomationMemory,
  useAutomationRuns,
  useResetAutomationMemory,
} from '@/features/automations/hooks'
import { ArrowLeft02Icon, ArrowRight01Icon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useParams } from 'react-router-dom'
import remarkGfm from 'remark-gfm'
import { toast } from 'sonner'

function formatDate(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('en-HK')
}

export function AutomationDetailPage() {
  const { id = '' } = useParams()
  const automation = useAutomation(id)
  const memory = useAutomationMemory(id)
  const runs = useAutomationRuns(id)
  const resetMemory = useResetAutomationMemory()
  const [resetOpen, setResetOpen] = useState(false)

  if (automation.isLoading) {
    return <div className="flex-1 bg-white p-10 text-sm text-zinc-500">Loading Automation…</div>
  }
  if (!automation.data) {
    return (
      <div className="flex-1 bg-white p-10">
        <p className="text-sm text-red-600">Automation could not be loaded.</p>
        <Button asChild variant="outline" className="mt-4">
          <Link to="/automations">Back to Automations</Link>
        </Button>
      </div>
    )
  }

  const item = automation.data
  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-white text-zinc-950">
      <div className="mx-auto w-full max-w-[1180px] px-6 py-8 md:px-10">
        <Button asChild variant="ghost" size="sm" className="-ml-2 text-zinc-500">
          <Link to="/automations">
            <HugeiconsIcon icon={ArrowLeft02Icon} size={14} strokeWidth={1.7} />
            Automations
          </Link>
        </Button>

        <header className="mt-5 flex flex-col gap-4 border-b border-zinc-200 pb-7 md:flex-row md:items-end md:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-[28px] font-semibold tracking-[-0.035em]">{item.name}</h1>
              <Badge variant="outline">{item.status}</Badge>
            </div>
            <p className="mt-3 max-w-3xl text-[13px] leading-5 text-zinc-500">{item.instruction}</p>
          </div>
          <div className="text-[11px] text-zinc-500">
            <p>{automationScheduleLabel(item)}</p>
            <p className="mt-1">Next run · {formatDate(item.next_run_at)}</p>
          </div>
        </header>

        <div className="mt-7 grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          <Card className="border-zinc-200 shadow-none">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 border-b border-zinc-100">
              <div>
                <CardTitle className="text-[15px]">Automation memory</CardTitle>
                <p className="mt-1 text-[11px] text-zinc-500">
                  Local memory.md read before every attempt.
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setResetOpen(true)}
                disabled={resetMemory.isPending}
              >
                <HugeiconsIcon icon={RefreshIcon} size={13} strokeWidth={1.7} />
                Reset memory
              </Button>
            </CardHeader>
            <CardContent className="p-0">
              {memory.isLoading ? (
                <p className="p-6 text-sm text-zinc-500">Loading memory…</p>
              ) : (
                <div className="prose prose-sm prose-zinc max-w-none px-6 py-5 text-[13px] leading-6">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {memory.data?.content || `# ${item.name} automation memory`}
                  </ReactMarkdown>
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="border-zinc-200 shadow-none">
            <CardHeader className="border-b border-zinc-100">
              <CardTitle className="text-[15px]">Run history</CardTitle>
              <p className="text-[11px] text-zinc-500">Each attempt opens its own standard Chat.</p>
            </CardHeader>
            <CardContent className="p-3">
              {runs.isLoading ? (
                <p className="p-3 text-sm text-zinc-500">Loading runs…</p>
              ) : runs.data?.length ? (
                <div className="space-y-3">
                  {runs.data.map((run) => (
                    <section key={run.id} className="rounded-[12px] border border-zinc-100 p-3">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-[12px] font-semibold text-zinc-900">
                          {run.status}
                        </span>
                        <span className="text-[10px] text-zinc-400">
                          {formatDate(run.updated_at)}
                        </span>
                      </div>
                      {run.error ? (
                        <p className="mt-2 text-[11px] text-red-600">{run.error}</p>
                      ) : null}
                      <div className="mt-2 space-y-1.5">
                        {run.attempts.map((attempt) => (
                          <Link
                            key={attempt.id}
                            to={`/chat?session=${encodeURIComponent(attempt.session_id)}`}
                            className="flex items-center justify-between rounded-[8px] bg-zinc-50 px-2.5 py-2 text-[11px] text-zinc-600 hover:bg-zinc-100 hover:text-zinc-950"
                          >
                            <span>
                              Attempt {attempt.attempt_no} · {attempt.status} · memory{' '}
                              {attempt.memory_status}
                            </span>
                            <HugeiconsIcon icon={ArrowRight01Icon} size={12} strokeWidth={1.7} />
                          </Link>
                        ))}
                      </div>
                    </section>
                  ))}
                </div>
              ) : (
                <p className="p-3 text-sm text-zinc-500">No runs yet.</p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <AlertDialog open={resetOpen} onOpenChange={setResetOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reset Automation memory?</AlertDialogTitle>
            <AlertDialogDescription>
              The current memory.md will be archived locally, then reset to its title. Run and Chat
              history will remain.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction asChild>
              <Button
                type="button"
                onClick={async () => {
                  try {
                    await resetMemory.mutateAsync(id)
                    toast.success('Automation memory reset')
                    setResetOpen(false)
                  } catch (error) {
                    toast.error('Could not reset Automation memory', {
                      description: error instanceof Error ? error.message : 'Try again.',
                    })
                  }
                }}
              >
                Reset memory
              </Button>
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
