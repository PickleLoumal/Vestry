import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import './ToolPermissionCard.testSupport'
import { ToolPermissionCard } from '../ToolPermissionCard'
import type { ProposalGroupView } from '../proposals/types'
import { setupToolPermissionCardMocks } from './ToolPermissionCard.testSupport'

const savingsGoalGroup = (): ProposalGroupView => ({
  group_id: 'grp_savings_goal',
  kind: 'goal',
  status: 'pending',
  title: 'Japan trip',
  summary: 'Create a dedicated account and move real money into it.',
  version: 1,
  items: [
    {
      item_id: 'itm_savings_goal',
      display_order: 1,
      action_type: 'create_goal',
      status: 'pending',
      execution_result: null,
      current_revision: {
        revision_id: 'rev_savings_goal',
        summary: 'Japan trip',
        details: {
          savings: {
            funding_mode: 'virtual',
            currency: 'JPY',
            target_amount: 500_000,
            initial_contribution: {
              source_account_id: 'acct_income',
              source_account_display: 'HSBC One',
              source_currency: 'HKD',
              destination_account_display: 'Japan trip · Goal account',
              destination_currency: 'JPY',
              amount: 1_000,
              settled_amount: 19_000,
              executed_fx_rate: 19,
            },
          },
        },
        impact_snapshot: {},
        payload: {
          title: 'Japan trip',
          kind: 'savings',
          status: 'active',
          priority: 'standard',
          scope_type: 'ledger',
          primary_metric: null,
          guardrails: [],
          target_date: '2027-04-01',
          savings: {
            funding_mode: 'virtual',
            currency: 'JPY',
            target_amount: 500_000,
            initial_contribution: {
              source_account_id: 'acct_income',
              amount: 1_000,
              settled_amount: 19_000,
              executed_fx_rate: 19,
            },
          },
        },
        status: 'pending',
      },
    },
  ],
})

const goalFundsGroup = (direction: 'contribute' | 'release'): ProposalGroupView => {
  const contribute = direction === 'contribute'
  return {
    group_id: `grp_goal_${direction}`,
    kind: 'goal_funds',
    status: 'pending',
    title: contribute ? 'Goal contribution' : 'Goal release',
    summary: contribute ? 'Move money into the Goal account.' : 'Move money back to HSBC One.',
    version: 1,
    items: [
      {
        item_id: `itm_goal_${direction}`,
        display_order: 1,
        action_type: contribute ? 'contribute_goal_funds' : 'release_goal_funds',
        status: 'pending',
        execution_result: null,
        current_revision: {
          revision_id: `rev_goal_${direction}`,
          summary: contribute ? 'Contribute to Japan trip' : 'Release from Japan trip',
          details: {
            goal_id: 'goal-japan',
            goal_display: 'Japan trip',
            source_account_id: contribute ? 'acct_income' : 'goal-account-jpy',
            source_account_display: contribute ? 'HSBC One' : 'Japan trip · Goal account',
            source_currency: contribute ? 'HKD' : 'JPY',
            destination_account_id: contribute ? 'goal-account-jpy' : 'acct_expense',
            destination_account_display: contribute ? 'Japan trip · Goal account' : 'HSBC One',
            destination_currency: contribute ? 'JPY' : 'HKD',
            amount: contribute ? 1_000 : 10_000,
            settled_amount: contribute ? 19_000 : 520,
            executed_fx_rate: contribute ? 19 : 0.052,
          },
          impact_snapshot: {},
          payload: {
            goal_id: 'goal-japan',
            ...(contribute
              ? { source_account_id: 'acct_income' }
              : { destination_account_id: 'acct_expense' }),
            amount: contribute ? 1_000 : 10_000,
            settled_amount: contribute ? 19_000 : 520,
            executed_fx_rate: contribute ? 19 : 0.052,
            idempotency_key: `goal-japan-${direction}`,
          },
          status: 'pending',
        },
      },
    ],
  }
}

