import { toastIcons } from '@/components/ui/toast-icons'
import type { CategoryRecord } from '@/features/categories/types'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CategoriesPage } from '../index'

const state = vi.hoisted(() => ({
  deleteCategory: vi.fn(),
  undoDeleteCategory: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  dismiss: vi.fn(),
  query: {
    data: undefined as undefined | { items: CategoryRecord[] },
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
  useDeleteCategory: () => ({ mutateAsync: state.deleteCategory }),
  useUndoDeleteCategory: () => ({ mutateAsync: state.undoDeleteCategory }),
  useBulkDeleteCategories: () => ({ mutateAsync: vi.fn() }),
  useReorderCategories: () => ({ mutateAsync: vi.fn() }),
}))
vi.mock('sonner', () => ({
  toast: {
    success: state.success,
    error: state.error,
    dismiss: state.dismiss,
  },
}))
vi.mock('@/features/categories/CategoryTreeTable', () => ({
  CategoryTreeTable: ({
    nodes,
    onDelete,
  }: { nodes: CategoryRecord[]; onDelete: (item: CategoryRecord) => void }) =>
    nodes.length ? (
      <button type="button" onClick={() => onDelete(nodes[0])}>
        Remove category
      </button>
    ) : (
      <span>No categories yet</span>
    ),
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
    vi.clearAllMocks()
    state.deleteCategory.mockResolvedValue('removal-receipt')
    state.undoDeleteCategory.mockResolvedValue(undefined)
    state.success.mockReturnValue('toast-id')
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
    expect(screen.getByRole('button', { name: 'New category' })).toBeDisabled()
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

  async function removeCategory() {
    state.query.isError = false
    state.query.data = {
      items: [
        {
          id: 'category-id',
          name: 'Food',
          type: 'expense',
          full_path: 'Food',
          depth: 0,
          is_leaf: true,
        },
      ],
    }
    render(<CategoriesPage />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove category' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete', exact: true }))
    await waitFor(() =>
      expect(state.success).toHaveBeenCalledWith('Category removed', expect.anything())
    )
    const options = state.success.mock.calls[0][1] as { cancel: ReactElement }
    render(options.cancel)
  }

  it('restores the exact removal once when Undo is clicked twice', async () => {
    await removeCategory()
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(state.success).toHaveBeenCalledWith('Category restored', { icon: toastIcons.undo }))
    expect(state.deleteCategory).toHaveBeenCalledWith('category-id')
    expect(state.undoDeleteCategory).toHaveBeenCalledExactlyOnceWith('removal-receipt')
    expect(state.dismiss).toHaveBeenCalledWith('toast-id')
  })

  it('reports a restore conflict without claiming success', async () => {
    state.undoDeleteCategory.mockRejectedValue(new Error('Budgets changed after removal'))
    await removeCategory()
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(state.error).toHaveBeenCalledWith('Could not undo', {
        description: 'Budgets changed after removal',
      })
    )
    expect(state.success).not.toHaveBeenCalledWith('Category restored', { icon: toastIcons.undo })
  })
})
