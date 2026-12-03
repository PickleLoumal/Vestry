import {
  archiveFundedGoalGoalsGoalIdArchivePost,
  bindGoalFundingGoalsGoalIdFundingBindingsPost,
  contributeToGoalGoalsGoalIdContributionsPost,
  createGoalDefinitionRevisionGoalsGoalIdDefinitionRevisionsPost,
  createGoalGoalsPost,
  getGoalFactorCatalogGoalsFactorsCatalogGet,
  getGoalFundingHistoryGoalsGoalIdFundingHistoryGet,
  getGoalGoalsGoalIdGet,
  getGoalHealthSeriesBatchGoalsHealthSeriesGet,
  getGoalMetricSeriesGoalsGoalIdMetricSeriesGet,
  getGoalPortfolioGoalsPortfolioGet,
  previewFundedGoalArchiveGoalsGoalIdArchivePreviewPost,
  previewGoalContributionGoalsGoalIdContributionsPreviewPost,
  previewGoalFundingBindingGoalsGoalIdFundingBindingsPreviewPost,
  previewGoalReleaseGoalsGoalIdReleasesPreviewPost,
  rebindGoalFundingGoalsGoalIdFundingBindingsRebindPost,
  releaseFromGoalGoalsGoalIdReleasesPost,
  setGoalFundingBalanceInclusionGoalsGoalIdFundingBindingsBalanceInclusionPost,
  transitionGoalLifecycleGoalsGoalIdLifecycleTransitionsPost,
  unbindGoalFundingGoalsGoalIdFundingBindingsUnbindPost,
} from '@/shared/api/generated/endpoints/goals/goals'
import type {
  GoalArchiveActionability as GeneratedGoalArchiveActionability,
  GoalArchiveFxOverride as GeneratedGoalArchiveFxOverride,
  GoalArchivePreview as GeneratedGoalArchivePreview,
  GoalArchivePreviewRequest as GeneratedGoalArchivePreviewRequest,
  GoalArchiveRequest as GeneratedGoalArchiveRequest,
  GoalArchiveReturnLeg as GeneratedGoalArchiveReturnLeg,
  GoalAssessmentScopePayload as GeneratedGoalAssessmentScopePayload,
  GoalCompleteness as GeneratedGoalCompleteness,
  GoalCreateRequest as GeneratedGoalCreateRequest,
  GoalDataAvailability as GeneratedGoalDataAvailability,
  GoalDefinitionInput as GeneratedGoalDefinitionInput,
  GoalFactorCatalogItem as GeneratedGoalFactorCatalogItem,
  GoalFactorCatalogResponse as GeneratedGoalFactorCatalogResponse,
  GoalFactorDirection as GeneratedGoalFactorDirection,
  GoalFactorRole as GeneratedGoalFactorRole,
  GoalFactorRuleInput as GeneratedGoalFactorRuleInput,
  GoalFactorScope as GeneratedGoalFactorScope,
  GoalFactorWindow as GeneratedGoalFactorWindow,
  GoalFreshness as GeneratedGoalFreshness,
  GoalFundingBindingActionability as GeneratedGoalFundingBindingActionability,
  GoalFundingMode as GeneratedGoalFundingMode,
  GoalFundingProgressScopePayload as GeneratedGoalFundingProgressScopePayload,
  GoalFundsMutationResponse as GeneratedGoalFundsMutationResponse,
  GoalHealth as GeneratedGoalHealth,
  GoalHealthEffect as GeneratedGoalHealthEffect,
  GoalHealthSeriesPoint as GeneratedGoalHealthSeriesPoint,
  GoalHealthSeriesScopePayload as GeneratedGoalHealthSeriesScopePayload,
  GoalLifecycleState as GeneratedGoalLifecycleState,
  GoalMetricSeriesResponse as GeneratedGoalMetricSeriesResponse,
  GoalMutationResponse as GeneratedGoalMutationResponse,
  GoalObservationScopePayload as GeneratedGoalObservationScopePayload,
  GoalPeriodState as GeneratedGoalPeriodState,
  GoalPortfolioResponse as GeneratedGoalPortfolioResponse,
  GoalPriority as GeneratedGoalPriority,
  GoalTransferPreview as GeneratedGoalTransferPreview,
  GoalTransferQuote as GeneratedGoalTransferQuote,
  GoalArchiveWriteCommand,
  GoalAssessmentResponse,
  GoalContributionRequest,
  GoalDefinitionResponse,
  GoalExpectedOperationalState,
  GoalFactorAssessmentResponse,
  GoalFactorObservationResponse,
  GoalFactorRuleResponse,
  GoalFundingAccountResponse,
  GoalFundingBalanceInclusionRequest,
  GoalFundingBindRequest,
  GoalFundingBindingPreviewRequest,
  GoalFundingHistoryResponse,
  GoalFundingPlanInput,
  GoalFundingRebindRequest,
  GoalFundingResponse,
  GoalFundingSourceResponse,
  GoalFundingUnbindRequest,
  GoalHealthInputResponse,
  GoalHealthSeriesBatchResponse,
  GoalHealthSeriesResponse,
  GoalLifecycleTransitionRequest,
  GoalReleaseRequest,
  GoalResponse,
  GoalTransferWriteCommand,
} from '@/shared/api/generated/model'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export type GoalLifecycleState = GeneratedGoalLifecycleState
export type GoalPriority = GeneratedGoalPriority
export type GoalHealth = GeneratedGoalHealth
export type GoalCompleteness = GeneratedGoalCompleteness
export type GoalFactorDirection = GeneratedGoalFactorDirection
export type GoalFactorRole = GeneratedGoalFactorRole
export type GoalHealthEffect = GeneratedGoalHealthEffect
export type GoalFundingMode = GeneratedGoalFundingMode
export type GoalFundsDirection = 'contribution' | 'release'
export type GoalDecimal = string
export type GoalDataAvailability = GeneratedGoalDataAvailability
export type GoalPeriodState = GeneratedGoalPeriodState
export type GoalFundingPlan = GoalFundingPlanInput
export type GoalFactorWindow = GeneratedGoalFactorWindow
export type GoalFactorScope = GeneratedGoalFactorScope
export type GoalFactorRuleInput = GeneratedGoalFactorRuleInput
export type GoalFactorRule = GoalFactorRuleResponse
export type GoalObservationScopePayload = GeneratedGoalObservationScopePayload
export type GoalAssessmentScopePayload = GeneratedGoalAssessmentScopePayload
export type GoalFactorObservation = GoalFactorObservationResponse
export type GoalFactorAssessment = GoalFactorAssessmentResponse
export type GoalHealthInput = GoalHealthInputResponse
export type GoalAssessment = GoalAssessmentResponse
export type GoalDefinition = GoalDefinitionResponse
export type GoalFundingAccount = GoalFundingAccountResponse
export type GoalFundingSource = GoalFundingSourceResponse
export type GoalFundingProgressScopePayload = GeneratedGoalFundingProgressScopePayload
export type GoalFunding = GoalFundingResponse
export type GoalFundingHistory = GoalFundingHistoryResponse
export type Goal = GoalResponse
export type GoalPortfolioResponse = GeneratedGoalPortfolioResponse
export type GoalFreshness = GeneratedGoalFreshness
export type GoalHealthSeriesPoint = GeneratedGoalHealthSeriesPoint
export type GoalHealthSeries = GoalHealthSeriesResponse
export type GoalHealthSeriesScopePayload = GeneratedGoalHealthSeriesScopePayload
export type GoalHealthSeriesBatch = GoalHealthSeriesBatchResponse
export type GoalMetricSeries = GeneratedGoalMetricSeriesResponse
export type GoalFactorCatalogItem = GeneratedGoalFactorCatalogItem
export type GoalFactorCatalogResponse = GeneratedGoalFactorCatalogResponse
export type GoalDefinitionInput = GeneratedGoalDefinitionInput
export type GoalCreateRequest = GeneratedGoalCreateRequest
export type GoalExpectedState = GoalExpectedOperationalState
export type GoalFundingBindingInput = GoalFundingBindRequest
export type GoalFundingBalanceInclusionInput = GoalFundingBalanceInclusionRequest
export type GoalFundingRebindInput = GoalFundingRebindRequest
export type GoalFundingBindingPreviewInput = GoalFundingBindingPreviewRequest
export type GoalFundingBindingActionability = GeneratedGoalFundingBindingActionability
export type GoalTransferPreview = GeneratedGoalTransferPreview
export type GoalTransferQuote = GeneratedGoalTransferQuote
export type GoalTransferWritePayload = GoalTransferWriteCommand
export type GoalFundsMutationRequest = GoalContributionRequest
export type GoalFundsMutationResponse = GeneratedGoalFundsMutationResponse
export type GoalArchiveFxOverride = GeneratedGoalArchiveFxOverride
export type GoalArchivePreviewRequest = GeneratedGoalArchivePreviewRequest
export type GoalArchiveReturnLeg = GeneratedGoalArchiveReturnLeg
export type GoalArchivePreview = GeneratedGoalArchivePreview
export type GoalArchiveActionability = GeneratedGoalArchiveActionability
export type GoalArchiveWritePayload = GoalArchiveWriteCommand
export type GoalArchiveRequest = GeneratedGoalArchiveRequest
export type GoalMutationResponse = GeneratedGoalMutationResponse