const savingsGoalUpdateGroup = (): ProposalGroupView => {
  const group = savingsGoalGroup()
  const item = group.items[0]
  group.group_id = 'grp_savings_goal_update'
  group.title = 'Japan trip target update'
  item.action_type = 'update_goal'
  item.current_revision.summary = 'Raise the Japan trip target'
  item.current_revision.payload = {
    goal_id: 'goal-japan',
    patch: { savings: { target_amount: 600_000 } },
  }
  item.current_revision.details = {
    title: 'Japan trip',
    kind: 'savings',
    savings: {
      funding_mode: 'virtual',
      funding_account_display: 'Japan trip · Goal account',
      funding_account_currency: 'JPY',
      target_amount: 600_000,
    },
  }
  return group
}

const quantifiedCurrencyGoalGroup = (): ProposalGroupView => ({
  group_id: 'grp_quantified_usd',
  kind: 'goal',
  status: 'pending',
  title: 'USD reserve',
  summary: 'Track an explicit USD reserve.',
  version: 1,
  items: [
    {
      item_id: 'itm_quantified_usd',
      display_order: 1,
      action_type: 'create_goal',
      status: 'pending',
      execution_result: null,
      current_revision: {
        revision_id: 'rev_quantified_usd',
        summary: 'USD reserve',
        details: {
          metric_snapshot: {
            primary_metric: { current_value: 1234.567, progress_ratio: 0.25, passed: false },
          },
        },
        impact_snapshot: {},
        payload: {
          title: 'USD reserve',
          kind: 'quantified',
          status: 'active',
          priority: 'standard',
          scope_type: 'ledger',
          primary_metric: {
            metric_id: 'usd_reserve',
            operator: 'gte',
            target_value: 5000.125,
            unit: 'USD',
          },
          guardrails: [],
        },
        status: 'pending',
      },
    },
  ],
})

