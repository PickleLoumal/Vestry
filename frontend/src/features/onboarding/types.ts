import type { CsvImportCategoryTreeNode } from '@/features/csv-import/types'
import type { CreateAccountMorphingSubmitData } from '@/pages/AccountsPage/CreateAccountMorphingForm'
import type { CsvOnboardingAccountDraft } from './CsvOnboardingFlow'

export const ONBOARDING_STEPS = [
  'profile-setup',
  'api-keys',
  'source',
  'upload',
  'accounts',
  'manual-account',
  'categories',
  'financial-picture',
  'review',
] as const

export type OnboardingStep = (typeof ONBOARDING_STEPS)[number]
export type OnboardingStatus = 'not_started' | 'in_progress' | 'completed'

export interface OnboardingDraft {
  source?: 'csv' | 'manual'
  preferred_name?: string
  reporting_currency?: string
  average_monthly_take_home_income?: string
  average_monthly_all_in_expenses?: string
  income_stability?: string
  accounts?: CreateAccountMorphingSubmitData[]
  manual_account_drafts?: CsvOnboardingAccountDraft[]
  categories?: CsvImportCategoryTreeNode[]
  csv_import_session_id?: string | null
}

export interface OnboardingHealthSnapshot {
  metrics: Record<string, { value: number | null; status: string; source: string }>
  source_legend: Record<string, string>
}

export interface OnboardingStateWire {
  status: OnboardingStatus
  current_step: OnboardingStep | null
  version: number
  draft: OnboardingDraft
  created_at: string | null
  updated_at: string | null
  completed_at: string | null
  completion_entity_ids_by_type: Record<string, string[]>
  initial_health_snapshot: OnboardingHealthSnapshot | null
}

export interface OnboardingState {
  status: OnboardingStatus
  currentStep: OnboardingStep | null
  version: number
  draft: OnboardingDraft
  createdAt: string | null
  updatedAt: string | null
  completedAt: string | null
  completionEntityIdsByType: Record<string, string[]>
  initialHealthSnapshot: OnboardingHealthSnapshot | null
}

export interface OnboardingCompleteResult {
  state: OnboardingState
  entityIdsByType: Record<string, string[]>
  healthSnapshot: OnboardingHealthSnapshot
  idempotentRetry: boolean
}