export type GoalFundsPreviewInput = {
  account_id: string
  amount: GoalDecimal
  settled_amount?: GoalDecimal
  executed_fx_rate?: GoalDecimal
  fx_fee_amount?: GoalDecimal
  fx_fee_currency?: string
}

export const goalKeys = {
  all: ['goals'] as const,
  portfolio: (lifecycleStates: readonly GoalLifecycleState[]) =>
    [...goalKeys.all, 'portfolio', [...lifecycleStates]] as const,
  definition: (goalId: string) => [...goalKeys.all, 'definition', goalId] as const,
  fundingHistory: (goalId: string) => [...goalKeys.all, 'funding-history', goalId] as const,
  healthSeriesBatch: (goalIds: string[], startDate?: string, endDate?: string) =>
    [...goalKeys.all, 'health-series-batch', ...goalIds, startDate, endDate] as const,
  metricSeries: (
    goalId: string,
    startDate?: string,
    endDate?: string,
    factorRuleIds?: readonly string[]
  ) => [...goalKeys.all, 'metric-series', goalId, startDate, endDate, factorRuleIds] as const,
  factorCatalog: [...['goals'], 'factor-catalog'] as const,
}

const DEFAULT_GOAL_PORTFOLIO_STATES = [
  'active',
  'paused',
] as const satisfies readonly GoalLifecycleState[]

