import { describe, expect, it } from 'vitest'
import type { CategoryRecord } from '@/features/categories/types'
import { subcategoryRefineOptions } from './categoryRefine'

function cat(overrides: Partial<CategoryRecord> & Pick<CategoryRecord, 'id' | 'name'>): CategoryRecord {
  return {
    type: 'expense',
    parent_id: null,
    full_path: overrides.name,
    depth: 0,
    is_leaf: true,
    ...overrides,
  }
}

const dining = cat({
  id: 'dining',
  name: 'Dining',
  full_path: 'Dining',
  is_leaf: false,
})
const dinnerOut = cat({
  id: 'dinner-out',
  name: 'Dinner out',
  parent_id: 'dining',
  full_path: 'Dining / Dinner out',
  depth: 1,
  is_leaf: true,
})
const transit = cat({
  id: 'transit',
  name: '交通',
  full_path: '交通',
  is_leaf: true,
})
const travel = cat({
  id: 'travel',
  name: 'Travel',
  full_path: 'Expenses / Travel',
  is_leaf: true,
})

const catalog = [dining, dinnerOut, transit, travel]

describe('subcategoryRefineOptions', () => {
  it('returns direct leaf children for a non-leaf parent', () => {
    expect(
      subcategoryRefineOptions({ id: 'dining', name: 'Dining', path: ['Dining'] }, catalog).map(
        (item) => item.id
      )
    ).toEqual(['dinner-out'])
  })

  it('returns empty for a leaf category even when path has one segment', () => {
    expect(
      subcategoryRefineOptions({ id: 'transit', name: '交通', path: ['交通'] }, catalog)
    ).toEqual([])
  })

  it('returns empty when the assigned category is missing from the ledger catalog', () => {
    expect(
      subcategoryRefineOptions({ id: 'ghost', name: 'Ghost', path: ['Ghost'] }, catalog)
    ).toEqual([])
  })

  it('returns empty when the row has no category id (CSV proposal)', () => {
    expect(subcategoryRefineOptions({ name: 'Proposed', path: ['Proposed'] }, catalog)).toEqual(
      []
    )
  })
})
