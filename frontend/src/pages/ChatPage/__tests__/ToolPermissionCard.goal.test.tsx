import { ProposalGroupCard } from '@/components/tool-permission/ToolPermissionCard/controller'
import { buildGoalDefinitionProposalGroup } from '@/components/tool-permission/ToolPermissionCard/fixtures'
import { renderGoalCard } from '@/components/tool-permission/ToolPermissionCard/goal'
import {
  buildGoalCardModel,
  formatGoalValue,
} from '@/components/tool-permission/ToolPermissionCard/goal/helpers'
import type { ProposalItemView } from '@/components/tool-permission/proposals/types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

function item(
  actionType: string,
  payload: Record<string, unknown>,
  details: Record<string, unknown>
): ProposalItemView {
  return {
    item_id: `item-${actionType}`,
    display_order: 1,
    action_type: actionType,
    status: 'pending',
    execution_result: null,
    current_revision: {
      revision_id: `revision-${actionType}`,
      supersedes_revision_id: null,
      summary: 'Emergency resilience',
      payload,
      details,
      impact_snapshot: {},
      status: 'pending',
      created_at: '2026-08-07T00:00:00Z',
    },
  }
}

function proposalFactor(months: number, id: string, role: 'primary' | 'supporting' = 'primary') {
  return {
    proposal_factor_rule_id: id,
    identity_key: `savings_rate_percent:ledger:trailing_months:${months}`,
    metric_key: 'savings_rate_percent',
    label: 'Savings rate',
    unit: 'percent',
    scope: { type: 'ledger' },
    window: { kind: 'trailing_months', months },
    enabled: true,
    presentation_role: role,
    health_effect: role === 'primary' ? 'required' : 'informational',
    direction: 'at_least',
    healthy_boundary: role === 'primary' ? '20' : '18',
    critical_boundary: role === 'primary' ? '10' : '8',
  }
}

