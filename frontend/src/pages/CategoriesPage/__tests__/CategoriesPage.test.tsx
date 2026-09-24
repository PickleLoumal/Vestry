import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CategoriesPage } from '../index'

const state = vi.hoisted(() => ({
  query: {
    data: undefined as undefined | { items: [] },
    isLoading: false,
    isError: true,
    isFetching: false,
    error: new Error('UndefinedColumnError: categories.archived_at'),
    refetch: vi.fn(),
  },
}))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => state.query,
  useCreateCategory: () => ({ mutateAsync: vi.fn() }),
  useUpdateCategory: () => ({ mutateAsync: vi.fn() }),
  useDeleteCategory: () => ({ mutateAsync: vi.fn() }),
  useBulkDeleteCategories: () => ({ mutateAsync: vi.fn() }),
  useReorderCategories: () => ({ mutateAsync: vi.fn() }),
}))
vi.mock('@/shared/api', () => ({
  useListLedgersLedgersGet: () => ({
    data: { items: [{ id: 'ledger', created_at: '2026-01-01' }] },
  }),
}))
vi.mock('@/components/accounts/AccountsWorkspaceHeader', () => ({
  AccountsWorkspaceHeader: () => null,
}))

describe('CategoriesPage read states', () => {
  beforeEach(() => {
    state.query.data = undefined
    state.query.isLoading = false
    state.query.isError = true
    state.query.refetch.mockReset()
  })

  it('shows a retryable load error instead of claiming the categories are empty', () => {
    render(<CategoriesPage />)
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load categories')
    expect(screen.queryByText('No categories yet')).not.toBeInTheDocument()
    expect(screen.queryByText(/UndefinedColumnError/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New group' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(state.query.refetch).toHaveBeenCalledOnce()
  })

  it('shows the empty state only after a successful empty response', () => {
    state.query.isError = false
    state.query.data = { items: [] }
    render(<CategoriesPage />)
    expect(screen.getByText('No categories yet')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
