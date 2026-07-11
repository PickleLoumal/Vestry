export const ONBOARDING_STEPS = ['profile_goals', 'accounts', 'categories', 'budget'] as const

export type OnboardingStep = (typeof ONBOARDING_STEPS)[number]
export type OnboardingStatus = 'not_started' | 'in_progress' | 'completed'
export type OnboardingStepStatus = 'pending' | 'draft' | 'confirmed'
export type OnboardingDraft = Record<string, unknown>

export interface OnboardingStepState {
  step: OnboardingStep
  status: OnboardingStepStatus
  draft: OnboardingDraft | null
  version: number
  confirmedEntityIds: string[]
}

export interface OnboardingState {
  status: OnboardingStatus
  currentStep: OnboardingStep | null
  sessionId: string | null
  steps: OnboardingStepState[]
  createdAt: string | null
  updatedAt: string | null
  completedAt: string | null
}

export interface OnboardingStateWire {
  status: OnboardingStatus
  current_step: OnboardingStep | null
  session_id: string | null
  steps: Array<{
    step: OnboardingStep
    status: OnboardingStepStatus
    draft: OnboardingDraft | null
    version: number
    confirmed_entity_ids: string[]
  }>
  created_at: string | null
  updated_at: string | null
  completed_at: string | null
}

export interface OnboardingConfirmResult {
  state: OnboardingState
  confirmedStep: OnboardingStep
  createdEntityIds: string[]
  idempotentRetry: boolean
}

export interface OnboardingConfirmResultWire {
  state: OnboardingStateWire
  confirmed_step: OnboardingStep
  created_entity_ids: string[]
  idempotent_retry: boolean
}
