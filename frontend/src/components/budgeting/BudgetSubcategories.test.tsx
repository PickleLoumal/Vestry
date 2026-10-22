import type { CategoryRecord } from '@/features/categories/types'
import type { BudgetPlanCategoryItem } from '@/shared/api/budgetPlan'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BudgetSubcategories } from './BudgetSubcategories'

const category = {
  category_name: 'Food',
  subcategories: [{ category_id: 'meals', category_name: 'Meals', spent: 40.25, share_pct: 33.54 }],
} as BudgetPlanCategoryItem
const categoriesById = new Map([['meals', { id: 'meals', color: '#26B5CE', icon_key: 'vestry:food' } as CategoryRecord]])

describe('budget subcategory spending', () => {
  it('uses the saved category icon and the backend share without treating the child amount as a budget', () => {
    const { container } = render(
      <BudgetSubcategories category={category} currency="HKD" categoriesById={categoriesById} />
    )
    expect(screen.getByText('Meals')).toBeInTheDocument()
    expect(screen.getByLabelText('Share of Food spending')).toHaveTextContent('33.5%')
    expect(screen.getByRole('listitem')).toHaveTextContent('40.25 HKD')
    expect(container.querySelector('[data-vestry-icon="food"]')).toBeInTheDocument()
    const progress = container.querySelectorAll('circle')[1]
    expect(Number(progress.getAttribute('stroke-dashoffset'))).toBeCloseTo(
      2 * Math.PI * 6 * (1 - 0.3354)
    )
  })

  it('keeps a zero-denominator share unavailable and hides the section without children', () => {
    const { rerender } = render(
      <BudgetSubcategories
        category={{
          ...category,
          subcategories: [{ ...category.subcategories![0], spent: 0, share_pct: null }],
        }}
        currency="HKD"
        categoriesById={categoriesById}
      />
    )
    expect(screen.getByLabelText('Share of Food spending')).toHaveTextContent('—')
    rerender(
      <BudgetSubcategories
        category={{ ...category, subcategories: [] }}
        currency="HKD"
        categoriesById={categoriesById}
      />
    )
    expect(screen.queryByRole('region', { name: 'Subcategory spending' })).not.toBeInTheDocument()
  })
})
