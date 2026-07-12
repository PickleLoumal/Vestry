import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { AutomationDetailPage } from '@/pages/AutomationDetailPage'
import { AutomationsPage } from '@/pages/AutomationsPage'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { automationScheduleLabel } from './AutomationCard'
import type { Automation } from './types'

const AUTOMATION = {
  id: 'automation-1',
  user_id: 'user-1',
  name: 'Monday cash-flow brief',
  instruction: 'Review upcoming obligations and leave a concise briefing.',
  status: 'active',
  triggers: {
    version: 1,
    root: {
      kind: 'schedule',
      schedule: { kind: 'cron', expression: '0 9 * * 1-5', timezone: 'Asia/Hong_Kong' },
    },
  },
  execution_config: {
    provider: 'xai',
    model: 'grok-4.3-latest',
    options: { mode: 'reasoning' },
    web_search: true,
    skill_ids: ['budget-review'],
    enabled_tool_names: ['ledger_read'],
  },
  grants: [{ tool_name: 'ledger_read', actions: ['invoke'], scope: {} }],
  version: 1,
  next_run_at: '2026-07-13T01:00:00Z',
  consecutive_failures: 0,
  pause_reason: null,
  created_at: '2026-07-10T01:00:00Z',
  updated_at: '2026-07-10T01:00:00Z',
}

const REVIEW_RUN = {
  id: 'run-1',
  automation_id: AUTOMATION.id,
  user_id: 'user-1',
  trigger: 'scheduled',
  status: 'succeeded',
  scheduled_for: '2026-07-10T01:00:00Z',
  attempt_count: 1,
  coalesced_count: 0,
  reviewed_at: null,
  error: null,
  attempts: [
    {
      id: 'attempt-1',
      run_id: 'run-1',
      attempt_no: 1,
      chat_run_id: 'automation-attempt:attempt-1',
      session_id: 'automation-session-1',
      status: 'succeeded',
      error: null,
      memory_status: 'appended',
      memory_error: null,
      memory_entry_at: '2026-07-10T01:02:00Z',
      started_at: '2026-07-10T01:00:00Z',
      completed_at: '2026-07-10T01:02:00Z',
      created_at: '2026-07-10T01:00:00Z',
      updated_at: '2026-07-10T01:02:00Z',
    },
  ],
  created_at: '2026-07-10T01:00:00Z',
  updated_at: '2026-07-10T01:02:00Z',
}

let currentAutomationStatus: 'active' | 'paused' = 'active'
let currentReviewStatus: 'succeeded' | 'needs_approval' = 'succeeded'
let currentRunReviewedAt: string | null = null

function json(status: number, body?: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
  })
}

