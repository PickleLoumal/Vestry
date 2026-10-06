import { moneyDisplayString } from '@/components/common/MoneyParts'
import {
  formatGoalDecimalValue,
  normalizeGoalDecimal,
  roundGoalDecimal,
} from '../../../goals/goalDecimal'
import type { ProposalItemView } from '../../proposals/types'
import { asRecord, humanizeKey } from '../shared/formatters'

export type GoalFactorProposalView = {
  key: string
  label: string
  unit: string | null
  enabled: boolean
  role: string
  effect: string
  direction: 'at_least' | 'at_most'
  healthyBoundary: string | null
  criticalBoundary: string | null
  currentValue: string | null
  health: string
  window: string
}

export type GoalFundingPlanProposalView = {
  currency: string
  targetAmount: string | null
  startDate: string | null
  targetDate: string | null
  monthlyContribution: string | null
}

export type GoalFundsProposalView = {
  direction: 'contribution' | 'release'
  title: string
  definitionRevisionId: string | null
  lifecycleState: string | null
  bindingRevision: number | null
  fundingAccountId: string | null
  fundingAmount: string | null
  sourceId: string | null
  source: string
  destinationId: string | null
  destination: string
  amount: string | null
  sourceCurrency: string | null
  settledAmount: string | null
  destinationCurrency: string | null
  executedRate: string | null
  feeAmount: string | null
  feeCurrency: string | null
  sourceAvailableBalance: string | null
  isCrossCurrency: boolean
  quoteDate: string | null
  systemFxRate: string | null
  systemSettledAmount: string | null
  rateSource: string | null
  settlementSource: string | null
  requiresSettlementConfirmation: boolean
}

export type GoalArchiveReturnLegView = {
  sourceId: string
  originalAccountId: string | null
  originalAccountName: string
  destinationAccountId: string | null
  destinationAccountName: string | null
  sourceAmount: string | null
  sourceCurrency: string | null
  destinationCurrency: string | null
  systemFxRate: string | null
  estimatedSettledAmount: string | null
  settledAmount: string | null
  executedRate: string | null
  settlementSource: string | null
  isCrossCurrency: boolean
  requiresSettlementConfirmation: boolean
  requiresReplacement: boolean
}

export type GoalCardModel =
  | {
      mode: 'definition'
      action: 'create' | 'revise'
      title: string
      goalId: string | null
      purpose: string | null
      priority: string | null
      effectiveFrom: string | null
      factors: GoalFactorProposalView[]
      fundingPlan: GoalFundingPlanProposalView | null
      includeAccountBalance: boolean | null
      fundingAccountName: string | null
      fundingAccountId: string | null
      fundingAccountNetwork: string | null
      fundingAccountLast4: string | null
      previewHealth: string | null
      previewCompleteness: string | null
    }
  | {
      mode: 'lifecycle'
      title: string
      goalId: string | null
      lifecycleState: string | null
      fromState: string | null
      reason: string | null
    }
  | {
      mode: 'binding'
      action: 'bind' | 'rebind' | 'unbind'
      title: string
      goalId: string | null
      fundingMode: string | null
      planCurrency: string | null
      selectedAccountId: string | null
      selectedAccountName: string | null
      selectedAccountCurrency: string | null
      stateTiming: 'before_approval' | 'after_approval'
      currentBindingRevision: number | null
      currentFundingAmount: string | null
      expectedDefinitionRevisionId: string | null
      expectedLifecycleState: string | null
      expectedFundingBindingRevision: number | null
      canExecute: boolean
      blockers: string[]
      reason: string | null
    }
  | {
      mode: 'funds'
      title: string
      goalId: string | null
      funds: GoalFundsProposalView
    }
  | {
      mode: 'archive'
      title: string
      goalId: string | null
      definitionRevisionId: string | null
      lifecycleState: string | null
      bindingRevision: number | null
      fundingAccountId: string | null
      fundingMode: string | null
      currentAmount: string | null
      currency: string | null
      quoteDate: string | null
      canArchive: boolean
      blockers: string[]
      returnLegs: GoalArchiveReturnLegView[]
    }
  | {
      mode: 'unsupported'
      title: string
      actionType: string
    }

