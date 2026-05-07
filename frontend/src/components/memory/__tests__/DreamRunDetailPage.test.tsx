import { DreamRunDetailPage } from '@/pages/DreamRunDetailPage'
import { fireEvent, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { jsonResponse, makeFetchRouter, renderWithClient } from './testUtils'

const ORIGINAL_FETCH = globalThis.fetch

const RUN = {
  id: '33333333-3333-3333-3333-333333333333',
  user_id: '11111111-1111-1111-1111-111111111111',
  trigger: 'loop',
  force: false,
  retry_of_run_id: null,
  status: 'applied',
  current_phase: 'complete',
  gate_status: 'ok',
  gate_detail: null,
  sessions_since_last: 5,
  inventory_size: 2,
  profile_candidate_count: 1,
  ops_proposed: 1,
  ops_applied: 1,
  deleted_ids: [],
  superseded_ids: [],
  rewritten_ids: [],
  validated_ops: [
    {
      op: 'supersede',
      target_id: '77777777-7777-7777-7777-777777777777',
      merged_ids: ['88888888-8888-8888-8888-888888888888'],
      reason: 'deduplicate overlapping facts',
      proposed_title: 'Consolidated profile',
      proposed_body: 'Consolidated body',
      target_memory: {
        id: '77777777-7777-7777-7777-777777777777',
        memory_type: 'user_profile',
        title: 'Old profile A',
        body_excerpt: 'Frequent takeout habits.',
      },
      merged_memories: [
        {
          id: '88888888-8888-8888-8888-888888888888',
          memory_type: 'user_profile',
          title: 'Old profile B',
          body_excerpt: 'Active subscriptions.',
        },
      ],
    },
  ],
  usage: {},
  error: null,
  cancel_requested_at: null,
  cancel_reason: null,
  started_at: '2026-05-05T09:00:00Z',
  completed_at: '2026-05-05T09:01:00Z',
  created_at: '2026-05-05T09:00:00Z',
  updated_at: '2026-05-05T09:01:00Z',
}

function renderPage() {
  return renderWithClient(
    <MemoryRouter initialEntries={[`/memory/dream/runs/${RUN.id}`]}>
      <Routes>
        <Route path="/memory/dream/runs/:runId" element={<DreamRunDetailPage />} />
      </Routes>
    </MemoryRouter>
  )
}

describe('DreamRunDetailPage', () => {
  afterEach(() => {
    globalThis.fetch = ORIGINAL_FETCH
  })

  it('renders run meta with related transactions and sessions', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith(`/memory/dream/runs/${RUN.id}/evidence`),
        handler: () =>
          jsonResponse(200, {
            run: RUN,
            events: [
              {
                run_id: RUN.id,
                seq: 1,
                event: 'input_evidence_loaded',
                phase: 'evidence',
                message: 'Dream input evidence loaded',
                payload: {},
                created_at: '2026-05-05T09:00:10Z',
              },
              {
                run_id: RUN.id,
                seq: 2,
                event: 'profile_planned',
                phase: 'plan',
                message: 'Planned profile update',
                payload: {},
                created_at: '2026-05-05T09:00:30Z',
              },
            ],
            signals: [
              {
                id: '44444444-4444-4444-4444-444444444444',
                user_id: RUN.user_id,
                signal_key: 'merchant:mcdonalds',
                signal_type: 'preference',
                source_kind: 'transaction',
                source_id: '55555555-5555-5555-5555-555555555555',
                observed_at: '2026-05-05T08:00:00Z',
                label: "McDonald's",
                metadata: {},
                confidence: 0.9,
                consolidated_at: null,
                created_at: '2026-05-05T08:00:00Z',
              },
            ],
            transactions: [
              {
                id: '55555555-5555-5555-5555-555555555555',
                description: "McDonald's breakfast",
                amount: '42.00',
                currency: 'HKD',
                type: 'expense',
                date: '2026-05-05',
                account: 'HSBC',
                category: 'Dining',
                tags: [],
                source_signal_ids: ['44444444-4444-4444-4444-444444444444'],
              },
            ],
            sessions: [
              {
                session_id: 'session-1',
                interaction_id: 'turn-1',
                title: 'Budget chat',
                query: 'How much did I spend on breakfast?',
                response_summary: 'Reviewed dining transactions.',
                created_at: '2026-05-05T08:30:00Z',
                source_signal_ids: [],
              },
            ],
          }),
      },
    ])

    renderPage()

    expect(await screen.findByText('Dream run audit')).toBeInTheDocument()
    expect(screen.getByTestId('dream-run-transactions')).toHaveTextContent("McDonald's breakfast")
    expect(screen.getByTestId('dream-run-transactions')).toHaveTextContent('42.00 HKD')
    expect(screen.getByTestId('dream-run-sessions')).toHaveTextContent('Budget chat')
    expect(screen.getByTestId('dream-run-sessions')).toHaveTextContent(
      'How much did I spend on breakfast?'
    )
    fireEvent.click(screen.getByText('show'))
    expect(screen.getByTestId('dream-run-ops')).toHaveTextContent('Old profile A')
    expect(screen.getByTestId('dream-run-ops')).toHaveTextContent('Old profile B')
    expect(screen.getByText('Meta').closest('section')).toHaveTextContent('applied')
    expect(screen.getByText('Timeline').closest('section')).toHaveTextContent('profile_planned')
  })

  it('shows a missing input evidence state for legacy runs', async () => {
    globalThis.fetch = makeFetchRouter([
      {
        match: (url) => url.endsWith(`/memory/dream/runs/${RUN.id}/evidence`),
        handler: () =>
          jsonResponse(200, {
            run: { ...RUN, validated_ops: [] },
            events: [],
            signals: [],
            transactions: [],
            sessions: [],
          }),
      },
    ])

    renderPage()

    expect(await screen.findByTestId('dream-input-evidence-missing')).toHaveTextContent(
      'Input evidence was not recorded for this run.'
    )
  })
})
