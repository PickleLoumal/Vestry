import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

const fetchMocks = vi.hoisted(() => ({ customFetch: vi.fn() }))

vi.mock('@/shared/api/fetcher', () => ({ customFetch: fetchMocks.customFetch }))

vi.mock('@/shared/api/generated/endpoints/accounts/accounts', () => ({
  useListAccountsAccountsGet: () => ({ data: { data: [{ id: 'acc-visa', name: 'Visa Gold' }] } }),
}))

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: ({ actions }: { actions?: ReactNode }) => (
    <div data-testid="workspace-header">{actions}</div>
  ),
}))

vi.mock('@/pages/ChatPage/FloatingChatInputDock', () => ({
  FloatingChatInputDock: () => <div data-testid="chat-dock" />,
}))

vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [
        {
          id: 'cat-ai',
          name: 'AI',
          full_path: 'App 订阅 / AI',
          color: '#0F172A',
          is_leaf: true,
        },
        { id: 'cat-books', name: 'Books', full_path: 'Learning / Books', is_leaf: true },
        { id: 'cat-coffee', name: 'Coffee', full_path: 'Food / Coffee', is_leaf: true },
        { id: 'cat-travel', name: 'Travel', full_path: 'Travel', is_leaf: true },
      ],
    },
    isLoading: false,
  }),
}))

vi.mock('../../components/transactions/useTransactionBusinessTags', () => ({
  useTransactionBusinessTags: () => ({
    data: {
      tags: ['Fixed Expenses'],
      total_transactions_with_business_tag: 1,
    },
    isLoading: false,
  }),
  resolveBusinessTagOptions: (payload?: { tags?: string[] } | null) => payload?.tags ?? [],
}))

vi.mock('../../components/transactions', async () => {
  const { Dialog, DialogDescription, DialogTitle } = await import('@/components/ui/dialog')
  const { VestryLightDialogContent } = await import('@/components/ui/VestryLightDialog')
  const { useState } = await import('react')
  const MockTransactionForm = ({
    transaction,
    initialCategoryId,
    initialTag,
    onCancel,
    onCreated,
    onSubmittingChange,
  }: {
    transaction?: { id: string } | null
    initialCategoryId?: string | null
    initialTag?: string | null
    onCancel: () => void
    onCreated: () => void
    onSubmittingChange?: (isSubmitting: boolean) => void
  }) => (
    <div
      data-testid="transaction-form"
      data-mode={transaction ? 'edit' : 'create'}
      data-category-id={initialCategoryId ?? ''}
      data-tag={initialTag ?? ''}
    >
      <DialogTitle className="sr-only">
        {transaction ? 'Edit transaction' : 'New transaction'}
      </DialogTitle>
      <DialogDescription className="sr-only">
        {transaction ? 'Update a transaction.' : 'Add a transaction.'}
      </DialogDescription>
      <button type="button" onClick={onCancel}>
        Close form
      </button>
      <button type="button" onClick={onCreated}>
        Complete form
      </button>
      <button type="button" onClick={() => onSubmittingChange?.(true)}>
        Start submitting
      </button>
    </div>
  )
  return {
    TAG_FILTER_UNTAGGED: '__untagged__',
    TransactionEditorDialog: ({
      open,
      transaction,
      initialCategoryId,
      initialTag,
      onOpenChange,
    }: {
      open: boolean
      transaction?: { id: string } | null
      categories: unknown[]
      initialCategoryId?: string | null
      initialTag?: string | null
      onOpenChange: (open: boolean) => void
    }) => {
      const [submitting, setSubmitting] = useState(false)
      return (
        <Dialog
          open={open}
          onOpenChange={(nextOpen) => {
            if (!nextOpen && submitting) return
            onOpenChange(nextOpen)
          }}
        >
          <VestryLightDialogContent
            onEscapeKeyDown={(event) => {
              if (submitting) event.preventDefault()
            }}
            className="flex h-[480px] min-h-[480px] max-h-[calc(100vh-2rem)] flex-col overflow-visible has-[[data-transaction-type=transfer]]:h-[672px] has-[[data-transaction-type=transfer]]:min-h-[672px]"
          >
            {open ? (
              <MockTransactionForm
                transaction={transaction}
                initialCategoryId={initialCategoryId}
                initialTag={initialTag}
                onCancel={() => onOpenChange(false)}
                onCreated={() => {
                  setSubmitting(false)
                  onOpenChange(false)
                }}
                onSubmittingChange={setSubmitting}
              />
            ) : null}
          </VestryLightDialogContent>
        </Dialog>
      )
    },
    TransactionList: ({
      onEdit,
      onAddTransaction,
      activeTags,
      onTagsChange,
      tagOperator,
      categoryIds,
      categoryOperator,
      accountId,
      dateRange,
      onDateRangeChange,
    }: {
      onEdit: (transaction: { id: string }) => void
      onAddTransaction?: () => void
      activeTags?: string[]
      onTagsChange?: (tags: string[]) => void
      tagOperator?: string
      dateRange?: { start: string; end: string }
      onDateRangeChange?: (range: undefined) => void
      accountId?: string | null
      categoryIds?: string[]
      categoryOperator?: string
    }) => (
      <div>
        <button type="button" onClick={() => onDateRangeChange?.(undefined)}>
          Clear linked date range
        </button>
        <button type="button" onClick={onAddTransaction}>
          Add transaction
        </button>
        <button
          type="button"
          data-active-tags={(activeTags ?? []).join('|')}
          data-account-id={accountId ?? ''}
          data-start-date={dateRange?.start ?? ''}
          data-end-date={dateRange?.end ?? ''}
          data-tag-operator={tagOperator ?? ''}
          data-category-ids={(categoryIds ?? []).join('|')}
          data-category-operator={categoryOperator ?? ''}
          onClick={() => onEdit({ id: 'tx-1' })}
        >
          Open editor
        </button>
        <button type="button" onClick={() => onTagsChange?.(['Fixed Expenses', 'Daily Expenses'])}>
          Apply tag filter
        </button>
      </div>
    ),
    isBalanceReconciliationTransaction: () => false,
  }
})