const text = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value.trim() : null

const number = (value: unknown): number | null => {
  if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return null
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

const decimal = (value: unknown): string | null =>
  typeof value === 'string' && normalizeGoalDecimal(value) !== null ? value : null

const factorSignature = (rule: Record<string, unknown>): string => {
  const scope = asRecord(rule.scope)
  const window = asRecord(rule.window)
  return [
    text(rule.metric_key) ?? '',
    JSON.stringify(scope),
    text(window.kind) ?? '',
    number(window.months) ?? '',
  ].join(':')
}

const factorAssessmentsByRuleId = (details: Record<string, unknown>) => {
  const snapshot = asRecord(details.metric_snapshot)
  const assessments = Array.isArray(snapshot.factors) ? snapshot.factors : []
  return new Map(
    assessments.flatMap((entry) => {
      const record = asRecord(entry)
      const ruleId = text(record.factor_rule_id)
      return ruleId ? ([[ruleId, record]] as const) : []
    })
  )
}

const factorWindowLabel = (windowValue: unknown): string => {
  const window = asRecord(windowValue)
  const kind = text(window.kind) ?? 'current_position'
  const trailingMonths = number(window.months)
  if (kind === 'trailing_months' && trailingMonths !== null) {
    return `${trailingMonths} trailing months`
  }
  return humanizeKey(kind)
}

const parseFactor = (
  value: unknown,
  assessments: Map<string, Record<string, unknown>>
): GoalFactorProposalView => {
  const rule = asRecord(value)
  const proposalRuleId = text(rule.proposal_factor_rule_id)
  const assessment = proposalRuleId ? (assessments.get(proposalRuleId) ?? {}) : {}
  const observation = asRecord(assessment.observation)
  const metricKey = text(rule.metric_key) ?? 'Unnamed factor'
  return {
    key: proposalRuleId ?? text(rule.identity_key) ?? factorSignature(rule),
    label: text(rule.label) ?? text(assessment.label) ?? humanizeKey(metricKey),
    unit: text(rule.unit) ?? text(observation.unit),
    enabled: rule.enabled === true,
    role: text(rule.presentation_role) ?? '—',
    effect: text(rule.health_effect) ?? '—',
    direction: text(rule.direction) === 'at_most' ? 'at_most' : 'at_least',
    healthyBoundary: decimal(rule.healthy_boundary),
    criticalBoundary: decimal(rule.critical_boundary),
    currentValue: decimal(observation.canonical_value),
    health: text(assessment.health) ?? 'unknown',
    window: factorWindowLabel(rule.window),
  }
}

const parseFactors = (details: Record<string, unknown>): GoalFactorProposalView[] => {
  const assessments = factorAssessmentsByRuleId(details)
  const factors = Array.isArray(details.factors) ? details.factors : []
  return factors.map((entry) => parseFactor(entry, assessments))
}

const parseFundingPlan = (value: unknown): GoalFundingPlanProposalView | null => {
  const plan = asRecord(value)
  const currency = text(plan.currency)
  if (!currency) return null
  return {
    currency,
    targetAmount: decimal(plan.target_amount),
    startDate: text(plan.start_date),
    targetDate: text(plan.target_date),
    monthlyContribution: decimal(plan.monthly_contribution),
  }
}

const bindingAction = (actionType: string): 'bind' | 'rebind' | 'unbind' | null => {
  if (actionType === 'bind_goal_funding') return 'bind'
  if (actionType === 'rebind_goal_funding') return 'rebind'
  if (actionType === 'unbind_goal_funding') return 'unbind'
  return null
}

const parseFunds = (
  item: ProposalItemView,
  details: Record<string, unknown>
): GoalFundsProposalView | null => {
  const expectedDirection =
    item.action_type === 'contribute_goal_funds'
      ? 'contribution'
      : item.action_type === 'release_goal_funds'
        ? 'release'
        : null
  const direction = text(details.direction)
  if (!expectedDirection || direction !== expectedDirection) return null
  return {
    direction: expectedDirection,
    title: text(details.goal_title) ?? item.current_revision.summary,
    definitionRevisionId: text(details.definition_revision_id),
    lifecycleState: text(details.lifecycle_state),
    bindingRevision: number(details.binding_revision),
    fundingAccountId: text(details.funding_account_id),
    fundingAmount: decimal(details.funding_amount),
    sourceId: text(details.source_account_id),
    source: text(details.source_account_name) ?? 'Source account',
    destinationId: text(details.destination_account_id),
    destination: text(details.destination_account_name) ?? 'Destination account',
    amount: decimal(details.source_amount),
    sourceCurrency: text(details.source_currency),
    settledAmount: decimal(details.settled_amount),
    destinationCurrency: text(details.destination_currency),
    executedRate: decimal(details.executed_fx_rate),
    feeAmount: decimal(details.fx_fee_amount),
    feeCurrency: text(details.fx_fee_currency),
    sourceAvailableBalance: decimal(details.source_available_balance),
    isCrossCurrency: details.is_cross_currency === true,
    quoteDate: text(details.quote_date),
    systemFxRate: decimal(details.system_fx_rate),
    systemSettledAmount: decimal(details.estimated_settled_amount),
    rateSource: text(details.rate_source),
    settlementSource: text(details.settlement_source),
    requiresSettlementConfirmation: details.requires_settlement_confirmation === true,
  }
}

const parseArchiveReturnLegs = (details: Record<string, unknown>): GoalArchiveReturnLegView[] => {
  const returnLegs = Array.isArray(details.return_legs) ? details.return_legs : []
  return returnLegs.map((value) => {
    const leg = asRecord(value)
    return {
      sourceId: text(leg.source_id) ?? 'Unknown source',
      originalAccountId: text(leg.original_account_id),
      originalAccountName: text(leg.original_account_name) ?? 'Original account',
      destinationAccountId: text(leg.destination_account_id),
      destinationAccountName: text(leg.destination_account_name),
      sourceAmount: decimal(leg.source_amount),
      sourceCurrency: text(leg.source_currency),
      destinationCurrency: text(leg.destination_currency),
      systemFxRate: decimal(leg.system_fx_rate),
      estimatedSettledAmount: decimal(leg.estimated_settled_amount),
      settledAmount: decimal(leg.settled_amount),
      executedRate: decimal(leg.executed_fx_rate),
      settlementSource: text(leg.settlement_source),
      isCrossCurrency: leg.is_cross_currency === true,
      requiresSettlementConfirmation: leg.requires_settlement_confirmation === true,
      requiresReplacement: leg.requires_replacement === true,
    }
  })
}

type DefinitionCardModel = Extract<GoalCardModel, { mode: 'definition' }>
type LifecycleCardModel = Extract<GoalCardModel, { mode: 'lifecycle' }>
type BindingCardModel = Extract<GoalCardModel, { mode: 'binding' }>
type FundsCardModel = Extract<GoalCardModel, { mode: 'funds' }>
type ArchiveCardModel = Extract<GoalCardModel, { mode: 'archive' }>
type UnsupportedCardModel = Extract<GoalCardModel, { mode: 'unsupported' }>

const unsupportedCardModel = (item: ProposalItemView): UnsupportedCardModel => ({
  mode: 'unsupported',
  title: item.current_revision.summary,
  actionType: item.action_type,
})

const parseBlockers = (value: unknown): string[] => {
  if (!Array.isArray(value)) return []
  return value.flatMap((entry) => {
    const blocker = text(entry)
    return blocker ? [blocker] : []
  })
}

const buildDefinitionCardModel = (
  item: ProposalItemView,
  payload: Record<string, unknown>,
  details: Record<string, unknown>
): DefinitionCardModel => {
  const definition = asRecord(payload.definition)
  const snapshot = asRecord(details.metric_snapshot)
  const fundingBindingPreview = asRecord(details.funding_binding_preview)
  const executedGoal = executedGoalFrom(item)
  const executedFunding = asRecord(executedGoal?.funding)
  const executedFundingAccount = asRecord(executedFunding.funding_account)
  return {
    mode: 'definition',
    action: item.action_type === 'create_goal' ? 'create' : 'revise',
    title: text(definition.title) ?? item.current_revision.summary,
    goalId: text(payload.goal_id),
    purpose: text(definition.purpose),
    priority: text(definition.priority),
    effectiveFrom: text(definition.effective_from),
    factors: parseFactors(details),
    fundingPlan: parseFundingPlan(definition.funding_plan),
    fundingAccountName:
      text(executedFundingAccount.name) ?? text(fundingBindingPreview.selected_account_name),
    fundingAccountId:
      text(executedFundingAccount.id) ?? text(fundingBindingPreview.existing_account_id),
    fundingAccountNetwork: text(executedFundingAccount.card_network),
    fundingAccountLast4: text(executedFundingAccount.card_last4),
    includeAccountBalance:
      typeof fundingBindingPreview.include_account_balance === 'boolean'
        ? fundingBindingPreview.include_account_balance
        : null,
    previewHealth: text(snapshot.health),
    previewCompleteness: text(snapshot.completeness),
  }
}

const buildLifecycleCardModel = (
  item: ProposalItemView,
  payload: Record<string, unknown>,
  details: Record<string, unknown>
): LifecycleCardModel => ({
  mode: 'lifecycle',
  title: text(details.title) ?? item.current_revision.summary,
  goalId: text(payload.goal_id),
  lifecycleState: text(payload.to_state),
  fromState: text(details.from_state),
  reason: text(payload.reason),
})

type BindingDisplayState = Pick<
  BindingCardModel,
  | 'title'
  | 'goalId'
  | 'fundingMode'
  | 'planCurrency'
  | 'selectedAccountId'
  | 'selectedAccountName'
  | 'selectedAccountCurrency'
  | 'stateTiming'
  | 'currentBindingRevision'
  | 'currentFundingAmount'
>

const proposedBindingDisplayState = (
  details: Record<string, unknown>,
  fallbackTitle: string
): BindingDisplayState => ({
  title: text(details.goal_title) ?? fallbackTitle,
  goalId: text(details.goal_id),
  fundingMode: text(details.funding_mode),
  planCurrency: text(details.plan_currency),
  selectedAccountId: text(details.selected_account_id),
  selectedAccountName: text(details.selected_account_name),
  selectedAccountCurrency: text(details.selected_account_currency),
  stateTiming: 'before_approval',
  currentBindingRevision: number(details.current_binding_revision),
  currentFundingAmount: decimal(details.current_funding_amount),
})

const executedGoalFrom = (item: ProposalItemView): Record<string, unknown> | null => {
  const result = asRecord(item.execution_result)
  const goal = asRecord(result.goal)
  return text(goal.id) ? goal : null
}

const appliedBindingDisplayState = (
  goal: Record<string, unknown>,
  fallbackTitle: string
): BindingDisplayState => {
  const definition = asRecord(goal.definition)
  const fundingPlan = asRecord(definition.funding_plan)
  const funding = asRecord(goal.funding)
  const account = asRecord(funding.funding_account)
  return {
    title: text(definition.title) ?? fallbackTitle,
    goalId: text(goal.id),
    fundingMode: text(funding.funding_mode),
    planCurrency: text(fundingPlan.currency),
    selectedAccountId: text(account.id),
    selectedAccountName: text(account.name),
    selectedAccountCurrency: text(account.currency_code),
    stateTiming: 'after_approval',
    currentBindingRevision: number(funding.binding_revision),
    currentFundingAmount: decimal(funding.current_amount),
  }
}

const buildBindingCardModel = (
  item: ProposalItemView,
  details: Record<string, unknown>,
  action: 'bind' | 'rebind' | 'unbind'
): BindingCardModel | UnsupportedCardModel => {
  if (text(details.action) !== action) return unsupportedCardModel(item)
  const expectedState = asRecord(details.expected_state)
  const executedGoal = executedGoalFrom(item)
  const displayState = executedGoal
    ? appliedBindingDisplayState(executedGoal, item.current_revision.summary)
    : proposedBindingDisplayState(details, item.current_revision.summary)
  return {
    mode: 'binding',
    action,
    ...displayState,
    expectedDefinitionRevisionId: text(expectedState.definition_revision_id),
    expectedLifecycleState: text(expectedState.lifecycle_state),
    expectedFundingBindingRevision: number(expectedState.funding_binding_revision),
    canExecute: details.can_execute === true,
    blockers: parseBlockers(details.blockers),
    reason: text(details.reason),
  }
}

const buildFundsCardModel = (
  item: ProposalItemView,
  details: Record<string, unknown>
): FundsCardModel | UnsupportedCardModel => {
  const funds = parseFunds(item, details)
  if (!funds) return unsupportedCardModel(item)
  return {
    mode: 'funds',
    title: funds.title,
    goalId: text(details.goal_id),
    funds,
  }
}

const buildArchiveCardModel = (
  item: ProposalItemView,
  details: Record<string, unknown>
): ArchiveCardModel => ({
  mode: 'archive',
  title: text(details.goal_title) ?? item.current_revision.summary,
  goalId: text(details.goal_id),
  definitionRevisionId: text(details.definition_revision_id),
  lifecycleState: text(details.lifecycle_state),
  bindingRevision: number(details.binding_revision),
  fundingAccountId: text(details.funding_account_id),
  fundingMode: text(details.funding_mode),
  currentAmount: decimal(details.current_amount),
  currency: text(details.currency),
  quoteDate: text(details.quote_date),
  canArchive: details.can_archive === true,
  blockers: parseBlockers(details.blockers),
  returnLegs: parseArchiveReturnLegs(details),
})

export const buildGoalCardModel = (item: ProposalItemView): GoalCardModel => {
  const payload = asRecord(item.current_revision.payload)
  const details = asRecord(item.current_revision.details)
  if (item.action_type === 'create_goal' || item.action_type === 'revise_goal_definition') {
    return buildDefinitionCardModel(item, payload, details)
  }
  if (item.action_type === 'transition_goal_lifecycle') {
    return buildLifecycleCardModel(item, payload, details)
  }
  const action = bindingAction(item.action_type)
  if (action) return buildBindingCardModel(item, details, action)
  if (item.action_type === 'contribute_goal_funds' || item.action_type === 'release_goal_funds') {
    return buildFundsCardModel(item, details)
  }
  if (item.action_type === 'archive_goal') return buildArchiveCardModel(item, details)
  return unsupportedCardModel(item)
}

export const goalLabel = (value: string | null): string => (value ? humanizeKey(value) : '—')

export const formatGoalValue = (value: string | null, unit: string | null): string => {
  if (value === null) return 'Unavailable'
  const rounded = roundGoalDecimal(value, 2)
  if (rounded === null) return 'Unavailable'
  const formatted = moneyDisplayString(rounded, null, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
  if (unit === 'percent') return `${formatted}%`
  if (unit === 'months') return `${formatted} months`
  return formatGoalDecimalValue(rounded, unit) ?? 'Unavailable'
}
