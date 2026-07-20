import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { BudgetPlan, BudgetPlanAnalysisResultBlock } from './ToolPermissionCard.stories'

describe('BudgetPlanAnalysisResult story', () => {
  it('renders the budget narrative from a closed answer attribution graph', () => {
    const { container } = render(<BudgetPlanAnalysisResultBlock />)

    expect(
      container.querySelector('[data-answer-document="budget-analysis-document"]')
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: '核心预算分类与历史统计对比' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Inspect evidence for 住房 mean' })).toHaveLength(
      2
    )
    expect(screen.getByText(/三条分位线完全重合/)).toBeInTheDocument()
  })

  it('exposes the current budget proposal contract without compatibility facts', () => {
    expect(BudgetPlan.args).toMatchObject({ messageId: 42, canAct: true })
    expect(BudgetPlan.args).not.toHaveProperty('facts')
  })
})
