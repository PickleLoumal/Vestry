import { CHAT_SESSION_LIST_INVALIDATED_EVENT } from '@/features/chat/sessionListLifecycle'
import { AutomationDetailPage } from '@/pages/AutomationDetailPage'
import { AutomationFormPage } from '@/pages/AutomationFormPage'
import { AutomationsPage } from '@/pages/AutomationsPage'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { automationKeys } from './hooks'
import { AppUpdatesBridge } from '@/features/updates/AppUpdatesBridge'

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  dismiss: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: toastMocks }))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ me: { id: 'user-1' }, status: 'authed' }),
}))
vi.mock('@/lib/supabaseClient', () => ({ supabase: null, getSupabaseAccessToken: vi.fn() }))

vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))

const AUTOMATION = {
  id: '00000000-0000-4000-8000-000000000101',
  user_id: 'user-1',
  name: 'Monday cash-flow brief',
  instruction: 'Review upcoming obligations and leave a concise briefing.',
  meta: { avatar: null },
  status: 'active',
  triggers: {
    version: 1,
    root: {
      kind: 'schedule',
      schedule: { kind: 'cron', expression: '0 9 * * 1-5', timezone: 'Asia/Hong_Kong' },
    },
  },
  trigger_summary: 'Weekdays at 9:00 AM',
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
  id: '00000000-0000-4000-8000-000000000102',
  automation_id: AUTOMATION.id,
  user_id: 'user-1',
  trigger: 'scheduled',
  status: 'succeeded',
  scheduled_for: '2026-07-10T01:00:00Z',
  attempt_count: 1,
  coalesced_count: 0,
  read_state: {
    session_id: 'automation-session-1',
    last_read_global_seq: 0,
    latest_attention_global_seq: 4,
    is_unread: true,
  },
  error: null,
  trigger_evidence_snapshot: [],
  contributing_event_ids: [],
  attempts: [
    {
      id: '00000000-0000-4000-8000-000000000103',
      run_id: '00000000-0000-4000-8000-000000000102',
      attempt_no: 1,
      chat_run_id: 'automation-attempt:00000000-0000-4000-8000-000000000103',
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
  result: null,
  created_at: '2026-07-10T01:00:00Z',
  updated_at: '2026-07-10T01:02:00Z',
}

let currentAutomationStatus: 'active' | 'paused' = 'active'
let currentReadSeq = 0
let runsUnavailable = false
let currentAutomation: Record<string, unknown> = AUTOMATION
let additionalAutomations: Record<string, unknown>[] = []
let unreadCountOverride: Record<string, number> | null = null

function json(status: number, body?: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
  })
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <AppUpdatesBridge />
      <MemoryRouter initialEntries={['/automations']}>
        <Routes>
          <Route path="/automations" element={<AutomationsPage />} />
          <Route path="/automations/new" element={<AutomationFormPage />} />
          <Route path="/automations/:id" element={<AutomationDetailPage />} />
          <Route path="/chat" element={<div>Chat loading</div>} />
          <Route path="/automations/:id/edit" element={<AutomationFormPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

function renderDetailPage({ seedList = false }: { seedList?: boolean } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  if (seedList) queryClient.setQueryData(automationKeys.list(), [AUTOMATION])
  return render(
    <QueryClientProvider client={queryClient}>
      <AppUpdatesBridge />
      <MemoryRouter initialEntries={['/automations/00000000-0000-4000-8000-000000000101']}>
        <Routes>
          <Route path="/automations/:id" element={<AutomationDetailPage />} />
          <Route path="/chat" element={<div>Chat loading</div>} />
          <Route path="/automations/:id/edit" element={<AutomationFormPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

describe('AutomationsPage', () => {
  beforeEach(() => {
    Object.values(toastMocks).forEach((mock) => mock.mockClear())
    currentAutomationStatus = 'active'
    currentReadSeq = 0
    runsUnavailable = false
    currentAutomation = AUTOMATION
    additionalAutomations = []
    unreadCountOverride = null
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = init?.method ?? 'GET'
        if (url.endsWith('/automation-runs/unread-count') && method === 'GET') {
          const by_automation =
            unreadCountOverride ?? (currentReadSeq >= 4 ? {} : { [AUTOMATION.id]: 1 })
          return json(200, {
            count: Object.values(by_automation).reduce((a, b) => a + b, 0),
            by_automation,
          })
        }
        if (url.endsWith('/automations') && method === 'GET') {
          return json(200, {
            automations: [
              { ...currentAutomation, status: currentAutomationStatus },
              ...additionalAutomations,
            ],
            total: 1 + additionalAutomations.length,
          })
        }
        if (url.endsWith('/automations/00000000-0000-4000-8000-000000000101') && method === 'GET') {
          return json(200, { ...currentAutomation, status: currentAutomationStatus })
        }
        if (
          url.endsWith('/automations/00000000-0000-4000-8000-000000000101/memory') &&
          method === 'GET'
        ) {
          return json(200, {
            automation_id: AUTOMATION.id,
            content:
              '# Monday cash-flow brief automation memory\n\n## 2026-07-10T11:19:10Z\n\n- Retrieved weekly spending summary.\n- Analyzed July budget progress.\n',
          })
        }
        if (
          url.endsWith('/automations/00000000-0000-4000-8000-000000000101/runs') &&
          method === 'GET'
        ) {
          if (runsUnavailable) return json(503, { detail: 'Unavailable' })
          return json(200, {
            runs: [
              {
                ...REVIEW_RUN,
                read_state: {
                  ...REVIEW_RUN.read_state,
                  last_read_global_seq: currentReadSeq,
                  is_unread: currentReadSeq < 4,
                },
              },
            ],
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
                capability_kind: 'read',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
                is_read_only: true,
                requires_user_interaction: false,
                is_executable: true,
              },
              {
                name: 'travel_budget_builder',
                display_name: 'Travel budget builder',
                description: 'Build a destination-aware travel budget.',
                group: 'Travel',
                capability_kind: 'analysis',
                interaction_kind: 'none',
                activity_surface: 'work',
                result_surface: 'work',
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
        if (url.endsWith('/agents/sessions/automation-session-1/read-state') && method === 'PUT') {
          currentReadSeq = JSON.parse(String(init?.body)).through_global_seq
          return json(200, {
            ...REVIEW_RUN.read_state,
            last_read_global_seq: currentReadSeq,
            is_unread: currentReadSeq < 4,
          })
        }
        if (url.endsWith('/run-now') && method === 'POST') {
          return json(200, { ...REVIEW_RUN, id: 'manual-run', trigger: 'manual', status: 'queued' })
        }
        if (url.endsWith('/pause') && method === 'POST') {
          currentAutomationStatus = 'paused'
          return json(200, { ...currentAutomation, status: 'paused' })
        }
        if (url.endsWith('/resume') && method === 'POST') {
          currentAutomationStatus = 'active'
          return json(200, currentAutomation)
        }
        if (url.endsWith('/automations/instructions/improve') && method === 'POST') {
          return json(200, {
            instruction:
              'Review this week’s cash flow, flag material budget variances, and return a concise action summary.',
          })
        }
        if (url.endsWith('/00000000-0000-4000-8000-000000000101') && method === 'DELETE')
          return json(204)
        if (url.endsWith('/automations') && method === 'POST') return json(201, AUTOMATION)
        if (url.endsWith('/00000000-0000-4000-8000-000000000101') && method === 'PATCH') {
          return json(200, currentAutomation)
        }
        throw new Error(`Unhandled request: ${method} ${url}`)
      })
    )
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('updates model settings inline from the connected Model/Effort menu', async () => {
    renderDetailPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Model' }))
    const modelNav = screen
      .getAllByRole('button')
      .find((el) => el.getAttribute('aria-expanded') != null && el.textContent?.includes('Model'))
    expect(modelNav).toBeTruthy()
    fireEvent.click(modelNav!)
    fireEvent.click(await screen.findByRole('button', { name: 'DeepSeek V4.1 Flash' }))

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101'),
        expect.objectContaining({
          method: 'PATCH',
          body: expect.stringContaining('deepseek-flash-effort-high'),
        })
      )
    })
    expect(screen.queryByRole('heading', { name: 'Edit automation' })).not.toBeInTheDocument()
  })

  it('keeps the detail shell mounted while cached list data refreshes', async () => {
    renderDetailPage({ seedList: true })

    expect(screen.queryByText('Loading automation…')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: AUTOMATION.name })).toBeInTheDocument()
    expect((await screen.findAllByText('Weekdays at 9:00 AM')).length).toBeGreaterThan(0)
  })

  it('renders Automation memory entries as a visible bulleted list', async () => {
    renderDetailPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Automation memory' }))
    expect(await screen.findByRole('list')).toHaveClass('list-disc')
    expect(screen.getByText('Retrieved weekly spending summary.')).toBeInTheDocument()
  })

  it('collapses and expands the automation memory panel', async () => {
    renderDetailPage()

    const toggle = await screen.findByRole('button', { name: 'Automation memory' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Retrieved weekly spending summary.')).not.toBeInTheDocument()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByText('Retrieved weekly spending summary.')).toBeInTheDocument()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Retrieved weekly spending summary.')).not.toBeInTheDocument()
  })

  it('shows one editable Instruction without a hidden template panel', async () => {
    renderDetailPage()

    expect(await screen.findByRole('textbox', { name: 'Instruction' })).toHaveValue(
      AUTOMATION.instruction
    )
    expect(screen.queryByText('Dream template')).not.toBeInTheDocument()
  })

  it('reuses the session unread indicator for previous runs', async () => {
    currentReadSeq = 4
    const rendered = renderDetailPage()

    await screen.findByRole('heading', { name: 'Previous runs' })
    expect(screen.queryByLabelText('Unread run')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Read run')).not.toBeInTheDocument()

    rendered.unmount()
    currentReadSeq = 0
    renderDetailPage()

    expect(await screen.findByLabelText('Unread run')).toHaveClass(
      'size-1.5',
      'rounded-full',
      'bg-blue-500'
    )
  })

  it('changes the detail action from pause to resume after pausing', async () => {
    renderDetailPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }))

    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101/pause'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    expect(await screen.findByRole('button', { name: 'Resume' })).toBeInTheDocument()
  })

  it('shows a loading failure instead of claiming there is no run history', async () => {
    runsUnavailable = true
    renderDetailPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load previous runs.')
    expect(screen.queryByText('No runs yet')).not.toBeInTheDocument()
    runsUnavailable = false
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Unread run')).toBeInTheDocument()
  })

  it('opens a previous run without marking an unloaded chat as read', async () => {
    renderDetailPage()
    const indicator = await screen.findByLabelText('Unread run')
    fireEvent.click(indicator.closest('button')!)
    expect(await screen.findByText('Chat loading')).toBeInTheDocument()
    expect(currentReadSeq).toBe(0)
    expect(
      vi
        .mocked(fetch)
        .mock.calls.some(
          ([url, init]) => String(url).includes('/read-state') && init?.method === 'PUT'
        )
    ).toBe(false)
  })

  it('marks previous runs read and refreshes the session unread projection', async () => {
    renderDetailPage()
    await screen.findByLabelText('Unread run')
    await screen.findByLabelText('1 unread run')
    const sessionListInvalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, sessionListInvalidated, {
      once: true,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Mark all runs as read' }))

    await waitFor(() => expect(screen.queryByLabelText('Unread run')).not.toBeInTheDocument())
    await waitFor(() => expect(screen.queryByLabelText('1 unread run')).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Mark all runs as read' })).toBeDisabled()
    expect(currentReadSeq).toBe(4)
    expect(sessionListInvalidated).toHaveBeenCalledOnce()
  })

  it('identifies unread runs on the automation roster without a separate review queue', async () => {
    renderPage()

    expect(
      await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    ).toHaveTextContent('Monday cash-flow brief')
    expect(screen.getAllByText(/Weekdays at 9:00 AM/).length).toBeGreaterThan(0)
    expect(screen.queryByText('Review queue')).not.toBeInTheDocument()
    expect(await screen.findByLabelText('1 unread run')).toBeInTheDocument()
  })

  it('shows which other task owns five unread runs while the selected task is already read', async () => {
    const otherId = '00000000-0000-4000-8000-000000000201'
    additionalAutomations = [
      { ...AUTOMATION, id: otherId, name: 'Weekly review', status: 'paused' },
    ]
    currentReadSeq = 4
    unreadCountOverride = { [otherId]: 5 }
    renderDetailPage()

    expect(await screen.findByLabelText('5 unread runs')).toBeInTheDocument()
    expect(screen.getByTestId(`automation-card-${otherId}`)).toHaveTextContent('5 unread')
    expect(screen.getByTestId(`automation-card-${AUTOMATION.id}`)).not.toHaveTextContent('unread')
    expect(screen.queryByLabelText('Unread run')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Mark all runs as read' })).toBeDisabled()
  })

  it('runs, pauses, edits, and deletes an automation through the public endpoints', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')

    const sessionListInvalidated = vi.fn()
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, sessionListInvalidated, {
      once: true,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Run Monday cash-flow brief now' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101/run-now'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    await waitFor(() => expect(sessionListInvalidated).toHaveBeenCalledOnce())

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101/pause'),
        expect.objectContaining({ method: 'POST' })
      )
    })
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Resume' }))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101/resume'),
        expect.objectContaining({ method: 'POST' })
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Monday cash-flow brief' }))
    const nameInput = await screen.findByTestId('automation-name')
    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation capabilities' }))
    expect(await screen.findByLabelText('Enable Ledger read')).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    fireEvent.change(nameInput, { target: { value: 'Updated cash-flow brief' } })
    fireEvent.click(screen.getByTestId('automation-save'))
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101'),
        expect.objectContaining({
          method: 'PATCH',
          body: expect.stringContaining('Updated cash-flow brief'),
        })
      )
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Close automation details' }))
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete automation' }))
    const deletion = toastMocks.success.mock.calls.find(
      ([message]) => message === 'Automation deleted'
    )?.[1]
    expect(deletion.cancel.props.children).toBe('Undo')
    act(() => deletion.onAutoClose())
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining('/automations/00000000-0000-4000-8000-000000000101'),
        expect.objectContaining({ method: 'DELETE' })
      )
    })
  })

  it('undo keeps the original automation without deleting or recreating it', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete automation' }))
    expect(
      screen.queryByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    ).not.toBeInTheDocument()
    const options = toastMocks.success.mock.calls.find(
      ([message]) => message === 'Automation deleted'
    )?.[1]
    act(() => options.cancel.props.onClick())
    act(() => options.onAutoClose())
    expect(
      screen.getByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    ).toBeInTheDocument()
    expect(vi.mocked(fetch).mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
  })

  it('uses capability selection as the access decision when creating an automation', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))

    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Friday budget review' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Review the ledger and leave a concise budget note.' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation skills' }))
    fireEvent.click(await screen.findByLabelText('Use Budget review'))
    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation capabilities' }))
    const ledgerCapability = await screen.findByLabelText('Enable Ledger read')
    expect(ledgerCapability).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText('Suggested')).toBeInTheDocument()
    fireEvent.click(ledgerCapability)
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
        },
      },
      execution_config: {
        skill_ids: ['budget-review'],
        enabled_tool_names: ['ledger_read'],
      },
    })
    expect(JSON.parse(String(createCall?.[1]?.body))).not.toHaveProperty('grants')
  })

  it('improves an instruction with the selected Automation model and access context', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))

    fireEvent.change(await screen.findByTestId('automation-instruction'), {
      target: { value: 'Review my weekly spending.' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation skills' }))
    fireEvent.click(await screen.findByLabelText('Use Budget review'))
    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation capabilities' }))
    fireEvent.click(await screen.findByLabelText('Enable Ledger read'))
    fireEvent.click(screen.getByRole('button', { name: 'Improve for you' }))

    await waitFor(() => {
      expect(screen.getByTestId('automation-instruction')).toHaveValue(
        'Review this week’s cash flow, flag material budget variances, and return a concise action summary.'
      )
    })
    const improveCall = vi
      .mocked(fetch)
      .mock.calls.find(
        ([url, init]) =>
          String(url).endsWith('/automations/instructions/improve') && init?.method === 'POST'
      )
    expect(JSON.parse(String(improveCall?.[1]?.body))).toMatchObject({
      instruction: 'Review my weekly spending.',
      enabled_tool_names: ['ledger_read'],
      skill_ids: ['budget-review'],
    })
  })

  it('shows and preserves an advanced trigger while editing other settings', async () => {
    const advancedTriggers = {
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
    }
    currentAutomation = {
      ...AUTOMATION,
      triggers: advancedTriggers,
      trigger_summary: 'When a transaction description contains Apple',
    }
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Monday cash-flow brief' }))

    expect(await screen.findByRole('combobox', { name: 'Trigger type' })).toHaveTextContent(
      'Transaction'
    )
    expect(screen.getByRole('button', { name: 'Transaction filter field' })).toHaveTextContent(
      'Description'
    )
    expect(screen.getByRole('button', { name: 'Transaction filter operator' })).toHaveTextContent(
      'contains'
    )
    expect(screen.getByLabelText('Transaction filter value')).toHaveValue('Apple')
    expect(screen.queryByTestId('automation-cron')).not.toBeInTheDocument()
    fireEvent.change(screen.getByTestId('automation-name'), {
      target: { value: 'Updated event watch' },
    })
    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      const patchCall = vi
        .mocked(fetch)
        .mock.calls.find(
          ([url, init]) =>
            String(url).endsWith('/automations/00000000-0000-4000-8000-000000000101') &&
            init?.method === 'PATCH'
        )
      expect(JSON.parse(String(patchCall?.[1]?.body))).toMatchObject({
        name: 'Updated event watch',
        triggers: advancedTriggers,
      })
    })
  })

  it('adds another transaction filter and saves the conditions as an AND group', async () => {
    currentAutomation = {
      ...AUTOMATION,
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
      trigger_summary: 'When a transaction description contains Apple',
    }
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Monday cash-flow brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Monday cash-flow brief' }))
    const addFilterButton = await screen.findByRole('button', { name: 'Add transaction filter' })
    fireEvent.click(addFilterButton)
    expect(addFilterButton).toHaveAttribute('data-state', 'open')
    fireEvent.click(await screen.findByRole('button', { name: 'Amount' }))

    const filterFields = screen.getAllByRole('button', { name: 'Transaction filter field' })
    expect(filterFields).toHaveLength(2)
    expect(filterFields[1]).toHaveTextContent('Amount')
    const filterValues = screen.getAllByLabelText('Transaction filter value')
    fireEvent.change(filterValues[1], { target: { value: '9007199254740993.01' } })
    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      const patchCall = vi
        .mocked(fetch)
        .mock.calls.find(
          ([url, init]) =>
            String(url).endsWith('/automations/00000000-0000-4000-8000-000000000101') &&
            init?.method === 'PATCH'
        )
      expect(JSON.parse(String(patchCall?.[1]?.body))).toMatchObject({
        triggers: {
          version: 1,
          root: {
            kind: 'event',
            condition: {
              op: 'and',
              children: [
                {
                  op: 'compare',
                  field: 'description',
                  operator: 'contains',
                  value: 'Apple',
                },
                {
                  op: 'compare',
                  field: 'amount',
                  operator: 'eq',
                  value: '9007199254740993.01',
                },
              ],
            },
          },
        },
      })
    })
  })

  it('hydrates a legacy Saturday cron as a structured schedule with its time', async () => {
    currentAutomation = {
      ...AUTOMATION,
      name: 'Saturday social brief',
      triggers: {
        version: 1,
        root: {
          kind: 'schedule',
          schedule: {
            kind: 'cron',
            expression: '0 9 * * 6',
            timezone: 'Asia/Hong_Kong',
          },
        },
      },
      trigger_summary: 'Saturdays at 9:00 AM',
    }
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')

    fireEvent.click(screen.getByRole('button', { name: 'Actions for Saturday social brief' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Saturday social brief' }))

    expect(await screen.findByRole('button', { name: 'Schedule interval' })).toHaveTextContent(
      'Saturday'
    )
    expect(screen.getByRole('combobox', { name: 'Schedule time' })).toHaveTextContent('9AM')
    expect(screen.queryByText('custom schedule')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Custom cron expression')).not.toBeInTheDocument()

    fireEvent.click(screen.getByTestId('automation-save'))

    await waitFor(() => {
      const patchCall = vi
        .mocked(fetch)
        .mock.calls.find(
          ([url, init]) =>
            String(url).endsWith('/automations/00000000-0000-4000-8000-000000000101') &&
            init?.method === 'PATCH'
        )
      expect(JSON.parse(String(patchCall?.[1]?.body))).toMatchObject({
        triggers: {
          version: 1,
          root: {
            kind: 'schedule',
            schedule: {
              kind: 'interval',
              every: 1,
              unit: 'week',
              days_of_week: [6],
              local_time: '09:00',
              timezone: 'Asia/Hong_Kong',
            },
          },
        },
      })
    })
  })

  it('does not expose schedule controls for a compound trigger', async () => {
    currentAutomation = {
      ...AUTOMATION,
      trigger_summary: 'Weekdays at 9:00 AM after a matching transaction',
      triggers: {
        version: 1,
        root: {
          op: 'and',
          window_seconds: 3600,
          children: [
            AUTOMATION.triggers.root,
            {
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
          ],
        },
      },
    }

    renderDetailPage()

    expect(
      await screen.findByText('Weekdays at 9:00 AM after a matching transaction')
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Repeat schedule')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Schedule time')).not.toBeInTheDocument()
  })

  it('creates a one-time schedule with an ISO run time and IANA timezone', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))
    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Quarter close reminder' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Prepare a short quarter-close briefing.' },
    })
    fireEvent.click(screen.getByRole('combobox', { name: 'Trigger type' }))
    fireEvent.click(await screen.findByRole('option', { name: 'One time' }))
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
      expect(new Date(body.triggers.root.schedule.run_at).toISOString()).toBe(
        body.triggers.root.schedule.run_at
      )
      expect(new Date(body.triggers.root.schedule.run_at).getTime()).toBeGreaterThan(Date.now())
    })
  })

  it('creates an automation with an explicitly selected domain capability and no skill', async () => {
    renderPage()
    await screen.findByTestId('automation-card-00000000-0000-4000-8000-000000000101')
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    fireEvent.click(await screen.findByTestId('automation-manual-create-open'))
    fireEvent.change(await screen.findByTestId('automation-name'), {
      target: { value: 'Travel budget watch' },
    })
    fireEvent.change(screen.getByTestId('automation-instruction'), {
      target: { value: 'Build a fresh travel budget and explain material changes.' },
    })

    fireEvent.click(screen.getByRole('combobox', { name: 'Select automation capabilities' }))
    const capabilitySearchInput = await screen.findByLabelText('Find a capability')
    fireEvent.change(capabilitySearchInput, {
      target: { value: 'travel' },
    })
    expect(screen.queryByLabelText('Enable Ledger read')).not.toBeInTheDocument()
    fireEvent.click(await screen.findByLabelText('Enable Travel budget builder'))
    fireEvent.change(capabilitySearchInput, { target: { value: '' } })
    await waitFor(() => {
      const capabilityOptions = screen
        .getAllByRole('button')
        .filter((button) => button.getAttribute('aria-label')?.startsWith('Enable '))
      expect(capabilityOptions[0]).toHaveAccessibleName('Enable Travel budget builder')
    })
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
      })
      expect(JSON.parse(String(createCall?.[1]?.body))).not.toHaveProperty('grants')
    })
  })
})