describe('Goal proposal card model', () => {
  it('renders a concise definition card with the shared money contract', () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    render(
      <QueryClientProvider client={queryClient}>
        <ProposalGroupCard
          proposalGroup={buildGoalDefinitionProposalGroup()}
          messageId={1}
          canAct={false}
        />
      </QueryClientProvider>
    )

    expect(screen.getByLabelText('180,000.00 HKD')).toBeInTheDocument()
    expect(screen.queryByText('New Goal definition')).not.toBeInTheDocument()
    expect(screen.queryByText(/complete data/i)).not.toBeInTheDocument()
    expect(
      screen.queryByText('Account binding and funding transfers are reviewed as separate commands.')
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText(
        'Create a measurable emergency-resilience goal from the current ledger position.'
      )
    ).not.toBeInTheDocument()
  })

  it('shows the complete creation decision in one card', () => {
    const factors = [
      proposalFactor(3, 'preview:0'),
      {
        ...proposalFactor(1, 'preview:1', 'supporting'),
        metric_key: 'monthly_expense',
        label: 'Monthly expense',
        unit: 'HKD',
        direction: 'at_most',
        healthy_boundary: '21000',
        critical_boundary: '24000',
      },
    ]
    const proposal = item(
      'create_goal',
      {
        definition: {
          title: 'One-year savings',
          priority: 'low',
          effective_from: '2026-10-07',
          factors,
          funding_plan: {
            currency: 'HKD',
            target_amount: '96000',
            start_date: '2026-10-07',
            target_date: '2027-10-07',
            monthly_contribution: '8000',
          },
        },
        funding_binding: {
          funding_mode: 'existing',
          existing_account_id: 'savings',
          include_account_balance: true,
        },
      },
      {
        factors,
        funding_binding_preview: {
          selected_account_name: 'Dedicated savings',
          include_account_balance: true,
        },
      }
    )
    render(
      renderGoalCard(
        proposal,
        false,
        [],
        {},
        vi.fn(),
        vi.fn(),
        vi.fn(),
        vi.fn().mockResolvedValue(undefined),
        false,
        false
      )
    )
    expect(screen.getByText('Dedicated savings')).toBeInTheDocument()
    expect(screen.getByLabelText('96,000.00 HKD')).toBeInTheDocument()
    expect(buildGoalCardModel(proposal)).toMatchObject({
      fundingPlan: {
        startDate: '2026-10-07',
        targetDate: '2027-10-07',
        monthlyContribution: '8000',
      },
      includeAccountBalance: true,
      factors: [
        { healthyBoundary: '20', criticalBoundary: '10', window: '3 trailing months' },
        { healthyBoundary: '21000', criticalBoundary: '24000', direction: 'at_most' },
      ],
    })
  })

  it('joins factor preview evidence only through the canonical proposal rule ID', () => {
    const factor = {
      ...proposalFactor(3, 'preview:0'),
      metric_key: 'liquidity_coverage_months',
      identity_key: 'liquidity_coverage_months:ledger:trailing_months:3',
      label: 'Liquidity coverage',
      unit: 'months',
      healthy_boundary: '6',
      critical_boundary: '4',
    }
    const definition = {
      title: 'Emergency resilience',
      purpose: 'Maintain liquid coverage.',
      priority: 'high',
      effective_from: '2026-08-07',
      factors: [factor],
    }
    const model = buildGoalCardModel(
      item(
        'create_goal',
        { action: 'create', definition },
        {
          factors: [factor],
          metric_snapshot: {
            health: 'at_risk',
            completeness: 'partial',
            factors: [
              {
                factor_rule_id: 'preview:0',
                metric_key: 'liquidity_coverage_months',
                label: 'Liquidity coverage',
                health: 'at_risk',
                observation: { canonical_value: '5.4', unit: 'months' },
              },
            ],
          },
        }
      )
    )

    expect(model).toMatchObject({
      mode: 'definition',
      action: 'create',
      priority: 'high',
      previewHealth: 'at_risk',
      previewCompleteness: 'partial',
    })
    if (model.mode !== 'definition') throw new Error('Expected definition model')
    expect(model.factors[0]).toMatchObject({
      key: 'preview:0',
      enabled: true,
      currentValue: '5.4',
      healthyBoundary: '6',
      criticalBoundary: '4',
      health: 'at_risk',
    })
    expect(formatGoalValue(model.factors[0].currentValue, 'months')).toBe('5.40 months')
  })

  it('keeps same-metric factor windows separate without a metric-only fallback', () => {
    const factors = [proposalFactor(3, 'preview:0'), proposalFactor(12, 'preview:1', 'supporting')]
    const model = buildGoalCardModel(
      item(
        'create_goal',
        {
          action: 'create',
          definition: {
            title: 'Sustainable saving',
            priority: 'high',
            effective_from: '2026-08-07',
            factors,
          },
        },
        {
          factors,
          metric_snapshot: {
            health: 'healthy',
            completeness: 'complete',
            factors: [
              {
                factor_rule_id: 'preview:0',
                label: 'Savings rate',
                health: 'at_risk',
                observation: { canonical_value: '17', unit: 'percent' },
              },
              {
                factor_rule_id: 'preview:1',
                label: 'Savings rate',
                health: 'healthy',
                observation: { canonical_value: '22', unit: 'percent' },
              },
            ],
          },
        }
      )
    )

    if (model.mode !== 'definition') throw new Error('Expected definition model')
    expect(model.factors.map((factor) => [factor.key, factor.currentValue, factor.window])).toEqual(
      [
        ['preview:0', '17', '3 trailing months'],
        ['preview:1', '22', '12 trailing months'],
      ]
    )
  })

  it('renders funding intent without binding or initial-transfer drift fields', () => {
    const model = buildGoalCardModel(
      item(
        'create_goal',
        {
          action: 'create',
          definition: {
            title: 'Japan trip',
            priority: 'medium',
            effective_from: '2026-08-07',
            factors: [],
            funding_plan: { currency: 'JPY', target_amount: '500000' },
          },
        },
        { factors: [], metric_snapshot: {} }
      )
    )

    expect(model).toMatchObject({
      mode: 'definition',
      fundingPlan: { currency: 'JPY', targetAmount: '500000' },
      factors: [],
    })
    expect(model).not.toHaveProperty('funding')
  })

  it('renders the frozen flat funding-binding proposal contract', () => {
    const model = buildGoalCardModel(
      item(
        'rebind_goal_funding',
        {
          action: 'rebind',
          goal_id: 'goal-1',
          funding_mode: 'existing',
          existing_account_id: 'account-jpy-2',
          reason: 'Use dedicated travel account',
        },
        {
          action: 'rebind',
          goal_id: 'goal-1',
          goal_title: 'Japan trip',
          funding_mode: 'existing',
          plan_currency: 'JPY',
          selected_account_id: 'account-jpy-2',
          selected_account_name: 'Travel reserve',
          selected_account_currency: 'JPY',
          current_binding_revision: 1,
          current_funding_amount: '0',
          expected_state: {
            definition_revision_id: 'definition-2',
            lifecycle_state: 'active',
            funding_binding_revision: 1,
          },
          can_execute: true,
          blockers: [],
          reason: 'Use dedicated travel account',
        }
      )
    )

    expect(model).toMatchObject({
      mode: 'binding',
      action: 'rebind',
      goalId: 'goal-1',
      fundingMode: 'existing',
      planCurrency: 'JPY',
      selectedAccountId: 'account-jpy-2',
      selectedAccountName: 'Travel reserve',
      selectedAccountCurrency: 'JPY',
      currentBindingRevision: 1,
      currentFundingAmount: '0',
      expectedDefinitionRevisionId: 'definition-2',
      expectedLifecycleState: 'active',
      expectedFundingBindingRevision: 1,
      canExecute: true,
      blockers: [],
      reason: 'Use dedicated travel account',
    })
  })

  it('renders lifecycle independently from definition, health, and funding', () => {
    const model = buildGoalCardModel(
      item(
        'transition_goal_lifecycle',
        { goal_id: 'goal-1', to_state: 'paused', reason: 'Review assumptions' },
        { title: 'Emergency resilience', from_state: 'active' }
      )
    )

    expect(model).toMatchObject({
      mode: 'lifecycle',
      goalId: 'goal-1',
      fromState: 'active',
      lifecycleState: 'paused',
      reason: 'Review assumptions',
    })
  })

  it('preserves canonical source, destination, frozen quote, settlement, and fee details', () => {
    const model = buildGoalCardModel(
      item(
        'contribute_goal_funds',
        {
          action: 'contribute',
          goal_id: 'goal-1',
          source_account_id: 'account-hkd',
          amount: '999',
          settled_amount: '999',
          executed_fx_rate: '1',
          fx_fee_amount: '999',
          fx_fee_currency: 'USD',
          idempotency_key: 'goal-contribution-1',
        },
        {
          goal_id: 'goal-1',
          goal_title: 'Japan trip',
          definition_revision_id: 'definition-2',
          lifecycle_state: 'active',
          binding_revision: 3,
          funding_account_id: 'goal-jpy',
          funding_amount: '100000',
          direction: 'contribution',
          source_account_id: 'account-hkd',
          source_account_name: 'HSBC One',
          source_currency: 'HKD',
          source_available_balance: '25000',
          destination_account_id: 'goal-jpy',
          destination_account_name: 'Japan trip account',
          destination_currency: 'JPY',
          source_amount: '1000',
          settled_amount: '19000',
          executed_fx_rate: '19',
          fx_fee_amount: '25',
          fx_fee_currency: 'HKD',
          is_cross_currency: true,
          quote_date: '2026-08-07',
          system_fx_rate: '18.9',
          estimated_settled_amount: '18900',
          rate_source: 'ecb-reference',
          settlement_source: 'ecb',
          requires_settlement_confirmation: true,
        }
      )
    )

    expect(model).toMatchObject({
      mode: 'funds',
      funds: {
        direction: 'contribution',
        title: 'Japan trip',
        definitionRevisionId: 'definition-2',
        lifecycleState: 'active',
        bindingRevision: 3,
        fundingAccountId: 'goal-jpy',
        fundingAmount: '100000',
        sourceId: 'account-hkd',
        source: 'HSBC One',
        destinationId: 'goal-jpy',
        destination: 'Japan trip account',
        amount: '1000',
        sourceCurrency: 'HKD',
        settledAmount: '19000',
        destinationCurrency: 'JPY',
        executedRate: '19',
        feeAmount: '25',
        sourceAvailableBalance: '25000',
        systemFxRate: '18.9',
        systemSettledAmount: '18900',
        rateSource: 'ecb-reference',
        quoteDate: '2026-08-07',
        feeCurrency: 'HKD',
        requiresSettlementConfirmation: true,
      },
    })
  })

  it('renders the canonical archive preview and return legs without payload aliases', () => {
    const model = buildGoalCardModel(
      item(
        'archive_goal',
        {
          goal_id: 'goal-1',
          replacement_account_ids: { 'source-1': 'account-2' },
          fx_overrides: {
            'source-1': {
              settled_amount: '1580',
              executed_fx_rate: '0.1264',
              fx_fee_amount: '3',
              fx_fee_currency: 'HKD',
            },
          },
        },
        {
          goal_id: 'goal-1',
          goal_title: 'Japan trip',
          definition_revision_id: 'definition-2',
          lifecycle_state: 'active',
          binding_revision: 3,
          funding_account_id: 'goal-jpy',
          funding_mode: 'virtual',
          current_amount: '12500',
          currency: 'JPY',
          quote_date: '2026-08-07',
          can_archive: true,
          blockers: [],
          return_legs: [
            {
              source_id: 'source-1',
              original_account_id: 'original-1',
              original_account_name: 'HSBC One',
              destination_account_id: 'account-2',
              destination_account_name: 'DBS Multiplier',
              source_amount: '12500',
              source_currency: 'JPY',
              destination_currency: 'HKD',
              system_fx_rate: '0.052',
              estimated_settled_amount: '650',
              executed_fx_rate: '0.0525',
              settled_amount: '656.25',
              settlement_source: 'bank-confirmed',
              is_cross_currency: true,
              requires_settlement_confirmation: true,
              requires_replacement: false,
            },
          ],
        }
      )
    )

    expect(model).toMatchObject({
      mode: 'archive',
      goalId: 'goal-1',
      title: 'Japan trip',
      definitionRevisionId: 'definition-2',
      lifecycleState: 'active',
      bindingRevision: 3,
      fundingAccountId: 'goal-jpy',
      fundingMode: 'virtual',
      currentAmount: '12500',
      currency: 'JPY',
      quoteDate: '2026-08-07',
      canArchive: true,
      blockers: [],
      returnLegs: [
        {
          sourceId: 'source-1',
          originalAccountId: 'original-1',
          originalAccountName: 'HSBC One',
          destinationAccountId: 'account-2',
          destinationAccountName: 'DBS Multiplier',
          sourceAmount: '12500',
          settledAmount: '656.25',
          executedRate: '0.0525',
          requiresSettlementConfirmation: true,
        },
      ],
    })
  })

  it('renders the canonical binding card without a generic fallback', () => {
    const proposal = item(
      'bind_goal_funding',
      { action: 'bind', goal_id: 'goal-1', funding_mode: 'virtual' },
      {
        goal_id: 'goal-1',
        goal_title: 'Japan trip',
        action: 'bind',
        funding_mode: 'virtual',
        plan_currency: 'JPY',
        selected_account_id: null,
        selected_account_name: 'Japan trip account',
        selected_account_currency: 'JPY',
        current_binding_revision: null,
        current_funding_amount: '0',
        expected_state: {
          definition_revision_id: 'definition-1',
          lifecycle_state: 'active',
          funding_binding_revision: null,
        },
        can_execute: true,
        blockers: [],
        reason: null,
      }
    )

    render(
      renderGoalCard(
        proposal,
        false,
        [],
        {},
        vi.fn(),
        vi.fn(),
        vi.fn(),
        vi.fn().mockResolvedValue(undefined),
        false,
        false
      )
    )

    expect(screen.getByText('Goal funding binding · bind · goal-1')).toBeInTheDocument()
    expect(screen.getByText('Funding state before approval')).toBeInTheDocument()
    expect(screen.getByText('Japan trip account')).toBeInTheDocument()
    expect(screen.getAllByText('Unbound').length).toBeGreaterThan(0)
    expect(screen.queryByText(/Unsupported Goal command/)).not.toBeInTheDocument()
  })

  it('renders the canonical Goal funding state returned by an approved command', () => {
    const proposal = item(
      'bind_goal_funding',
      { action: 'bind', goal_id: 'goal-1', funding_mode: 'existing' },
      {
        goal_id: 'goal-1',
        goal_title: 'Emergency resilience',
        action: 'bind',
        funding_mode: 'existing',
        plan_currency: 'HKD',
        selected_account_id: 'account-1',
        selected_account_name: 'HSBC One',
        selected_account_currency: 'HKD',
        current_binding_revision: null,
        current_funding_amount: '0',
        expected_state: {
          definition_revision_id: 'definition-1',
          lifecycle_state: 'active',
          funding_binding_revision: null,
        },
        can_execute: true,
        blockers: [],
        reason: null,
      }
    )
    proposal.status = 'approved'
    proposal.execution_result = {
      goal: {
        id: 'goal-1',
        definition: {
          title: 'Emergency resilience',
          funding_plan: { currency: 'HKD', target_amount: '20000' },
        },
        funding: {
          binding_revision: 1,
          funding_mode: 'existing',
          current_amount: '71891.76',
          funding_account: {
            id: 'account-1',
            name: 'HSBC One',
            currency_code: 'HKD',
          },
        },
      },
    }

    render(
      renderGoalCard(
        proposal,
        false,
        [],
        {},
        vi.fn(),
        vi.fn(),
        vi.fn(),
        vi.fn().mockResolvedValue(undefined),
        false,
        false
      )
    )

    expect(screen.getByText('Funding state after approval')).toBeInTheDocument()
    expect(screen.getByText('Binding revision 1')).toBeInTheDocument()
    expect(screen.getByText('Applied binding')).toBeInTheDocument()
    expect(screen.getByText('Balance 71,891.76 HKD')).toBeInTheDocument()
  })

  it('formats canonical Decimal strings without crossing the JS number boundary', () => {
    expect(formatGoalValue('9007199254740993.123456', null)).toBe('9,007,199,254,740,993.12')
    expect(formatGoalValue('9007199254740993.12', 'HKD')).toBe('9,007,199,254,740,993.12 HKD')
    expect(formatGoalValue('-0.000001', 'percent')).toBe('0.00%')
    expect(formatGoalValue('1.2300', null)).toBe('1.23')
  })
})
