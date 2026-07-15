import { describe, expect, it } from 'vitest'
import { buildCategoryTree, filterCategoryTree, toggleCategoryTreeSelection } from './categoryTree'
import type { CategoryRecord } from './types'

function cat(
  partial: Partial<CategoryRecord> & Pick<CategoryRecord, 'id' | 'name'>
): CategoryRecord {
  return {
    type: 'expense',
    parent_id: null,
    full_path: partial.name,
    depth: 0,
    is_leaf: true,
    sort_order: 0,
    transaction_count: 0,
    ...partial,
  }
}

describe('buildCategoryTree', () => {
  it('nests labels under root groups', () => {
    const root = cat({ id: 'r1', name: 'Food', is_leaf: false })
    const child = cat({
      id: 'c1',
      name: 'Coffee',
      parent_id: 'r1',
      depth: 1,
      full_path: 'Food / Coffee',
    })
    const tree = buildCategoryTree([root, child])
    expect(tree).toHaveLength(1)
    expect(tree[0].isGroup).toBe(true)
    expect(tree[0].children.map((item) => item.id)).toEqual(['c1'])
  })

  it('keeps childless roots as non-groups', () => {
    const root = cat({ id: 'r1', name: 'Misc' })
    const tree = buildCategoryTree([root])
    expect(tree[0].isGroup).toBe(false)
  })
})

describe('filterCategoryTree', () => {
  it('filters by type and query', () => {
    const tree = buildCategoryTree([
      cat({ id: 'r1', name: 'Food', type: 'expense', is_leaf: false }),
      cat({ id: 'c1', name: 'Coffee', type: 'expense', parent_id: 'r1' }),
      cat({ id: 'r2', name: 'Salary', type: 'income' }),
    ])
    const filtered = filterCategoryTree(tree, { query: 'cof', type: 'expense' })
    expect(filtered).toHaveLength(1)
    expect(filtered[0].children.map((item) => item.name)).toEqual(['Coffee'])
  })
})

describe('toggleCategoryTreeSelection', () => {
  const tree = buildCategoryTree([
    cat({ id: 'r1', name: 'Food', is_leaf: false }),
    cat({ id: 'c1', name: 'Coffee', parent_id: 'r1' }),
    cat({ id: 'c2', name: 'Dinner', parent_id: 'r1' }),
    cat({ id: 'r2', name: 'Transport' }),
  ])

  it('selects every child when a parent is selected without disturbing other selections', () => {
    const selected = toggleCategoryTreeSelection(new Set(['r2']), tree, 'r1')

    expect([...selected]).toEqual(['r2', 'r1', 'c1', 'c2'])
  })

  it('clears the whole subtree when a fully selected parent is deselected', () => {
    const selected = toggleCategoryTreeSelection(new Set(['r2', 'r1', 'c1', 'c2']), tree, 'r1')

    expect([...selected]).toEqual(['r2'])
  })

  it('keeps leaf selection independent', () => {
    const selected = toggleCategoryTreeSelection(new Set(['r1']), tree, 'c1')

    expect([...selected]).toEqual(['r1', 'c1'])
  })
})
