import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CategoryPicker } from './CategoryPicker'
import { VestrySearchableSelection } from '@/components/ui/vestry-selection-menu'
import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import type { CategoryRecord } from '@/features/categories/types'

const categories: CategoryRecord[] = [
  { id: 'food', name: 'Food', full_path: 'Food', depth: 0, is_leaf: false, type: 'expense', icon_key: 'vestry:food' },
  { id: 'coffee', parent_id: 'food', name: 'Coffee', full_path: 'Food / Coffee', depth: 1, is_leaf: true, type: 'expense', icon_key: 'vestry:coffee-starbucks-aligned-c02--mist_blue' },
]

describe('category dropdown artwork', () => {
  it('renders the stored icon in the trigger and searchable leaf result', () => {
    const onChange = vi.fn()
    const { container } = render(<CategoryPicker value="coffee" categories={categories} onValueChange={onChange} />)
    expect(container.querySelector('[data-vestry-icon="coffee-starbucks-aligned-c02--mist_blue"]')).not.toBeNull()
    fireEvent.click(container.querySelector('button')!)
    expect(document.querySelector('[data-category-group="food"] [data-vestry-icon="food"]')).not.toBeNull()
    fireEvent.change(screen.getByRole('textbox', { name: 'Search categories' }), { target: { value: 'Coffee' } })
    const option = screen.getByRole('button', { name: 'Food / Coffee' })
    expect(option.querySelector('[data-vestry-icon="coffee-starbucks-aligned-c02--mist_blue"]')).not.toBeNull()
    fireEvent.click(option)
    expect(onChange).toHaveBeenCalledWith('coffee')
  })

  it('keeps category icons in flat searchable forms and their selected trigger', () => {
    render(<VestrySearchableSelection ariaLabel="Category" value="food" onValueChange={vi.fn()} options={[{ value: 'food', label: 'Food', icon: <CategoryIconPreview iconKey="vestry:food" name="Food" /> }]} />)
    const trigger = screen.getByRole('combobox', { name: 'Category' })
    expect(trigger.querySelector('[data-vestry-icon="food"]')).not.toBeNull()
    fireEvent.click(trigger)
    expect(screen.getByRole('button', { name: 'Food' }).querySelector('[data-vestry-icon="food"]')).not.toBeNull()
  })
})
