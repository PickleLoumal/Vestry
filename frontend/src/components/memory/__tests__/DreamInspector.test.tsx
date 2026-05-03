import { DreamInspector } from '@/components/memory/DreamInspector'
import type { DreamRunSummary } from '@/hooks/useCuratedMemory'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

function makeRun(overrides: Partial<DreamRunSummary> = {}): DreamRunSummary {
  return {
    id: '11111111-1111-1111-1111-111111111111',
    user_id: 'alice',
    trigger: 'manual',
    force: false,
    retry_of_run_id: null,
    status: 'running',
    current_phase: 'llm',
    gate_status: 'passed',
    gate_detail: null,
    sessions_since_last: 4,
    inventory_size: 7,
    profile_candidate_count: 1,
    ops_proposed: 1,
    ops_applied: 0,
    deleted_ids: [],
    superseded_ids: [],
    rewritten_ids: ['33333333-3333-3333-3333-333333333333'],
    validated_ops: [
      {
        op: 'rewrite',
        target_id: '33333333-3333-3333-3333-333333333333',
        proposed_title: 'Risk tolerance',
        proposed_body: 'Prefers capital preservation.',
        reason: 'Recent conversations clarified preference.',
      },
    ],
    usage: { input_tokens: 120, output_tokens: 40 },
    error: null,
    cancel_requested_at: null,
    cancel_reason: null,
    started_at: '2026-05-03T04:00:00Z',
    completed_at: null,
    created_at: '2026-05-03T04:00:00Z',
    updated_at: '2026-05-03T04:00:02Z',
    ...overrides,
  }
}

function renderInspector(initialRunId: string | null = null) {
  function Harness() {
    const [selectedRunId, setSelectedRunId] = useState(initialRunId)
    return (
      <DreamInspector
        userId="alice"
        selectedRunId={selectedRunId}
        onSelectedRunIdChange={setSelectedRunId}
      />
    )
  }
  return renderWithClient(<Harness />)
}

