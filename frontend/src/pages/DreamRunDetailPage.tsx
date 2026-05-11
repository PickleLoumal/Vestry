import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { DreamOpsList } from '@/components/memory/DreamOpsList'
import { Button } from '@/components/ui/Button'
import { useDreamRunEvidence } from '@/hooks/useCuratedMemory'
import { format, formatDistanceToNow, parseISO } from 'date-fns'
import { ArrowLeft, CircleDollarSign, MessageSquareText } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

function parseDate(value?: string | null): Date | null {
  if (!value) return null
  const parsed = parseISO(value)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

function absoluteTime(value?: string | null): string {
  const parsed = parseDate(value)
  if (!parsed) return '-'
  return format(parsed, 'MMM d, h:mm a')
}

function relativeTime(value?: string | null): string {
  const parsed = parseDate(value)
  if (!parsed) return '-'
  return formatDistanceToNow(parsed, { addSuffix: true })
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-5 text-xs leading-5">
      <span className="text-zinc-500">{label}</span>
      <span className="max-w-[190px] truncate text-right text-zinc-800">{value}</span>
    </div>
  )
}

function hasInputEvidenceEvent(events?: { event: string }[]): boolean {
  return Boolean(events?.some((event) => event.event === 'input_evidence_loaded'))
}

