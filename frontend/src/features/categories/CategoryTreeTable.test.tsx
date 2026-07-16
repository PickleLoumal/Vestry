import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { CategoryTreeTable } from './CategoryTreeTable'
import type { CategoryTreeNode } from './types'

const nodes: CategoryTreeNode[] = [
  {
    id: 'housing',
    name: 'Housing',
    type: 'expense',
    full_path: 'Housing',
    depth: 0,
    is_leaf: false,
    color: '#5E6AD2',
    transaction_count: 4,
    children: [
      {
        id: 'rent',
        name: 'Rent',
        type: 'expense',
        parent_id: 'housing',
        full_path: 'Housing / Rent',
        depth: 1,
        is_leaf: true,
        color: '#4CB782',
        transaction_count: 3,
      },
      {
        id: 'utilities',
        name: 'Utilities',
        type: 'expense',
        parent_id: 'housing',
        full_path: 'Housing / Utilities',
        depth: 1,
        is_leaf: true,
        color: '#26B5CE',
        transaction_count: 1,
      },
    ],
    isGroup: true,
  },
]

describe('CategoryTreeTable', () => {
  it('renders grouped rows with the shared tree guides and markers', () => {
    const { container } = render(
      <MemoryRouter>
        <CategoryTreeTable
          nodes={nodes}
          selectedIds={new Set(['rent', 'utilities'])}
          onToggleSelect={vi.fn()}
          onToggleSelectAll={vi.fn()}
          onPatch={vi.fn()}
          onDelete={vi.fn()}
          onReorder={vi.fn()}
          draft={null}
          roots={[nodes[0]]}
          onCancelDraft={vi.fn()}
          onCreateDraft={vi.fn()}
        />
      </MemoryRouter>
    )

    expect(screen.getByText('Transactions')).toBeInTheDocument()
    expect(screen.queryByLabelText('Drag Housing')).not.toBeInTheDocument()
    expect(screen.getAllByPlaceholderText('Add label description...')[0]).toHaveClass(
      'placeholder:text-transparent',
      'group-hover:placeholder:text-zinc-300',
      'focus:placeholder:text-zinc-300'
    )
    expect(container.querySelector('[data-category-marker="group"]')).toBeInTheDocument()
    expect(container.querySelector('[data-category-marker="label"]')).toBeInTheDocument()
    expect(container.querySelectorAll('[data-category-spine]')).toHaveLength(1)
    expect(container.querySelector('[data-category-spine]')).toHaveClass(
      'left-[7.5px]',
      'top-[34px]',
      'bottom-8'
    )
    expect(container.querySelectorAll('[data-category-connector]')).toHaveLength(2)
    expect(container.querySelector('[data-category-spine-mask]')).not.toBeInTheDocument()
    expect(container.querySelector('[data-category-connector]')).toHaveClass(
      'rounded-bl-[8px]',
      'border-b',
      'border-l'
    )

    const child = screen.getByDisplayValue('Utilities').closest('[data-category-depth="1"]')
    expect(child).toHaveAttribute('data-category-last', 'true')
    expect(child).toHaveClass('pl-[26px]')
    expect(child?.querySelector('[data-category-connector]')).toHaveClass(
      'left-[7.5px]',
      'top-1/2',
      'h-3',
      'w-2',
      'rounded-bl-[8px]',
      '-translate-y-full'
    )

    const selectAll = screen.getByLabelText('Select all visible categories')
    expect(selectAll).toHaveClass('-left-14')
    expect(selectAll).toHaveAttribute('data-state', 'indeterminate')
    expect(selectAll).toHaveAttribute('aria-checked', 'mixed')
    expect(selectAll.querySelector('[data-category-selection-icon="minus"]')).toBeInTheDocument()
    expect(selectAll).toHaveProperty(
      'parentElement',
      container.querySelector('[data-category-name-header]')
    )
    expect(container.querySelector('[data-category-name-header]')).not.toHaveClass('pl-16')
    expect(screen.getByLabelText('Select Housing')).toHaveClass('-left-14', 'rounded-[4px]')
    expect(screen.getByLabelText('Select Housing')).toHaveAttribute('data-state', 'indeterminate')
    expect(screen.getByLabelText('Select Housing')).toHaveAttribute('aria-checked', 'mixed')
    expect(
      screen
        .getByLabelText('Select Housing')
        .querySelector('[data-category-selection-icon="minus"]')
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Select Housing')).toHaveClass('opacity-100')
    expect(screen.getByLabelText('Select Rent')).toHaveClass(
      'data-[state=checked]:border-[#504B04]',
      'data-[state=checked]:bg-[#504B04]',
      'focus-visible:ring-[#504B04]/25'
    )
    expect(screen.getByLabelText('Select Rent').querySelector('svg')).toHaveAttribute(
      'stroke-width',
      '2.2'
    )
    expect(screen.getByLabelText('Select Rent').querySelector('svg')).toHaveAttribute('width', '11')
    expect(screen.getByLabelText('Select Housing').closest('[data-category-name-cell]')).toBe(
      screen.getByDisplayValue('Housing').closest('[data-category-name-cell]')
    )
    expect(
      screen.getByDisplayValue('Housing').closest('[data-category-depth="0"]')
    ).not.toHaveClass('ml-9')
    expect(screen.getByDisplayValue('Housing')).not.toHaveAttribute('size')
    expect(screen.getByDisplayValue('Housing')).toHaveClass(
      'w-32',
      'hover:bg-white',
      'focus:bg-white',
      'h-6',
      'leading-5',
      'rounded-md'
    )
    expect(screen.getByDisplayValue('Housing')).not.toHaveClass('group-hover:bg-white')
    for (const input of container.querySelectorAll('[data-category-name-input]')) {
      expect(input).toHaveClass('box-border', 'h-6', 'w-32', 'leading-5')
    }
    expect(screen.getByDisplayValue('Housing')).not.toHaveClass('flex-1')
    expect(container.querySelector('[data-category-table]')).toHaveClass('overflow-visible')
    expect(screen.getByDisplayValue('Housing').closest('[data-category-row]')).toHaveClass(
      'rounded-[10px]'
    )
    expect(
      screen
        .getByDisplayValue('Housing')
        .closest('[data-category-row]')
        ?.querySelector('[data-category-row-background]')
    ).toHaveClass(
      'pointer-events-auto',
      '-left-[72px]',
      '-right-16',
      'rounded-[10px]',
      'group-hover:bg-zinc-100/80'
    )
    expect(
      screen
        .getByDisplayValue('Housing')
        .closest('[data-category-row]')
        ?.querySelector('[data-category-row-background]')
    ).not.toHaveClass('group-hover:bg-[#504B04]/[0.05]')
    const rentSelection = screen
      .getByDisplayValue('Rent')
      .closest('[data-category-row]')
      ?.querySelector('[data-category-row-background]')
    const utilitiesSelection = screen
      .getByDisplayValue('Utilities')
      .closest('[data-category-row]')
      ?.querySelector('[data-category-row-background]')
    expect(rentSelection).toHaveClass(
      'bg-[#504B04]/[0.06]',
      'group-hover:bg-[#504B04]/[0.09]',
      'rounded-t-[10px]',
      'rounded-b-none'
    )
    expect(utilitiesSelection).toHaveClass(
      'bg-[#504B04]/[0.06]',
      'group-hover:bg-[#504B04]/[0.09]',
      'rounded-t-none',
      'rounded-b-[10px]'
    )
    expect(rentSelection).not.toHaveClass('rounded-[10px]')
    const selectedMarkerButton = screen
      .getByDisplayValue('Rent')
      .closest('[data-category-row]')
      ?.querySelector('button[aria-label="Change color"]')
    expect(selectedMarkerButton).toHaveClass('bg-transparent', 'hover:bg-white')
    expect(selectedMarkerButton).not.toHaveClass(
      'bg-[#504B04]/[0.06]',
      'group-hover:bg-[#504B04]/[0.09]'
    )
    expect(screen.getByLabelText('Actions for Housing')).toHaveClass(
      'absolute',
      '-right-12',
      'z-[1]',
      'rounded-none',
      'hover:bg-transparent',
      'aria-expanded:bg-transparent',
      'data-[state=open]:bg-transparent'
    )
    fireEvent.click(screen.getByLabelText('Actions for Housing'))
    expect(container.ownerDocument.querySelector('[data-category-row-menu]')).toHaveClass(
      'w-56',
      'rounded-2xl'
    )
    expect(screen.getByRole('button', { name: /Edit label name/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change group' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'View transactions' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete' })).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Change group' }))
    expect(container.ownerDocument.querySelector('[data-category-group-menu]')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'No group' })).toBeInTheDocument()

    expect(screen.getByRole('button', { name: 'Collapse group' })).toHaveClass(
      'absolute',
      '-left-8'
    )
    expect(screen.getByRole('button', { name: 'Collapse group' })).not.toHaveClass(
      'hover:bg-zinc-100',
      'rounded'
    )
    expect(
      screen.getByRole('button', { name: 'Collapse group' }).querySelector('svg')
    ).toHaveAttribute('fill', 'currentColor')
    expect(screen.getByRole('button', { name: 'Collapse group' }).querySelector('svg')).toHaveClass(
      'rotate-90'
    )

    fireEvent.click(screen.getByRole('button', { name: 'Collapse group' }))
    expect(screen.queryByDisplayValue('Rent')).not.toBeInTheDocument()
    expect(container.querySelector('[data-category-spine]')).not.toBeInTheDocument()
  })
})
