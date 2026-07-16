import { customFetch } from '@/shared/api/fetcher'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export type GoalMetricOperator = 'gte' | 'lte' | 'eq'
export type GoalStatus = 'draft' | 'active' | 'paused' | 'completed' | 'archived'
export type GoalPriority = 'critical' | 'standard' | 'aspirational'
export type GoalKind = 'quantified' | 'savings'
export type SavingsFundingMode = 'existing' | 'virtual'

export type SavingsFundingAccount = {
  id: string
  name: string
  currency_code: string
  is_virtual: boolean
  current_balance: number
}

export type SavingsSourceBreakdownItem = {
  source_id: string
  account_id: string | null
  account_name: string
  contributed_amount: number
  outstanding_amount: number
}

export type GoalSavings = {
  funding_mode: SavingsFundingMode
  funding_account: SavingsFundingAccount
  target_amount: number | null
  current_amount: number
  percentage: number | null
  funded: boolean
  source_breakdown: SavingsSourceBreakdownItem[]
}

export type GoalSavingsCreate = {
  funding_mode: SavingsFundingMode
  target_amount?: number
  currency?: string
  existing_account_id?: string
  initial_contribution?: {
    source_account_id: string
    amount: number
    settled_amount?: number
    executed_fx_rate?: number
    fx_fee_amount?: number
    fx_fee_currency?: string
  }
}

export type SavingsGoalCreateRequest = {
  kind: 'savings'
  title: string
  status: GoalStatus
  priority: GoalPriority
  target_date?: string
  savings: GoalSavingsCreate
}

export type GoalMetricTarget = {
  metric_id: string
  operator: GoalMetricOperator
  target_value: number
  unit?: string | null
  label?: string | null
}

export type GoalGuardrail = GoalMetricTarget & {
  enabled?: boolean
}

export type GoalEvaluationSnapshot = {
  id?: string
  goal_id?: string
  evaluated_at?: string
  primary_metric_value?: Record<string, unknown>
  guardrail_values?: Record<string, unknown>[]
  health_score?: number | null
  status?: string
  blockers?: Record<string, unknown>[]
  quant_meta?: Record<string, unknown>
  created_at?: string
}

export type Goal = {
  id: string
  kind?: GoalKind
  title: string
  template_id?: string
  status: GoalStatus
  priority: GoalPriority
  scope_type?: string
  scope_ref_id?: string | null
  scope_value?: string | null
  primary_metric?: GoalMetricTarget | null
  guardrails?: GoalGuardrail[]
  target_date?: string | null
  savings?: GoalSavings | null
  metadata?: Record<string, unknown>
  latest_snapshot?: GoalEvaluationSnapshot | null
  created_at: string
  updated_at: string
}

export type GoalListResponse = {
  goals: Goal[]
  total: number
}

export type GoalEvaluationResponse = {
  snapshots: GoalEvaluationSnapshot[]
  total: number
}

export type GoalFundsDirection = 'contribution' | 'release'

export type GoalFundsPreview = {
  direction: GoalFundsDirection
  source_account_id: string
  source_account_name: string
  source_currency: string
  destination_account_id: string
  destination_account_name: string
  destination_currency: string
  source_amount: number
  system_fx_rate: number
  estimated_settled_amount: number
  is_cross_currency: boolean
  requires_settlement_confirmation: boolean
  rate_source: string
}

export type GoalFundsMutationRequest = {
  account_id: string
  amount: number
  settled_amount?: number
  executed_fx_rate?: number
  fx_fee_amount?: number
  fx_fee_currency?: string
  idempotency_key: string
}

export type GoalArchiveRequest = {
  replacement_account_ids?: Record<string, string>
  fx_overrides?: Record<string, Record<string, unknown>>
}

export type GoalArchiveReturnLeg = {
  source_id: string
  original_account_id: string | null
  original_account_name: string
  destination_account_id: string | null
  destination_account_name: string | null
  source_amount: number
  source_currency: string
  destination_currency: string
  system_fx_rate: number
  estimated_settled_amount: number
  is_cross_currency: boolean
  requires_replacement: boolean
}

export type GoalArchivePreview = {
  funding_mode: SavingsFundingMode
  current_amount: number
  currency: string
  can_archive: boolean
  blockers: string[]
  return_legs: GoalArchiveReturnLeg[]
}

export type GoalMutationResponse = {
  success: boolean
  goal: Goal | null
  message: string
}