export function DreamRunDetailPage() {
  const { runId } = useParams()
  const evidence = useDreamRunEvidence(runId ?? null, { enabled: Boolean(runId) })
  const data = evidence.data
  const run = data?.run
  const inputEvidenceRecorded = hasInputEvidenceEvent(data?.events)

  return (
    <div className="flex h-full w-full flex-col bg-[#fbfbfa]">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Memory', to: '/memory' },
          { label: 'Dream', to: '/memory/dream' },
          { label: run ? `Run ${run.status}` : 'Run' },
        ]}
        actions={
          <Button type="button" variant="outline" size="sm" asChild>
            <Link to="/memory/dream">
              <ArrowLeft className="size-3.5" />
              Dream
            </Link>
          </Button>
        }
      />

      <div className="grid min-h-0 flex-1 overflow-hidden lg:grid-cols-[minmax(0,1fr)_360px]">
        <main className="min-h-0 overflow-y-auto border-r border-zinc-200/80 px-8 py-8">
          {evidence.isLoading ? (
            <div className="mx-auto max-w-4xl space-y-4">
              <div className="h-8 w-56 animate-pulse rounded bg-zinc-100" />
              <div className="h-28 animate-pulse rounded bg-zinc-100" />
              <div className="h-28 animate-pulse rounded bg-zinc-100" />
            </div>
          ) : evidence.error ? (
            <div className="mx-auto max-w-4xl text-sm text-red-700">
              Failed to load Dream run evidence.
            </div>
          ) : (
            <div className="mx-auto max-w-4xl space-y-10">
              <section className="space-y-3">
                <h1 className="text-2xl font-semibold tracking-normal text-zinc-950">
                  Dream run audit
                </h1>
                <p className="max-w-2xl text-sm leading-6 text-zinc-500">
                  Transactions, sessions, and Dream profile changes recorded during this run.
                </p>
              </section>

              {!inputEvidenceRecorded ? (
                <section
                  className="border-y border-zinc-200 py-4 text-sm text-zinc-500"
                  data-testid="dream-input-evidence-missing"
                >
                  Input evidence was not recorded for this run.
                </section>
              ) : null}

              <section className="space-y-3" data-testid="dream-run-transactions">
                <div className="flex items-center gap-2">
                  <CircleDollarSign className="size-4 text-zinc-400" />
                  <h2 className="text-sm font-medium text-zinc-900">Related transactions</h2>
                  <span className="text-xs text-zinc-400">{data?.transactions.length ?? 0}</span>
                </div>
                {data && data.transactions.length > 0 ? (
                  <div className="divide-y divide-zinc-100 border-y border-zinc-200">
                    {data.transactions.map((transaction) => (
                      <div
                        key={transaction.id}
                        className="grid gap-2 py-3 text-sm sm:grid-cols-[1fr_auto]"
                      >
                        <div className="min-w-0">
                          <div className="truncate font-medium text-zinc-900">
                            {transaction.description || transaction.id}
                          </div>
                          <div className="mt-1 truncate text-xs text-zinc-500">
                            {transaction.category || 'Uncategorized'}
                            {transaction.account ? ` / ${transaction.account}` : ''}
                            {transaction.date ? ` / ${transaction.date}` : ''}
                          </div>
                        </div>
                        <div className="text-right font-mono text-sm text-zinc-800">
                          {transaction.amount ?? '-'} {transaction.currency ?? ''}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="border-y border-zinc-200 py-6 text-sm text-zinc-500">
                    No transaction evidence was recorded for this run.
                  </div>
                )}
              </section>

              <section className="space-y-3" data-testid="dream-run-sessions">
                <div className="flex items-center gap-2">
                  <MessageSquareText className="size-4 text-zinc-400" />
                  <h2 className="text-sm font-medium text-zinc-900">Related sessions</h2>
                  <span className="text-xs text-zinc-400">{data?.sessions.length ?? 0}</span>
                </div>
                {data && data.sessions.length > 0 ? (
                  <div className="divide-y divide-zinc-100 border-y border-zinc-200">
                    {data.sessions.map((session) => (
                      <div
                        key={`${session.session_id}:${session.interaction_id ?? ''}`}
                        className="py-3"
                      >
                        <div className="flex items-baseline justify-between gap-4">
                          <div className="min-w-0 truncate text-sm font-medium text-zinc-900">
                            {session.title || session.session_id}
                          </div>
                          <div className="shrink-0 text-xs text-zinc-400">
                            {relativeTime(session.created_at)}
                          </div>
                        </div>
                        {session.query ? (
                          <p className="mt-2 text-sm leading-6 text-zinc-700">{session.query}</p>
                        ) : null}
                        {session.response_summary ? (
                          <p className="mt-1 text-xs leading-5 text-zinc-500">
                            {session.response_summary}
                          </p>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="border-y border-zinc-200 py-6 text-sm text-zinc-500">
                    No session evidence was recorded for this run.
                  </div>
                )}
              </section>

              {run && (run.validated_ops?.length ?? 0) > 0 ? (
                <section className="space-y-3" data-testid="dream-run-ops">
                  <h2 className="text-sm font-medium text-zinc-900">Profile patches</h2>
                  <div className="border-y border-zinc-200 py-3">
                    <DreamOpsList ops={run.validated_ops ?? []} compact />
                  </div>
                </section>
              ) : null}
            </div>
          )}
        </main>

        <aside className="min-h-0 overflow-y-auto bg-white px-6 py-8">
          <div className="space-y-8">
            <section className="space-y-2.5">
              <h2 className="text-xs font-medium text-zinc-400">Meta</h2>
              <MetaRow label="Status" value={run?.status ?? '-'} />
              <MetaRow label="Trigger" value={run?.trigger ?? '-'} />
              <MetaRow label="Started" value={absoluteTime(run?.started_at)} />
              <MetaRow label="Completed" value={absoluteTime(run?.completed_at)} />
              <MetaRow
                label="Gate"
                value={run?.gate_status ? run.gate_status.replaceAll('_', ' ') : '-'}
              />
              <MetaRow label="Ops" value={run ? `${run.ops_applied}/${run.ops_proposed}` : '-'} />
              <MetaRow label="Events" value={String(data?.events.length ?? 0)} />
              <MetaRow label="Signals" value={String(data?.signals.length ?? 0)} />
            </section>

            {run?.error ? (
              <section className="space-y-2.5">
                <h2 className="text-xs font-medium text-zinc-400">Error</h2>
                <div className="text-xs leading-5 text-red-700">{run.error}</div>
              </section>
            ) : null}

            {data && data.events.length > 0 ? (
              <section className="space-y-2.5">
                <h2 className="text-xs font-medium text-zinc-400">Timeline</h2>
                <div className="space-y-2">
                  {data.events.map((event) => (
                    <div key={event.seq} className="text-xs leading-5 text-zinc-500">
                      <span className="font-mono text-zinc-700">{event.event}</span>
                      <span className="text-zinc-300"> / </span>
                      {event.message}
                    </div>
                  ))}
                </div>
              </section>
            ) : null}
          </div>
        </aside>
      </div>
    </div>
  )
}
