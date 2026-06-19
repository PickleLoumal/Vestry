import type { TransactionResponse } from '@/components/transactions/types'
import type { DreamRunSummary } from '@/hooks/useCuratedMemory'
import type { PaymentOccurrenceItem } from '@/shared/api/paymentOccurrences'
import { describe, expect, it } from 'vitest'
import { buildActivityTimelineDays, getOverviewActivityRange } from './activityTimeline'

function makeTransaction(overrides: Partial<TransactionResponse>): TransactionResponse {
  return {
    id: 'tx-1',
    type: 'expense',
    amount: 100,
    currency: 'HKD',
    amount_base: 100,
    reporting_currency: 'HKD',
    description: 'Lunch',
    date: '2026-06-15',
    source_account: 'HSBC',
    source_account_id: 'acc-1',
    destination_account: '',
    destination_account_id: null,
    category: null,
    category_id: null,
    category_name: null,
    category_path: null,
    tags: ['Daily'],
    ...overrides,
  }
}

function makePayment(overrides: Partial<PaymentOccurrenceItem>): PaymentOccurrenceItem {
  return {
    source_type: 'subscription',
    source_id: 'sub-1',
    occurrence_date: '2026-07-01',
    status: 'due',
    name: 'Netflix',
    amount: 88,
    currency: 'HKD',
    account_id: 'acc-1',
    category_id: 'cat-1',
    tags: ['Fixed'],
    payment_number: null,
    installments_total: null,
    transaction_id: null,
    ...overrides,
  }
}

function makeDreamRun(overrides: Partial<DreamRunSummary>): DreamRunSummary {
  return {
    id: 'dream-1',
    user_id: 'user-1',
    trigger: 'scheduled',
    status: 'completed',
    ops_proposed: 2,
    ops_applied: 1,
    created_at: '2026-06-20T08:00:00Z',
    updated_at: '2026-06-20T08:05:00Z',
    completed_at: '2026-06-20T08:05:00Z',
    ...overrides,
  }
}

describe('activity timeline view model', () => {
  it('defaults to current month start through 30 days ahead', () => {
    expect(getOverviewActivityRange(new Date('2026-06-19T12:00:00'))).toEqual({
      startDate: '2026-06-01',
      endDate: '2026-07-19',
      asOfDate: '2026-06-19',
      budgetMonth: '2026-06',
    })
  })

  it('groups transactions, split payments, and dream runs by day in timeline order', () => {
    const days = buildActivityTimelineDays({
      startDate: '2026-06-01',
      endDate: '2026-07-19',
      today: new Date('2026-06-20T12:00:00'),
      transactions: [
        makeTransaction({ id: 'tx-expense', amount_base: 100 }),
        makeTransaction({ id: 'tx-income', type: 'income', amount_base: 300 }),
        makeTransaction({ id: 'tx-excluded', amount_base: 40, exclude_from_budget: true }),
      ],
      payments: [
        makePayment({
          source_type: 'subscription',
          source_id: 'sub-1',
          occurrence_date: '2026-07-01',
        }),
        makePayment({
          source_type: 'installment',
          source_id: 'inst-1',
          occurrence_date: '2026-06-20',
          payment_number: 2,
          installments_total: 6,
        }),
      ],
      dreamRuns: [makeDreamRun({ id: 'dream-1' })],
    })

    expect(days.map((day) => day.date)).toEqual(['2026-07-01', '2026-06-20', '2026-06-15'])
    expect(days[0]?.subscriptionPayments).toHaveLength(1)
    expect(days[1]?.installmentPayments).toHaveLength(1)
    expect(days[1]?.dreamRuns).toHaveLength(1)
    expect(days[1]?.isToday).toBe(true)
    expect(days[2]?.dailySpend).toBe(100)
  })
})