export type GoalFundsMutationResponse = {
  success: boolean
  goal: Goal
  transaction: Record<string, unknown>
  message: string
}

export const goalKeys = {
  all: ['goals'] as const,
  list: (activeOnly: boolean) => [...goalKeys.all, 'list', activeOnly] as const,
}

export function useGoals(activeOnly = false) {
  return useQuery({
    queryKey: goalKeys.list(activeOnly),
    queryFn: async () =>
      customFetch<GoalListResponse>(`/goals?active_only=${activeOnly ? 'true' : 'false'}`, {
        method: 'GET',
      }),
    staleTime: 0,
    refetchOnMount: 'always',
  })
}

export function useEvaluateGoals() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (body: { cash_flow_months?: number } = {}) =>
      customFetch<GoalEvaluationResponse>('/goals/evaluate', {
        method: 'POST',
        body: {
          limit: 500,
          max_pages: 10,
          cash_flow_months: body.cash_flow_months ?? 12,
          shock_income_drop_pct: 0.2,
          shock_expense_increase_pct: 0.15,
        },
      }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: goalKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['quant'] }),
      ])
    },
  })
}

export function useUpdateGoalStatus() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ goalId, status }: { goalId: string; status: GoalStatus }) =>
      customFetch<{ success: boolean; goal: Goal | null; message: string }>(
        `/goals/${encodeURIComponent(goalId)}`,
        {
          method: 'PATCH',
          body: { status },
        }
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: goalKeys.all })
    },
  })
}

export function useCreateSavingsGoal() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (body: SavingsGoalCreateRequest) =>
      customFetch<{ success: boolean; goal: Goal | null; message: string }>('/goals', {
        method: 'POST',
        body,
      }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: goalKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['accounts'] }),
        queryClient.invalidateQueries({ queryKey: ['/accounts/'] }),
        queryClient.invalidateQueries({ queryKey: ['quant'] }),
      ])
    },
  })
}

function useInvalidateGoalFundsQueries() {
  const queryClient = useQueryClient()

  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: goalKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['accounts'] }),
      queryClient.invalidateQueries({ queryKey: ['/accounts/'] }),
      queryClient.invalidateQueries({ queryKey: ['transactions'] }),
      queryClient.invalidateQueries({ queryKey: ['quant'] }),
    ])
  }
}

export function usePreviewGoalFunds(goalId: string, direction: GoalFundsDirection) {
  return useMutation({
    mutationFn: async ({
      account_id,
      amount,
    }: Pick<GoalFundsMutationRequest, 'account_id' | 'amount'>) =>
      customFetch<GoalFundsPreview>(
        `/goals/${encodeURIComponent(goalId)}/${
          direction === 'contribution' ? 'contributions' : 'releases'
        }/preview`,
        {
          method: 'POST',
          body:
            direction === 'contribution'
              ? { source_account_id: account_id, amount }
              : { destination_account_id: account_id, amount },
        }
      ),
  })
}

export function useMoveGoalFunds(goalId: string, direction: GoalFundsDirection) {
  const invalidateGoalFundsQueries = useInvalidateGoalFundsQueries()

  return useMutation({
    mutationFn: async ({ account_id, ...request }: GoalFundsMutationRequest) =>
      customFetch<GoalFundsMutationResponse>(
        `/goals/${encodeURIComponent(goalId)}/${
          direction === 'contribution' ? 'contributions' : 'releases'
        }`,
        {
          method: 'POST',
          body:
            direction === 'contribution'
              ? { source_account_id: account_id, ...request }
              : { destination_account_id: account_id, ...request },
        }
      ),
    onSuccess: invalidateGoalFundsQueries,
  })
}

export function useArchiveSavingsGoal(goalId: string) {
  const invalidateGoalFundsQueries = useInvalidateGoalFundsQueries()

  return useMutation({
    mutationFn: async (request: GoalArchiveRequest = {}) =>
      customFetch<GoalMutationResponse>(`/goals/${encodeURIComponent(goalId)}/archive`, {
        method: 'POST',
        body: request,
      }),
    onSuccess: invalidateGoalFundsQueries,
  })
}

export function usePreviewSavingsGoalArchive(goalId: string) {
  return useMutation({
    mutationFn: async (request: Pick<GoalArchiveRequest, 'replacement_account_ids'> = {}) =>
      customFetch<GoalArchivePreview>(`/goals/${encodeURIComponent(goalId)}/archive/preview`, {
        method: 'POST',
        body: request,
      }),
  })
}