export function useGoals(
  lifecycleStates: readonly GoalLifecycleState[] = DEFAULT_GOAL_PORTFOLIO_STATES
) {
  return useQuery({
    queryKey: goalKeys.portfolio(lifecycleStates),
    queryFn: () => getGoalPortfolioGoalsPortfolioGet({ lifecycle_states: [...lifecycleStates] }),
    staleTime: 0,
    refetchOnMount: 'always',
  })
}

export function useGoal(goalId: string | null) {
  return useQuery({
    queryKey: goalKeys.definition(goalId ?? ''),
    queryFn: () => getGoalGoalsGoalIdGet(goalId ?? ''),
    enabled: Boolean(goalId),
  })
}

export function useGoalFundingHistory(goalId: string | null) {
  return useQuery({
    queryKey: goalKeys.fundingHistory(goalId ?? ''),
    queryFn: () => getGoalFundingHistoryGoalsGoalIdFundingHistoryGet(goalId ?? ''),
    enabled: Boolean(goalId),
  })
}

export function useGoalHealthSeries(
  goalId: string | null,
  range?: { startDate?: string; endDate?: string }
) {
  const batch = useGoalHealthSeriesBatch(goalId ? [goalId] : [], range)
  return {
    ...batch,
    data: batch.data?.series.find((series) => series.goal_id === goalId),
  }
}

export function useGoalHealthSeriesBatch(
  goalIds: string[],
  range?: { startDate?: string; endDate?: string }
) {
  return useQuery({
    queryKey: goalKeys.healthSeriesBatch(goalIds, range?.startDate, range?.endDate),
    queryFn: () =>
      getGoalHealthSeriesBatchGoalsHealthSeriesGet({
        goal_ids: goalIds,
        start_date: range?.startDate,
        end_date: range?.endDate,
        include_partial: true,
      }),
    enabled: goalIds.length > 0,
  })
}

export function useGoalMetricSeries(
  goalId: string | null,
  range?: { startDate?: string; endDate?: string; factorRuleIds?: string[] }
) {
  return useQuery({
    queryKey: goalKeys.metricSeries(
      goalId ?? '',
      range?.startDate,
      range?.endDate,
      range?.factorRuleIds
    ),
    queryFn: () =>
      getGoalMetricSeriesGoalsGoalIdMetricSeriesGet(goalId ?? '', {
        factor_rule_ids: range?.factorRuleIds,
        start_date: range?.startDate,
        end_date: range?.endDate,
        include_partial: true,
      }),
    enabled: Boolean(goalId),
    placeholderData: (previousData) => previousData,
  })
}

