import { describe, expect, it } from 'vitest'

import { buildCategoryTree, getCategoryIcon } from './categoryUi'
import type { CategoryOption } from './types'

describe('buildCategoryTree', () => {
  it('excludes non-budgetable expense categories from user pickers', () => {
    const categories: CategoryOption[] = [
      { id: 'food', name: '餐饮', type: 'expense', is_budgetable: true },
      { id: 'fx-fee', name: 'fx_fee', type: 'expense', is_budgetable: false },
      { id: 'salary', name: '工资', type: 'income', is_budgetable: false },
    ]

    const expenseTree = buildCategoryTree(categories, 'expense')
    const incomeTree = buildCategoryTree(categories, 'income')

    expect(expenseTree.parentCategories.map((category) => category.name)).toEqual(['餐饮'])
    expect(expenseTree.categoryById.has('fx-fee')).toBe(false)
    expect(incomeTree.parentCategories.map((category) => category.name)).toEqual(['工资'])
  })
})

describe('getCategoryIcon', () => {
  it('resolves English demo category labels without falling back to HelpCircle', () => {
    const fallback = getCategoryIcon('zzzz')

    for (const label of [
      'Dining',
      'Transport',
      'Groceries',
      'Internet & Mobile',
      'Healthcare',
      'Personal Care',
      'Loan Payment',
      'Side Project',
    ]) {
      expect(getCategoryIcon(label), label).not.toBe(fallback)
    }
  })
})
