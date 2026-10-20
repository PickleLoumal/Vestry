import {
  LinearGoalHealthStatus,
  getLinearGoalHealthColor,
} from '@/components/goals/LinearGoalHealthStatus'
import type { GoalHealth } from '@/components/goals/api'
import type { BudgetHealth } from '@/shared/api/budgetPlan'

const states: Record<BudgetHealth, { health: GoalHealth; label: string }> = {
  on_track: { health: 'healthy', label: 'On track' },
  watch: { health: 'at_risk', label: 'Watch' },
  at_risk: { health: 'at_risk', label: 'At risk' },
  critical: { health: 'critical', label: 'Off track' },
  exhausted: { health: 'critical', label: 'Budget reached' },
  unknown: { health: 'unknown', label: 'No estimate' },
  complete: { health: 'healthy', label: 'Complete' },
  not_started: { health: 'unknown', label: 'Not started' },
  no_budget: { health: 'unknown', label: 'No allocation' },
}

/** Display server decisions without deriving another risk policy in the browser. */
export function getBudgetHealthColor(health?: BudgetHealth | null): string {
  return getLinearGoalHealthColor(states[health ?? 'unknown'].health)
}

export function BudgetHealthStatus({ health }: { health?: BudgetHealth | null }) {
  return <LinearGoalHealthStatus {...states[health ?? 'unknown']} />
}

export function isBudgetCritical(health?: BudgetHealth | null): boolean {
  return health === 'critical' || health === 'exhausted'
}