describe('ToolPermissionCard.goal', () => {
  beforeEach(setupToolPermissionCardMocks)

  it('renders quantified ISO units with currency-aware MoneyParts', () => {
    render(
      <ToolPermissionCard
        proposalGroup={quantifiedCurrencyGoalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
      />
    )

    expect(screen.getByLabelText('5,000.13 USD')).toBeInTheDocument()
    expect(screen.getAllByLabelText('1,234.57 USD')).not.toHaveLength(0)
    expect(screen.queryByLabelText('5,000.13 HKD')).not.toBeInTheDocument()
  })

  it('renders a savings Goal as account-backed funding with MoneyParts amounts', () => {
    render(
      <ToolPermissionCard
        proposalGroup={savingsGoalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('heading', { name: 'Japan trip' })).toBeInTheDocument()
    expect(screen.getByText('Savings funding')).toBeInTheDocument()
    expect(screen.getByText(/Virtual Goal account/)).toHaveTextContent('JPY')
    expect(screen.getByLabelText('500,000 JPY')).toBeInTheDocument()
    expect(screen.getByLabelText('1,000 HKD')).toBeInTheDocument()
    expect(screen.getByLabelText('19,000 JPY')).toBeInTheDocument()
    expect(screen.getByText('HSBC One')).toBeInTheDocument()
    expect(screen.queryByText('Primary target')).not.toBeInTheDocument()
  })

  it('edits savings Goal funding through structured money and account controls', () => {
    render(
      <ToolPermissionCard
        proposalGroup={savingsGoalGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit goal' }))

    expect(screen.getByText('Goal type')).toBeInTheDocument()
    expect(screen.getByText('Savings funding')).toBeInTheDocument()
    expect(screen.getByText('savings')).toBeInTheDocument()
    const statusField = screen.getByText('Status').parentElement
    expect(statusField).not.toBeNull()
    fireEvent.click(within(statusField as HTMLElement).getByRole('combobox'))
    expect(screen.queryByRole('option', { name: 'Archived' })).not.toBeInTheDocument()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.getByLabelText('Savings target amount')).toHaveValue('500000')
    expect(screen.getByRole('combobox', { name: 'Initial transfer source' })).toBeInTheDocument()
    expect(screen.getByLabelText('Initial contribution amount')).toHaveValue('1000')
    expect(screen.getByLabelText('Initial settled amount')).toHaveValue('19000')
    expect(screen.getByLabelText('Initial executed FX rate')).toHaveValue('19')
    expect(screen.getByLabelText('Initial settled amount')).toHaveAttribute('inputmode', 'decimal')
    expect(screen.queryByDisplayValue(/"funding_mode": "virtual"/)).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Initial contribution amount'), {
      target: { value: '1001' },
    })

    expect(screen.getByLabelText('Initial settled amount')).toHaveValue('')
    expect(screen.getByLabelText('Initial executed FX rate')).toHaveValue('')
    expect(screen.getByLabelText('Initial FX fee')).toHaveValue('')
  })

  it('renders a savings target update with the hydrated Goal account currency', () => {
    render(
      <ToolPermissionCard
        proposalGroup={savingsGoalUpdateGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    expect(screen.getByRole('heading', { name: 'Japan trip' })).toBeInTheDocument()
    expect(screen.getByText('Virtual account')).toBeInTheDocument()
    expect(screen.getByLabelText('600,000 JPY')).toBeInTheDocument()
  })

  it('edits a savings target update without exposing the raw patch JSON', () => {
    render(
      <ToolPermissionCard
        proposalGroup={savingsGoalUpdateGroup()}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit goal' }))

    expect(screen.getByLabelText('Savings target amount')).toHaveValue('600000')
    expect(screen.queryByRole('textbox', { name: /patch/i })).not.toBeInTheDocument()
    expect(screen.getByText(/Goal account remains fixed in JPY/)).toBeInTheDocument()
  })

  it.each([
    ['contribute', 'Goal contribution', '1,000 HKD', '19,000 JPY'],
    ['release', 'Goal release', '10,000 JPY', '520 HKD'],
  ] as const)(
    'renders %s as a Goal-owned transfer card with currency-aware amounts',
    (direction, label, amount, settled) => {
      render(
        <ToolPermissionCard
          proposalGroup={goalFundsGroup(direction)}
          messageId={42}
          canAct
          onApproveProposalGroup={vi.fn()}
          onRejectProposalGroup={vi.fn()}
          onEditProposalGroupItem={vi.fn()}
        />
      )

      expect(screen.getByText(label)).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'Japan trip' })).toBeInTheDocument()
      expect(screen.getByLabelText(amount)).toBeInTheDocument()
      expect(screen.getByLabelText(settled)).toBeInTheDocument()
      expect(screen.queryByText('Proposal')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    }
  )

  it('edits Goal funds accounts through canonical account controls', () => {
    render(
      <ToolPermissionCard
        proposalGroup={goalFundsGroup('contribute')}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={vi.fn()}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit Goal funds transfer' }))

    expect(screen.getByText('Source account')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Source account' })).toHaveTextContent('汇丰One')
    expect(screen.getByLabelText('56,000.00 HKD')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('combobox', { name: 'Source account' }))
    expect(screen.queryByRole('option', { name: /花呗/ })).not.toBeInTheDocument()
  })

  it('edits Goal funds with ISO-aware money fields and a fixed debit fee currency', async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined)
    render(
      <ToolPermissionCard
        proposalGroup={goalFundsGroup('contribute')}
        messageId={42}
        canAct
        onApproveProposalGroup={vi.fn()}
        onRejectProposalGroup={vi.fn()}
        onEditProposalGroupItem={onEdit}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: 'Edit Goal funds transfer' }))

    expect(screen.getByLabelText('Amount')).toHaveValue('1000')
    expect(screen.getByLabelText('Settled amount')).toHaveValue('19000')
    expect(screen.getByLabelText('FX fee')).toHaveValue('')
    expect(screen.getByText('Fixed to the debit account · HKD')).toBeInTheDocument()
    expect(screen.queryByText('Goal ID')).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('goal-japan')).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Settled amount'), { target: { value: '19000.5' } })
    expect(screen.getByRole('alert')).toHaveTextContent('0 decimal places for JPY')
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled()

    fireEvent.change(screen.getByLabelText('Settled amount'), { target: { value: '19000' } })
    fireEvent.change(screen.getByLabelText('FX fee'), { target: { value: '2.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() => expect(onEdit).toHaveBeenCalledTimes(1))
    const patch = onEdit.mock.calls[0]?.[4]
    expect(patch).toMatchObject({ fx_fee_amount: 2.5 })
    expect(patch).not.toHaveProperty('fx_fee_currency')
    expect(patch).not.toHaveProperty('goal_id')
  })
})
