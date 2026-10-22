import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TransactionCard } from './TransactionCard'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import { DEFAULT_ICON_APPEARANCE, saveIconAppearance } from '@/components/icons/iconAppearance'

const deleteTransaction = vi.hoisted(() => vi.fn())
vi.mock('./api', () => ({
  useDeleteTransaction: () => ({ mutateAsync: deleteTransaction }),
}))

vi.mock('../subscriptions/SubscriptionBrandMark', () => ({
  SubscriptionBrandMark: () => <span data-subscription-brand-mark />,
}))

describe('TransactionCard category identity', () => {
  afterEach(() => {
    act(() => saveIconAppearance({ defaults: null, overrides: {} }))
    vi.unstubAllGlobals()
    deleteTransaction.mockReset()
  })

  it('shares the current category appearance with Categories and honors color edits and icon resets', () => {
    saveIconAppearance({ defaults: { ...DEFAULT_ICON_APPEARANCE, mode: 'monochrome' }, overrides: {} })
    const transaction = {
      id: 'tx-category-color', type: 'expense', amount: 68, currency: 'HKD',
      amount_base: 68, reporting_currency: 'HKD', source_account: 'Cash', destination_account: '',
      description: 'Trip', date: '2026-10-18', category_id: 'cat-travel',
      category_path: 'Old group / Old name', category_icon_key: 'vestry:coffee-starbucks-aligned-c02',
    }
    const category = {
      id: 'cat-travel', name: '交通', full_path: '生活 / 交通', type: 'expense', depth: 1,
      is_leaf: true, icon_key: 'vestry:food', color: '#123456',
    }
    const content = (current: typeof category | Omit<typeof category, 'icon_key'> & { icon_key: null }) => <>
      <div data-testid="category-reference">
        <CategoryIconPreview name={current.name} iconKey={current.icon_key} color={current.color} />
      </div>
      <TransactionCard transaction={transaction} category={current} />
    </>
    const { container, rerender } = render(content(category))
    const assertAppearance = (name: string) => {
      const reference = screen.getByTestId('category-reference').querySelector('svg')
      for (const selector of ['[data-transaction-category-mark]', '[data-transaction-category-pill]']) {
        const icon = container.querySelector<SVGElement>(`${selector} svg`)
        expect(icon).toHaveAttribute('data-vestry-icon', name)
        expect(icon?.style.color).toBe(reference?.style.color)
      }
    }
    assertAppearance('food')
    expect(screen.getByTitle('生活 · 交通')).toBeInTheDocument()
    rerender(content({ ...category, icon_key: null, color: '#654321' }))
    assertAppearance('travel')
  })

  it('deletes a reconciliation after confirmation without enabling edits', async () => {
    const onEdit = vi.fn()
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', confirm)
    deleteTransaction.mockResolvedValue({ success: true })
    render(
      <TransactionCard
        transaction={{
          id: 'tx-reconciliation',
          type: 'transfer',
          entry_kind: 'reconciliation',
          amount: 200,
          currency: 'HKD',
          amount_base: 200,
          reporting_currency: 'HKD',
          source_account: 'Reconciliation',
          destination_account: 'Cash account',
          date: '2026-09-13',
          description: 'Balance reconciliation',
        }}
        onEdit={onEdit}
      />
    )

    expect(screen.queryByRole('button', { name: 'Edit transaction' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByText('Balance reconciliation'))
    expect(onEdit).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete transaction' }))
    expect(deleteTransaction).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Delete transaction' }))
    expect(deleteTransaction).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'tx-reconciliation' }))
  })

  it('renders the resolved category icon without a background', () => {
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
          category_icon_key: 'vestry:food',
          tags: [],
        }}
      />
    )

    const categoryMark = container.querySelector('[data-transaction-category-mark]')
    expect(categoryMark).toHaveClass('size-6')
    expect(categoryMark).not.toHaveClass('bg-transaction-icon-surface')
    expect(categoryMark?.querySelector('[data-vestry-icon="food"]')).toHaveAttribute('width', '20')
    expect(container.querySelector('[data-transaction-category-pill] [data-vestry-icon="food"]')).toHaveAttribute('width', '16')
  })

  it.each([
    ['transfer', 'transfer', { type: 'transfer' }, 'bg-blue-soft', 'text-blue-ink'],
    [
      'FX exchange',
      'transfer',
      { type: 'expense', entry_kind: 'fx_exchange' },
      'bg-blue-soft',
      'text-blue-ink',
    ],
    [
      'reconciliation',
      'reconciliation',
      { type: 'expense', entry_kind: 'reconciliation' },
      'bg-amber-soft',
      'text-amber-ink',
    ],
    [
      'installment charge',
      'installment',
      { type: 'expense', entry_kind: 'installment_charge' },
      'bg-purple-soft',
      'text-purple-ink',
    ],
    [
      'installment adjustment',
      'installment_adjustment',
      { type: 'expense', entry_kind: 'installment_adjustment', installment_kind: 'adjustment' },
      'bg-blue-soft',
      'text-blue-ink',
    ],
  ] as const)(
    'renders the %s mark without a colored background',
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
      expect(mark).toHaveClass('size-6')
      expect(mark).not.toHaveClass(bg, ink)
      expect(mark?.querySelector('[data-vestry-icon]')).toHaveAttribute('width', '20')
    }
  )
})
