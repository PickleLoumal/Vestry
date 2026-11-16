import type { Goal, GoalExpectedState } from './api'

export function createGoalCommandIdempotencyKey(command: string, goalId = 'new') {
  const nonce =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `goal:${goalId}:${command}:${nonce}`
}

export function goalExpectedState(goal: {
  definition: Pick<Goal['definition'], 'id'>
  lifecycle_state: Goal['lifecycle_state']
  funding?: Pick<NonNullable<Goal['funding']>, 'binding_revision'> | null
}): GoalExpectedState {
  return {
    definition_revision_id: goal.definition.id,
    lifecycle_state: goal.lifecycle_state,
    funding_binding_revision: goal.funding?.binding_revision ?? null,
  }
}
