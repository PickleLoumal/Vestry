import { UserApiError } from '@/lib/userClient'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingGate } from './OnboardingGate'
import { OnboardingPage } from './OnboardingPage'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    status: 'authed',
    me: { id: 'user-1', authenticated: true },
  }),
}))

vi.mock('@/pages/ChatPage', async () => {
  const { useEffect } = await vi.importActual<typeof import('react')>('react')

  return {
    default: ({
      fixedSessionId,
      onSessionSettled,
      onInteractionStateChange,
    }: {
      fixedSessionId: string
      onSessionSettled?: () => void
      onInteractionStateChange?: (state: {
        isProcessing: boolean
        hasPendingQuestion: boolean
      }) => void
    }) => {
      useEffect(() => {
        onInteractionStateChange?.({ isProcessing: false, hasPendingQuestion: false })
      }, [onInteractionStateChange])

      return (
        <div data-testid="shared-chat-page">
          {fixedSessionId}
          <button type="button" onClick={onSessionSettled}>
            Settle assistant turn
          </button>
          <button
            type="button"
            onClick={() =>
              onInteractionStateChange?.({ isProcessing: true, hasPendingQuestion: false })
            }
          >
            Set chat busy
          </button>
          <button
            type="button"
            onClick={() =>
              onInteractionStateChange?.({ isProcessing: false, hasPendingQuestion: false })
            }
          >
            Set chat idle
          </button>
          <button
            type="button"
            onClick={() =>
              onInteractionStateChange?.({ isProcessing: false, hasPendingQuestion: true })
            }
          >
            Set pending question
          </button>
        </div>
      )
    },
  }
})

vi.mock('./api', () => ({
  onboardingApi: {
    getState: vi.fn(),
    start: vi.fn(),
    saveDraft: vi.fn(),
    confirm: vi.fn(),
  },
}))

const accountDraft = {
  reporting_currency: 'HKD',
  accounts: [
    {
      draft_id: 'account-1',
      name: 'Everyday account',
      account_type: 'asset',
      subtype: 'checking',
      currency_code: 'HKD',
      opening_balance: 12_000,
      include_net_worth: true,
    },
  ],
}

function stateAt(step: 'accounts' | 'categories', version: number): OnboardingState {
  return {
    status: 'in_progress',
    currentStep: step,
    sessionId: 'onboarding-session-1',
    steps: [
      {
        step: 'profile_goals',
        status: 'confirmed',
        draft: { preferences: {}, goals: [] },
        version: 2,
        confirmedEntityIds: ['goal-1'],
      },
      {
        step: 'accounts',
        status: step === 'accounts' ? 'draft' : 'confirmed',
        draft: accountDraft,
        version,
        confirmedEntityIds: step === 'accounts' ? [] : ['account-1'],
      },
      {
        step: 'categories',
        status: step === 'categories' ? 'draft' : 'pending',
        draft: step === 'categories' ? { categories: [] } : null,
        version: step === 'categories' ? 1 : 0,
        confirmedEntityIds: [],
      },
      {
        step: 'budget',
        status: 'pending',
        draft: null,
        version: 0,
        confirmedEntityIds: [],
      },
    ],
    createdAt: '2026-07-11T00:00:00Z',
    updatedAt: '2026-07-11T00:00:00Z',
    completedAt: null,
  }
}

