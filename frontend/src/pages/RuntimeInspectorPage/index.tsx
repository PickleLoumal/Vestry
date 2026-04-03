import { useMemo, useRef, useState } from 'react'
import { streamAgentChat } from '@/shared/api'
import type { RuntimeStreamEvent } from '@/shared/api'

type EventEntry = {
  receivedAt: string
  event: RuntimeStreamEvent
}

const DEFAULT_QUERY = '详细全面分析我的财务状况，采用专业视角'

const modelOptions = {
  gemini: ['gemini-3-flash-preview'],
  xai: ['grok-4.20-reasoning', 'grok-4.20-0309-non-reasoning'],
} as const

const toolDisplaySummary = (
  display: { label?: string | null; user_facing_name?: string | null; group?: string | null } | null | undefined,
  fallback: string
): string => {
  const label = typeof display?.label === 'string' && display.label.trim()
    ? display.label.trim()
    : typeof display?.user_facing_name === 'string' && display.user_facing_name.trim()
    ? display.user_facing_name.trim()
    : fallback
  const group = typeof display?.group === 'string' && display.group.trim()
    ? display.group.trim()
    : null
  return group ? `${label} · ${group}` : label
}

const summarizeEvent = (event: RuntimeStreamEvent): string => {
  switch (event.event) {
    case 'run_started':
      return `graph=${event.graph}`
    case 'phase':
      return `${event.phase} · ${event.status}`
    case 'retrieval':
      return `${event.source} · ${event.items.length} items`
    case 'tool_call':
      return toolDisplaySummary(event.display, event.tool_name)
    case 'tool_permission_request':
      return toolDisplaySummary(event.display, event.tool_name)
    case 'tool_permission_resolved':
      return toolDisplaySummary(event.display, `${event.tool_name} · ${event.decision}`)
    case 'tool_result':
      return `${toolDisplaySummary(event.display, event.tool_name)} · evidence=${event.evidence.length} · provenance=${event.provenance.length} · artifacts=${event.artifacts.length}`
    case 'artifact':
      return `${event.artifact.title ?? event.artifact.kind}`
    case 'answer_delta':
      return `${event.delta.length} chars`
    case 'verification':
      return `${event.status} · issues=${event.issues.length} · evidence=${event.evidence.length}`
    case 'run_completed':
      return `answer=${event.output.answer.text.length} chars · evidence=${event.output.evidence.records.length}`
    case 'run_failed':
      return event.error.message
  }
}