function LocationProbe() {
  const location = useLocation()
  return (
    <div data-testid="location-probe">
      {location.pathname}
      {location.search}
    </div>
  )
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/automations']}>
        <Routes>
          <Route path="/automations" element={<AutomationsPage />} />
          <Route path="/chat" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

function renderDetailPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/automations/automation-1']}>
        <Routes>
          <Route path="/automations/:id" element={<AutomationDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('AutomationsPage', () => {
  beforeEach(() => {
    currentAutomationStatus = 'active'
    currentReviewStatus = 'succeeded'
    currentRunReviewedAt = null
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url.endsWith('/automations') && method === 'GET') {
          return json(200, {
            automations: [{ ...AUTOMATION, status: currentAutomationStatus }],
            total: 1,
          })
        }
        if (url.endsWith('/automations/automation-1') && method === 'GET') {
          return json(200, { ...AUTOMATION, status: currentAutomationStatus })
        }
        if (url.endsWith('/automations/automation-1/memory') && method === 'GET') {
          return json(200, {
            automation_id: AUTOMATION.id,
            content:
              '# Monday cash-flow brief automation memory\n\n## 2026-07-10T11:19:10Z\n\n- Retrieved weekly spending summary.\n- Analyzed July budget progress.\n',
          })
        }
        if (url.endsWith('/automations/automation-1/runs') && method === 'GET') {
          return json(200, {
            runs: [{ ...REVIEW_RUN, reviewed_at: currentRunReviewedAt }],
            total: 1,
          })
        }
        if (url.includes('/automation-runs?review=unread') && method === 'GET') {
          return json(200, {
            runs: [{ ...REVIEW_RUN, status: currentReviewStatus }],
            total: 1,
          })
        }
        if (url.endsWith('/automations/tools/catalog') && method === 'GET') {
          return json(200, {
            items: [
              {
                name: 'ledger_read',
                display_name: 'Ledger read',
                description: 'Read current-user ledger data.',
                group: 'Ledger',
                is_read_only: true,
                requires_user_interaction: false,
                is_executable: true,
              },
              {
                name: 'travel_budget_builder',
                display_name: 'Travel budget builder',
                description: 'Build a destination-aware travel budget.',
                group: 'Travel',
                is_read_only: false,
                requires_user_interaction: false,
                is_executable: true,
              },
            ],
            total: 2,
          })
        }
        if (url.endsWith('/agents/skills/catalog') && method === 'GET') {
          return json(200, {
            items: [
              {
                id: 'budget-review',
                display_name: 'Budget review',
                description: 'Review household cash flow.',
                allowed_tools: ['ledger_read'],
              },
            ],
          })
        }
        if (url.includes('/mark-reviewed') && method === 'POST') {
          currentRunReviewedAt = '2026-07-10T02:00:00Z'
          return json(200, { ...REVIEW_RUN, reviewed_at: currentRunReviewedAt })
        }
        if (url.endsWith('/run-now') && method === 'POST') {
          return json(200, { ...REVIEW_RUN, id: 'manual-run', trigger: 'manual', status: 'queued' })
        }
        if (url.endsWith('/pause') && method === 'POST') {
          currentAutomationStatus = 'paused'
          return json(200, { ...AUTOMATION, status: 'paused' })
        }
        if (url.endsWith('/resume') && method === 'POST') {
          currentAutomationStatus = 'active'
          return json(200, AUTOMATION)
        }
        if (url.endsWith('/automation-1') && method === 'DELETE') return json(204)
        if (url.endsWith('/automations/grants/infer') && method === 'POST') {
          const body = JSON.parse(String(init?.body)) as { enabled_tool_names?: string[] }
          return json(200, {
            grants: (body.enabled_tool_names ?? []).map((toolName) => ({
              tool_name: toolName,
              actions: ['invoke'],
              scope: {},
            })),
            requires_confirmation: true,
          })
        }
        if (url.endsWith('/automations/triggers/compile') && method === 'POST') {
          return json(200, {
            triggers: {
              version: 1,
              root: {
                kind: 'event',
                event_type: 'ledger.transaction.created',
                condition: {
                  op: 'compare',
                  field: 'description',
                  operator: 'contains',
                  value: 'Apple',
                },
                coalesce_seconds: 300,
              },
            },
            preview: 'ledger.transaction.created: description contains Apple',
          })
        }
        if (url.endsWith('/automations') && method === 'POST') return json(201, AUTOMATION)
        if (url.endsWith('/automation-1') && method === 'PATCH') return json(200, AUTOMATION)
        throw new Error(`Unhandled request: ${method} ${url}`)
      })
    )
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('renders weekly cron schedules as human-readable copy', () => {
    expect(
      automationScheduleLabel({
        ...AUTOMATION,
        triggers: {
          version: 1,
          root: {
            kind: 'schedule',
            schedule: { kind: 'cron', expression: '0 20 * * 0', timezone: 'Asia/Hong_Kong' },
          },
        },
      } as Automation)
    ).toBe('Sundays at 8:00 PM')
    expect(
      automationScheduleLabel({
        ...AUTOMATION,
        triggers: {
          version: 1,
          root: {
            kind: 'schedule',
            schedule: { kind: 'cron', expression: '0 20 ** 0', timezone: 'Asia/Hong_Kong' },
          },
        },
      } as Automation)
    ).toBe('Sundays at 8:00 PM')
  })

  it('updates model settings inline from the detail table', async () => {
    renderDetailPage()

    fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'gemini' } })

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1'),
        expect.objectContaining({
          method: 'PATCH',
          body: expect.stringContaining('gemini-3.5-flash'),
        })
      )
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('renders Automation memory entries as a visible bulleted list', async () => {
    renderDetailPage()

    expect(await screen.findByRole('list')).toHaveClass('list-disc')
    expect(screen.getByText('Retrieved weekly spending summary.')).toBeInTheDocument()
  })

  it('shows one editable Instruction without a hidden template panel', async () => {
    renderDetailPage()

    expect(await screen.findByRole('textbox', { name: 'Instruction' })).toHaveValue(
      AUTOMATION.instruction
    )
    expect(screen.queryByText('Dream template')).not.toBeInTheDocument()
  })

  it('uses gray and orange circular read indicators for previous runs', async () => {
    currentRunReviewedAt = '2026-07-10T02:00:00Z'
    const rendered = renderDetailPage()

    expect(await screen.findByLabelText('Read run')).toHaveClass('rounded-full', 'bg-zinc-300')

    rendered.unmount()
    currentRunReviewedAt = null
    renderDetailPage()

    expect(await screen.findByLabelText('Unread run')).toHaveClass('rounded-full', 'bg-orange-500')
  })

  it('changes the detail action from pause to resume after pausing', async () => {
    renderDetailPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }))

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1/pause'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeInTheDocument()
  })

  it('renders the roster and opens an unread result in its bound standard Chat session', async () => {
    renderPage()

    expect(await screen.findByTestId('automation-card-automation-1')).toHaveTextContent(
      'Monday cash-flow brief'
    )
    expect(screen.getAllByText(/Weekdays at 9:00 AM/).length).toBeGreaterThan(0)
    expect(screen.getByText('Review queue')).toBeInTheDocument()
    fireEvent.click(await screen.findByTestId('automation-review-run-1'))

    await waitFor(() => {
      expect(screen.getByTestId('location-probe')).toHaveTextContent(
        '/chat?session=automation-session-1'
      )
    })
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining('/automation-runs/run-1/mark-reviewed'),
      expect.objectContaining({ method: 'POST' })
    )
  })

  it('opens a needs-approval run in Chat without marking it reviewed', async () => {
    currentReviewStatus = 'needs_approval'
    renderPage()

    fireEvent.click(await screen.findByTestId('automation-review-run-1'))

    await waitFor(() => {
      expect(screen.getByTestId('location-probe')).toHaveTextContent(
        '/chat?session=automation-session-1'
      )
    })
    expect(fetch).not.toHaveBeenCalledWith(
      expect.stringContaining('/automation-runs/run-1/mark-reviewed'),
      expect.anything()
    )
  })

  it('runs, pauses, edits, and deletes an automation through the public endpoints', async () => {
    renderPage()
    await screen.findByTestId('automation-card-automation-1')

    const sessionListInvalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, sessionListInvalidated, {
      once: true,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Run Monday cash-flow brief now' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1/run-now'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    await waitFor(() => expect(sessionListInvalidated).toHaveBeenCalledOnce())

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1/pause'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Resume' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1/resume'),
        expect.objectContaining({ method: 'POST' })
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Monday cash-flow brief' }))
    const nameInput = await screen.findByTestId('automation-name')
    expect(await screen.findByLabelText('Enable Ledger read')).toHaveAttribute(
      'aria-checked',
      'true'
    )
    fireEvent.change(nameInput, { target: { value: 'Updated cash-flow brief' } })
    fireEvent.click(screen.getByTestId('automation-save'))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1'),
        expect.objectContaining({
          method: 'PATCH',
          body: expect.stringContaining('Updated cash-flow brief'),
        })
      )
    })
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete automation' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/automation-1'),
        expect.objectContaining({ method: 'DELETE' })
      )
    })
  })

  it('requires explicit inferred-grant confirmation before creating a cron automation', async () => {
    renderPage()
    await screen.findByTestId('automation-card-automation-1')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))

    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Friday budget review' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Review the ledger and leave a concise budget note.' },
    })
    fireEvent.click(await screen.findByLabelText('Use Budget review'))
    const ledgerCapability = await screen.findByLabelText('Enable Ledger read')
    expect(ledgerCapability).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByText('Suggested')).toBeInTheDocument()
    fireEvent.click(ledgerCapability)
    fireEvent.click(screen.getByTestId('automation-review-access'))

    const confirmGrant = await screen.findByLabelText('Confirm ledger_read')
    expect(screen.getByTestId('automation-save')).toBeDisabled()
    fireEvent.click(confirmGrant)
    expect(screen.getByTestId('automation-save')).toBeEnabled()
    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations'),
        expect.objectContaining({
          method: 'POST',
          body: expect.stringContaining('Friday budget review'),
        })
      )
    })
    const inferCall = vi
      .mocked(fetch)
      .mock.calls.find(
        ([url, init]) =>
          String(url).endsWith('/automations/grants/infer') && init?.method === 'POST'
      )
    expect(JSON.parse(String(inferCall?.[1]?.body))).toEqual({
      instruction: 'Review the ledger and leave a concise budget note.',
      enabled_tool_names: ['ledger_read'],
    })
    const createCall = vi
      .mocked(fetch)
      .mock.calls.find(
        ([url, init]) => String(url).endsWith('/automations') && init?.method === 'POST'
      )
    expect(JSON.parse(String(createCall?.[1]?.body))).toMatchObject({
      name: 'Friday budget review',
      triggers: {
        version: 1,
        root: {
          kind: 'schedule',
          schedule: { kind: 'cron', expression: '0 9 * * 1-5' },
        },
      },
      execution_config: {
        skill_ids: ['budget-review'],
        enabled_tool_names: ['ledger_read'],
      },
      grants: [{ tool_name: 'ledger_read', actions: ['invoke'], scope: {} }],
    })
  })

  it('creates a one-time schedule with an ISO run time and IANA timezone', async () => {
    renderPage()
    await screen.findByTestId('automation-card-automation-1')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))
    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Quarter close reminder' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Prepare a short quarter-close briefing.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'One time' }))
    fireEvent.change(screen.getByTestId('automation-once-at'), {
      target: { value: '2099-08-01T09:30' },
    })
    fireEvent.change(screen.getByTestId('automation-timezone'), {
      target: { value: 'Asia/Hong_Kong' },
    })
    fireEvent.click(screen.getByTestId('automation-review-access'))
    await screen.findByText('No tool grants are required.')
    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      const createCall = vi
        .mocked(fetch)
        .mock.calls.find(
          ([url, init]) => String(url).endsWith('/automations') && init?.method === 'POST'
        )
      const body = JSON.parse(String(createCall?.[1]?.body)) as {
        triggers: {
          root: { schedule: { kind: string; run_at: string; timezone: string } }
        }
      }
      expect(body.triggers.root.schedule).toMatchObject({
        kind: 'once',
        timezone: 'Asia/Hong_Kong',
      })
      expect(body.triggers.root.schedule.run_at).toBe('2099-08-01T01:30:00.000Z')
    })
  })

  it('compiles a natural-language event trigger before saving', async () => {
    renderPage()
    await screen.findByTestId('automation-card-automation-1')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))
    fireEvent.click(screen.getByRole('button', { name: 'Event or condition' }))
    fireEvent.change(screen.getByTestId('automation-trigger-description'), {
      target: { value: '当出现 Apple transaction 之后运行' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Compile trigger' }))

    expect(await screen.findByText(/description contains Apple/)).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining('/automations/triggers/compile'),
      expect.objectContaining({
        method: 'POST',
        body: expect.stringContaining('Apple transaction'),
      })
    )
  })

  it('creates an automation with an explicitly selected domain capability and no skill', async () => {
    renderPage()
    await screen.findByTestId('automation-card-automation-1')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))
    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Travel budget watch' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Build a fresh travel budget and explain material changes.' },
    })

    fireEvent.change(await screen.findByLabelText('Search automation capabilities'), {
      target: { value: 'travel' },
    })
    expect(screen.queryByLabelText('Enable Ledger read')).not.toBeInTheDocument()
    fireEvent.click(await screen.findByLabelText('Enable Travel budget builder'))
    fireEvent.click(screen.getByTestId('automation-review-access'))
    fireEvent.click(await screen.findByLabelText('Confirm travel_budget_builder'))
    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      const createCall = vi
        .mocked(fetch)
        .mock.calls.find(
          ([url, init]) => String(url).endsWith('/automations') && init?.method === 'POST'
        )
      expect(JSON.parse(String(createCall?.[1]?.body))).toMatchObject({
        execution_config: {
          skill_ids: [],
          enabled_tool_names: ['travel_budget_builder'],
        },
        grants: [{ tool_name: 'travel_budget_builder', actions: ['invoke'], scope: {} }],
      })
    })
    const inferCall = vi
      .mocked(fetch)
      .mock.calls.find(
        ([url, init]) =>
          String(url).endsWith('/automations/grants/infer') && init?.method === 'POST'
      )
    expect(JSON.parse(String(inferCall?.[1]?.body))).toEqual({
      instruction: 'Build a fresh travel budget and explain material changes.',
      enabled_tool_names: ['travel_budget_builder'],
    })
  })
})
