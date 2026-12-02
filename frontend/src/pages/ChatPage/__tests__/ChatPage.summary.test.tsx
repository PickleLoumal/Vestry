import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render as testingRender } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const render = (ui: ReactNode) => testingRender(ui, { wrapper: MemoryRouter })

const dataMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  useFinancialReport: vi.fn(),
  useTransactionSummary: vi.fn(),
  useTransactionCategoryBreakdown: vi.fn(),
  useBudgetPlan: vi.fn(),
}))

vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  useNavigate: () => dataMocks.navigate,
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

vi.mock('framer-motion', async (importOriginal) => {
  const actual = await importOriginal<typeof import('framer-motion')>()
  return {
    ...actual,
    useReducedMotion: () => false,
    // biome-ignore lint/style/useNamingConvention: mock must match the framer-motion export.
    AnimatePresence: ({ children }: { children?: ReactNode }) => <>{children}</>,
  }
})

vi.mock('@/components/ui/GradualBlur', () => ({
  default: () => null,
}))

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({
    me: { authenticated: true, id: 'user-1', username: 'jiajun', displayName: 'Alex Chen' },
  }),
}))

vi.mock('@/components/transactions/api', () => ({
  useFinancialReport: dataMocks.useFinancialReport,
  useTransactionSummary: dataMocks.useTransactionSummary,
  useTransactionCategoryBreakdown: dataMocks.useTransactionCategoryBreakdown,
}))

vi.mock('@/shared/api/budgetPlan', () => ({
  useBudgetPlan: dataMocks.useBudgetPlan,
}))

vi.mock('../TranscriptRow', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  TranscriptRow: () => null,
}))

vi.mock('../StructuredStrategistRow', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  StructuredStrategistRow: () => null,
}))

vi.mock('../ChatInput', () => ({
  // biome-ignore lint/style/useNamingConvention: mock must match the component export.
  ChatInput: ({
    input,
    setInput,
  }: {
    input: string
    setInput: (value: string) => void
  }) => (
    <input
      aria-label="chat-input"
      value={input}
      onChange={(event) => setInput((event.target as HTMLInputElement).value)}
    />
  ),
}))

vi.mock('../useChatPageController', async () => {
  const React = await import('react')

  return {
    useChatPageController: () => {
      const [input, setInput] = React.useState('')

      return {
        input,
        setInput,
        modelPreference: 'reasoning',
        setModelPreference: vi.fn(),
        sessionId: 'session-a',
        sessionRefreshTrigger: 0,
        chatHistory: [],
        historyPagination: { hasMore: false, beforeSequence: null, isLoading: false, error: null },
        loadOlderHistory: vi.fn(),
        isProcessing: false,
        isEmptySession: true,
        handleSend: vi.fn(),
        handleScroll: vi.fn(),
        handleSessionSelect: vi.fn(),
        handleNewSession: vi.fn(),
        handleSessionDeleted: vi.fn(),
        handleFactSelect: vi.fn(),
        handleApproveProposalGroup: vi.fn(),
        handleRejectProposalGroup: vi.fn(),
        handleEditProposalGroupItem: vi.fn(),
        handleToolPermissionDecision: vi.fn(),
        handleAskUserQuestionSubmit: vi.fn(),
        messagesEndRef: { current: null },
        tailSpacerRef: { current: null },
        scrollContainerRef: { current: null },
      }
    },
  }
})

import ChatPage from '../ChatPage'
import { buildChatPageSummary } from '../ChatPageSummary'

describe('ChatPage summary', () => {
  let queryClient: QueryClient
  beforeEach(() => {
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-04-08T20:00:00Z'))

    dataMocks.useFinancialReport.mockReturnValue({
      data: {
        metrics: {
          survival_runway: {
            months: 7.5,
            status: 'Safe',
          },
          net_worth: {
            total_assets: 156500.23,
            total_liabilities: 32000,
            net_worth: 124500.23,
            base_currency: 'HKD',
            assets_breakdown: [],
          },
          expense_mtd_month: {
            current_mtd_expense: '3456.78',
            prior_mtd_expense: '2890.65',
          },
        },
      },
      isLoading: false,
      isError: false,
    })

    dataMocks.useTransactionSummary.mockReturnValue({
      data: {
        income: 0,
        expense: 128.5,
        balance: -128.5,
        entries: 2,
        currency: 'HKD',
      },
      isLoading: false,
      isError: false,
    })
    dataMocks.useTransactionCategoryBreakdown.mockReturnValue({
      data: [],
      isLoading: false,
      isError: false,
    })

    dataMocks.useBudgetPlan.mockReturnValue({
      data: {
        month: '2026-04',
        source_type: 'template',
        effective_month: '2026-04',
        total_amount: 10000,
        currency: 'HKD',
        allocated_amount: 0,
        tag_allocated_amount: 0,
        unallocated_amount: 10000,
        spent: 4321.5,
        remaining: 5678.5,
        utilization_pct: 43.215,
        categories: [],
        tags: [],
      },
      isLoading: false,
      isError: false,
    })
  })

  afterEach(() => {
    cleanup()
    queryClient.clear()
    vi.useRealTimers()
  })

  it('displays exact monthly spending, change, net worth and liabilities', () => {
    const { container } = render(
      buildChatPageSummary({
        todaySpent: 0,
        todayCategoryItems: [],
        currentMtdExpense: '90071992547409.93',
        priorMtdExpense: '0.01',
        budgetUtilizationPct: null,
        budgetRemaining: null,
        budgetTotal: null,
        runwayMonths: null,
        runwayState: 'not_depleting',
        netWorth: '90071992547409.91',
        liabilities: '0.00',
        currency: 'HKD',
      })
    )
    expect(container.textContent).toContain('90,071,992,547,409.91 HKD')
    expect(container.textContent).toContain('0.00 HKD')
    expect(container.textContent).toContain('90,071,992,547,409.93 HKD')
    expect(container.textContent).toContain(
      '900,719,925,474,099,200.0% versus the same point last month'
    )
  })

  it('hides the editorial finance summary in the empty chat state', () => {
    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <ChatPage />
      </QueryClientProvider>
    )

    expect(container.textContent).not.toContain("Today you've spent")
    expect(container.textContent).not.toContain('Month to date, spending stands at')
    expect(container.textContent).not.toContain('Income-stable runway stands at')
  })

  it('keeps the summary hidden when there is no usable monthly budget total', () => {
    dataMocks.useBudgetPlan.mockReturnValue({
      data: {
        month: '2026-04',
        source_type: 'empty',
        effective_month: null,
        total_amount: 0,
        currency: 'HKD',
        allocated_amount: 0,
        tag_allocated_amount: 0,
        unallocated_amount: 0,
        spent: 0,
        remaining: 0,
        utilization_pct: 0,
        categories: [],
        tags: [],
      },
      isLoading: false,
      isError: false,
    })

    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <ChatPage />
      </QueryClientProvider>
    )

    expect(container.textContent).not.toContain("Today you've spent")
    expect(container.textContent).not.toContain('Month to date, spending stands at')
    expect(container.textContent).not.toContain('Income-stable runway stands at')
  })
})
