import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoriesToolbar } from './CategoriesToolbar'

describe('CategoriesToolbar', () => {
  it('keeps the search compact and filters with the Vestry selection menu', () => {
    const onQueryChange = vi.fn()
    const onTypeFilterChange = vi.fn()
    render(
      <CategoriesToolbar
        query=""
        typeFilter="all"
        onQueryChange={onQueryChange}
        onTypeFilterChange={onTypeFilterChange}
        onNewGroup={vi.fn()}
        onNewLabel={vi.fn()}
      />
    )

    const search = screen.getByPlaceholderText('Filter by name...')
    expect(search.closest('label')).toHaveClass('w-80', 'max-w-full', 'flex-none')

    const typeFilter = screen.getByRole('button', { name: 'Filter by type' })
    expect(typeFilter).toHaveClass('vestry-selection-pill')

    fireEvent.change(search, { target: { value: 'Food' } })
    fireEvent.click(typeFilter)
    fireEvent.click(screen.getByRole('button', { name: 'Expense' }))

    expect(onQueryChange).toHaveBeenCalledWith('Food')
    expect(onTypeFilterChange).toHaveBeenCalledWith('expense')
  })
})