describe('DreamInspector', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('renders active timeline events from the Dream SSE stream', async () => {
    const run = makeRun()
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${run.id}`),
        handler: () => jsonResponse(200, { run }),
      },
      {
        match: (url) => url.includes(`/admin/memory/dream/runs/${run.id}/events`),
        handler: () =>
          new Response(
            [
              'event: dream_run_event',
              `data: ${JSON.stringify({
                run_id: run.id,
                seq: 1,
                event: 'gate_checked',
                phase: 'gate',
                message: 'Gate checked',
                payload: {},
                created_at: '2026-05-03T04:00:01Z',
              })}`,
              '',
              '',
            ].join('\n'),
            { headers: { 'content-type': 'text/event-stream' } }
          ),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () =>
          jsonResponse(200, {
            user_id: 'alice',
            signals: [],
            candidates: [
              {
                signal_key: 'risk_tolerance',
                signal_type: 'preference',
                label: 'Risk tolerance',
                wording: 'Prefers capital preservation.',
                evidence_ids: ['e1'],
                evidence_count: 1,
                source_scope: 'conversation',
                confidence: 0.8,
                metadata: {},
              },
            ],
          }),
      },
    ])

    renderInspector()

    expect(await screen.findByTestId('dream-timeline')).toBeInTheDocument()
    expect(await screen.findByText('gate_checked')).toBeInTheDocument()
    expect(screen.getAllByText('Risk tolerance').length).toBeGreaterThan(0)
  })

  it('cancels a running run through the cancel endpoint', async () => {
    const run = makeRun()
    let cancelUrl = ''
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${run.id}`),
        handler: () => jsonResponse(200, { run }),
      },
      {
        match: (url) => url.includes(`/admin/memory/dream/runs/${run.id}/events`),
        handler: () => new Response('', { headers: { 'content-type': 'text/event-stream' } }),
      },
      {
        match: (url, init) =>
          url.includes(`/admin/memory/dream/runs/${run.id}/cancel`) && init?.method === 'POST',
        handler: (url) => {
          cancelUrl = url
          return jsonResponse(200, {
            run: { ...run, cancel_requested_at: '2026-05-03T04:00:03Z' },
          })
        },
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    renderInspector(run.id)

    fireEvent.click(await screen.findByTestId('dream-cancel-button'))

    await waitFor(() => {
      expect(cancelUrl).toContain(`/admin/memory/dream/runs/${run.id}/cancel`)
      expect(cancelUrl).toContain('reason=operator_cancelled')
    })
  })

  it('retries error runs with retry_of_run_id instead of overwriting history', async () => {
    const failedRun = makeRun({
      status: 'error',
      current_phase: 'error',
      error: 'provider failed',
      completed_at: '2026-05-03T04:01:00Z',
    })
    const retryRun = makeRun({
      id: '22222222-2222-2222-2222-222222222222',
      retry_of_run_id: failedRun.id,
      status: 'queued',
      current_phase: 'queued',
    })
    let retryUrl = ''
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [failedRun] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${failedRun.id}`),
        handler: () => jsonResponse(200, { run: failedRun }),
      },
      {
        match: (url) =>
          url.endsWith('/admin/memory/dream/runs/44444444-4444-4444-4444-444444444444'),
        handler: () =>
          jsonResponse(200, {
            run: makeRun({
              id: '44444444-4444-4444-4444-444444444444',
              status: 'completed',
              current_phase: 'completed',
              completed_at: '2026-05-03T04:02:00Z',
            }),
          }),
      },
      {
        match: (url, init) => url.includes('/admin/memory/dream/runs') && init?.method === 'POST',
        handler: (url) => {
          retryUrl = url
          return jsonResponse(200, { run: retryRun })
        },
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    renderInspector(failedRun.id)

    fireEvent.click(await screen.findByTestId('dream-retry-button'))

    await waitFor(() => {
      expect(retryUrl).toContain(`retry_of_run_id=${failedRun.id}`)
    })
  })

  it('ignores stale retry responses after the selected run context changes', async () => {
    const failedRun = makeRun({
      status: 'error',
      current_phase: 'error',
      error: 'provider failed',
      completed_at: '2026-05-03T04:01:00Z',
    })
    const retryRun = makeRun({
      id: '22222222-2222-2222-2222-222222222222',
      retry_of_run_id: failedRun.id,
      status: 'queued',
      current_phase: 'queued',
    })
    let resolveRetry: ((response: Response) => void) | null = null
    const onSelectedRunIdChange = vi.fn()
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [failedRun] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${failedRun.id}`),
        handler: () => jsonResponse(200, { run: failedRun }),
      },
      {
        match: (url, init) => url.includes('/admin/memory/dream/runs') && init?.method === 'POST',
        handler: () =>
          new Promise<Response>((resolve) => {
            resolveRetry = resolve
          }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    let setSelectedRunId: (runId: string) => void = () => undefined
    function Harness() {
      const [selectedRunId, setSelectedRunIdState] = useState(failedRun.id)
      setSelectedRunId = setSelectedRunIdState
      return (
        <DreamInspector
          userId="alice"
          selectedRunId={selectedRunId}
          onSelectedRunIdChange={onSelectedRunIdChange}
        />
      )
    }

    renderWithClient(<Harness />)

    fireEvent.click(await screen.findByTestId('dream-retry-button'))
    act(() => setSelectedRunId('44444444-4444-4444-4444-444444444444'))
    resolveRetry?.(jsonResponse(200, { run: retryRun }))

    await waitFor(() => expect(onSelectedRunIdChange).not.toHaveBeenCalledWith(retryRun.id))
  })

  it('expands history rows to show validated ops', async () => {
    const run = makeRun({ status: 'completed', current_phase: 'completed' })
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('status=active'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 0, runs: [] }),
      },
      {
        match: (url) => url.includes('/admin/memory/dream/runs') && url.includes('limit=12'),
        handler: () => jsonResponse(200, { user_id: 'alice', count: 1, runs: [run] }),
      },
      {
        match: (url) => url.endsWith(`/admin/memory/dream/runs/${run.id}`),
        handler: () => jsonResponse(200, { run }),
      },
      {
        match: (url) => url.includes('/admin/memory/profile-signals'),
        handler: () => jsonResponse(200, { user_id: 'alice', signals: [], candidates: [] }),
      },
    ])

    renderInspector(run.id)

    fireEvent.click(await screen.findByTestId(`dream-history-expand-${run.id}`))
    const showButtons = await screen.findAllByText('show')
    fireEvent.click(showButtons[showButtons.length - 1])

    expect(await screen.findByText('Prefers capital preservation.')).toBeInTheDocument()
  })
})
