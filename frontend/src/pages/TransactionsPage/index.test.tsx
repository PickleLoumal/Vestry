import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => <div data-testid="workspace-header" />,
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

vi.mock('../../components/transactions', () => ({
  AccountTransactionEditForm: () => <div data-testid="transaction-editor" />,
  TransactionList: ({
    onEdit,
    categoryId,
  }: {
    onEdit: (transaction: { id: string }) => void
    categoryId?: string | null
  }) => (
    <button
      type="button"
      data-category-id={categoryId ?? ''}
      onClick={() => onEdit({ id: 'tx-1' })}
    >
      Open editor
    </button>
  ),
  isBalanceReconciliationTransaction: () => false,
}))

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
  })

  it('opens the editor in the compact dialog shell', () => {
    render(
      <MemoryRouter>
        <TransactionsPage />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Open editor' }))

    expect(screen.getByRole('dialog')).toHaveClass('sm:max-w-[680px]')
    expect(screen.getByText('Edit transaction')).toHaveClass('text-[16px]')
    expect(
      screen.getByText('Update type, amount, description, date, accounts, or category.')
    ).toHaveClass('sr-only')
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
