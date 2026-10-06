import { confirmCsvImportCategories, uploadCsvImport } from '@/features/csv-import/api'
import { makeSession } from '@/features/csv-import/storyMocks'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useEffect, useState } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OnboardingPage } from './OnboardingPage'
import { onboardingApi } from './api'

const mocks = vi.hoisted(() => ({
  updateState: vi.fn(),
  updateProfile: vi.fn(),
  uploadAvatar: vi.fn(),
  logout: vi.fn(),
  flowMounts: 0,
}))

const state = {
  status: 'in_progress' as const,
  currentStep: 'source' as const,
  version: 1,
  draft: {
    preferred_name: 'Ada',
  },
  createdAt: '2026-09-03T00:00:00Z',
  updatedAt: null,
  completedAt: null,
  completionEntityIdsByType: {},
  initialHealthSnapshot: null,
}

vi.mock('./OnboardingGate', () => ({
  useOnboarding: () => {
    const [currentState, setCurrentState] = useState<Record<string, unknown>>(state)
    return {
      state: currentState,
      updateState: (nextState: Record<string, unknown>) => {
        mocks.updateState(nextState)
        setCurrentState(nextState)
      },
    }
  },
}))
vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: {
      id: 'user-1',
      username: 'ada@example.com',
      displayName: 'Ada',
      avatarUrl: null,
      timezone: 'Asia/Hong_Kong',
    },
    updateProfile: mocks.updateProfile,
    uploadAvatar: mocks.uploadAvatar,
    logout: mocks.logout,
  }),
}))
vi.mock('./api', () => ({
  onboardingApi: { saveDraft: vi.fn(), complete: vi.fn() },
}))
vi.mock('@/features/csv-import/api', () => ({
  confirmCsvImportAccounts: vi.fn(),
  confirmCsvImportCategories: vi.fn(),
  getCsvImport: vi.fn(),
  uploadCsvImport: vi.fn(),
}))
vi.mock('@/features/csv-import/CsvImportReviewWorkspace', () => ({
  CsvImportReviewWorkspace: () => null,
}))
vi.mock('@/features/csv-import/CsvImportWorkspace', () => ({
  CsvImportWorkspace: () => null,
}))
vi.mock('./CsvOnboardingFlow', () => ({
  CsvOnboardingFlow: (props: {
    initialStep: string
    prefill: { preferredName?: string; timezone?: string }
    onCheckpoint: (
      step: string,
      values: Record<string, unknown>,
      prefill?: Record<string, unknown>
    ) => Promise<void>
    onAnalyzeCsv: (file: File) => Promise<unknown>
    onConfirmCsvCategories: (payload: {
      source: 'csv' | 'strategy'
      strategyId: string | null
      tree: Record<string, unknown>[]
    }) => Promise<unknown>
    onComplete: (values: Record<string, unknown>) => Promise<void>
    onEnterApp: () => void
    onLogout: () => Promise<void>
  }) => {
    const [analyzedPrefill, setAnalyzedPrefill] = useState<Record<string, unknown> | null>(null)
    useEffect(() => {
      mocks.flowMounts += 1
    }, [])

    return (
      <div>
        <button type="button" onClick={() => void props.onLogout()}>
          log out
        </button>
        <span data-testid="initial-step">{props.initialStep}</span>
        <span data-testid="preferred-name">{props.prefill.preferredName}</span>
        <span data-testid="timezone">{props.prefill.timezone}</span>
        <span data-testid="analyzed-prefill">{JSON.stringify(analyzedPrefill)}</span>
        <button
          type="button"
          onClick={() =>
            void props.onConfirmCsvCategories({
              source: 'strategy',
              strategyId: 'balanced',
              tree: [{ name: 'Housing', category_type: 'expense', children: [] }],
            })
          }
        >
          confirm category strategy
        </button>
        <button
          type="button"
          onClick={() =>
            void props.onCheckpoint('manual-account', {
              source: 'manual',
              preferredName: 'Ada',
              timezone: 'America/New_York',
              reportingCurrency: 'HKD',
              averageMonthlyIncome: '50,000',
              averageMonthlyExpenses: '28,000',
              incomeStability: 'stable',
              accounts: [
                {
                  name: 'Cash',
                  accountType: 'asset',
                  currencyCode: 'HKD',
                  cardNetwork: 'generic',
                  cardColor: 'pine',
                  cardArtId: 'cardentify:487:1040',
                },
              ],
              categories: [],
              categoryTree: [],
            })
          }
        >
          checkpoint
        </button>
        <button
          type="button"
          onClick={() => {
            void props.onAnalyzeCsv(new File(['date,amount'], 'ledger.csv')).then((prefill) => {
              setAnalyzedPrefill(prefill as Record<string, unknown>)
              return props.onCheckpoint(
                'accounts',
                {
                  source: 'csv',
                  preferredName: 'Ada',
                  timezone: props.prefill.timezone,
                  reportingCurrency: 'HKD',
                  averageMonthlyIncome: '',
                  averageMonthlyExpenses: '',
                  incomeStability: '',
                  accounts: [],
                  categories: [],
                  categoryTree: [],
                },
                prefill as Record<string, unknown>
              )
            })
          }}
        >
          upload CSV
        </button>
        <button
          type="button"
          onClick={() =>
            void props.onComplete({
              source: 'manual',
              preferredName: 'Ada',
              timezone: 'America/New_York',
              profilePhoto: null,
              reportingCurrency: 'HKD',
              averageMonthlyIncome: '50000',
              averageMonthlyExpenses: '28000',
              incomeStability: 'stable',
              accounts: [
                {
                  name: 'Cash',
                  accountType: 'asset',
                  currencyCode: 'HKD',
                  cardNetwork: 'generic',
                  cardColor: 'pine',
                },
              ],
              categories: [],
              categoryTree: [],
            })
          }
        >
          complete onboarding
        </button>
        <button type="button" onClick={props.onEnterApp}>
          enter Vestry
        </button>
      </div>
    )
  },
}))

