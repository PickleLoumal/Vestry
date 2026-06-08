import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const dataMocks = vi.hoisted(() => ({
  useQuantDeepscan: vi.fn(),
  useTransactionSummary: vi.fn(),
  useTransactionCategoryBreakdown: vi.fn(),
  useBudgetPlan: vi.fn(),
}))

vi.mock('react-router-dom', () => ({
  useOutletContext: () => ({
    chatHistoryOpen: false,
    setChatHistoryOpen: vi.fn(),
    setChatSessionApi: vi.fn(),
  }),
}))

vi.mock('framer-motion', () => {
  const motion = new Proxy(
    {},
    {
      get:
        () =>
        ({ children, ...props }: { children?: ReactNode }) => <div {...props}>{children}</div>,
    }
  )

  return {
    motion,
    ['AnimatePresence']: ({ children }: { children?: ReactNode }) => <>{children}</>,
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
  useQuantDeepscan: dataMocks.useQuantDeepscan,
  useTransactionSummary: dataMocks.useTransactionSummary,
  useTransactionCategoryBreakdown: dataMocks.useTransactionCategoryBreakdown,
}))

vi.mock('@/shared/api/budgetPlan', () => ({
  useBudgetPlan: dataMocks.useBudgetPlan,
}))

vi.mock('../TranscriptRow', () => ({
  ['TranscriptRow']: () => null,
}))

vi.mock('../StructuredStrategistRow', () => ({
  ['StructuredStrategistRow']: () => null,
}))

vi.mock('../ChatInput', () => ({
  ['ChatInput']: ({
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

describe('ChatPage summary', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-04-08T20:00:00Z'))

    dataMocks.useQuantDeepscan.mockReturnValue({
      data: {
        metrics: {
          ['survival_runway']: {
            months: 7.5,
            status: 'Safe',
          },
          ['net_worth']: {
            ['total_assets']: 156500.23,
            ['total_liabilities']: 32000,
            ['net_worth']: 124500.23,
            ['base_currency']: 'HKD',
            ['assets_breakdown']: [],
          },
          ['expense_mtd_month']: {
            ['current_mtd_expense']: 3456.78,
            ['prior_mtd_expense']: 2890.65,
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
    vi.useRealTimers()
  })

  it('renders the editorial finance summary when real summary metrics are available', () => {
    const { container } = render(<ChatPage />)

    expect(container.textContent).toContain(
      "Today you've spent HK$128.50. Month to date, spending stands at HK$3,456.78, 19.6% versus the same point last month, with 43.2% of this month's budget used and HK$5,678.50 remaining.Income-stable runway stands at 7.5 months; net worth is HK$124,500.23, and liabilities are HK$32,000.00."
    )
  })

  it('omits the budget clause when there is no usable monthly budget total', () => {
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

    const { container } = render(<ChatPage />)

    expect(container.textContent).toContain(
      "Today you've spent HK$128.50. Month to date, spending stands at HK$3,456.78, 19.6% versus the same point last month.Income-stable runway stands at 7.5 months; net worth is HK$124,500.23, and liabilities are HK$32,000.00."
    )
  })
})