function budgetState(): OnboardingState {
  const base = stateAt('categories', 5)
  return {
    ...base,
    currentStep: 'budget',
    steps: [
      { ...base.steps[0], status: 'confirmed' },
      { ...base.steps[1], status: 'confirmed', confirmedEntityIds: ['account-1'] },
      {
        ...base.steps[2],
        status: 'confirmed',
        confirmedEntityIds: ['food'],
      },
      {
        step: 'budget',
        status: 'draft',
        version: 2,
        confirmedEntityIds: [],
        draft: {
          month: '2026-07',
          scope: 'from_month',
          currency: 'HKD',
          net_monthly_income: 50_000,
          fixed_monthly_expenses: 18_000,
          total_amount: 35_000,
          allocations: [{ category_id: 'food', amount: 6_000 }],
          tag_allocations: [],
        },
      },
    ],
  }
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/onboarding']}>
        <Routes>
          <Route element={<OnboardingGate />}>
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="/chat" element={<ChatHome />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

function ChatHome() {
  const navigate = useNavigate()
  return (
    <div>
      Chat home
      <button type="button" onClick={() => navigate('/onboarding')}>
        Reopen onboarding
      </button>
    </div>
  )
}

describe('OnboardingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(onboardingApi.getState).mockResolvedValue(stateAt('accounts', 4))
  })

  it('saves inline edits before confirming and advancing the stage', async () => {
    const savedState = stateAt('accounts', 5)
    vi.mocked(onboardingApi.saveDraft).mockResolvedValue(savedState)
    vi.mocked(onboardingApi.confirm).mockResolvedValue({
      state: stateAt('categories', 5),
      confirmedStep: 'accounts',
      createdEntityIds: ['account-1'],
      idempotentRetry: false,
    })
    renderPage()

    fireEvent.change(await screen.findByLabelText('Account name 1'), {
      target: { value: 'Main account' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and continue' }))

    await waitFor(() => {
      expect(onboardingApi.saveDraft).toHaveBeenCalledWith(
        'accounts',
        expect.objectContaining({
          accounts: [expect.objectContaining({ name: 'Main account' })],
        }),
        4
      )
    })
    expect(onboardingApi.confirm).toHaveBeenCalledWith('accounts', 5)
    expect(await screen.findByText('Category preferences')).toBeInTheDocument()
  })

  it('refreshes the structured draft when the shared chat turn settles', async () => {
    const aiUpdated = stateAt('accounts', 5)
    aiUpdated.steps[1] = {
      ...aiUpdated.steps[1],
      draft: {
        ...accountDraft,
        accounts: [{ ...accountDraft.accounts[0], name: 'AI matched savings' }],
      },
    }
    vi.mocked(onboardingApi.getState)
      .mockResolvedValueOnce(stateAt('accounts', 4))
      .mockResolvedValueOnce(aiUpdated)
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Settle assistant turn' }))

    await waitFor(() => expect(onboardingApi.getState).toHaveBeenCalledTimes(2))
    expect(await screen.findByDisplayValue('AI matched savings')).toBeInTheDocument()
  })

  it('refetches the latest draft when a version conflict has no state payload', async () => {
    const latest = stateAt('accounts', 5)
    latest.steps[1] = {
      ...latest.steps[1],
      draft: {
        ...accountDraft,
        accounts: [{ ...accountDraft.accounts[0], name: 'Latest server account' }],
      },
    }
    vi.mocked(onboardingApi.getState)
      .mockResolvedValueOnce(stateAt('accounts', 4))
      .mockResolvedValueOnce(latest)
    vi.mocked(onboardingApi.saveDraft).mockRejectedValue(
      new UserApiError(409, 'Draft was updated', {
        detail: { code: 'draft_version_conflict', current_version: 5 },
      })
    )
    renderPage()
    fireEvent.change(await screen.findByLabelText('Account name 1'), {
      target: { value: 'My local edit' },
    })

    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }))

    await waitFor(() => expect(onboardingApi.getState).toHaveBeenCalledTimes(2))
    expect(await screen.findByDisplayValue('Latest server account')).toBeInTheDocument()
  })

  it('blocks stage confirmation while the onboarding chat has not settled', async () => {
    renderPage()
    const confirm = await screen.findByRole('button', { name: 'Confirm and continue' })
    expect(confirm).toBeEnabled()

    fireEvent.click(screen.getByRole('button', { name: 'Set chat busy' }))

    expect(confirm).toBeDisabled()
    expect(screen.getByLabelText('Account name 1')).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'Set chat idle' }))
    expect(confirm).toBeEnabled()
    expect(screen.getByLabelText('Account name 1')).toBeEnabled()

    fireEvent.click(screen.getByRole('button', { name: 'Set pending question' }))
    expect(confirm).toBeDisabled()
  })

  it('shows an in-place summary after the final step, then opens the app', async () => {
    const current = budgetState()
    const completed: OnboardingState = {
      ...current,
      status: 'completed',
      currentStep: null,
      completedAt: '2026-07-11T03:00:00Z',
      steps: current.steps.map((step) => ({
        ...step,
        status: 'confirmed',
        confirmedEntityIds: step.step === 'budget' ? ['budget-1'] : step.confirmedEntityIds,
      })),
    }
    vi.mocked(onboardingApi.getState).mockResolvedValue(current)
    vi.mocked(onboardingApi.confirm).mockResolvedValue({
      state: completed,
      confirmedStep: 'budget',
      createdEntityIds: ['budget-1'],
      idempotentRetry: false,
    })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: 'Confirm and continue' }))

    expect(await screen.findByText('Vestry now has your starting picture.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open Vestry' }))
    expect(await screen.findByText('Chat home')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Reopen onboarding' }))
    expect(await screen.findByText('Chat home')).toBeInTheDocument()
    expect(screen.queryByText('Vestry now has your starting picture.')).not.toBeInTheDocument()
  })
})