describe('OnboardingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    const values = new Map<string, string>()
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        get length() {
          return values.size
        },
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => values.set(key, value),
        removeItem: (key: string) => values.delete(key),
        key: (index: number) => [...values.keys()][index] ?? null,
      },
    })
    mocks.flowMounts = 0
    vi.mocked(onboardingApi.saveDraft).mockResolvedValue({
      ...state,
      currentStep: 'manual-account',
      version: 2,
    })
  })

  it('resumes a retired source step at blank account setup and persists canonical draft fields', async () => {
    render(
      <MemoryRouter>
        <OnboardingPage />
      </MemoryRouter>
    )

    expect(screen.getByTestId('initial-step')).toHaveTextContent('manual-account')
    expect(screen.getByTestId('preferred-name')).toHaveTextContent('Ada')
    expect(screen.getByTestId('timezone')).toHaveTextContent('Asia/Hong_Kong')
    fireEvent.click(screen.getByRole('button', { name: 'checkpoint' }))

    await waitFor(() =>
      expect(onboardingApi.saveDraft).toHaveBeenCalledWith(
        'manual-account',
        expect.objectContaining({
          preferred_name: 'Ada',
          reporting_currency: 'HKD',
          average_monthly_take_home_income: '50000',
        }),
        1
      )
    )
    expect(mocks.updateState).toHaveBeenCalled()
    expect(mocks.updateProfile).toHaveBeenCalledWith({
      username: 'ada@example.com',
      displayName: 'Ada',
      avatarUrl: null,
      timezone: 'America/New_York',
    })
    expect(mocks.updateProfile.mock.invocationCallOrder[0]).toBeLessThan(
      vi.mocked(onboardingApi.saveDraft).mock.invocationCallOrder[0]
    )
    expect(window.localStorage.getItem('vestry:account-card-art:onboarding:user-1:Cash')).toBe(
      'cardentify:487:1040'
    )
  })

  it('waits for the shared logout before returning to login without completing onboarding', async () => {
    let finishLogout!: () => void
    mocks.logout.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finishLogout = resolve
        })
    )
    render(
      <MemoryRouter initialEntries={['/onboarding']}>
        <Routes>
          <Route path="/onboarding" element={<OnboardingPage />} />
          <Route path="/login" element={<p>Login page</p>} />
        </Routes>
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'log out' }))
    expect(mocks.logout).toHaveBeenCalledOnce()
    expect(screen.queryByText('Login page')).not.toBeInTheDocument()
    expect(onboardingApi.saveDraft).not.toHaveBeenCalled()
    expect(onboardingApi.complete).not.toHaveBeenCalled()
    finishLogout()
    expect(await screen.findByText('Login page')).toBeVisible()
  })

  it('keeps the production flow mounted when an uploaded CSV session arrives', async () => {
    vi.mocked(uploadCsvImport).mockResolvedValue({
      ...makeSession({ id: 'uploaded-onboarding-session' }),
      filename: 'ledger.csv',
      status: 'ready',
      cash_flow_summary: {
        availability: 'available',
        reporting_currency: 'HKD',
        period_start: '2026-01-01',
        period_end: '2026-06-30',
        complete_months: ['2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06'],
        average_monthly_income: '48600.00',
        average_monthly_spending: '31240.00',
        income_stability: 'stable',
        coefficient_of_variation: '0.1000',
        source_rows: 700,
        included_rows: 700,
        converted_rows: 100,
        omitted_rows: 0,
        method: 'complete_calendar_months_daily_historical_fx_v1',
      },
    })
    vi.mocked(onboardingApi.saveDraft).mockResolvedValue({
      ...state,
      currentStep: 'accounts',
      version: 2,
      draft: {
        ...state.draft,
        source: 'csv',
        csv_import_session_id: 'uploaded-onboarding-session',
      },
    })

    render(
      <MemoryRouter>
        <OnboardingPage />
      </MemoryRouter>
    )

    expect(mocks.flowMounts).toBe(1)
    fireEvent.click(screen.getByRole('button', { name: 'upload CSV' }))

    await waitFor(() => expect(uploadCsvImport).toHaveBeenCalledOnce())
    expect(vi.mocked(uploadCsvImport).mock.calls[0].slice(1)).toEqual([true, undefined, true])
    await waitFor(() => expect(onboardingApi.saveDraft).toHaveBeenCalledOnce())
    await waitFor(() => expect(mocks.flowMounts).toBe(1))
    expect(screen.getByTestId('analyzed-prefill')).toHaveTextContent(
      '"averageMonthlyIncome":"48600.00"'
    )
    expect(screen.getByTestId('analyzed-prefill')).toHaveTextContent('"reportingCurrency":"HKD"')
  })

  it('confirms a selected category strategy through the CSV import contract', async () => {
    const uploaded = {
      ...makeSession({ id: 'strategy-session' }),
      filename: 'ledger.csv',
      status: 'ready' as const,
    }
    vi.mocked(uploadCsvImport).mockResolvedValue(uploaded)
    vi.mocked(confirmCsvImportCategories).mockResolvedValue({
      ...uploaded,
      version: uploaded.version + 1,
      entity_setup: {
        accounts_confirmed_at: '2026-09-03T06:53:43Z',
        categories_confirmed_at: '2026-09-03T06:54:00Z',
        category_source: 'strategy',
        strategy_id: 'balanced',
      },
    })

    render(
      <MemoryRouter>
        <OnboardingPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'upload CSV' }))
    await waitFor(() => expect(uploadCsvImport).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'confirm category strategy' }))

    await waitFor(() =>
      expect(confirmCsvImportCategories).toHaveBeenCalledWith('strategy-session', {
        version: uploaded.version,
        source: 'strategy',
        strategy_id: 'balanced',
        tree: [{ name: 'Housing', category_type: 'expense', children: [] }],
      })
    )
  })

  it('holds the completed route on the welcome frame until the user enters Vestry', async () => {
    const completedState = {
      ...state,
      status: 'completed' as const,
      currentStep: null,
      version: 20,
      completedAt: '2026-09-03T06:05:30Z',
      initialHealthSnapshot: { metrics: {}, source_legend: {} },
    }
    vi.mocked(onboardingApi.complete).mockResolvedValue({
      state: completedState,
      entityIdsByType: { accounts: ['created-cash'] },
      healthSnapshot: completedState.initialHealthSnapshot,
      idempotentRetry: false,
    })
    window.localStorage.setItem('vestry_getting_started_v2:user-1', '{"dismissed":true}')
    window.localStorage.setItem('vestry_first_entry_welcome_v1:user-1', '1')
    window.localStorage.setItem('vestry_active_session:user-1', 'old-session')
    window.localStorage.setItem('vestry_chat_draft:old-session:user-1', 'unfinished')
    window.localStorage.setItem('vestry:active-csv-import', 'old-import')
    window.localStorage.setItem(
      'vestry:account-card-art:onboarding:user-1:Cash',
      'cardentify:487:1040'
    )

    render(
      <MemoryRouter>
        <OnboardingPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'complete onboarding' }))

    await waitFor(() => expect(onboardingApi.complete).toHaveBeenCalledWith(1))
    expect(mocks.updateProfile).toHaveBeenCalledWith(
      expect.objectContaining({ timezone: 'America/New_York' })
    )
    await waitFor(() => expect(mocks.updateState).toHaveBeenCalledWith(completedState))
    expect(window.localStorage.getItem('vestry:account-card-color:created-cash')).toBe('pine')
    expect(window.localStorage.getItem('vestry:account-card-art:created-cash')).toBe(
      'cardentify:487:1040'
    )
    expect(window.localStorage.getItem('vestry_onboarding_completion_pending:user-1')).toBe('1')
    expect(window.localStorage.getItem('vestry_getting_started_v2:user-1')).toBeNull()
    expect(window.localStorage.getItem('vestry_first_entry_welcome_v1:user-1')).toBeNull()
    expect(window.localStorage.getItem('vestry_active_session:user-1')).toBeNull()
    expect(window.localStorage.getItem('vestry_chat_draft:old-session:user-1')).toBeNull()
    expect(window.localStorage.getItem('vestry:active-csv-import')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'enter Vestry' }))
    expect(window.localStorage.getItem('vestry_onboarding_completion_pending:user-1')).toBeNull()
  })

  it('stops draft writes after the server reports completed onboarding', async () => {
    const completedState = {
      ...state,
      status: 'completed' as const,
      currentStep: null,
      version: 20,
      completedAt: '2026-09-03T06:05:30Z',
    }
    vi.mocked(onboardingApi.saveDraft).mockResolvedValueOnce(completedState)

    render(
      <MemoryRouter>
        <OnboardingPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'checkpoint' }))

    await waitFor(() => expect(mocks.updateState).toHaveBeenCalledWith(completedState))
    expect(onboardingApi.saveDraft).toHaveBeenCalledOnce()

    fireEvent.click(screen.getByRole('button', { name: 'checkpoint' }))
    expect(onboardingApi.saveDraft).toHaveBeenCalledOnce()
  })
})
