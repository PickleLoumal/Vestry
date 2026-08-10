import type { GoalFactorRuleInput } from '@/components/goals/api'

export function goalFactorSetValidationError(factors: GoalFactorRuleInput[]) {
  const enabledFactors = factors.filter((factor) => factor.enabled)
  if (
    enabledFactors.length > 0 &&
    !enabledFactors.some((factor) => factor.health_effect === 'required')
  ) {
    return 'Factor-backed Goals require at least one required health factor.'
  }
  if (
    enabledFactors.length > 0 &&
    enabledFactors.filter((factor) => factor.presentation_role === 'primary').length !== 1
  ) {
    return 'Factor-backed Goals require exactly one enabled primary factor.'
  }
  const identities = new Set<string>()
  for (const [index, factor] of factors.entries()) {
    const identity = JSON.stringify([
      factor.metric_key,
      factor.scope?.type ?? 'ledger',
      factor.window.kind,
      factor.window.months ?? null,
    ])
    if (identities.has(identity)) {
      return `Factor ${index + 1} repeats the same metric, scope, and window.`
    }
    identities.add(identity)
  }
  return null
}
