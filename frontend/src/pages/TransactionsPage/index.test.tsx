import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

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
      ],
    },
    isLoading: false,
  }),
}))

vi.mock('../../components/transactions', async () => {
  const { DialogDescription, DialogTitle } = await import('@/components/ui/dialog')
  return {
    AccountTransactionCreateForm: ({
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
    ),
    TransactionList: ({
      onEdit,
      onAddTransaction,
      categoryId,
    }: {
      onEdit: (transaction: { id: string }) => void
      onAddTransaction?: () => void
      categoryId?: string | null
    }) => (
      <div>
        <button type="button" onClick={onAddTransaction}>
          Add transaction
        </button>
        <button
          type="button"
          data-category-id={categoryId ?? ''}
          onClick={() => onEdit({ id: 'tx-1' })}
        >
          Open editor
        </button>
      </div>
    ),
    isBalanceReconciliationTransaction: () => false,
  }
})

import { TransactionsPage } from './index'

describe('TransactionsPage', () => {
  it('constrains the desktop transaction column so its inner list can scroll', () => {
    render(
      <MemoryRouter>
        <TransactionsPage />
      </MemoryRouter>
    )

    const main = screen.getByRole('main', { name: 'Transactions' })
    const transactionColumn = main.querySelector('section')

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
      'h-[min(480px,calc(100vh-2rem))]',
      'has-[[data-transaction-type=transfer]]:h-[min(672px,calc(100vh-2rem))]',
      'sm:max-w-[760px]',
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
      'h-[min(480px,calc(100vh-2rem))]',
      'has-[[data-transaction-type=transfer]]:h-[min(672px,calc(100vh-2rem))]',
      'sm:max-w-[760px]',
      'gap-0',
      'p-0'
    )
    expect(dialog).not.toHaveClass(
      'data-[state=open]:zoom-in-95',
      'data-[state=open]:slide-in-from-left-1/2'
    )
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-mode', 'create')
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-category-id', 'cat-ai')
    expect(screen.getByTestId('transaction-form')).toHaveAttribute('data-tag', 'all')
    expect(journalMain).toHaveClass('max-w-4xl')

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

  it('shows the filtered category path and clears the URL filter', () => {
    render(
      <MemoryRouter initialEntries={['/transactions?category=cat-ai']}>
        <TransactionsPage />
      </MemoryRouter>
    )

    const filterBar = screen.getByRole('complementary', {
      name: 'Filtered by category: App 订阅 / AI',
    })
    expect(filterBar).toHaveClass('h-10', 'rounded-full', 'bg-white', 'pl-3')
    expect(filterBar).not.toHaveClass('bg-[#F4F7F4]', 'p-1')
    expect(filterBar.querySelector('[data-category-filter-value]')).not.toHaveClass(
      'rounded-lg',
      'bg-white',
      'shadow-[0_0_0_1px_rgba(0,0,0,0.05),0_1px_2px_-1px_rgba(0,0,0,0.04)]'
    )
    expect(screen.queryByText('Filtered category')).not.toBeInTheDocument()
    expect(screen.getByText('App 订阅 / AI')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-category-id',
      'cat-ai'
    )
    expect(screen.getByRole('button', { name: 'Clear category filter' })).toHaveClass(
      'size-10',
      'active:scale-[0.96]'
    )

    fireEvent.click(screen.getByRole('button', { name: 'Clear category filter' }))

    expect(screen.queryByText('Filtered category')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open editor' })).toHaveAttribute(
      'data-category-id',
      ''
    )
  })
})
