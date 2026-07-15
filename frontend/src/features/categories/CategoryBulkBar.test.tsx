import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoryBulkBar } from './CategoryBulkBar'
import type { CategoryRecord } from './types'

const roots: CategoryRecord[] = [
  {
    id: 'housing',
    name: 'Housing',
    type: 'expense',
    full_path: 'Housing',
    depth: 0,
    is_leaf: false,
  },
]

describe('CategoryBulkBar', () => {
  it('uses a floating selection toolbar and opens actions above it', () => {
    const onClear = vi.fn()
    const onChangeGroup = vi.fn()

    const { container } = render(
      <CategoryBulkBar
        selectedCount={2}
        roots={roots}
        onClear={onClear}
        onDelete={vi.fn()}
        onChangeGroup={onChangeGroup}
      />
    )

    expect(container.querySelector('[data-category-selection-toolbar]')).toHaveClass(
      'absolute',
      'bottom-6',
      'left-1/2',
      'rounded-full'
    )
    expect(screen.getByText('2 selected')).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Actions' }))
    expect(screen.getByText('Selected category actions')).toBeInTheDocument()
    expect(screen.getByText('Change group')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Move selected to Housing' }))
    expect(onChangeGroup).toHaveBeenCalledWith('housing')

    fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
    expect(onClear).toHaveBeenCalledTimes(1)
  })
})
