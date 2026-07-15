import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoriesToolbar } from './CategoriesToolbar'

describe('CategoriesToolbar', () => {
  it('keeps the search compact and optically positions the custom type chevron', () => {
    const onQueryChange = vi.fn()
    const onTypeFilterChange = vi.fn()
    const { container } = render(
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

    const typeFilter = screen.getByRole('combobox', { name: 'Filter by type' })
    expect(typeFilter.parentElement).toHaveClass('relative', 'w-28', 'shrink-0')
    expect(typeFilter).toHaveClass('appearance-none', 'pr-8', 'pl-3')
    expect(container.querySelector('[data-category-type-chevron]')).toHaveClass(
      'right-2.5',
      'top-1/2',
      '-translate-y-1/2'
    )

    fireEvent.change(search, { target: { value: 'Food' } })
    fireEvent.change(typeFilter, { target: { value: 'expense' } })

    expect(onQueryChange).toHaveBeenCalledWith('Food')
    expect(onTypeFilterChange).toHaveBeenCalledWith('expense')
  })
})