export function useGoalFactorCatalog() {
  return useQuery({
    queryKey: goalKeys.factorCatalog,
    queryFn: () => getGoalFactorCatalogGoalsFactorsCatalogGet(),
    staleTime: Number.POSITIVE_INFINITY,
  })
}

function useInvalidateGoalQueries() {
  const queryClient = useQueryClient()
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: goalKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['accounts'] }),
      queryClient.invalidateQueries({ queryKey: ['/accounts/'] }),
      queryClient.invalidateQueries({ queryKey: ['transactions'] }),
      queryClient.invalidateQueries({ queryKey: ['financial'] }),
    ])
  }
}

export function useCreateGoal() {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (request: Parameters<typeof createGoalGoalsPost>[0]) => createGoalGoalsPost(request),
    onSuccess: invalidate,
  })
}

export function useBindGoalFunding() {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: ({ goal_id, binding }: { goal_id: string; binding: GoalFundingBindingInput }) =>
      bindGoalFundingGoalsGoalIdFundingBindingsPost(goal_id, binding),
    onSuccess: invalidate,
  })
}

export function usePreviewGoalFundingBinding() {
  return useMutation({
    mutationFn: ({
      goal_id,
      request,
    }: { goal_id: string; request: GoalFundingBindingPreviewInput }) =>
      previewGoalFundingBindingGoalsGoalIdFundingBindingsPreviewPost(goal_id, request),
  })
}

export function useRebindGoalFunding(goalId: string) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (body: GoalFundingRebindInput) =>
      rebindGoalFundingGoalsGoalIdFundingBindingsRebindPost(goalId, body),
    onSuccess: invalidate,
  })
}

export function useSetGoalFundingBalanceInclusion(goalId: string) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (body: GoalFundingBalanceInclusionInput) =>
      setGoalFundingBalanceInclusionGoalsGoalIdFundingBindingsBalanceInclusionPost(goalId, body),
    onSuccess: invalidate,
  })
}

export function useUnbindGoalFunding(goalId: string) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (body: GoalFundingUnbindRequest) =>
      unbindGoalFundingGoalsGoalIdFundingBindingsUnbindPost(goalId, body),
    onSuccess: invalidate,
  })
}

export function useReviseGoalDefinition(goalId: string) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (body: {
      idempotency_key: string
      expected_state: GoalExpectedState
      definition: GoalDefinitionInput
    }) => createGoalDefinitionRevisionGoalsGoalIdDefinitionRevisionsPost(goalId, body),
    onSuccess: invalidate,
  })
}

export function useTransitionGoalLifecycle() {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: ({ goal_id, ...body }: GoalLifecycleTransitionRequest & { goal_id: string }) =>
      transitionGoalLifecycleGoalsGoalIdLifecycleTransitionsPost(goal_id, body),
    onSuccess: invalidate,
  })
}

export function usePreviewGoalFunds(goalId: string, direction: GoalFundsDirection) {
  return useMutation({
    mutationFn: ({ account_id, ...request }: GoalFundsPreviewInput) =>
      direction === 'contribution'
        ? previewGoalContributionGoalsGoalIdContributionsPreviewPost(goalId, {
            source_account_id: account_id,
            ...request,
          })
        : previewGoalReleaseGoalsGoalIdReleasesPreviewPost(goalId, {
            destination_account_id: account_id,
            ...request,
          }),
  })
}

export function useMoveGoalFunds(goalId: string, direction: GoalFundsDirection) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (request: GoalFundsMutationRequest) =>
      direction === 'contribution'
        ? contributeToGoalGoalsGoalIdContributionsPost(goalId, request)
        : releaseFromGoalGoalsGoalIdReleasesPost(goalId, request as GoalReleaseRequest),
    onSuccess: invalidate,
  })
}

export function useArchiveGoal(goalId: string) {
  const invalidate = useInvalidateGoalQueries()
  return useMutation({
    mutationFn: (request: GoalArchiveRequest) =>
      archiveFundedGoalGoalsGoalIdArchivePost(goalId, request),
    onSuccess: invalidate,
  })
}

export function usePreviewGoalArchive(goalId: string) {
  return useMutation({
    mutationFn: (request: GoalArchivePreviewRequest = {}) =>
      previewFundedGoalArchiveGoalsGoalIdArchivePreviewPost(goalId, request),
  })
}