export function RuntimeInspectorPage() {
  const [query, setQuery] = useState(DEFAULT_QUERY)
  const [sessionId, setSessionId] = useState(() => crypto.randomUUID())
  const [provider, setProvider] = useState<'gemini' | 'xai'>('gemini')
  const [providerModel, setProviderModel] = useState<string>('gemini-3-flash-preview')
  const [events, setEvents] = useState<EventEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [isRunning, setIsRunning] = useState(false)
  const controllerRef = useRef<AbortController | null>(null)

  const counts = useMemo(() => {
    const byType = new Map<string, number>()
    for (const entry of events) {
      byType.set(entry.event.event, (byType.get(entry.event.event) ?? 0) + 1)
    }
    return {
      total: events.length,
      toolCalls: byType.get('tool_call') ?? 0,
      toolResults: byType.get('tool_result') ?? 0,
      retrievals: byType.get('retrieval') ?? 0,
      artifacts: byType.get('artifact') ?? 0,
      answerDeltas: byType.get('answer_delta') ?? 0,
      verifications: byType.get('verification') ?? 0,
      phases: byType.get('phase') ?? 0,
    }
  }, [events])

  const handleAbort = () => {
    controllerRef.current?.abort()
    controllerRef.current = null
  }

  const handleRun = async () => {
    const trimmedQuery = query.trim()
    if (!trimmedQuery || isRunning) {
      return
    }

    const controller = new AbortController()
    controllerRef.current = controller
    setEvents([])
    setError(null)
    setIsRunning(true)

    try {
      await streamAgentChat({
        endpoint: '/agents/analyze/sse',
        body: {
          query: trimmedQuery,
          session_id: sessionId.trim() || crypto.randomUUID(),
          provider,
          provider_model: providerModel,
        },
        signal: controller.signal,
        throwOnValidationError: true,
        onEvent: (event) => {
          setEvents((current) => [
            ...current,
            {
              receivedAt: new Date().toISOString(),
              event,
            },
          ])
        },
      })
    } catch (caught) {
      if (!(caught instanceof DOMException && caught.name === 'AbortError')) {
        setError(caught instanceof Error ? caught.message : String(caught))
      }
    } finally {
      controllerRef.current = null
      setIsRunning(false)
    }
  }

  return (
    <div className="min-h-screen bg-white text-zinc-900">
      <main className="pt-[120px] pb-20 px-8 lg:px-16">
        <div className="max-w-7xl mx-auto space-y-10">
          <header className="space-y-3">
            <p className="text-[11px] uppercase tracking-[0.22em] text-zinc-400">
              Agentic Runtime Inspector
            </p>
            <h1 className="text-5xl font-light tracking-tight text-zinc-900">
              LangGraph Event Stream
            </h1>
            <p className="max-w-3xl text-sm leading-6 text-zinc-500">
              This page shows the raw runtime SSE flow so you can verify whether the
              backend actually emits retrieval, tool, artifact, verification, and
              answer events for a run.
            </p>
          </header>

          <section className="grid gap-4 lg:grid-cols-[2fr,1fr,1fr,1fr]">
            <label className="space-y-2">
              <span className="text-[11px] uppercase tracking-[0.2em] text-zinc-400">
                Query
              </span>
              <textarea
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="h-32 w-full rounded-2xl border border-zinc-200 px-4 py-3 text-sm leading-6 outline-none transition focus:border-zinc-400"
              />
            </label>

            <label className="space-y-2">
              <span className="text-[11px] uppercase tracking-[0.2em] text-zinc-400">
                Session ID
              </span>
              <input
                value={sessionId}
                onChange={(event) => setSessionId(event.target.value)}
                className="w-full rounded-2xl border border-zinc-200 px-4 py-3 text-sm outline-none transition focus:border-zinc-400"
              />
            </label>

            <label className="space-y-2">
              <span className="text-[11px] uppercase tracking-[0.2em] text-zinc-400">
                Provider
              </span>
              <select
                value={provider}
                onChange={(event) => {
                  const nextProvider = event.target.value as 'gemini' | 'xai'
                  setProvider(nextProvider)
                  setProviderModel(modelOptions[nextProvider][0])
                }}
                className="w-full rounded-2xl border border-zinc-200 px-4 py-3 text-sm outline-none transition focus:border-zinc-400"
              >
                <option value="gemini">gemini</option>
                <option value="xai">xai</option>
              </select>
            </label>

            <label className="space-y-2">
              <span className="text-[11px] uppercase tracking-[0.2em] text-zinc-400">
                Model
              </span>
              <select
                value={providerModel}
                onChange={(event) => setProviderModel(event.target.value)}
                className="w-full rounded-2xl border border-zinc-200 px-4 py-3 text-sm outline-none transition focus:border-zinc-400"
              >
                {modelOptions[provider].map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </label>
          </section>

          <section className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleRun}
              disabled={isRunning}
              className="rounded-full border border-zinc-900 px-5 py-2 text-sm text-zinc-900 transition hover:bg-zinc-900 hover:text-white disabled:cursor-not-allowed disabled:border-zinc-200 disabled:text-zinc-300"
            >
              {isRunning ? 'Streaming...' : 'Start Runtime Stream'}
            </button>
            <button
              type="button"
              onClick={handleAbort}
              disabled={!isRunning}
              className="rounded-full border border-zinc-200 px-5 py-2 text-sm text-zinc-500 transition hover:border-zinc-400 hover:text-zinc-800 disabled:cursor-not-allowed disabled:text-zinc-300"
            >
              Abort
            </button>
            {error && <span className="text-sm text-rose-600">{error}</span>}
          </section>

          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ['events', counts.total],
              ['retrievals', counts.retrievals],
              ['tool calls', counts.toolCalls],
              ['tool results', counts.toolResults],
              ['artifacts', counts.artifacts],
              ['answer deltas', counts.answerDeltas],
              ['verifications', counts.verifications],
              ['phases', counts.phases],
            ].map(([label, value]) => (
              <div key={label} className="rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3">
                <div className="text-[11px] uppercase tracking-[0.18em] text-zinc-400">
                  {label}
                </div>
                <div className="mt-2 text-2xl font-light tabular-nums text-zinc-900">
                  {value}
                </div>
              </div>
            ))}
          </section>

          <section className="rounded-3xl border border-zinc-200">
            <div className="border-b border-zinc-200 px-5 py-4 text-[11px] uppercase tracking-[0.18em] text-zinc-400">
              Runtime Timeline
            </div>
            <div className="divide-y divide-zinc-100">
              {events.length === 0 ? (
                <div className="px-5 py-10 text-sm text-zinc-400">
                  No events yet.
                </div>
              ) : (
                events.map((entry, index) => (
                  <details key={`${entry.event.event}-${entry.event.sequence}-${index}`} className="group px-5 py-4">
                    <summary className="flex cursor-pointer list-none items-start justify-between gap-4">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] text-zinc-500">
                            {entry.event.event}
                          </span>
                          <span className="text-xs text-zinc-400">
                            seq {entry.event.sequence}
                          </span>
                          <span className="text-xs text-zinc-400">
                            node {entry.event.node ?? 'terminal'}
                          </span>
                        </div>
                        <div className="text-sm leading-6 text-zinc-700">
                          {summarizeEvent(entry.event)}
                        </div>
                      </div>
                      <span className="shrink-0 text-xs text-zinc-400">
                        {entry.receivedAt.slice(11, 19)}
                      </span>
                    </summary>
                    <pre className="mt-4 overflow-x-auto rounded-2xl bg-zinc-950 p-4 text-xs leading-6 text-zinc-100">
                      {JSON.stringify(entry.event, null, 2)}
                    </pre>
                  </details>
                ))
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  )
}