import { TransactionsPage } from './index'

describe('TransactionsPage', () => {
  it('opens the exact transaction supplied by a View link', async () => {
    fetchMocks.customFetch.mockResolvedValueOnce({ id: 'tx-reviewed', description: 'Reviewed' })
    render(
      <MemoryRouter initialEntries={['/transactions?transaction_id=tx-reviewed']}>
        <TransactionsPage />
      </MemoryRouter>
    )
    await waitFor(() =>
      expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-mode', 'edit')
    )
    expect(fetchMocks.customFetch).toHaveBeenCalledWith(
      '/transactions/tx-reviewed',
      { method: 'GET' },
      expect.any(AbortSignal)
    )
  })
  it('restores the account filter from the URL and clears only that filter', () => {
    render(
      <MemoryRouter initialEntries={['/transactions?account_id=acc-visa&tag=Fixed%20Expenses']}>
        <TransactionsPage />
      </MemoryRouter>
    )
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-account-id',
      'acc-visa'
    )
    expect(screen.getByText('Visa Gold')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear account filter' }))
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-account-id',
      ''
    )
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-active-tags',
      'Fixed Expenses'
    )
  })

  it('constrains the desktop transaction column so its inner list can scroll', () => {
    render(
      <MemoryRouter>
        <TransactionsPage />
      </MemoryRouter>
    )

    const main = screen.getByRole('main', { name: 'Transactions' })
    const transactionColumn = main.querySelector('section')
    const pageRoot = main.closest('.vestry-type-normal')

    expect(pageRoot).not.toBeNull()
    expect(pageRoot).not.toHaveClass('vestry-compact-typography')
    expect(main).toHaveClass('max-w-6xl')
    expect(main).not.toHaveClass('max-w-4xl')
    expect(transactionColumn).toHaveClass('max-w-6xl')
    expect(transactionColumn).toHaveClass('xl:h-full', 'xl:min-h-0')
    expect(transactionColumn?.querySelector('.xl\\:overflow-y-auto')).not.toBeNull()
    expect(screen.queryByTestId('chat-dock')).not.toBeInTheDocument()
  })

  it('reuses the add-transaction form and dialog shell for editing', () => {
    render(
      <MemoryRouter>
        <TransactionsPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Open editor' }))

    expect(screen.getByRole('dialog')).toHaveClass(
      'h-[480px]',
      'min-h-[480px]',
      'has-[[data-transaction-type=transfer]]:h-[672px]',
      'has-[[data-transaction-type=transfer]]:min-h-[672px]',
      'max-w-none',
      'gap-0',
      'p-0'
    )
    expect(screen.getByRole('dialog')).not.toHaveClass(
      'data-[state=open]:zoom-in-95',
      'data-[state=open]:slide-in-from-left-1/2'
    )
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-mode', 'edit')
    expect(screen.getByText('Edit transaction')).toHaveClass('sr-only')
    expect(screen.queryByTestId('transaction-editor')).not.toBeInTheDocument()
  })

  it('opens budget links with category and dates and allows clearing dates independently', () => {
    render(
      <MemoryRouter
        initialEntries={['/transactions?category=cat-ai&start_date=2026-10-01&end_date=2026-10-16']}
      >
        <TransactionsPage />
      </MemoryRouter>
    )
    const list = screen.getByRole('button', { name: 'Open editor' })
    expect(list).toHaveAttribute('data-category-ids', 'cat-ai')
    expect(list).toHaveAttribute('data-start-date', '2026-10-01')
    expect(list).toHaveAttribute('data-end-date', '2026-10-16')
    fireEvent.click(screen.getByRole('button', { name: 'Clear linked date range' }))
    expect(list).toHaveAttribute('data-start-date', '')
    expect(list).toHaveAttribute('data-category-ids', 'cat-ai')
  })

  it('opens manual entry from the journal toolbar without changing the journal layout', () => {
    render(
      <MemoryRouter initialEntries={['/transactions?category=cat-ai']}>
        <TransactionsPage />
      </MemoryRouter>
    )

    const journalMain = screen.getByRole('main', { name: 'Transactions' })
    fireEvent.click(screen.getByRole('button', { name: 'Add transaction' }))

    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveClass(
      'h-[480px]',
      'min-h-[480px]',
      'has-[[data-transaction-type=transfer]]:h-[672px]',
      'has-[[data-transaction-type=transfer]]:min-h-[672px]',
      'max-w-none',
      'gap-0',
      'p-0'
    )
    expect(dialog).not.toHaveClass(
      'data-[state=open]:zoom-in-95',
      'data-[state=open]:slide-in-from-left-1/2'
    )
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-mode', 'create')
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-category-id', 'cat-ai')
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-tag', '')
    expect(journalMain).toHaveClass('max-w-6xl')

    fireEvent.click(screen.getByRole('button', { name: 'Close form' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('does not dismiss the create dialog while a transaction is submitting', () => {
    render(
      <MemoryRouter initialEntries={['/transactions']}>
        <TransactionsPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add transaction' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start submitting' }))
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })

    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Complete form' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('reads repeated URL filters, formats multi-value chips, and clears dimensions independently', async () => {
    render(
      <MemoryRouter
        initialEntries={[
          '/transactions?tag=Fixed%20Expenses&tag=Daily%20Expenses&category=cat-ai&category=cat-books&category=cat-coffee&category=cat-travel',
        ]}
      >
        <TransactionsPage />
      </MemoryRouter>
    )

    const chips = screen.getByRole('region', { name: 'Active filters' })
    expect(chips).toHaveAttribute('data-transaction-filter-chips')
    expect(screen.getByText('Category')).toBeInTheDocument()
    expect(screen.getByText('Fixed Expenses, Daily Expenses')).toBeInTheDocument()
    expect(screen.getByText('4 categories')).toBeInTheDocument()
    expect(screen.getAllByText('is any of')).toHaveLength(2)
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-active-tags',
      'Fixed Expenses|Daily Expenses'
    )
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-category-ids',
      'cat-ai|cat-books|cat-coffee|cat-travel'
    )

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Change Tag filter operator, currently is any of',
      })
    )
    fireEvent.click(screen.getByRole('button', { name: 'is not' }))
    expect(
      screen.getByRole('button', { name: 'Change Tag filter operator, currently is not' })
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-tag-operator',
      'not'
    )

    fireEvent.click(screen.getByRole('button', { name: 'Apply tag filter' }))
    expect(screen.getByText('Fixed Expenses, Daily Expenses')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Clear category filter' }))
    expect(screen.queryByText('Category')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-category-ids',
      ''
    )
    expect(screen.getByText('Tag')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Clear tag filter' }))
    // Exit height/opacity animation keeps the region mounted briefly.
    await waitFor(() => {
      expect(screen.queryByRole('region', { name: 'Active filters' })).not.toBeInTheDocument()
    })
  })
})
