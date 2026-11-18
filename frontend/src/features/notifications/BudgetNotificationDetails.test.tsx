import type { Notification } from '@/shared/api/generated/model'
import { forecastFixture } from '@/test/fixtures/forecast'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import BudgetNotificationDetails, { budgetNotificationTarget } from './BudgetNotificationDetails'
const { usePlan } = vi.hoisted(() => ({ usePlan: vi.fn() }))
vi.mock('@/features/categories/hooks', () => ({
  useCategories: () => ({
    data: {
      items: [{ id: 'phone', name: 'Phone', color: '#123456', is_leaf: true }],
    },
  }),
}))
vi.mock('@/shared/api/budgetPlan', () => ({ useBudgetPlan: usePlan }))
vi.mock('@/hooks/useProfileTimezone', () => ({
  useProfileTimezone: () => 'Asia/Hong_Kong',
}))
vi.mock('@/components/budgeting/CategoryBudgetForecast', () => ({
  CategoryBudgetForecast: ({
    focusedCategoryId,
  }: {
    focusedCategoryId: string
  }) => <div>Category {focusedCategoryId}</div>,
}))
vi.mock('@/components/budgeting/MonthlyPaceCard', () => ({
  MonthlyPaceCard: () => <div>Monthly pace</div>,
}))
vi.mock('@/components/budgeting/BudgetScopeTable', () => ({
  BudgetScopeTable: () => <div>Tag budget</div>,
}))
const item = {
  id: 1,
  category: 'budget',
  event_key: 'budget:ledger-1:2026-09:category:phone:100',
  title: 'Phone budget',
  body: 'Original alert',
  occurred_at: '2026-09-20T00:00:00Z',
  href: '/budgeting',
  read_at: null,
} as Notification
const plan = {
  availability: 'available',
  ledger_id: 'ledger-1',
  month: '2026-09',
  categories: [{ category_id: 'other' }, { category_id: 'phone' }],
  tags: [],
}
beforeEach(() => {
  usePlan.mockReset()
  usePlan.mockReturnValue({ data: plan, isPending: false, isError: false })
})
const show = (notification = item) =>
  render(
    <MemoryRouter>
      <BudgetNotificationDetails item={notification} />
    </MemoryRouter>
  )
it('shows the category name and its saved color without the budget suffix', () => {
  show()
  const title = screen.getByRole('heading', { level: 1, name: 'Phone' })
  expect(title.querySelector('[data-category-marker]')).toHaveStyle({
    backgroundColor: '#123456',
  })
})
it('loads the notification month and exact category, rather than the first category', () => {
  show()
  expect(usePlan).toHaveBeenCalledWith(
    '2026-09',
    expect.objectContaining({ asOfDate: expect.any(String) })
  )
  expect(screen.getByText('Category phone')).toBeInTheDocument()
  expect(screen.queryByText('Category other')).not.toBeInTheDocument()
})
it('does not show a plan from a different ledger', () => {
  usePlan.mockReturnValue({ data: { ...plan, ledger_id: 'other-ledger' } })
  show()
  expect(screen.getByText('This budget is unavailable in the current ledger.')).toBeInTheDocument()
  expect(screen.queryByText('Category phone')).not.toBeInTheDocument()
})
it('keeps the original alert when its identity cannot be resolved', () => {
  show({ ...item, event_key: 'legacy-budget' })
  expect(screen.getByText('Original alert')).toBeInTheDocument()
  expect(usePlan).not.toHaveBeenCalled()
})
it('marks pending details for the notification readiness boundary', () => {
  usePlan.mockReturnValue({ isPending: true })
  const { container } = show()
  expect(container.querySelector('[data-notification-detail-loading]')).toBeInTheDocument()
})
it('parses monthly and tag identities, including colons in tag names', () => {
  expect(budgetNotificationTarget('budget:ledger-1:2026-09:90')?.kind).toBeUndefined()
  expect(budgetNotificationTarget('budget:ledger-1:2026-09:tag:team:ops:100')?.identity).toBe(
    'team:ops'
  )
  expect(budgetNotificationTarget('budget:ledger-1:2026-13:100')).toBeNull()
})
it.each([
  ['on_track', 50, 'On track'],
  ['at_risk', 90, 'At risk'],
  ['exhausted', 129, 'Budget reached'],
])('uses the shared health label for %s', (status, spent, label) => {
  usePlan.mockReturnValue({
    data: {
      ...plan,
      categories: [
        {
          category_id: 'phone',
          allocated_amount: 100,
          spent,
          forecast: forecastFixture({
            health: status,
          }),
        },
      ],
    },
  })
  show()
  expect(screen.getByText(label)).toBeInTheDocument()
})
