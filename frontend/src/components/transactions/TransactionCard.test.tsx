import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { TransactionCard } from './TransactionCard'

vi.mock('./api', () => ({
  useDeleteTransaction: () => ({ mutateAsync: vi.fn() }),
}))

vi.mock('../subscriptions/SubscriptionBrandMark', () => ({
  SubscriptionBrandMark: () => <span data-subscription-brand-mark />,
}))

describe('TransactionCard category identity', () => {
  it('renders the resolved category icon on the light-blue rounded-square mark', () => {
    const { container } = render(
      <TransactionCard
        transaction={{
          id: 'tx-category-mark',
          type: 'expense',
          amount: 68,
          currency: 'HKD',
          amount_base: 68,
          reporting_currency: 'HKD',
          description: 'Coffee',
          date: '2026-08-25',
          source_account: 'HSBC',
          source_account_id: 'acc-1',
          destination_account: '',
          destination_account_id: null,
          category_name: 'Dining',
          tags: [],
        }}
      />
    )

    const categoryMark = container.querySelector('[data-transaction-category-mark]')
    expect(categoryMark).toHaveClass('size-6', 'rounded-md', 'bg-[#EEF3F6]')
    expect(categoryMark?.querySelector('svg')).toHaveClass('text-[#4B6F86]')
    expect(categoryMark?.querySelector('svg')).toHaveAttribute('width', '12')
  })

  it.each([
    ['transfer', 'transfer', { type: 'transfer' }, 'bg-[#EEF2F8]', 'text-[#506B95]'],
    [
      'FX exchange',
      'transfer',
      { type: 'expense', entry_kind: 'fx_exchange' },
      'bg-[#EEF2F8]',
      'text-[#506B95]',
    ],
    [
      'reconciliation',
      'reconciliation',
      { type: 'expense', entry_kind: 'reconciliation' },
      'bg-[#F3F1EA]',
      'text-[#7A6E4F]',
    ],
    [
      'installment charge',
      'installment',
      { type: 'expense', entry_kind: 'installment_charge' },
      'bg-[#F3EFF7]',
      'text-[#766887]',
    ],
    [
      'installment adjustment',
      'installment',
      { type: 'expense', entry_kind: 'installment_adjustment' },
      'bg-[#F3EFF7]',
      'text-[#766887]',
    ],
  ] as const)(
    'renders the %s mark in the shared rounded-square geometry',
    (label, markKind, variant, bg, ink) => {
      const { container } = render(
        <TransactionCard
          transaction={{
            id: `tx-${label}`,
            amount: 68,
            currency: 'HKD',
            amount_base: 68,
            reporting_currency: 'HKD',
            description: label,
            date: '2026-08-25',
            source_account: 'HSBC',
            source_account_id: 'acc-1',
            destination_account: label === 'transfer' ? 'Savings' : '',
            destination_account_id: label === 'transfer' ? 'acc-2' : null,
            category_name: null,
            tags: [],
            ...variant,
          }}
        />
      )

      const mark = container.querySelector(`[data-transaction-special-mark="${markKind}"]`)
      expect(mark).toHaveClass('size-6', 'rounded-md', bg, ink)
      expect(mark?.querySelector('svg')).toHaveAttribute('width', '12')
    }
  )
})
